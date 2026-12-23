from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import workbench_io  # noqa: E402

QA_SCRIPT = SCRIPTS_DIR / "qa_check.py"
FIXTURE_HTML = SCRIPTS_DIR / "fixtures" / "visual-explainer-sample.html"


def _has_playwright() -> bool:
    return (
        importlib.util.find_spec("playwright") is not None
        and importlib.util.find_spec("playwright.sync_api") is not None
    )


def _run_qa(html_path: Path, *extra_args: str) -> tuple[int, str, str]:
    res = subprocess.run(
        [sys.executable, "-I", str(QA_SCRIPT), str(html_path), *extra_args],
        capture_output=True,
        text=True,
    )
    return res.returncode, res.stdout, res.stderr


PRINT_FIRST_HTML = """<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <title>Print First</title>
  <style>
    /* :root { --surface-page: #000000; } */
    @media print {
      :root {
        --surface-page: #FFFFFF;
        --accent: #000000;
      }
    }
    :root {
      --surface-page: #F8F8F6;
      --ink-primary: #18191B;
      --accent: #2B485C;
      --accent-soft: #EBF0F3;
    }
    body { background: var(--surface-page); color: var(--ink-primary); }
  </style>
</head>
<body>
  <article data-doc-type="visual-explainer" data-theme="editorial-quiet">
    <section id="sec-01" data-section-id="sec-01">
      <h2>概要</h2>
      <section class="nested">
        <p>内側<br>改行</p>
        <svg viewBox="0 0 100 40"><rect x="1" y="1" width="20" height="20" fill="var(--surface-page)" /><line x1="0" y1="20" x2="100" y2="20" stroke="var(--accent)" /></svg>
      </section>
      <p>末尾</p>
    </section>
    <section id="sec-02" data-section-id="sec-02">
      <h2>詳細</h2>
      <p>そのまま</p>
    </section>
  </article>
  <script type="application/json" id="doc-manifest">
  {
    "schemaVersion": "1.0",
    "docType": "visual-explainer",
    "theme": "editorial-quiet",
    "sections": [
      {"id": "sec-01", "title": "概要"},
      {"id": "sec-02", "title": "詳細"}
    ]
  }
  </script>
</body>
</html>
"""


class WorkbenchIoTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_primary_root_patch_preserves_earlier_media_print_root_and_ignores_comments(self):
        span = workbench_io.find_primary_root_span(PRINT_FIRST_HTML)
        self.assertIsNotNone(span)
        root_block = PRINT_FIRST_HTML[span[0] : span[1]]
        self.assertIn("--surface-page: #F8F8F6;", root_block)
        self.assertNotIn("--surface-page: #FFFFFF;", root_block)
        self.assertNotIn("--surface-page: #000000;", root_block)

        updated, updated_tokens = workbench_io.apply_patch(
            PRINT_FIRST_HTML,
            workbench_io.WriteBackPatch(
                tokens={"--surface-page": "#F7F7F5", "--accent": "#C41E16"},
            ),
        )
        self.assertEqual(updated_tokens, ("--surface-page", "--accent"))
        self.assertIn("/* :root { --surface-page: #000000; } */", updated)
        self.assertIn("@media print {\n      :root {\n        --surface-page: #FFFFFF;\n        --accent: #000000;\n      }\n    }", updated)
        parsed_tokens = workbench_io.parse_root_tokens(updated)
        self.assertEqual(parsed_tokens["--surface-page"], "#F7F7F5")
        self.assertEqual(parsed_tokens["--accent"], "#C41E16")
        self.assertEqual(parsed_tokens["--accent-soft"], "#EBF0F3")

    def test_noop_token_updates_are_excluded(self):
        updated, updated_tokens = workbench_io.apply_patch(
            PRINT_FIRST_HTML,
            workbench_io.WriteBackPatch(
                tokens={
                    "--surface-page": "#F8F8F6",
                    "--accent": "#C41E16",
                    "--accent-soft": " #EBF0F3 ",
                },
            ),
        )
        self.assertEqual(updated_tokens, ("--accent",))
        self.assertEqual(workbench_io.parse_root_tokens(updated)["--accent"], "#C41E16")

    def test_theme_updates_article_and_manifest(self):
        updated, _ = workbench_io.apply_patch(
            PRINT_FIRST_HTML,
            workbench_io.WriteBackPatch(tokens={}, theme="swiss-technical"),
        )
        self.assertIn('<article data-doc-type="visual-explainer" data-theme="swiss-technical">', updated)
        manifest = workbench_io.parse_manifest(updated)
        self.assertEqual(manifest["theme"], "swiss-technical")
        self.assertEqual(manifest["sections"][0]["id"], "sec-01")

    def test_load_theme_presets_reads_bundled_override_and_user_themes(self):
        data_dir = self.tmp / "shitate-data"
        user_themes = data_dir / "themes"
        user_themes.mkdir(parents=True)
        (user_themes / "editorial-quiet.md").write_text(
            "# Override\n\n```css\n:root {\n  --accent: #123456;\n}\n```\n",
            encoding="utf-8",
        )
        (user_themes / "night-grid.md").write_text(
            "# Night Grid\n\n```css\n:root {\n  --surface-page: #101214;\n  --ink-primary: #F5F6F7;\n}\n```\n",
            encoding="utf-8",
        )

        with patch.dict(os.environ, {"SHITATE_DATA_DIR": str(data_dir)}):
            presets = workbench_io.load_theme_presets()

        by_name = {p.name: p for p in presets}
        self.assertEqual(set(by_name), {"editorial-quiet", "swiss-technical", "night-grid"})
        self.assertEqual(by_name["editorial-quiet"].source, "override")
        self.assertEqual(by_name["editorial-quiet"].tokens, {"--accent": "#123456"})
        self.assertEqual(by_name["swiss-technical"].source, "bundled")
        self.assertEqual(by_name["swiss-technical"].tokens["--accent"], "#C41E16")
        self.assertEqual(by_name["night-grid"].source, "user")
        self.assertEqual(by_name["night-grid"].tokens["--surface-page"], "#101214")

    def test_validate_patch_rejects_invalid_inputs(self):
        invalid_patches = [
            workbench_io.WriteBackPatch(tokens={"accent": "#111111"}),
            workbench_io.WriteBackPatch(tokens={"--bad_name": "#111111"}),
            workbench_io.WriteBackPatch(tokens={"--accent\n": "#111111"}),
            workbench_io.WriteBackPatch(tokens={"--accent": ""}),
            workbench_io.WriteBackPatch(tokens={"--accent": "   "}),
            workbench_io.WriteBackPatch(tokens={"--accent": "#111; color: red"}),
            workbench_io.WriteBackPatch(tokens={"--accent": "#111} body {"}),
            workbench_io.WriteBackPatch(tokens={"--accent": "#111\n--x: 2"}),
            workbench_io.WriteBackPatch(tokens={"--accent": "url(https://evil.example/a.css)"}),
            workbench_io.WriteBackPatch(tokens={"--accent": "url(http://evil.example/a.css)"}),
            workbench_io.WriteBackPatch(tokens={"--accent": "url(//evil.example/a.css)"}),
            workbench_io.WriteBackPatch(tokens={}, theme="bad theme!"),
            workbench_io.WriteBackPatch(tokens={}, theme="../secret"),
        ]
        for patch_obj in invalid_patches:
            with self.subTest(patch=patch_obj):
                with self.assertRaises(ValueError):
                    workbench_io.validate_patch(PRINT_FIRST_HTML, patch_obj)

    def test_contrast_ratio_matches_wcag_reference_values(self):
        self.assertEqual(workbench_io.contrast_ratio("#18191B", "#F8F8F6"), 16.54)
        self.assertEqual(workbench_io.contrast_ratio("#111214", "#F7F7F5"), 17.47)
        self.assertEqual(workbench_io.contrast_ratio("#000", "#fff"), 21.0)
        self.assertIsNone(workbench_io.contrast_ratio("not-a-color", "#FFFFFF"))
        self.assertIsNone(workbench_io.contrast_ratio("#12345678", "#FFFFFF"))

    def test_list_sections_falls_back_to_dom_without_manifest(self):
        no_manifest = (
            "<article>"
            '<section data-section-id="intro"><h2><span>01</span> 導入</h2></section>'
            '<section data-section-id="body"><p>本文のみ</p></section>'
            "</article>"
        )
        sections = workbench_io.list_sections(no_manifest)
        self.assertEqual(
            sections,
            (
                workbench_io.SectionInfo(id="intro", title="01 導入"),
                workbench_io.SectionInfo(id="body", title="body"),
            ),
        )

    def test_round_trip_token_and_theme_write_back_passes_static_qa(self):
        target = self.tmp / "doc.html"
        shutil.copy2(FIXTURE_HTML, target)

        snapshot = workbench_io.load_document_snapshot(target, data_dir=self.tmp / "empty-data")
        self.assertEqual(snapshot.doc_type, "visual-explainer")
        self.assertEqual(snapshot.theme, "editorial-quiet")
        self.assertEqual(len(snapshot.sections), 4)
        presets = {p.name: p for p in snapshot.presets}
        swiss_tokens = dict(presets["swiss-technical"].tokens)
        swiss_tokens["--accent"] = "#9E1B14"


        result = workbench_io.write_back(
            target,
            workbench_io.WriteBackPatch(
                tokens=swiss_tokens,
                theme="swiss-technical",
            ),
        )
        self.assertEqual(result.theme, "swiss-technical")
        self.assertIn("--accent", result.updated_tokens)
        self.assertEqual(result.bytes_written, target.stat().st_size)

        saved = target.read_text(encoding="utf-8")
        self.assertIn('data-theme="swiss-technical"', saved)
        self.assertEqual(workbench_io.parse_manifest(saved)["theme"], "swiss-technical")
        self.assertEqual(workbench_io.parse_root_tokens(saved)["--accent"], "#9E1B14")
        self.assertIn("--surface-page: #FFFFFF;", saved)

        code, out, err = _run_qa(target, "--driver", "static", "--json")
        self.assertEqual(code, 2, f"{err}\n{out}")
        data = json.loads(out)
        self.assertEqual(data["verdict"], "UNVERIFIED_STATIC_ONLY")
        self.assertEqual(data["violations"], [])

    @unittest.skipUnless(_has_playwright(), "playwright not installed")
    def test_round_trip_write_back_passes_playwright_qa(self):
        target = self.tmp / "doc-pw.html"
        shutil.copy2(FIXTURE_HTML, target)

        snapshot = workbench_io.load_document_snapshot(target, data_dir=self.tmp / "empty-data")
        presets = {p.name: p for p in snapshot.presets}
        swiss_tokens = dict(presets["swiss-technical"].tokens)
        swiss_tokens["--accent"] = "#9E1B14"


        workbench_io.write_back(
            target,
            workbench_io.WriteBackPatch(
                tokens=swiss_tokens,
                theme="swiss-technical",
            ),
        )
        code, out, err = _run_qa(target, "--driver", "playwright", "--json")
        self.assertEqual(code, 0, f"{err}\n{out}")
        data = json.loads(out)
        self.assertEqual(data["verdict"], "PASS")
        self.assertEqual(data["driver"], "playwright")
        self.assertEqual(data["violations"], [])


if __name__ == "__main__":
    unittest.main()
