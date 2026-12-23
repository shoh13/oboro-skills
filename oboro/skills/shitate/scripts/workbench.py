#!/usr/bin/env python3
"""shitate Sidecar のローカルサーバ（127.0.0.1 ループバック専用・標準ライブラリのみ）。

対象 HTML の種類で 2 つのモードに自動で切り替わる。
- deck（html-deck v2.0、#deck-ir あり）: フルオーサリング。編集は Deck IR に対して行い、保存時に
  compile_deck.py で単一 HTML を作り直す。SHA-256 の楽観ロックで外部更新との衝突を 409 で返し、
  deck_merge.py の 3-Way マージ結果を添える。
- document（v1.0 の文書系 3 プレイブックと v1.0 html-deck）: 軽量モード。:root トークンとテーマだけを書き戻す。

画面（workbench_web/）はビルド不要の素の JS で、Content-Security-Policy で自分の出どころのスクリプトだけを読む。
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import compile_deck  # noqa: E402
import deck_merge  # noqa: E402
import deck_schema  # noqa: E402
import qa_check  # noqa: E402
import reflexion  # noqa: E402
import workbench_io  # noqa: E402

WEB_DIR = SCRIPTS_DIR / "workbench_web"
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
VALID_QA_DRIVERS = ("auto", "orca", "playwright", "static")
MAX_BODY_BYTES = 16 * 1024 * 1024
UI_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "connect-src 'self'; frame-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'"
)
HOST_RE = re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]{1,5})?")
SSE_POLL_SECONDS = 0.4
SSE_HEARTBEAT_SECONDS = 15.0
ORCA_TIMEOUT = 6


def validate_host(host: str) -> str:
    if host not in LOOPBACK_HOSTS:
        raise ValueError(f"non-loopback host refused: {host!r} (allowed: 127.0.0.1, localhost, ::1)")
    return host


def validate_qa_driver(driver: object) -> str:
    if not isinstance(driver, str) or driver not in VALID_QA_DRIVERS:
        raise ValueError(f"invalid qa driver: {driver!r} (allowed: {', '.join(VALID_QA_DRIVERS)})")
    return driver


def allowed_origins(host: str, port: int) -> frozenset[str]:
    origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
    if host == "::1":
        origins.add(f"http://[::1]:{port}")
    return frozenset(origins)


def server_url(host: str, port: int) -> str:
    formatted_host = f"[{host}]" if ":" in host else host
    return f"http://{formatted_host}:{port}/"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _require_non_empty_str(body: dict, field: str) -> str:
    raw = body.get(field)
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return raw.strip()


def parse_lesson_payload(body: dict) -> dict[str, str]:
    raw_playbook = body.get("playbook")
    if not isinstance(raw_playbook, str) or raw_playbook not in reflexion.VALID_PLAYBOOKS:
        raise ValueError(f"invalid playbook: {raw_playbook!r} (allowed: {', '.join(reflexion.VALID_PLAYBOOKS)})")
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


def parse_token_payload(body: dict) -> workbench_io.WriteBackPatch:
    raw_tokens = body.get("tokens") or {}
    raw_theme = body.get("theme")
    if not isinstance(raw_tokens, dict):
        raise ValueError("tokens must be an object")
    if raw_theme is not None and not isinstance(raw_theme, str):
        raise ValueError("theme must be a string or null")
    return workbench_io.WriteBackPatch(tokens=raw_tokens, theme=raw_theme)


def _ir_from(body: dict, field: str) -> dict:
    ir = body.get(field)
    if not isinstance(ir, dict):
        raise ValueError(f"{field} must be a Deck IR object")
    errors = deck_schema.validate(ir)
    if errors:
        raise deck_schema.DeckIrError(errors)
    return ir


# ---------------------------------------------------------------- Orca 注釈

def _orca_json(orca: str, *args: str) -> dict:
    proc = subprocess.run([orca, *args, "--json"], capture_output=True, text=True, timeout=ORCA_TIMEOUT)
    data = json.loads(proc.stdout or "{}")
    if proc.returncode != 0 or not data.get("ok", False):
        raise RuntimeError((data.get("error") or {}).get("message") or proc.stderr.strip() or "orca command failed")
    return data.get("result") or {}


_NODE_ATTR_RE = re.compile(r"data-node-id\s*=\s*[\"']?([A-Za-z][A-Za-z0-9_-]*)")
_SECTION_ATTR_RE = re.compile(r"data-section-id\s*=\s*[\"']?([A-Za-z0-9_-]+)")


def normalize_annotation(raw: dict, index: int) -> dict:
    """Orca の注釈 1 件を、Sidecar のピン表示に要る形へ寄せる（フィールド名の違いは吸収する）。"""
    strings: list[str] = []

    def collect(v) -> None:
        if isinstance(v, str):
            strings.append(v)
        elif isinstance(v, dict):
            for x in v.values():
                collect(x)
        elif isinstance(v, list):
            for x in v:
                collect(x)

    collect(raw)
    blob = "\n".join(strings)
    text = next((raw.get(k) for k in ("comment", "note", "text", "body", "message") if isinstance(raw.get(k), str)), "")
    node = _NODE_ATTR_RE.search(blob)
    section = _SECTION_ATTR_RE.search(blob)
    rect = next((raw.get(k) for k in ("rect", "boundingBox", "bounds") if isinstance(raw.get(k), dict)), None)
    return {
        "n": index + 1,
        "id": str(raw.get("id", index + 1)),
        "text": text,
        "nodeId": node.group(1) if node else None,
        "sectionId": section.group(1) if section else None,
        "selector": next((raw.get(k) for k in ("selector", "cssSelector") if isinstance(raw.get(k), str)), None),
        "rect": rect,
    }


def fetch_orca_annotations(target: Path, port: int) -> dict:
    orca = qa_check._find_orca_cmd()
    if not orca:
        return {"available": False, "reason": "orca CLI が見つかりません", "annotations": []}
    try:
        tabs = _orca_json(orca, "tab", "list").get("tabs", [])
    except (OSError, subprocess.SubprocessError, RuntimeError, json.JSONDecodeError) as exc:
        return {"available": False, "reason": str(exc), "annotations": []}
    file_uri = target.resolve().as_uri()
    doc_urls = tuple(f"http://{h}:{port}/doc" for h in ("127.0.0.1", "localhost", "[::1]"))
    matched = [t for t in tabs if isinstance(t, dict) and (str(t.get("url", "")).split("#")[0] == file_uri or str(t.get("url", "")).startswith(doc_urls))]
    out: list[dict] = []
    for tab in matched:
        try:
            result = _orca_json(orca, "tab", "annotations", "--page", str(tab.get("browserPageId")))
        except (OSError, subprocess.SubprocessError, RuntimeError, json.JSONDecodeError):
            continue
        for raw in result.get("annotations", []) or []:
            if isinstance(raw, dict):
                out.append(normalize_annotation(raw, len(out)))
    return {"available": True, "tabs": len(matched), "annotations": out}


# ---------------------------------------------------------------- サーバ

class _WorkbenchHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, server_address, handler_cls, target_path: Path, host: str, qa_driver: str, data_dir: Path | None) -> None:
        if host == "::1":
            self.address_family = socket.AF_INET6
        self.target_path = target_path
        self.bound_host = host
        self.qa_driver = qa_driver
        self.data_dir = data_dir
        self.write_lock = threading.Lock()
        self.lesson_lock = threading.Lock()
        self.stopping = threading.Event()
        self.last_written_hash: str | None = None
        super().__init__(server_address, handler_cls)

    def server_close(self) -> None:
        self.stopping.set()
        super().server_close()

    def read_target(self) -> tuple[bytes, str]:
        data = self.target_path.read_bytes()
        return data, sha256_bytes(data)

    def mode(self, text: str) -> str:
        return "deck" if deck_schema.is_deck_v2(text) else "document"

    def theme_tokens(self, theme: str) -> dict[str, str]:
        return compile_deck.load_theme_tokens(theme, self.data_dir)


class _WorkbenchHandler(BaseHTTPRequestHandler):
    server: _WorkbenchHTTPServer
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:
        return

    def _send_bytes(self, status: int, body: bytes, content_type: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict) -> None:
        self._send_bytes(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _host_allowed(self) -> bool:
        """DNS リバインディング対策。ループバックの Host だけを受け付ける。"""
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or not HOST_RE.fullmatch(hosts[0].strip()):
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden host"})
            return False
        return True

    def _origin_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        return origin.strip() in allowed_origins(self.server.bound_host, self.server.server_address[1])

    def _read_json_body(self) -> dict:
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            raise ValueError("Content-Type must be application/json")
        try:
            length = int(self.headers.get("Content-Length", "0"))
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

    # ---------------------------------------------------------- GET

    def do_GET(self) -> None:
        if not self._host_allowed():
            return
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send_bytes(HTTPStatus.OK, (WEB_DIR / "index.html").read_bytes(), STATIC_TYPES[".html"], {"Content-Security-Policy": UI_CSP})
            return
        if path.startswith("/web/"):
            name = path[len("/web/"):]
            target = WEB_DIR / name
            if "/" in name or name.startswith(".") or target.suffix not in STATIC_TYPES or not target.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                return
            self._send_bytes(HTTPStatus.OK, target.read_bytes(), STATIC_TYPES[target.suffix], {"Content-Security-Policy": UI_CSP})
            return
        if path == "/doc":
            self._send_bytes(HTTPStatus.OK, self.server.target_path.read_bytes(), "text/html; charset=utf-8")
            return
        if path == "/api/meta":
            self._send_json(HTTPStatus.OK, self._meta())
            return
        if path == "/api/events":
            self._sse()
            return
        if path == "/api/orca-annotations":
            self._send_json(HTTPStatus.OK, fetch_orca_annotations(self.server.target_path, self.server.server_address[1]))
            return
        if path == "/api/export.pptx":
            self._export_pptx()
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def _meta(self) -> dict:
        data, file_hash = self.server.read_target()
        text = data.decode("utf-8")
        mode = self.server.mode(text)
        presets = [{"name": p.name, "source": p.source, "path": p.path, "tokens": dict(p.tokens)} for p in workbench_io.load_theme_presets(self.server.data_dir)]
        base = {
            "mode": mode,
            "filePath": str(self.server.target_path),
            "fileName": self.server.target_path.name,
            "fileHash": file_hash,
            "presets": presets,
            "orcaCli": bool(qa_check._find_orca_cmd()),
        }
        if mode == "deck":
            ir = deck_schema.extract_ir(text)
            base.update({"docType": "html-deck", "theme": ir["meta"]["theme"], "deckIr": ir, "irHash": deck_schema.ir_sha256(ir),
                         "schemaErrors": deck_schema.validate(ir)})
            return base
        snapshot = workbench_io.load_document_snapshot(self.server.target_path, self.server.data_dir)
        base.update({
            "docType": snapshot.doc_type, "theme": snapshot.theme, "manifest": snapshot.manifest,
            "sections": [{"id": s.id, "title": s.title} for s in snapshot.sections], "tokens": dict(snapshot.tokens),
        })
        return base

    def _sse(self) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        target = self.server.target_path

        def stamp():
            try:
                st = target.stat()
                return (st.st_mtime_ns, st.st_size)
            except OSError:
                return None

        last_stamp = stamp()
        last_hash = self.server.read_target()[1]
        last_beat = time.monotonic()
        try:
            self.wfile.write(f"event: hello\ndata: {json.dumps({'fileHash': last_hash})}\n\n".encode())
            self.wfile.flush()
            while not self.server.stopping.wait(SSE_POLL_SECONDS):
                cur = stamp()
                if cur != last_stamp:
                    last_stamp = cur
                    data, file_hash = self.server.read_target()
                    if file_hash != last_hash:
                        last_hash = file_hash
                        if file_hash != self.server.last_written_hash:
                            payload = {"event": "external-change", "fileHash": file_hash}
                            text = data.decode("utf-8", errors="replace")
                            if deck_schema.is_deck_v2(text):
                                try:
                                    payload["irHash"] = deck_schema.ir_sha256(deck_schema.extract_ir(text))
                                except (ValueError, json.JSONDecodeError):
                                    payload["irHash"] = None
                            self.wfile.write(f"event: external-change\ndata: {json.dumps(payload)}\n\n".encode())
                            self.wfile.flush()
                if time.monotonic() - last_beat > SSE_HEARTBEAT_SECONDS:
                    last_beat = time.monotonic()
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            return

    def _export_pptx(self) -> None:
        import export_pptx

        text = self.server.target_path.read_text(encoding="utf-8")
        ir = deck_schema.extract_ir(text) if deck_schema.is_deck_v2(text) else None
        if ir is None:
            self._send_json(HTTPStatus.CONFLICT, {"error": ".pptx 書き出しは html-deck v2.0 だけに対応します"})
            return
        data = export_pptx.export_pptx_bytes(ir, self.server.theme_tokens(ir["meta"]["theme"]))
        name = self.server.target_path.with_suffix(".pptx").name
        self._send_bytes(HTTPStatus.OK, data, "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                         {"Content-Disposition": f"attachment; filename*=UTF-8''{_quote(name)}"})

    # ---------------------------------------------------------- POST

    def do_POST(self) -> None:
        if not self._host_allowed():
            return
        if not self._origin_allowed():
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden origin"})
            return
        path = self.path.split("?", 1)[0]
        routes = {
            "/api/preview": self._preview, "/api/save": self._save, "/api/merge": self._merge, "/api/qa": self._qa,
            "/api/lesson": self._lesson, "/api/lesson-candidates": self._lesson_candidates,
        }
        handler = routes.get(path)
        if handler is None:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        try:
            body = self._read_json_body()
            handler(body)
        except deck_schema.DeckIrError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Deck IR schema violation", "errors": exc.errors})
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def _preview(self, body: dict) -> None:
        text = self.server.target_path.read_text(encoding="utf-8")
        if self.server.mode(text) == "document":
            patch = parse_token_payload(body)
            html_text, _ = workbench_io.apply_patch(text, patch)
            self._send_json(HTTPStatus.OK, {"html": html_text})
            return
        ir = _ir_from(body, "deckIr")
        tokens = self.server.theme_tokens(ir["meta"]["theme"])
        slide_ids = body.get("slideIds")
        if isinstance(slide_ids, list):
            pages = {}
            for sid in slide_ids[:200]:
                if isinstance(sid, str):
                    pages[sid] = compile_deck.compile_deck(ir, tokens, mode="preview", slide_id=sid)["html"]
            self._send_json(HTTPStatus.OK, {"pages": pages})
            return
        step = body.get("step")
        if step is not None and (not isinstance(step, int) or isinstance(step, bool) or step < 0):
            raise ValueError("step must be a non-negative integer")
        res = compile_deck.compile_deck(ir, tokens, mode="preview", slide_id=body.get("slideId"), preview_step=step)
        self._send_json(HTTPStatus.OK, res)

    def _conflict(self, data: bytes, file_hash: str, body: dict) -> None:
        text = data.decode("utf-8")
        payload: dict = {"error": "conflict", "currentFileHash": file_hash}
        if self.server.mode(text) == "deck":
            current = deck_schema.extract_ir(text)
            payload.update({"currentIrHash": deck_schema.ir_sha256(current), "currentIr": current})
            base_ir, local_ir = body.get("baseIr"), body.get("deckIr")
            if isinstance(base_ir, dict) and isinstance(local_ir, dict):
                payload["merge"] = deck_merge.merge3(base_ir, local_ir, current)
        self._send_json(HTTPStatus.CONFLICT, payload)

    def _save(self, body: dict) -> None:
        base_hash = body.get("baseFileHash")
        if not isinstance(base_hash, str):
            raise ValueError("baseFileHash must be a string")
        with self.server.write_lock:
            data, file_hash = self.server.read_target()
            if file_hash != base_hash:
                self._conflict(data, file_hash, body)
                return
            text = data.decode("utf-8")
            if self.server.mode(text) == "deck":
                ir = _ir_from(body, "deckIr")
                res = compile_deck.compile_deck(ir, self.server.theme_tokens(ir["meta"]["theme"]))
                out = res["html"].encode("utf-8")
                self.server.last_written_hash = sha256_bytes(out)  # 自分の保存を外部変更として通知しないよう、書く前に覚える
                compile_deck.write_atomic(self.server.target_path, res["html"])
                self._send_json(HTTPStatus.OK, {"saved": True, "bytes": len(out), "fileHash": sha256_bytes(out),
                                                "irHash": deck_schema.ir_sha256(ir), "warnings": res["warnings"]})
                return
            patch = parse_token_payload(body)
            updated, changed = workbench_io.apply_patch(text, patch)
            out = updated.encode("utf-8")
            self.server.last_written_hash = sha256_bytes(out)
            compile_deck.write_atomic(self.server.target_path, updated)
            self._send_json(HTTPStatus.OK, {"saved": True, "bytes": len(out), "fileHash": sha256_bytes(out),
                                            "updatedTokens": list(changed), "theme": patch.theme})

    def _merge(self, body: dict) -> None:
        base_ir, local_ir = body.get("baseIr"), body.get("localIr")
        if not isinstance(base_ir, dict) or not isinstance(local_ir, dict):
            raise ValueError("baseIr and localIr must be objects")
        resolutions = body.get("resolutions") or {}
        if not isinstance(resolutions, dict) or any(v not in ("local", "remote", "both") for v in resolutions.values()):
            raise ValueError("resolutions must map conflict keys to local, remote or both")
        data, file_hash = self.server.read_target()
        current = deck_schema.extract_ir(data.decode("utf-8"))
        if current is None:
            raise ValueError("target is not a v2.0 html-deck")
        res = deck_merge.merge3(base_ir, local_ir, current, resolutions)
        self._send_json(HTTPStatus.OK, {**res, "currentFileHash": file_hash, "currentIr": current, "currentIrHash": deck_schema.ir_sha256(current)})

    def _qa(self, body: dict) -> None:
        raw_driver = body.get("driver")
        driver = self.server.qa_driver if raw_driver is None else validate_qa_driver(raw_driver)
        _, report = qa_check.run_qa(self.server.target_path, driver=driver)
        self._send_json(HTTPStatus.OK, report)

    def _lesson(self, body: dict) -> None:
        lesson = parse_lesson_payload(body)
        replace_id = body.get("replaceId")
        now = dt.datetime.now(dt.timezone.utc).astimezone()
        lesson_id = f"les-{now.strftime('%Y%m%d')}-{secrets.token_hex(3)}"
        record = {"id": lesson_id, "created_at": now.isoformat(timespec="seconds"), **lesson}
        with self.server.lesson_lock:
            data_dir = self.server.data_dir or reflexion.resolve_data_dir()
            records = reflexion.load_lessons(data_dir)
            if isinstance(replace_id, str) and replace_id:
                if not any(r.get("id") == replace_id for r in records):
                    raise ValueError(f"unknown lesson id: {replace_id!r}")
                records = [r for r in records if r.get("id") != replace_id]
            records.append(record)
            reflexion.save_lessons(data_dir, records)
        self._send_json(HTTPStatus.OK, {"saved": True, "id": lesson_id, "replaced": replace_id or None, "total": len(records),
                                        "bloatWarning": len(records) > reflexion.BLOAT_THRESHOLD})

    def _lesson_candidates(self, body: dict) -> None:
        import deck_lessons

        txs = body.get("transactions")
        if not isinstance(txs, list):
            raise ValueError("transactions must be a list")
        data_dir = self.server.data_dir or reflexion.resolve_data_dir()
        existing = reflexion.load_lessons(data_dir)
        candidates = deck_lessons.extract_candidates(txs, body.get("deckIr") if isinstance(body.get("deckIr"), dict) else None)
        self._send_json(HTTPStatus.OK, {"candidates": deck_lessons.attach_duplicates(candidates, existing),
                                        "total": len(existing), "bloatThreshold": reflexion.BLOAT_THRESHOLD})


def _quote(name: str) -> str:
    from urllib.parse import quote

    return quote(name)


def create_server(target_path: Path, host: str = "127.0.0.1", port: int = 0, qa_driver: str = "auto", data_dir: Path | None = None) -> ThreadingHTTPServer:
    resolved_host = validate_host(host)
    resolved_driver = validate_qa_driver(qa_driver)
    resolved_target = Path(target_path).expanduser().resolve()
    if not resolved_target.is_file():
        raise FileNotFoundError(f"target HTML file not found: {resolved_target}")
    return _WorkbenchHTTPServer((resolved_host, port), _WorkbenchHandler, target_path=resolved_target, host=resolved_host,
                                qa_driver=resolved_driver, data_dir=data_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Start the shitate Sidecar local server.")
    parser.add_argument("html", help="Target shitate HTML file path")
    parser.add_argument("--host", default="127.0.0.1", help="Loopback host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=0, help="Port number (default: 0 for ephemeral)")
    parser.add_argument("--no-open", action="store_true", help="Do not open the browser automatically")
    parser.add_argument("--qa-driver", choices=VALID_QA_DRIVERS, default="auto", help="Default QA driver for /api/qa (default: auto)")
    args = parser.parse_args(argv)
    try:
        server = create_server(Path(args.html), host=args.host, port=args.port, qa_driver=args.qa_driver)
    except (FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    url = server_url(args.host, server.server_address[1])
    print(f"shitate Sidecar listening on {url} (target={server.target_path})", flush=True)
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
