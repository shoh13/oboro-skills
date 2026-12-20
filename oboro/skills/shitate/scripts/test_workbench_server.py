from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import workbench  # noqa: E402
import workbench_io  # noqa: E402

WORKBENCH_SCRIPT = SCRIPTS_DIR / "workbench.py"
QA_SCRIPT = SCRIPTS_DIR / "qa_check.py"
REFLEXION_SCRIPT = SCRIPTS_DIR / "reflexion.py"
UI_HTML = SCRIPTS_DIR / "workbench_ui.html"
FIXTURE_HTML = SCRIPTS_DIR / "fixtures" / "visual-explainer-sample.html"


def _has_playwright() -> bool:
    return (
        importlib.util.find_spec("playwright") is not None
        and importlib.util.find_spec("playwright.sync_api") is not None
    )


def _request(
    url: str,
    method: str = "GET",
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, dict(resp.headers.items()), resp.read()
    except urllib.error.HTTPError as err:
        with err:
            return err.code, dict(err.headers.items()), err.read()


class _ServerFixture:
    def __init__(self, target: Path, host: str = "127.0.0.1", qa_driver: str = "static") -> None:
        self.server = workbench.create_server(target, host=host, port=0, qa_driver=qa_driver)
        self.port = self.server.server_address[1]
        self.base_url = workbench.server_url(host, self.port).rstrip("/")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> _ServerFixture:
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


class WorkbenchServerTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.target = self.tmp / "sample.html"
        shutil.copy2(FIXTURE_HTML, self.target)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_ui_html_is_offline_self_contained(self) -> None:
        text = UI_HTML.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"""(?:https?:)?//""", text, re.I))

    def test_refuses_non_loopback_host(self) -> None:
        for host in ("0.0.0.0", "192.168.1.10", "example.com"):
            with self.subTest(host=host):
                with self.assertRaises(ValueError):
                    workbench.create_server(self.target, host=host)

        proc = subprocess.run(
            [sys.executable, str(WORKBENCH_SCRIPT), str(self.target), "--host", "0.0.0.0", "--no-open"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("non-loopback", proc.stderr)

    def test_get_endpoints_and_user_theme_presets(self) -> None:
        data_dir = self.tmp / "shitate-data"
        themes_dir = data_dir / "themes"
        themes_dir.mkdir(parents=True)
        (themes_dir / "editorial-quiet.md").write_text(
            "```css\n:root {\n  --accent: #123456;\n}\n```\n",
            encoding="utf-8",
        )
        (themes_dir / "custom-sand.md").write_text(
            "```css\n:root {\n  --surface-page: #F5EFE6;\n  --accent: #8C4A27;\n}\n```\n",
            encoding="utf-8",
        )

        with patch.dict(os.environ, {"SHITATE_DATA_DIR": str(data_dir)}):
            with _ServerFixture(self.target) as srv:
                status, headers, body = _request(f"{srv.base_url}/")
                self.assertEqual(status, 200)
                self.assertEqual(headers.get("Cache-Control"), "no-store")
                self.assertIn(b"SHITATE SIDECAR", body)

                status, headers, body = _request(f"{srv.base_url}/doc")
                self.assertEqual(status, 200)
                self.assertEqual(headers.get("Cache-Control"), "no-store")
                self.assertEqual(body, self.target.read_bytes())

                status, _, body = _request(f"{srv.base_url}/api/meta")
                self.assertEqual(status, 200)
                meta = json.loads(body.decode("utf-8"))
                self.assertEqual(meta["fileName"], "sample.html")
                self.assertEqual(meta["docType"], "visual-explainer")
                self.assertEqual(meta["theme"], "editorial-quiet")
                self.assertEqual(len(meta["sections"]), 4)
                presets = {p["name"]: p for p in meta["presets"]}
                self.assertEqual(presets["editorial-quiet"]["source"], "override")
                self.assertEqual(presets["custom-sand"]["source"], "user")
                self.assertEqual(presets["swiss-technical"]["source"], "bundled")

                status, _, _ = _request(f"{srv.base_url}/missing")
                self.assertEqual(status, 404)

    def test_post_origin_check(self) -> None:
        with _ServerFixture(self.target) as srv:
            payload = b'{"driver":"static"}'
            for bad_origin in (
                "https://evil.example",
                f"http://127.0.0.1:{srv.port + 1}",
                "null",
            ):
                with self.subTest(origin=bad_origin):
                    for endpoint in ("/api/save", "/api/qa", "/api/lesson"):
                        status, _, body = _request(
                            f"{srv.base_url}{endpoint}",
                            method="POST",
                            body=payload,
                            headers={"Content-Type": "application/json", "Origin": bad_origin},
                        )
                        self.assertEqual(status, 403)
                        self.assertIn("error", json.loads(body.decode("utf-8")))

            for ok_origin in (f"http://127.0.0.1:{srv.port}", f"http://localhost:{srv.port}"):
                with self.subTest(origin=ok_origin):
                    status, _, body = _request(
                        f"{srv.base_url}/api/qa",
                        method="POST",
                        body=payload,
                        headers={"Content-Type": "application/json", "Origin": ok_origin},
                    )
                    self.assertEqual(status, 200)
                    self.assertEqual(json.loads(body.decode("utf-8"))["verdict"], "UNVERIFIED_STATIC_ONLY")

    def test_post_save_and_qa_validation_and_write_back(self) -> None:
        with _ServerFixture(self.target) as srv:
            bad_bodies = [
                b"{not-json",
                b'["array"]',
                b'{"tokens":["not-dict"]}',
                b'{"sections":"bad"}',
                b'{"theme":123}',
                b'{"tokens":{"--accent":"url(https://evil.example/a.css)"}}',
                b'{"tokens":{"--accent":"#111; color: red"}}',
                b'{"sections":{"sec-missing":"<p>x</p>"}}',
            ]
            for raw in bad_bodies:
                with self.subTest(raw=raw):
                    status, _, body = _request(
                        f"{srv.base_url}/api/save",
                        method="POST",
                        body=raw,
                        headers={"Content-Type": "application/json"},
                    )
                    self.assertEqual(status, 400)
                    self.assertIn("error", json.loads(body.decode("utf-8")))

            status, _, body = _request(
                f"{srv.base_url}/api/qa",
                method="POST",
                body=b'{"driver":"bogus"}',
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(status, 400)
            self.assertIn("error", json.loads(body.decode("utf-8")))

            save_payload = json.dumps(
                {
                    "tokens": {"--accent": "#9E1B14", "--surface-elevated": "#FFFFFF"},
                    "sections": {},
                    "theme": "swiss-technical",
                }
            ).encode("utf-8")
            status, _, body = _request(
                f"{srv.base_url}/api/save",
                method="POST",
                body=save_payload,
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(status, 200)
            res = json.loads(body.decode("utf-8"))
            self.assertTrue(res["saved"])
            self.assertEqual(res["bytes"], self.target.stat().st_size)
            self.assertEqual(res["updatedTokens"], ["--accent"])
            self.assertEqual(res["updatedSections"], [])
            self.assertEqual(res["theme"], "swiss-technical")

            saved_text = self.target.read_text(encoding="utf-8")
            self.assertEqual(workbench_io.parse_root_tokens(saved_text)["--accent"], "#9E1B14")
            self.assertIn('data-theme="swiss-technical"', saved_text)

            status, _, body = _request(
                f"{srv.base_url}/api/qa",
                method="POST",
                body=b"{}",
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(status, 200)
            qa_report = json.loads(body.decode("utf-8"))
            self.assertEqual(qa_report["verdict"], "UNVERIFIED_STATIC_ONLY")
            self.assertEqual(qa_report["violations"], [])

    def test_post_lesson_validation_persistence_and_bloat_warning(self) -> None:
        data_dir = self.tmp / "lessons-data"
        original_bytes = self.target.read_bytes()
        valid_payload = {
            "playbook": "visual-explainer",
            "theme": "editorial-quiet",
            "trigger": "visual-explainer のトークン調整時",
            "before": "--accent: #2B485C",
            "after": "--accent: #9E1B14",
            "rule": "強調色は背景とのコントラスト 4.5:1 以上を維持し、警戒箇所だけ赤系を使う",
        }

        with patch.dict(os.environ, {"SHITATE_DATA_DIR": str(data_dir)}):
            with _ServerFixture(self.target) as srv:
                invalid_payloads = [
                    {**valid_payload, "rule": "   "},
                    {**valid_payload, "playbook": "unknown-playbook"},
                    {**valid_payload, "theme": "../escape"},
                    {**valid_payload, "theme": ""},
                    {**valid_payload, "theme": None},
                    {**valid_payload, "trigger": ""},
                    {**valid_payload, "before": "  "},
                    {**valid_payload, "after": ""},
                ]
                for bad in invalid_payloads:
                    with self.subTest(bad=bad):
                        status, _, body = _request(
                            f"{srv.base_url}/api/lesson",
                            method="POST",
                            body=json.dumps(bad).encode("utf-8"),
                            headers={"Content-Type": "application/json"},
                        )
                        self.assertEqual(status, 400)
                        self.assertIn("error", json.loads(body.decode("utf-8")))

                self.assertFalse((data_dir / "lessons.jsonl").exists())

                status, _, body = _request(
                    f"{srv.base_url}/api/lesson",
                    method="POST",
                    body=json.dumps(valid_payload).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{srv.port}"},
                )
                self.assertEqual(status, 200)
                res = json.loads(body.decode("utf-8"))
                self.assertTrue(res["saved"])
                self.assertRegex(res["id"], r"^les-\d{8}-[0-9a-f]{6}$")
                self.assertEqual(res["total"], 1)
                self.assertFalse(res["bloatWarning"])
                self.assertEqual(self.target.read_bytes(), original_bytes)

                cli = subprocess.run(
                    [sys.executable, str(REFLEXION_SCRIPT), "lessons", "--playbook", "visual-explainer", "--json"],
                    capture_output=True,
                    text=True,
                    env={**os.environ, "SHITATE_DATA_DIR": str(data_dir)},
                )
                self.assertEqual(cli.returncode, 0, cli.stderr)
                records = json.loads(cli.stdout)
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]["id"], res["id"])
                for key, val in valid_payload.items():
                    self.assertEqual(records[0][key], val)

                omitted_theme = {k: v for k, v in valid_payload.items() if k != "theme"}
                status, _, body = _request(
                    f"{srv.base_url}/api/lesson",
                    method="POST",
                    body=json.dumps(omitted_theme).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(status, 200)
                res_default = json.loads(body.decode("utf-8"))
                self.assertEqual(res_default["total"], 2)
                self.assertFalse(res_default["bloatWarning"])
                lines = [
                    json.loads(line)
                    for line in (data_dir / "lessons.jsonl").read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
                self.assertEqual(lines[-1]["theme"], "all")

                seeded = [
                    {
                        "id": f"les-20261201-{i:06x}",
                        "created_at": "2026-12-01T10:00:00+09:00",
                        **valid_payload,
                    }
                    for i in range(30)
                ]
                (data_dir / "lessons.jsonl").write_text(
                    "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in seeded),
                    encoding="utf-8",
                )
                status, _, body = _request(
                    f"{srv.base_url}/api/lesson",
                    method="POST",
                    body=json.dumps(valid_payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(status, 200)
                res_bloat = json.loads(body.decode("utf-8"))
                self.assertTrue(res_bloat["saved"])
                self.assertEqual(res_bloat["total"], 31)
                self.assertTrue(res_bloat["bloatWarning"])
                self.assertEqual(self.target.read_bytes(), original_bytes)

    @unittest.skipUnless(_has_playwright(), "playwright not installed")
    def test_playwright_e2e_register_lesson_without_modifying_html(self) -> None:
        from playwright.sync_api import sync_playwright

        data_dir = self.tmp / "lessons-e2e"
        original_bytes = self.target.read_bytes()
        rule_text = "強調色は白背景でコントラスト 4.5:1 以上を保ち、注意箇所のみ赤系を使う"

        with patch.dict(os.environ, {"SHITATE_DATA_DIR": str(data_dir)}):
            with _ServerFixture(self.target, qa_driver="static") as srv:
                with sync_playwright() as p:
                    browser = p.chromium.launch()
                    try:
                        context = browser.new_context(viewport={"width": 1440, "height": 900})
                        page = context.new_page()
                        page.goto(srv.base_url, wait_until="networkidle")
                        page.wait_for_selector("#doc-frame")
                        page.frame_locator("#doc-frame").locator('[data-section-id="sec-01"]').wait_for()

                        accent_input = page.locator('[data-tok-text="--accent"]')
                        accent_input.fill("#9E1B14")
                        accent_input.dispatch_event("change")

                        page.locator('[data-tab="prompt"]').click()
                        self.assertIn("#2B485C", page.locator("#lesson-before").input_value())
                        self.assertIn("#9E1B14", page.locator("#lesson-after").input_value())
                        self.assertEqual(page.locator("#lesson-rule").input_value(), "")

                        page.locator("#btn-save-lesson").click()
                        page.wait_for_function(
                            "() => document.querySelector('#lesson-status').classList.contains('is-err')"
                        )
                        self.assertFalse((data_dir / "lessons.jsonl").exists())

                        page.locator("#lesson-rule").fill(rule_text)
                        page.locator("#btn-save-lesson").click()
                        page.locator("#lesson-id-badge").wait_for()
                        badge_id = page.locator("#lesson-id-badge").text_content().strip()
                        self.assertRegex(badge_id, r"^les-\d{8}-[0-9a-f]{6}$")
                        context.close()
                    finally:
                        browser.close()

        self.assertEqual(self.target.read_bytes(), original_bytes)
        cli = subprocess.run(
            [sys.executable, str(REFLEXION_SCRIPT), "lessons", "--playbook", "visual-explainer", "--json"],
            capture_output=True,
            text=True,
            env={**os.environ, "SHITATE_DATA_DIR": str(data_dir)},
        )
        self.assertEqual(cli.returncode, 0, cli.stderr)
        records = json.loads(cli.stdout)
        self.assertGreaterEqual(len(records), 1)
        self.assertEqual(records[0]["id"], badge_id)
        self.assertEqual(records[0]["playbook"], "visual-explainer")
        self.assertIn("#2B485C", records[0]["before"])
        self.assertIn("#9E1B14", records[0]["after"])
        self.assertEqual(records[0]["rule"], rule_text)

    @unittest.skipUnless(_has_playwright(), "playwright not installed")
    def test_playwright_e2e_edit_copy_save_and_qa_pass(self) -> None:
        from playwright.sync_api import sync_playwright

        with _ServerFixture(self.target, qa_driver="playwright") as srv:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                try:
                    context = browser.new_context(
                        viewport={"width": 1440, "height": 900},
                        permissions=["clipboard-read", "clipboard-write"],
                    )
                    page = context.new_page()
                    page.goto(srv.base_url, wait_until="networkidle")
                    page.wait_for_selector("#doc-frame")
                    page.frame_locator("#doc-frame").locator('[data-section-id="sec-01"]').wait_for()

                    frame_box = page.locator("#doc-frame").bounding_box()
                    self.assertIsNotNone(frame_box)
                    self.assertGreater(frame_box["width"], 900)

                    contrast_h = page.locator("#contrast-bar").bounding_box()["height"]
                    self.assertLessEqual(contrast_h, 36)

                    page.locator('[data-preset="swiss-technical"]').click()
                    accent_input = page.locator('[data-tok-text="--accent"]')
                    accent_input.fill("#9E1B14")
                    accent_input.dispatch_event("change")

                    page.locator('[data-tab="sections"]').click()
                    page.locator('[data-section-btn="sec-01"]').click()
                    page.locator("#btn-edit-section").click()

                    sec1_p = page.frame_locator("#doc-frame").locator('[data-section-id="sec-01"] .conclusion-box p')
                    sec1_p.evaluate(
                        """(el) => {
                            el.textContent = 'E2E 直接編集後のサマリ本文です。';
                            el.dispatchEvent(new Event('input', { bubbles: true }));
                        }"""
                    )
                    page.locator('[data-section-btn="sec-01"] .has-edit').wait_for()

                    page.locator('[data-section-btn="sec-02"]').click()
                    page.locator("#comment-input").fill("矢印の間隔を少し広げる")
                    page.locator("#btn-add-comment").click()
                    page.locator('[data-section-btn="sec-02"] .has-note').wait_for()

                    page.locator('[data-tab="prompt"]').click()
                    prompt_text = page.locator("#prompt-output").input_value()
                    self.assertIn("sample.html", prompt_text)
                    self.assertIn("swiss-technical", prompt_text)
                    self.assertIn("--accent: #2B485C -> #9E1B14", prompt_text)
                    self.assertNotIn("#FFFFFF -> #FFFFFF", prompt_text)
                    self.assertNotIn("--surface-elevated:", prompt_text)
                    self.assertIn("sec-01", prompt_text)
                    self.assertIn("矢印の間隔を少し広げる", prompt_text)

                    page.locator("#btn-copy-prompt").click()
                    page.wait_for_function("() => document.querySelector('#btn-copy-prompt').textContent === 'コピー済み'")
                    copied = page.evaluate("() => navigator.clipboard.readText()")
                    self.assertIn("--accent: #2B485C -> #9E1B14", copied)

                    page.locator("#btn-save").click()
                    page.wait_for_function(
                        "() => document.querySelector('#save-status').textContent.includes('書き戻し完了')"
                    )
                    page.wait_for_function(
                        "() => document.querySelector('#qa-badge').textContent.includes('QA: PASS (playwright)')"
                    )

                    page.locator("#btn-toggle-panel").click()
                    page.wait_for_selector("#wb-main.is-collapsed")
                    collapsed_box = page.locator("#doc-frame").bounding_box()
                    self.assertGreaterEqual(collapsed_box["width"], 1270)
                    context.close()
                finally:
                    browser.close()

        saved_html = self.target.read_text(encoding="utf-8")
        self.assertNotIn("__wb_ephemeral", saved_html)
        self.assertNotIn("contenteditable", saved_html)
        self.assertNotIn("data-wb-", saved_html)
        self.assertNotIn("spellcheck", saved_html)
        self.assertIn("E2E 直接編集後のサマリ本文です。", saved_html)
        self.assertIn('data-theme="swiss-technical"', saved_html)
        self.assertEqual(workbench_io.parse_manifest(saved_html)["theme"], "swiss-technical")
        self.assertEqual(workbench_io.parse_root_tokens(saved_html)["--accent"], "#9E1B14")

        qa_proc = subprocess.run(
            [sys.executable, "-I", str(QA_SCRIPT), str(self.target), "--driver", "playwright", "--json"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(qa_proc.returncode, 0, f"{qa_proc.stderr}\n{qa_proc.stdout}")
        qa_data = json.loads(qa_proc.stdout)
        self.assertEqual(qa_data["verdict"], "PASS")
        self.assertEqual(qa_data["violations"], [])


if __name__ == "__main__":
    unittest.main()
