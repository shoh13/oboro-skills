#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime as dt
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import socket
import sys
import threading
import webbrowser

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import qa_check
import reflexion
import workbench_io

UI_HTML_PATH = SCRIPTS_DIR / "workbench_ui.html"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
VALID_QA_DRIVERS = ("auto", "orca", "playwright", "static")
MAX_BODY_BYTES = 16 * 1024 * 1024


def validate_host(host: str) -> str:
    if host not in LOOPBACK_HOSTS:
        raise ValueError(f"non-loopback host refused: {host!r} (allowed: 127.0.0.1, localhost, ::1)")
    return host


def validate_qa_driver(driver: object) -> str:
    if not isinstance(driver, str) or driver not in VALID_QA_DRIVERS:
        raise ValueError(f"invalid qa driver: {driver!r} (allowed: {', '.join(VALID_QA_DRIVERS)})")
    return driver


def allowed_origins(host: str, port: int) -> frozenset[str]:
    origins = {
        f"http://127.0.0.1:{port}",
        f"http://localhost:{port}",
    }
    if host == "::1":
        origins.add(f"http://[::1]:{port}")
    return frozenset(origins)


def server_url(host: str, port: int) -> str:
    formatted_host = f"[{host}]" if ":" in host else host
    return f"http://{formatted_host}:{port}/"


def serialize_snapshot(snapshot: workbench_io.DocumentSnapshot) -> dict:
    return {
        "filePath": snapshot.file_path,
        "fileName": snapshot.file_name,
        "docType": snapshot.doc_type,
        "theme": snapshot.theme,
        "manifest": snapshot.manifest,
        "sections": [{"id": s.id, "title": s.title} for s in snapshot.sections],
        "tokens": dict(snapshot.tokens),
        "presets": [
            {
                "name": p.name,
                "source": p.source,
                "path": p.path,
                "tokens": dict(p.tokens),
            }
            for p in snapshot.presets
        ],
    }


def parse_save_payload(body: dict) -> workbench_io.WriteBackPatch:
    raw_tokens = body.get("tokens")
    raw_sections = body.get("sections")
    raw_theme = body.get("theme")

    if raw_tokens is None:
        tokens: dict[str, str] = {}
    elif isinstance(raw_tokens, dict):
        tokens = raw_tokens
    else:
        raise ValueError("tokens must be an object")

    if raw_sections is None:
        sections: dict[str, str] = {}
    elif isinstance(raw_sections, dict):
        sections = raw_sections
    else:
        raise ValueError("sections must be an object")

    if raw_theme is not None and not isinstance(raw_theme, str):
        raise ValueError("theme must be a string or null")

    return workbench_io.WriteBackPatch(tokens=tokens, sections=sections, theme=raw_theme)


def _require_non_empty_str(body: dict, field: str) -> str:
    raw = body.get(field)
    if not isinstance(raw, str):
        raise ValueError(f"{field} must be a non-empty string")
    trimmed = raw.strip()
    if not trimmed:
        raise ValueError(f"{field} must be a non-empty string")
    return trimmed


def parse_lesson_payload(body: dict) -> dict[str, str]:
    raw_playbook = body.get("playbook")
    if not isinstance(raw_playbook, str) or raw_playbook not in reflexion.VALID_PLAYBOOKS:
        raise ValueError(
            f"invalid playbook: {raw_playbook!r} (allowed: {', '.join(reflexion.VALID_PLAYBOOKS)})"
        )

    if "theme" not in body:
        theme = "all"
    else:
        raw_theme = body["theme"]
        if not isinstance(raw_theme, str):
            raise ValueError("theme must be a non-empty string")
        theme = raw_theme.strip()
        if not theme or (theme != "all" and not workbench_io.THEME_NAME_RE.fullmatch(theme)):
            raise ValueError(f"invalid theme: {raw_theme!r}")

    return {
        "playbook": raw_playbook,
        "theme": theme,
        "trigger": _require_non_empty_str(body, "trigger"),
        "before": _require_non_empty_str(body, "before"),
        "after": _require_non_empty_str(body, "after"),
        "rule": _require_non_empty_str(body, "rule"),
    }


class _WorkbenchHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        target_path: Path,
        host: str,
        qa_driver: str,
    ) -> None:
        if host == "::1":
            self.address_family = socket.AF_INET6
        self.target_path = target_path
        self.bound_host = host
        self.qa_driver = qa_driver
        self.write_lock = threading.Lock()
        self.lesson_lock = threading.Lock()
        super().__init__(server_address, handler_cls)


class _WorkbenchHandler(BaseHTTPRequestHandler):
    server: _WorkbenchHTTPServer

    def log_message(self, format: str, *args) -> None:
        return

    def _send_bytes(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def _origin_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        port = self.server.server_address[1]
        return origin.strip() in allowed_origins(self.server.bound_host, port)

    def _read_json_body(self) -> dict:
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ValueError("invalid Content-Length header") from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValueError(f"request body size out of range: {length}")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"malformed JSON body: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("JSON body must be an object")
        return parsed

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/":
            self._send_bytes(HTTPStatus.OK, UI_HTML_PATH.read_bytes(), "text/html; charset=utf-8")
            return
        if path == "/doc":
            self._send_bytes(HTTPStatus.OK, self.server.target_path.read_bytes(), "text/html; charset=utf-8")
            return
        if path == "/api/meta":
            snapshot = workbench_io.load_document_snapshot(self.server.target_path)
            self._send_json(HTTPStatus.OK, serialize_snapshot(snapshot))
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def do_POST(self) -> None:
        if not self._origin_allowed():
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden origin"})
            return

        path = self.path.split("?", 1)[0]
        if path not in ("/api/save", "/api/qa", "/api/lesson"):
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return

        try:
            body = self._read_json_body()
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/lesson":
            try:
                lesson = parse_lesson_payload(body)
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            now = dt.datetime.now(dt.timezone.utc).astimezone()
            lesson_id = f"les-{now.strftime('%Y%m%d')}-{secrets.token_hex(3)}"
            record = {
                "id": lesson_id,
                "created_at": now.isoformat(timespec="seconds"),
                **lesson,
            }
            with self.server.lesson_lock:
                data_dir = reflexion.resolve_data_dir()
                records = reflexion.load_lessons(data_dir)
                records.append(record)
                reflexion.save_lessons(data_dir, records)
            self._send_json(
                HTTPStatus.OK,
                {
                    "saved": True,
                    "id": lesson_id,
                    "total": len(records),
                    "bloatWarning": len(records) > reflexion.BLOAT_THRESHOLD,
                },
            )
            return

        if path == "/api/save":
            try:
                patch = parse_save_payload(body)
                with self.server.write_lock:
                    result = workbench_io.write_back(self.server.target_path, patch)
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            self._send_json(
                HTTPStatus.OK,
                {
                    "saved": True,
                    "bytes": result.bytes_written,
                    "updatedTokens": list(result.updated_tokens),
                    "updatedSections": list(result.updated_sections),
                    "theme": result.theme,
                },
            )
            return

        raw_driver = body.get("driver")
        try:
            driver = self.server.qa_driver if raw_driver is None else validate_qa_driver(raw_driver)
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        _, report = qa_check.run_qa(self.server.target_path, driver=driver)
        self._send_json(HTTPStatus.OK, report)


def create_server(
    target_path: Path,
    host: str = "127.0.0.1",
    port: int = 0,
    qa_driver: str = "auto",
) -> ThreadingHTTPServer:
    resolved_host = validate_host(host)
    resolved_driver = validate_qa_driver(qa_driver)
    resolved_target = Path(target_path).expanduser().resolve()
    if not resolved_target.is_file():
        raise FileNotFoundError(f"target HTML file not found: {resolved_target}")
    return _WorkbenchHTTPServer(
        (resolved_host, port),
        _WorkbenchHandler,
        target_path=resolved_target,
        host=resolved_host,
        qa_driver=resolved_driver,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Start the shitate Sidecar Workbench local server.")
    parser.add_argument("html", help="Target shitate HTML file path")
    parser.add_argument("--host", default="127.0.0.1", help="Loopback host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=0, help="Port number (default: 0 for ephemeral)")
    parser.add_argument("--no-open", action="store_true", help="Do not open the browser automatically")
    parser.add_argument(
        "--qa-driver",
        choices=VALID_QA_DRIVERS,
        default="auto",
        help="Default QA driver for /api/qa (default: auto)",
    )
    args = parser.parse_args(argv)

    try:
        server = create_server(
            Path(args.html),
            host=args.host,
            port=args.port,
            qa_driver=args.qa_driver,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    actual_port = server.server_address[1]
    url = server_url(args.host, actual_port)
    print(f"Sidecar Workbench listening on {url} (target={server.target_path})", flush=True)
    if not args.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
