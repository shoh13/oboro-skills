"""shitate Sidecar のサーバ API・画面の計算部分・Playwright による実操作の試験。"""

from __future__ import annotations

import http.client
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import deck_patch  # noqa: E402
import deck_schema as S  # noqa: E402
import qa_check  # noqa: E402
import workbench  # noqa: E402

WORKBENCH_SCRIPT = SCRIPTS_DIR / "workbench.py"
WEB_DIR = SCRIPTS_DIR / "workbench_web"
DOC_FIXTURE = SCRIPTS_DIR / "fixtures" / "visual-explainer-sample.html"
DECK_FIXTURE = SCRIPTS_DIR / "fixtures" / "html-deck-v2-sample.html"
SAMPLE_IR = SCRIPTS_DIR / "fixtures" / "deck-ir-sample.json"


def _has_playwright() -> bool:
    return importlib.util.find_spec("playwright") is not None and importlib.util.find_spec("playwright.sync_api") is not None


def _request(url: str, method: str = "GET", body: bytes | None = None, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, dict(resp.headers.items()), resp.read()
    except urllib.error.HTTPError as err:
        with err:
            return err.code, dict(err.headers.items()), err.read()


def _post(srv, path: str, payload: dict, headers: dict | None = None) -> tuple[int, dict]:
    status, _, body = _request(f"{srv.base_url}{path}", "POST", json.dumps(payload).encode("utf-8"),
                               {"Content-Type": "application/json", **(headers or {})})
    return status, json.loads(body.decode("utf-8"))


def _get_json(srv, path: str) -> dict:
    status, _, body = _request(f"{srv.base_url}{path}")
    assert status == 200, (status, body[:200])
    return json.loads(body.decode("utf-8"))


def _fake_orca(directory: Path, target: Path, annotations: list[dict]) -> Path:
    """orca tab list / annotations の応答だけを返す、試験用の Orca CLI。"""
    fake = directory / "fake-orca"
    tabs = {"ok": True, "result": {"tabs": [{"browserPageId": "p1", "url": target.resolve().as_uri()}]}}
    notes = {"ok": True, "result": {"annotations": annotations}}
    fake.write_text(
        f"#!{sys.executable}\nimport json, sys\na = sys.argv[1:]\n"
        f"print(json.dumps({tabs!r} if a[:2] == ['tab', 'list'] else {notes!r}, ensure_ascii=False))\n", encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    return fake


class _ServerFixture:
    def __init__(self, target: Path, host: str = "127.0.0.1", qa_driver: str = "static", data_dir: Path | None = None) -> None:
        self.server = workbench.create_server(target, host=host, port=0, qa_driver=qa_driver, data_dir=data_dir)
        self.port = self.server.server_address[1]
        self.base_url = workbench.server_url(host, self.port).rstrip("/")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> "_ServerFixture":
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


class _Tmp(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.data_dir = self.tmp / "shitate-data"
        self.doc = self.tmp / "doc.html"
        self.deck = self.tmp / "deck.html"
        shutil.copy2(DOC_FIXTURE, self.doc)
        shutil.copy2(DECK_FIXTURE, self.deck)
        self._env = patch.dict(os.environ, {"SHITATE_DATA_DIR": str(self.data_dir)})
        self._env.start()

    def tearDown(self) -> None:
        self._env.stop()
        self._tmp.cleanup()


class WebAssetsTest(unittest.TestCase):
    def test_ui_is_offline_without_inline_scripts_or_orca_duplicate_controls(self) -> None:
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        for name in ("index.html", "app.js", "model.js", "sidecar.css"):
            text = (WEB_DIR / name).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"https?://", text), name)
        self.assertIsNone(re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html), "CSP の script-src 'self' で動くよう、インラインスクリプトを置かない")
        for removed in ("vp-desktop", "vp-mobile", "comment-input", "btn-add-comment", "panel-prompt", "btn-copy-prompt", "prompt-output"):
            self.assertNotIn(removed, html, f"Orca と重複する {removed} は削除済み")
        app = (WEB_DIR / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("__wb_ephemeral", app)
        self.assertNotIn("contentEditable = ", app)
        self.assertFalse((SCRIPTS_DIR / "workbench_ui.html").exists())

    @unittest.skipUnless(shutil.which("node"), "node is required for the model checks")
    def test_model_js_matches_deck_patch_and_produces_valid_ir(self) -> None:
        proc = subprocess.run(["node", str(WEB_DIR / "web_checks.cjs")], capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        ir = json.loads(SAMPLE_IR.read_text(encoding="utf-8"))
        for case in json.loads((SCRIPTS_DIR / "fixtures" / "step-cases.json").read_text(encoding="utf-8")):
            work = json.loads(json.dumps(ir))
            deck_patch.apply_ops(work, case["steps"])
            self.assertEqual(work, out["cases"][case["name"]], f"{case['name']}: JS と Python の Step 適用結果が一致する")
        for name, result in out["irs"].items():
            self.assertEqual(S.validate(result), [], name)
        # レイアウト切替後、受け皿に入ったノードの解決後の矩形はスライド（1280x720）からはみ出さない
        import deck_geometry as G

        layouts = {ly["layoutId"]: ly for ly in ir["layouts"]}
        for name, slide in out["switches"].items():
            rects = G.resolve_slide(slide, layouts[slide["layoutId"]], ir["masters"][0])
            for n in slide["nodes"]:
                if n.get("slotId"):
                    r = rects[n["id"]]
                    with self.subTest(switch=name, node=n["id"]):
                        self.assertTrue(r.x >= -1 and r.y >= -1 and r.x + r.w <= 1281 and r.y + r.h <= 721, (r.x, r.y, r.w, r.h))


class ServerSecurityTest(_Tmp):
    def test_refuses_non_loopback_bind_host(self) -> None:
        for host in ("0.0.0.0", "192.168.1.10", "example.com"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                workbench.create_server(self.doc, host=host)
        proc = subprocess.run([sys.executable, str(WORKBENCH_SCRIPT), str(self.doc), "--host", "0.0.0.0", "--no-open"], capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("non-loopback", proc.stderr)

    def test_host_origin_content_type_and_static_allowlist(self) -> None:
        with _ServerFixture(self.deck) as srv:
            status, headers, body = _request(f"{srv.base_url}/")
            self.assertEqual(status, 200)
            self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
            self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
            self.assertIn(b'src="/web/app.js"', body)
            status, headers, _ = _request(f"{srv.base_url}/web/model.js")
            self.assertEqual((status, headers["Content-Type"]), (200, "text/javascript; charset=utf-8"))
            for bad in ("/web/../workbench.py", "/web/web_checks.cjs", "/web/.hidden.js", "/web/missing.js"):
                self.assertEqual(_request(f"{srv.base_url}{bad}")[0], 404, bad)
            self.assertEqual(_request(f"{srv.base_url}/api/meta", headers={"Host": "evil.example:80"})[0], 403)
            status, res = _post(srv, "/api/qa", {}, {"Origin": "http://evil.example"})
            self.assertEqual(status, 403)
            status, _, _ = _request(f"{srv.base_url}/api/qa", "POST", b"{}", {"Content-Type": "text/plain"})
            self.assertEqual(status, 400)
            status, res = _post(srv, "/api/qa", {"driver": "rm -rf"})
            self.assertEqual(status, 400)


    def test_rejected_post_body_is_not_parsed_as_a_second_request(self) -> None:
        """403 で本文を読まずに返しても、本文に仕込んだリクエストは同じ接続で実行されない。"""
        import socket

        lesson = json.dumps({"playbook": "visual-explainer", "theme": "editorial-quiet", "trigger": "t", "before": "b",
                             "after": "a", "rule": "仕込まれた教訓"}).encode()
        with _ServerFixture(self.doc, data_dir=self.data_dir) as srv:
            host = f"127.0.0.1:{srv.port}"
            inner = (f"POST /api/lesson HTTP/1.1\r\nHost: {host}\r\nContent-Type: application/json\r\n"
                     f"Content-Length: {len(lesson)}\r\n\r\n").encode() + lesson
            outer = (f"POST /api/lesson HTTP/1.1\r\nHost: {host}\r\nOrigin: http://127.0.0.1:1\r\nContent-Type: text/plain\r\n"
                     f"Content-Length: {len(inner)}\r\nConnection: keep-alive\r\n\r\n").encode() + inner
            with socket.create_connection(("127.0.0.1", srv.port), timeout=5) as sock:
                sock.sendall(outer)
                received = b""
                while chunk := sock.recv(65536):
                    received += chunk
            self.assertIn(b" 403 ", received.split(b"\r\n", 1)[0])
            self.assertEqual(received.count(b"HTTP/1."), 1, received)
            self.assertFalse((self.data_dir / "lessons.jsonl").exists())


class DocumentModeTest(_Tmp):
    def test_meta_preview_and_token_save_with_optimistic_lock(self) -> None:
        with _ServerFixture(self.doc) as srv:
            meta = _get_json(srv, "/api/meta")
            self.assertEqual((meta["mode"], meta["docType"], meta["theme"]), ("document", "visual-explainer", "editorial-quiet"))
            self.assertEqual(len(meta["sections"]), 4)
            self.assertIn("swiss-technical", {p["name"] for p in meta["presets"]})
            status, res = _post(srv, "/api/preview", {"tokens": {"--accent": "#9E1B14"}})
            self.assertEqual(status, 200)
            self.assertIn("--accent: #9E1B14", res["html"])
            self.assertNotIn("#9E1B14", self.doc.read_text(encoding="utf-8"), "プレビューはファイルを書き換えない")
            status, res = _post(srv, "/api/save", {"baseFileHash": "0" * 64, "tokens": {"--accent": "#9E1B14"}})
            self.assertEqual(status, 409)
            self.assertEqual(res["currentFileHash"], meta["fileHash"])
            status, res = _post(srv, "/api/save", {"baseFileHash": meta["fileHash"], "tokens": {"--accent": "#9E1B14"}, "theme": "swiss-technical"})
            self.assertEqual(status, 200, res)
            saved = self.doc.read_text(encoding="utf-8")
            self.assertIn("--accent: #9E1B14", saved)
            self.assertIn('data-theme="swiss-technical"', saved)
            self.assertEqual(qa_check.run_qa(self.doc, driver="static")[1]["violations"], [])
            status, res = _post(srv, "/api/save", {"baseFileHash": res["fileHash"], "tokens": {"--accent": "red; } body {"}})
            self.assertEqual(status, 400)

    def test_lesson_validation_replacement_and_bloat_warning(self) -> None:
        valid = {"playbook": "visual-explainer", "theme": "editorial-quiet", "trigger": "トークン調整時", "before": "--accent: #2B485C",
                 "after": "--accent: #9E1B14", "rule": "強調色は背景とのコントラスト 4.5:1 以上を維持する。"}
        original = self.doc.read_bytes()
        with _ServerFixture(self.doc, data_dir=self.data_dir) as srv:
            for bad in ({**valid, "rule": "  "}, {**valid, "playbook": "x"}, {**valid, "theme": "../escape"}, {**valid, "trigger": ""}):
                with self.subTest(bad=bad):
                    self.assertEqual(_post(srv, "/api/lesson", bad)[0], 400)
            self.assertFalse((self.data_dir / "lessons.jsonl").exists())
            status, first = _post(srv, "/api/lesson", valid)
            self.assertEqual(status, 200)
            self.assertRegex(first["id"], r"^les-\d{8}-[0-9a-f]{6}$")
            status, res = _post(srv, "/api/lesson", {**valid, "rule": "置き換え後の規則。", "replaceId": first["id"]})
            self.assertEqual((status, res["total"], res["replaced"]), (200, 1, first["id"]))
            self.assertEqual(_post(srv, "/api/lesson", {**valid, "replaceId": "les-unknown"})[0], 400)
            seeded = [{"id": f"les-20261201-{i:06x}", "created_at": "2026-12-01T10:00:00+09:00", **valid} for i in range(30)]
            (self.data_dir / "lessons.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in seeded), encoding="utf-8")
            status, res = _post(srv, "/api/lesson", valid)
            self.assertTrue(res["bloatWarning"])
        self.assertEqual(self.doc.read_bytes(), original, "教訓の登録は対象 HTML を書き換えない")


class DeckModeTest(_Tmp):
    def _ir(self) -> dict:
        return S.extract_ir(self.deck.read_text(encoding="utf-8"))

    def test_meta_preview_thumbnails_and_schema_errors(self) -> None:
        with _ServerFixture(self.deck) as srv:
            meta = _get_json(srv, "/api/meta")
            self.assertEqual(meta["mode"], "deck")
            self.assertEqual(meta["irHash"], S.ir_sha256(meta["deckIr"]))
            self.assertEqual(meta["schemaErrors"], [])
            status, res = _post(srv, "/api/preview", {"deckIr": meta["deckIr"], "slideId": "sl_03", "step": 1})
            self.assertEqual(status, 200)
            self.assertIn("nd_box_redis", res["geometry"]["sl_03"])
            self.assertEqual(len(res["connectors"]["sl_03"]["cn_edge_redis"]["points"]), 2)
            status, res = _post(srv, "/api/preview", {"deckIr": meta["deckIr"], "slideIds": ["sl_01", "sl_07"]})
            self.assertEqual(sorted(res["pages"]), ["sl_01", "sl_07"])
            broken = json.loads(json.dumps(meta["deckIr"]))
            broken["slides"][0]["nodes"][0]["blocks"] = "x"
            status, res = _post(srv, "/api/preview", {"deckIr": broken, "slideId": "sl_01"})
            self.assertEqual(status, 400)
            self.assertTrue(res["errors"])

    def test_save_conflict_auto_merge_and_conflict_resolution(self) -> None:
        with _ServerFixture(self.deck) as srv:
            meta = _get_json(srv, "/api/meta")
            base = meta["deckIr"]
            local = json.loads(json.dumps(base))
            S_node = lambda ir, sid, nid: next(n for s in ir["slides"] if s["slideId"] == sid for n, _ in S.iter_nodes(s["nodes"]) if n["id"] == nid)  # noqa: E731
            S_node(local, "sl_03", "nd_box_db")["transform"]["x"] = 60
            # 外部（AI）が別スライドの本文を IR パッチで更新する
            patch_file = self.tmp / "p.json"
            patch_file.write_text(json.dumps([{"op": "set", "path": ["slides", "sl_01", "nodes", "nd_lead01", "blocks", 0, "runs", 0, "text"], "value": "AI が更新した説明文"}]), encoding="utf-8")
            self.assertEqual(deck_patch.main([str(self.deck), str(patch_file)]), 0)
            status, res = _post(srv, "/api/save", {"baseFileHash": meta["fileHash"], "baseIr": base, "deckIr": local})
            self.assertEqual(status, 409)
            self.assertTrue(res["merge"]["autoMerged"])
            merged = res["merge"]["merged"]
            self.assertEqual(S_node(merged, "sl_03", "nd_box_db")["transform"]["x"], 60)
            self.assertEqual(S_node(merged, "sl_01", "nd_lead01")["blocks"][0]["runs"][0]["text"], "AI が更新した説明文")
            status, saved = _post(srv, "/api/save", {"baseFileHash": res["currentFileHash"], "baseIr": res["currentIr"], "deckIr": merged})
            self.assertEqual(status, 200, saved)
            ir = self._ir()
            self.assertEqual(S_node(ir, "sl_03", "nd_box_db")["transform"]["x"], 60)
            self.assertEqual(S_node(ir, "sl_01", "nd_lead01")["blocks"][0]["runs"][0]["text"], "AI が更新した説明文")
            self.assertEqual(qa_check.run_qa(self.deck, driver="static")[1]["violations"], [])
            # 同じプロパティを両方が変えたときだけ衝突になり、解決方法を選べる
            base2 = ir
            local2 = json.loads(json.dumps(base2))
            S_node(local2, "sl_03", "nd_box_db")["transform"]["y"] = 370
            patch_file.write_text(json.dumps([{"op": "set", "path": ["slides", "sl_03", "nodes", "nd_diag03", "nodes", "nd_box_db", "transform", "y"], "value": 340}]), encoding="utf-8")
            self.assertEqual(deck_patch.main([str(self.deck), str(patch_file), "--actor", "human"]), 0)
            status, res = _post(srv, "/api/save", {"baseFileHash": saved["fileHash"], "baseIr": base2, "deckIr": local2})
            self.assertEqual(status, 409)
            self.assertFalse(res["merge"]["autoMerged"])
            key = res["merge"]["conflicts"][0]["key"]
            self.assertTrue(key.endswith("nd_box_db/transform/y"))
            status, res2 = _post(srv, "/api/merge", {"baseIr": base2, "localIr": local2, "resolutions": {key: "both"}})
            self.assertTrue(res2["autoMerged"])
            self.assertEqual(S_node(res2["merged"], "sl_03", "nd_box_db_l1")["transform"]["y"], 370)
            self.assertEqual(_post(srv, "/api/merge", {"baseIr": base2, "localIr": local2, "resolutions": {key: "mine"}})[0], 400)

    def test_sse_reports_external_changes_but_not_own_saves(self) -> None:
        with _ServerFixture(self.deck) as srv:
            conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
            conn.request("GET", "/api/events")
            resp = conn.getresponse()
            self.assertEqual(resp.getheader("Content-Type"), "text/event-stream; charset=utf-8")
            events: list[str] = []

            def reader():
                try:
                    for raw in resp:
                        line = raw.decode().strip()
                        if line.startswith("event:"):
                            events.append(line.split(":", 1)[1].strip())
                except (OSError, ValueError):
                    pass

            threading.Thread(target=reader, daemon=True).start()
            time.sleep(0.6)
            meta = _get_json(srv, "/api/meta")
            ir = meta["deckIr"]
            ir["meta"]["title"] = "Sidecar が保存したタイトル"
            status, saved = _post(srv, "/api/save", {"baseFileHash": meta["fileHash"], "baseIr": meta["deckIr"], "deckIr": ir})
            self.assertEqual(status, 200)
            time.sleep(1.2)
            self.assertEqual(events, ["hello"], "自分の保存は外部変更として通知しない")
            text = self.deck.read_text(encoding="utf-8")
            self.deck.write_text(text.replace("Sidecar が保存したタイトル", "外部エディタのタイトル"), encoding="utf-8")
            deadline = time.time() + 5
            while time.time() < deadline and "external-change" not in events:
                time.sleep(0.1)
            self.assertIn("external-change", events)
            conn.close()

    def test_orca_annotations_bridge_with_and_without_cli(self) -> None:
        with _ServerFixture(self.deck) as srv:
            with patch.dict(os.environ, {"ORCA_CLI_COMMAND": "definitely-missing-orca"}), patch("shutil.which", return_value=None):
                res = _get_json(srv, "/api/orca-annotations")
                self.assertFalse(res["available"])
            fake = self.tmp / "fake-orca"
            uri = self.deck.resolve().as_uri()
            fake.write_text(
                "#!" + sys.executable + "\nimport json, sys\na = sys.argv[1:]\n"
                f"if a[:2] == ['tab', 'list']:\n    print(json.dumps({{'ok': True, 'result': {{'tabs': [{{'browserPageId': 'p1', 'url': {uri!r} + '#sec-03'}}, {{'browserPageId': 'p2', 'url': 'https://other.example/'}}]}}}}))\n"
                "elif a[:2] == ['tab', 'annotations']:\n    assert a[a.index('--page') + 1] == 'p1'\n"
                "    print(json.dumps({'ok': True, 'result': {'annotations': [{'id': 'n1', 'comment': 'Redis の箱を強調', 'element': {'selector': 'g[data-node-id=\"nd_box_redis\"]'}}, {'id': 'n2', 'note': 'この章を短く', 'element': {'outerHTML': '<section data-section-id=\"sec-05\">'}}]}}))\n"
                "else:\n    sys.exit(2)\n", encoding="utf-8")
            fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
            with patch.dict(os.environ, {"ORCA_CLI_COMMAND": str(fake)}):
                res = _get_json(srv, "/api/orca-annotations")
            self.assertTrue(res["available"])
            self.assertEqual(res["tabs"], 1)
            self.assertEqual([(a["n"], a["nodeId"], a["sectionId"], a["text"]) for a in res["annotations"]],
                             [(1, "nd_box_redis", None, "Redis の箱を強調"), (2, None, "sec-05", "この章を短く")])

    def test_lesson_candidates_and_pptx_export_endpoints(self) -> None:
        with _ServerFixture(self.deck, data_dir=self.data_dir) as srv:
            meta = _get_json(srv, "/api/meta")
            txs = [{"actor": "human", "intentTag": "layout.switch", "steps": [{"op": "set", "path": ["slides", "sl_06", "layoutId"], "value": "ly_visual_split"}],
                    "inverseSteps": [{"op": "set", "path": ["slides", "sl_06", "layoutId"], "value": "ly_two_column"}]}]
            status, res = _post(srv, "/api/lesson-candidates", {"transactions": txs, "deckIr": meta["deckIr"]})
            self.assertEqual(status, 200)
            self.assertEqual([c["pattern"] for c in res["candidates"]], ["visual-split"])
            self.assertFalse((self.data_dir / "lessons.jsonl").exists(), "候補を作るだけでは登録しない")
            status, headers, body = _request(f"{srv.base_url}/api/export.pptx")
            self.assertEqual(status, 200)
            self.assertIn("presentationml", headers["Content-Type"])
            self.assertIn("deck.pptx", headers["Content-Disposition"])
            with zipfile.ZipFile(__import__("io").BytesIO(body)) as z:
                self.assertIn("ppt/slides/slide7.xml", z.namelist())
        with _ServerFixture(self.doc) as srv:
            self.assertEqual(_request(f"{srv.base_url}/api/export.pptx")[0], 409)


@unittest.skipUnless(_has_playwright(), "playwright not installed")
class SidecarPlaywrightTest(_Tmp):
    """実ブラウザで Sidecar を操作し、IR・ファイル・描画が期待どおり変わることを確かめる。"""

    def _point(self, page, node_id: str, fx: float = 0.5, fy: float = 0.5) -> tuple[float, float]:
        return page.evaluate(
            """([id, fx, fy]) => { const s = window.__sidecar.state; const r = s.geo[id]; const b = document.querySelector('#adorner').getBoundingClientRect();
               return [b.left + (r.x + r.w * fx) * s.view.scale + s.view.panX, b.top + (r.y + r.h * fy) * s.view.scale + s.view.panY]; }""",
            [node_id, fx, fy])

    def _node(self, page, node_id: str) -> dict:
        return page.evaluate("""id => { let out = null; const walk = ns => ns.forEach(n => { if (n.id === id) out = n; if (n.nodes) walk(n.nodes); });
            window.__sidecar.ir().slides.forEach(s => walk(s.nodes)); return out; }""", node_id)

    def _wait_preview(self, page) -> None:
        page.wait_for_timeout(450)

    def _drag(self, page, node_id: str, dx: float, dy: float = 0) -> None:
        x, y = self._point(page, node_id)
        scale = page.evaluate("window.__sidecar.state.view.scale")
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + dx * scale, y + dy * scale, steps=8)
        page.mouse.up()

    def test_in_progress_edits_survive_switch_save_and_external_change(self) -> None:
        """ノートの未確定入力・保存の通信中の編集・テキスト編集中の外部更新で、入力が失われないことを確かめる。"""
        from playwright.sync_api import sync_playwright

        import compile_deck

        file_ir = lambda: S.extract_ir(self.deck.read_text(encoding="utf-8"))  # noqa: E731
        file_node = lambda sid, nid: next(n for n, _ in S.iter_nodes(next(s for s in file_ir()["slides"] if s["slideId"] == sid)["nodes"]) if n["id"] == nid)  # noqa: E731
        with _ServerFixture(self.deck, data_dir=self.data_dir) as srv, sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1600, "height": 1000}, bypass_csp=True)
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(srv.base_url + "/")
            page.wait_for_function("document.body.dataset.mode === 'deck' && Object.keys(window.__sidecar.geo()).length > 0")
            # 指摘 2: ノートを入力した直後に別のスライドへ切り替えても、入力したスライドに書かれる
            page.click('.sorter-list li[data-slide="sl_02"] .thumb')
            page.fill("#notes", "ノートA")
            page.click('.sorter-list li[data-slide="sl_03"] .thumb')
            notes = "slides => slides.find(s => s.slideId === '{}').speakerNotes.markdown"
            self.assertEqual(page.evaluate(f"({notes.format('sl_02')})(window.__sidecar.ir().slides)"), "ノートA")
            # 入力直後に保存しても書き込まれる
            page.wait_for_function("window.__sidecar.state.slideId === 'sl_03' && window.__sidecar.geo().nd_box_redis")
            self._wait_preview(page)
            page.fill("#notes", "ノートB")
            page.click("#save-btn")
            page.wait_for_function("document.querySelector('#dirty-chip').hidden")
            self.assertEqual(next(s for s in file_ir()["slides"] if s["slideId"] == "sl_03")["speakerNotes"]["markdown"], "ノートB")
            # 指摘 3: 保存の通信中に動かしたノードは未保存のまま残る
            page.evaluate("""() => { const of = window.fetch; window.fetch = async (u, o) => {
                if (String(u).includes('/api/save')) await new Promise(r => setTimeout(r, 800)); return of(u, o); }; }""")
            self._drag(page, "nd_box_redis", 60)
            self._wait_preview(page)
            page.click("#save-btn")
            self._drag(page, "nd_box_db", 0, -30)
            page.wait_for_timeout(1300)
            self.assertNotEqual(file_node("sl_03", "nd_box_redis")["transform"]["x"], 40)
            self.assertEqual(file_node("sl_03", "nd_box_db")["transform"]["y"], self._node(page, "nd_box_db")["transform"]["y"] + 30)
            self.assertTrue(page.locator("#dirty-chip").is_visible(), "通信中の編集は未保存として残る")
            page.click("#save-btn")
            page.wait_for_function("document.querySelector('#dirty-chip').hidden", timeout=5000)
            self.assertEqual(file_node("sl_03", "nd_box_db")["transform"]["y"], self._node(page, "nd_box_db")["transform"]["y"])
            # 指摘 15: Auto Layout の枠に 1 つだけのノードを動かすと、枠から外れて実際に動く
            before = page.evaluate("window.__sidecar.geo().nd_bullets03.x")
            self._drag(page, "nd_bullets03", -40)
            self._wait_preview(page)
            self.assertNotIn("slotId", self._node(page, "nd_bullets03"))
            self.assertAlmostEqual(page.evaluate("window.__sidecar.geo().nd_bullets03.x"), before - 40, delta=2)
            # 指摘 14: 一覧の余白へ落とすと末尾へ移る
            page.evaluate("""() => { const list = document.querySelector('#sorter-list'); const src = list.querySelector('li[data-slide="sl_01"]');
                const dt = new DataTransfer(); src.dispatchEvent(new DragEvent('dragstart', { bubbles: true, dataTransfer: dt }));
                const r = list.getBoundingClientRect(); const at = { bubbles: true, cancelable: true, dataTransfer: dt, clientX: r.left + 20, clientY: r.bottom - 4 };
                list.dispatchEvent(new DragEvent('dragover', at)); list.dispatchEvent(new DragEvent('drop', at)); }""")
            self.assertEqual(page.evaluate("window.__sidecar.ir().slides.at(-1).slideId"), "sl_01")
            page.click("#save-btn")
            page.wait_for_function("document.querySelector('#dirty-chip').hidden", timeout=5000)
            # 指摘 4: テキスト編集中に届いた外部更新で読み直さず、保存時に 3-Way マージへ回す
            page.click('.sorter-list li[data-slide="sl_03"] .thumb')
            page.wait_for_function("window.__sidecar.state.slideId === 'sl_03' && window.__sidecar.geo().nd_title03")
            self._wait_preview(page)
            tx_, ty_ = self._point(page, "nd_title03")
            page.mouse.dblclick(tx_, ty_)
            portal = page.locator("textarea.portal")
            portal.fill("Sidecar で直したタイトル")
            remote = file_ir()
            next(n for n in next(s for s in remote["slides"] if s["slideId"] == "sl_03")["nodes"] if n["id"] == "nd_title03")["blocks"][0]["runs"][0]["text"] = "AI が直したタイトル"
            compile_deck.compile_to_file(remote, self.deck, data_dir=self.data_dir)
            page.wait_for_function("window.__sidecar.state.external === true", timeout=5000)
            self.assertTrue(portal.is_visible(), "編集中のテキストは読み直しで消えない")
            portal.press("ControlOrMeta+Enter")
            page.click("#save-btn")
            page.wait_for_function("document.querySelector('#conflict-dialog').open", timeout=5000)
            self.assertIn("AI が直したタイトル", page.locator("#conflict-list").inner_text())
            self.assertEqual(errors, [])
            browser.close()

    def test_cards_in_a_shared_auto_layout_slot_never_overlap(self) -> None:
        """指摘 H: 並んだ KPI の 1 枚を矢印キーやリサイズで操作しても、スロットから外れず、3 枚が重ならない。"""
        from playwright.sync_api import sync_playwright

        cards = ["nd_kpi_p95", "nd_kpi_edge", "nd_kpi_jitter"]
        with _ServerFixture(self.deck, data_dir=self.data_dir) as srv, sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1600, "height": 1000}, bypass_csp=True)
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(srv.base_url + "/")
            page.wait_for_function("document.body.dataset.mode === 'deck'")
            page.click('.sorter-list li[data-slide="sl_02"] .thumb')
            page.wait_for_function("window.__sidecar.state.slideId === 'sl_02' && window.__sidecar.geo().nd_kpi_edge")
            self._wait_preview(page)
            original = {c: self._node(page, c)["transform"] for c in cards}

            def assert_no_overlap(label: str) -> None:
                geo = page.evaluate("window.__sidecar.geo()")
                rects = sorted((geo[c] for c in cards), key=lambda r: r["x"])
                for a, b in zip(rects, rects[1:]):
                    self.assertLessEqual(a["x"] + a["w"], b["x"] + 0.5, f"{label}: {rects}")
                for c in cards:
                    self.assertEqual(self._node(page, c).get("slotId"), "kpis", f"{label}: {c} stays in the slot")

            # 主軸（横）の矢印キーは、隣のカードとの入れ替えになる
            page.mouse.click(*self._point(page, "nd_kpi_edge"))
            page.locator("#adorner").focus()
            page.keyboard.press("ArrowRight")
            self._wait_preview(page)
            order = page.evaluate("window.__sidecar.ir().slides.find(s => s.slideId === 'sl_02').nodes.filter(n => n.slotId === 'kpis').map(n => n.id)")
            self.assertEqual(order, ["nd_kpi_p95", "nd_kpi_jitter", "nd_kpi_edge"])
            assert_no_overlap("ArrowRight")
            # 交差軸の矢印キーは何も記録しない
            page.keyboard.press("ArrowDown")
            self._wait_preview(page)
            assert_no_overlap("ArrowDown")
            # 右端のハンドルで幅を縮めても、効かない座標は記録されず、重ならない
            page.mouse.click(*self._point(page, "nd_kpi_p95"))
            handle = page.locator('.ad-handle[data-handle="e"]').bounding_box()
            hx, hy = handle["x"] + handle["width"] / 2, handle["y"] + handle["height"] / 2
            page.mouse.move(hx, hy)
            page.mouse.down()
            page.mouse.move(hx - 80, hy, steps=6)
            page.mouse.up()
            self._wait_preview(page)
            assert_no_overlap("resize")
            for c in cards:
                self.assertEqual(self._node(page, c)["transform"], original[c], f"{c}: transform is untouched")
                self.assertEqual(self._node(page, c)["provenance"]["humanOverrides"], {}, f"{c}: no ineffective override")
            self.assertIn("並び順だけ", page.locator("#toast").inner_text())
            self.assertEqual(errors, [])
            browser.close()

    def test_align_nudge_remerge_during_save_and_notes_in_pptx(self) -> None:
        """2 往復目の指摘 A・D・F・G: 揃えの変更を保存できる、矢印キーで Auto Layout から外れて動く、
        409 の自動統合を待つ間の編集が残る、入力直後のノードが .pptx に入る。"""
        from playwright.sync_api import sync_playwright

        import compile_deck

        file_ir = lambda: S.extract_ir(self.deck.read_text(encoding="utf-8"))  # noqa: E731
        file_node = lambda sid, nid: next(n for n, _ in S.iter_nodes(next(s for s in file_ir()["slides"] if s["slideId"] == sid)["nodes"]) if n["id"] == nid)  # noqa: E731
        with _ServerFixture(self.deck, data_dir=self.data_dir) as srv, sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1600, "height": 1000}, accept_downloads=True, bypass_csp=True)
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(srv.base_url + "/")
            page.wait_for_function("document.body.dataset.mode === 'deck' && window.__sidecar.geo().nd_lead01")
            self._wait_preview(page)
            # A: 文字揃えを変えると humanOverrides.align が記録され、それでも保存できる
            page.mouse.click(*self._point(page, "nd_lead01"))
            page.select_option('select[data-f="align"]', "center")
            self._wait_preview(page)
            page.click("#save-btn")
            page.wait_for_function("document.querySelector('#dirty-chip').hidden", timeout=5000)
            saved = file_node("sl_01", "nd_lead01")
            self.assertEqual(saved["align"], "center")
            self.assertIn("align", saved["provenance"]["humanOverrides"])
            # D: Auto Layout に 1 つだけのノードを矢印キーで動かすと、枠から外れて実際に動く
            page.click('.sorter-list li[data-slide="sl_03"] .thumb')
            page.wait_for_function("window.__sidecar.state.slideId === 'sl_03' && window.__sidecar.geo().nd_bullets03")
            self._wait_preview(page)
            before = page.evaluate("window.__sidecar.geo().nd_bullets03")
            page.mouse.click(*self._point(page, "nd_bullets03"))
            page.locator("#adorner").focus()
            page.keyboard.press("Shift+ArrowRight")
            self._wait_preview(page)
            self.assertNotIn("slotId", self._node(page, "nd_bullets03"))
            self.assertAlmostEqual(page.evaluate("window.__sidecar.geo().nd_bullets03.x"), before["x"] + 10, delta=1)
            # F: 重ならない外部更新がある状態で保存し、応答を待つ間に動かした分は自動統合のあとも残る
            remote = file_ir()
            remote["meta"]["title"] = "AI が変えた資料名"
            compile_deck.compile_to_file(remote, self.deck, data_dir=self.data_dir)
            page.wait_for_function("window.__sidecar.state.external === true", timeout=5000)
            page.evaluate("""() => { const of = window.__realFetch = window.fetch; window.fetch = async (u, o) => {
                if (String(u).includes('/api/save')) await new Promise(r => setTimeout(r, 1200)); return of(u, o); }; }""")
            page.click("#save-btn")
            page.locator("#adorner").focus()
            for _ in range(5):
                page.keyboard.press("ArrowDown")
            y_after_keys = self._node(page, "nd_bullets03")["transform"]["y"]
            page.wait_for_function("window.__sidecar.ir().meta.title === 'AI が変えた資料名'", timeout=6000)
            self.assertEqual(self._node(page, "nd_bullets03")["transform"]["y"], y_after_keys, "応答待ちの間の編集が統合後も残る")
            self.assertAlmostEqual(y_after_keys, before["y"] + 5, delta=1)
            # G: ノートを入力した直後に書き出しても、入力が .pptx に入る
            page.evaluate("() => { window.fetch = window.__realFetch; }")
            page.click("#save-btn")
            page.wait_for_function("document.querySelector('#dirty-chip').hidden", timeout=5000)
            page.fill("#notes", "書き出し直前のノート")
            with page.expect_download() as dl:
                page.click('[data-cmd="export-pptx"]')
            with zipfile.ZipFile(dl.value.path()) as z:
                notes = "".join(z.read(n).decode("utf-8") for n in z.namelist() if n.startswith("ppt/notesSlides/"))
            self.assertIn("書き出し直前のノート", notes)
            self.assertEqual(errors, [])
            browser.close()

    def test_deck_authoring_round_trip(self) -> None:
        from playwright.sync_api import sync_playwright

        with _ServerFixture(self.deck, data_dir=self.data_dir) as srv, sync_playwright() as p:
            browser = p.chromium.launch()
            # wait_for_function は文字列を評価するため、試験のときだけ CSP を外す（CSP の内容はヘッダの試験で確かめる）
            page = browser.new_page(viewport={"width": 1600, "height": 1000}, accept_downloads=True, bypass_csp=True)
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(srv.base_url + "/")
            page.wait_for_function("document.body.dataset.mode === 'deck' && Object.keys(window.__sidecar.geo()).length > 0")
            self.assertTrue(page.locator("#dirty-chip").is_hidden())
            self.assertTrue(page.locator("#banner").is_hidden())
            # スライドソーターから 3 枚目を選び、図解内の箱をドラッグする
            page.click('.sorter-list li[data-slide="sl_03"] .thumb')
            page.wait_for_function("window.__sidecar.state.slideId === 'sl_03' && window.__sidecar.geo().nd_box_redis")
            self._wait_preview(page)
            before_route = page.evaluate("JSON.stringify(window.__sidecar.state.cnGeo.cn_edge_redis.points)")
            x, y = self._point(page, "nd_box_redis")
            scale = page.evaluate("window.__sidecar.state.view.scale")
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x + 60 * scale, y, steps=8)
            page.mouse.up()
            self._wait_preview(page)
            box = self._node(page, "nd_box_redis")
            self.assertAlmostEqual(box["transform"]["x"], 100, delta=1)
            self.assertEqual(box["transform"]["y"], 192)
            self.assertIn("transform.x", box["provenance"]["humanOverrides"])
            self.assertNotEqual(page.evaluate("JSON.stringify(window.__sidecar.state.cnGeo.cn_edge_redis.points)"), before_route, "コネクタが箱に追従して再配線される")
            self.assertTrue(page.locator("#dirty-chip").is_visible())
            # スマートガイド: 3px だけずらすと、隣の箱の左端（x=40）へ吸着して戻る
            sx, sy = self._point(page, "nd_box_db")
            page.mouse.move(sx, sy)
            page.mouse.down()
            page.mouse.move(sx + 3 * scale, sy, steps=4)
            self.assertTrue(page.locator(".ad-guide").count() >= 1, "吸着中はガイド線を描く")
            page.mouse.up()
            self.assertEqual(self._node(page, "nd_box_db")["transform"]["x"], 40)
            # Undo / Redo（キーボード）
            page.locator("#adorner").focus()
            page.keyboard.press("ControlOrMeta+z")
            self.assertEqual(self._node(page, "nd_box_redis")["transform"]["x"], 40)
            self.assertEqual(self._node(page, "nd_box_redis")["provenance"]["humanOverrides"], {})
            page.keyboard.press("ControlOrMeta+Shift+z")
            self.assertAlmostEqual(self._node(page, "nd_box_redis")["transform"]["x"], 100, delta=1)
            # テキスト編集ポータル（対象 DOM に contenteditable を書かない）
            tx, ty = self._point(page, "nd_title03")
            page.mouse.dblclick(tx, ty)
            portal = page.locator("textarea.portal")
            portal.fill("Edge → Redis → DB の 3 段で読取を吸収")
            portal.press("ControlOrMeta+Enter")
            self._wait_preview(page)
            self.assertEqual(self._node(page, "nd_title03")["blocks"][0]["runs"][0]["text"], "Edge → Redis → DB の 3 段で読取を吸収")
            self.assertEqual(page.evaluate("document.querySelector('#frame-a').contentDocument.querySelectorAll('[contenteditable]').length + document.querySelector('#frame-b').contentDocument.querySelectorAll('[contenteditable]').length"), 0)
            # Fragments: 本文を選んで新しいステップにする
            bx, by = self._point(page, "nd_bullets03")
            page.mouse.click(bx, by)
            page.click('[data-cmd="frag-new"]')
            frags = page.evaluate("window.__sidecar.ir().slides.find(s => s.slideId === 'sl_03').fragments")
            self.assertEqual(frags[-1], {"step": 4, "trigger": "click", "targets": [{"nodeId": "nd_bullets03", "effect": "appear"}]})
            page.keyboard.press("ControlOrMeta+z")
            # 保存 → ファイルが決定的コンパイラで書き直される
            page.click("#save-btn")
            page.wait_for_function("document.querySelector('#dirty-chip').hidden")
            ir = S.extract_ir(self.deck.read_text(encoding="utf-8"))
            box_saved = next(n for n, _ in S.iter_nodes(ir["slides"][2]["nodes"]) if n["id"] == "nd_box_redis")
            self.assertAlmostEqual(box_saved["transform"]["x"], 100, delta=1)
            self.assertIn("transform.x", box_saved["provenance"]["humanOverrides"])
            page.wait_for_function("document.querySelector('#qa-badge').textContent.includes('UNVERIFIED_STATIC_ONLY')")
            # AI 側の IR パッチは人間が動かした座標を変えられない
            patch_file = self.tmp / "ai.json"
            patch_file.write_text(json.dumps([{"op": "set", "path": ["slides", "sl_03", "nodes", "nd_diag03", "nodes", "nd_box_redis", "transform", "x"], "value": 40}]), encoding="utf-8")
            self.assertEqual(deck_patch.main([str(self.deck), str(patch_file)]), 3)
            # 未保存の変更がないときの外部更新は自動で取り込む（SSE）
            patch_file.write_text(json.dumps([{"op": "set", "path": ["slides", "sl_01", "nodes", "nd_lead01", "blocks", 0, "runs", 0, "text"], "value": "AI が書き換えたリード文"}]), encoding="utf-8")
            self.assertEqual(deck_patch.main([str(self.deck), str(patch_file)]), 0)
            page.wait_for_function("window.__sidecar.ir().slides[0].nodes.find(n => n.id === 'nd_lead01').blocks[0].runs[0].text === 'AI が書き換えたリード文'", timeout=8000)
            self.assertEqual(page.evaluate("window.__sidecar.state.slideId"), "sl_03", "再読み込みしても表示中のスライドを保つ")
            # 未保存の編集中に外部更新 → 保存で 409 → 3-Way マージ → 再保存
            page.locator("#adorner").focus()
            dx, dy = self._point(page, "nd_box_db")
            page.mouse.click(dx, dy)
            page.keyboard.press("Shift+ArrowRight")
            page.keyboard.press("Shift+ArrowRight")
            self.assertEqual(self._node(page, "nd_box_db")["transform"]["x"], 60)
            patch_file.write_text(json.dumps([{"op": "set", "path": ["slides", "sl_02", "nodes", "nd_title02", "blocks", 0, "runs", 0, "text"], "value": "AI が直した見出し"}]), encoding="utf-8")
            self.assertEqual(deck_patch.main([str(self.deck), str(patch_file)]), 0)
            page.wait_for_function("document.querySelector('#banner-text').textContent.includes('3-Way')", timeout=8000)
            page.click("#save-btn")
            page.wait_for_function("document.querySelector('#banner-text').textContent.includes('自動統合')")
            page.click("#banner-action")
            page.wait_for_function("document.querySelector('#dirty-chip').hidden")
            ir = S.extract_ir(self.deck.read_text(encoding="utf-8"))
            nodes = {n["id"]: n for s in ir["slides"] for n, _ in S.iter_nodes(s["nodes"])}
            self.assertEqual(nodes["nd_box_db"]["transform"]["x"], 60)
            self.assertEqual(nodes["nd_title02"]["blocks"][0]["runs"][0]["text"], "AI が直した見出し")
            self.assertEqual(nodes["nd_lead01"]["blocks"][0]["runs"][0]["text"], "AI が書き換えたリード文")
            # 同じプロパティの衝突 → ダイアログで外部更新を採用
            page.keyboard.press("Shift+ArrowDown")
            patch_file.write_text(json.dumps([{"op": "set", "path": ["slides", "sl_03", "nodes", "nd_diag03", "nodes", "nd_box_db", "transform", "y"], "value": 330}]), encoding="utf-8")
            self.assertEqual(deck_patch.main([str(self.deck), str(patch_file), "--allow-override", "nd_box_db"]), 0)
            page.wait_for_function("document.querySelector('#banner-text').textContent.includes('3-Way')", timeout=8000)
            page.click("#save-btn")
            page.wait_for_selector("#conflict-dialog[open]")
            self.assertIn("nd_box_db/transform/y", page.inner_text("#conflict-list"))
            page.check('input[name="cf0"][value="remote"]')
            page.click('[data-cmd="conflict-apply"]')
            page.wait_for_function("document.querySelector('#dirty-chip').hidden")
            ir = S.extract_ir(self.deck.read_text(encoding="utf-8"))
            self.assertEqual(next(n for n, _ in S.iter_nodes(ir["slides"][2]["nodes"]) if n["id"] == "nd_box_db")["transform"]["y"], 330)
            # レイアウト切替（スロット自動対応）と 1 回の Undo での復元
            page.click('.sorter-list li[data-slide="sl_06"] .thumb')
            page.click('.tabs [data-tab="slide"]')
            page.click('[data-layout="ly_visual_split"]')
            self.assertEqual(self._node(page, "nd_prim06")["slotId"], "body")
            page.locator("#adorner").focus()
            page.keyboard.press("ControlOrMeta+z")
            self.assertEqual(page.evaluate("window.__sidecar.ir().slides.find(s => s.slideId === 'sl_06').layoutId"), "ly_two_column")
            self.assertEqual(self._node(page, "nd_prim06")["slotId"], "primary")
            # チャート: ミニ表計算へ TSV を貼り付けると SVG が再コンパイルされる
            page.click('.sorter-list li[data-slide="sl_04"] .thumb')
            page.wait_for_function("window.__sidecar.state.slideId === 'sl_04' && window.__sidecar.geo().nd_chart_latency")
            cx, cy = self._point(page, "nd_chart_latency")
            page.mouse.click(cx, cy)
            page.wait_for_selector('[data-cell="0,1"]')
            page.evaluate("""() => { const el = document.querySelector('[data-cell="0,1"]'); const dt = new DataTransfer();
                dt.setData('text/plain', '層\\tp95\\tp99\\nEdge\\t12\\t20\\nRedis\\t30\\t55\\nDB\\t150\\t210\\nCDN\\t5\\t9\\n');
                el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true })); }""")
            self._wait_preview(page)
            spec = self._node(page, "nd_chart_latency")["spec"]
            self.assertEqual(spec["data"]["rows"][3], ["CDN", 5, 9])
            self.assertEqual(spec["encoding"]["values"], ["v1", "v2"])
            self.assertIn("CDN", page.evaluate("[...document.querySelectorAll('iframe')].map(f => f.contentDocument && f.contentDocument.body.textContent).join(' ')"))
            page.select_option('[data-f="spec.chartType"]', "bar")
            self.assertEqual(self._node(page, "nd_chart_latency")["spec"]["chartType"], "bar")
            # スライドソーター: 複製・非表示・並べ替え・削除
            page.click('.sorter-list li[data-slide="sl_02"] [data-sl="dup"]')
            ids = page.evaluate("window.__sidecar.ir().slides.map(s => s.slideId)")
            self.assertEqual(len(ids), 8)
            self.assertEqual(ids[1], "sl_02")
            copy_id = ids[2]
            page.click(f'.sorter-list li[data-slide="{copy_id}"] [data-sl="hide"]')
            self.assertTrue(page.evaluate(f"window.__sidecar.ir().slides.find(s => s.slideId === '{copy_id}').hidden"))
            page.drag_and_drop(f'.sorter-list li[data-slide="{copy_id}"]', '.sorter-list li[data-slide="sl_01"]')
            self.assertEqual(page.evaluate("window.__sidecar.ir().slides[0].slideId"), copy_id)
            page.click(f'.sorter-list li[data-slide="{copy_id}"] [data-sl="del"]')
            self.assertEqual(len(page.evaluate("window.__sidecar.ir().slides")), 7)
            # 挿入・整列・グループ化
            page.click('.sorter-list li[data-slide="sl_06"] .thumb')
            page.click('[data-insert="shape"]')
            new_id = page.evaluate("window.__sidecar.state.sel[0]")
            self.assertEqual(self._node(page, new_id)["kind"], "shape")
            page.click('[data-align="left"]')
            self.assertEqual(self._node(page, new_id)["transform"]["x"], 0)
            # テーマ: :root トークンを変えると WCAG のコントラスト比が更新される
            page.click('.tabs [data-tab="theme"]')
            page.fill('[data-token="--ink-muted"]', "#3F434A")
            page.dispatch_event('[data-token="--ink-muted"]', "change")
            self.assertEqual(page.evaluate("window.__sidecar.ir().meta.tokenOverrides['--ink-muted']"), "#3F434A")
            self.assertIn("--ink-muted / --surface-subtle: 8.", page.inner_text("#panel"))
            page.click("#save-btn")
            page.wait_for_function("document.querySelector('#dirty-chip').hidden")
            self.assertEqual(qa_check.run_qa(self.deck, driver="static")[1]["violations"], [])
            # 教訓候補（登録は利用者のボタン操作だけ）
            page.click('[data-cmd="lessons"]')
            page.wait_for_selector('#lessons-dialog[open] .lesson')
            self.assertIn("--ink-muted", page.inner_text("#lessons-list"))
            self.assertFalse((self.data_dir / "lessons.jsonl").exists())
            page.locator('#lessons-list .lesson [data-cmd="lesson-save"]').first.click()
            page.wait_for_function("document.querySelector('#lessons-list .status').textContent.includes('les-')")
            lessons = [json.loads(line) for line in (self.data_dir / "lessons.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual((len(lessons), lessons[0]["playbook"], lessons[0]["theme"]), (1, "html-deck", "swiss-technical"))
            page.click('[data-cmd="lessons-close"]')
            # .pptx 書き出し
            with page.expect_download() as dl:
                page.click('[data-cmd="export-pptx"]')
            path = dl.value.path()
            with zipfile.ZipFile(path) as z:
                self.assertIn("ppt/presentation.xml", z.namelist())
            self.assertEqual(errors, [], "\n".join(errors))
            browser.close()

    def test_orca_annotation_pins_in_deck_and_document_modes(self) -> None:
        from playwright.sync_api import sync_playwright

        note = [{"id": "n1", "comment": "Redis の箱をもっと目立たせる", "element": {"selector": 'g[data-node-id="nd_box_redis"]'}}]
        with patch.dict(os.environ, {"ORCA_CLI_COMMAND": str(_fake_orca(self.tmp, self.deck, note))}), _ServerFixture(self.deck) as srv, sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1600, "height": 1000}, bypass_csp=True)
            page.goto(srv.base_url + "/")
            page.wait_for_function("!document.querySelector('#orca-badge').hidden")
            self.assertEqual(page.inner_text("#orca-badge"), "Orca 注釈 1")
            self.assertEqual(page.inner_text('.sorter-list li[data-slide="sl_03"] .pin-count'), "1")
            page.click('.sorter-list li[data-slide="sl_03"] .thumb')
            page.wait_for_selector(".ad-pin")
            self.assertIn("Redis の箱", page.inner_text(".ad-pin .tip"))
            browser.close()
        note = [{"id": "n2", "note": "この節の結論を先に書く", "element": {"outerHTML": '<section data-section-id="sec-02">'}}]
        with patch.dict(os.environ, {"ORCA_CLI_COMMAND": str(_fake_orca(self.tmp, self.doc, note))}), _ServerFixture(self.doc) as srv, sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1400, "height": 900}, bypass_csp=True)
            page.goto(srv.base_url + "/")
            page.wait_for_selector("#doc-pins .ad-pin", timeout=15000)
            self.assertIn("結論を先に", page.inner_text("#doc-pins .ad-pin .tip"))
            browser.close()
        with patch.dict(os.environ, {"ORCA_CLI_COMMAND": "definitely-missing-orca"}), patch("shutil.which", return_value=None), _ServerFixture(self.deck) as srv, sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(bypass_csp=True)
            page.goto(srv.base_url + "/")
            page.wait_for_function("Object.keys(window.__sidecar.geo()).length > 0")
            page.wait_for_timeout(500)
            self.assertTrue(page.locator("#orca-badge").is_hidden(), "Orca CLI がない環境ではバッジを出さない")
            page.click('[data-insert="text"]')
            self.assertEqual(page.evaluate("window.__sidecar.state.doc.undo.length"), 1, "ほかの編集機能は影響なく動く")
            browser.close()

    def test_overset_adorner_and_diagnostics(self) -> None:
        from playwright.sync_api import sync_playwright

        import compile_deck

        ir = json.loads(SAMPLE_IR.read_text(encoding="utf-8"))
        prim = next(n for n in ir["slides"][5]["nodes"] if n["id"] == "nd_prim06")
        prim["transform"]["h"] = 70
        compile_deck.compile_to_file(ir, self.deck, data_dir=self.data_dir)
        with _ServerFixture(self.deck) as srv, sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1600, "height": 1000}, bypass_csp=True)
            page.goto(srv.base_url + "/")
            page.wait_for_function("Object.keys(window.__sidecar.geo()).length > 0")
            page.click('.sorter-list li[data-slide="sl_06"] .thumb')
            page.wait_for_selector(".ad-overset")
            self.assertRegex(page.inner_text(".ad-overset span"), r"^\+\d+行溢れ$")
            page.check("#diag-safe")
            page.check("#diag-order")
            self.assertEqual(page.locator(".ad-safe").count(), 1)
            self.assertEqual(page.locator(".ad-order").all_inner_texts()[:2], ["1", "2"])
            browser.close()

    def test_document_mode_tokens_and_no_edit_attributes(self) -> None:
        from playwright.sync_api import sync_playwright

        with _ServerFixture(self.doc) as srv, sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1400, "height": 900}, bypass_csp=True)
            page.goto(srv.base_url + "/")
            page.wait_for_function("document.body.dataset.mode === 'document'")
            self.assertTrue(page.locator("#toolbar").is_hidden())
            self.assertTrue(page.locator('[data-cmd="export-pptx"]').is_hidden())
            page.fill('[data-token="--accent"]', "#9E1B14")
            page.dispatch_event('[data-token="--accent"]', "change")
            page.wait_for_function("document.querySelector('#doc-frame').srcdoc.includes('#9E1B14')")
            page.click("#save-btn")
            page.wait_for_function("document.querySelector('#dirty-chip').hidden")
            saved = self.doc.read_text(encoding="utf-8")
            self.assertIn("--accent: #9E1B14", saved)
            self.assertNotIn("contenteditable", saved)
            self.assertNotIn("data-wb-", saved)
            # C: 保存の通信中に変えたトークンは、未保存として残る
            page.evaluate("""() => { const of = window.fetch; window.fetch = async (u, o) => {
                if (String(u).includes('/api/save')) await new Promise(r => setTimeout(r, 1000)); return of(u, o); }; }""")
            page.fill('[data-token="--accent"]', "#1B4F9E")
            page.dispatch_event('[data-token="--accent"]', "change")
            page.click("#save-btn")
            page.fill('[data-token="--accent"]', "#445566")
            page.dispatch_event('[data-token="--accent"]', "change")
            page.wait_for_timeout(1500)
            self.assertIn("--accent: #1B4F9E", self.doc.read_text(encoding="utf-8"))
            self.assertTrue(page.locator("#dirty-chip").is_visible(), "通信中に変えたトークンは未保存のまま")
            page.click("#save-btn")
            page.wait_for_function("document.querySelector('#dirty-chip').hidden", timeout=5000)
            self.assertIn("--accent: #445566", self.doc.read_text(encoding="utf-8"))
            browser.close()


if __name__ == "__main__":
    unittest.main()
