"""shitate の qa_check.py と reflexion.py の試験。

実行: python3 -m unittest discover -s oboro/skills/shitate/scripts -p 'test_*.py' -v
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
QA_SCRIPT = SCRIPTS_DIR / "qa_check.py"
REFLEXION_SCRIPT = SCRIPTS_DIR / "reflexion.py"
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

VALID_HTML = """<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <title>Test Doc</title>
  <style>
    :root {
      --surface-page: #F8F8F6;
      --surface-elevated: #FFFFFF;
      --surface-subtle: #F0F0EB;
      --ink-primary: #18191B;
      --ink-muted: #565A60;
      --accent: #2B485C;
      --status-positive: #24533E;
      --status-caution: #783F28;
      --border-subtle: #DFDFD8;
      --border-strong: #B4B6B0;
      --radius: 2px;
      --font-display: serif;
      --font-body: sans-serif;
      --font-mono: monospace;
    }
    body {
      background: var(--surface-page);
      color: var(--ink-primary);
    }
    @media screen and (max-width: 680px) {
      .grid { display: block; }
    }
    @media print {
      :root { --surface-page: #FFFFFF; }
    }
  </style>
</head>
<body>
  <article data-doc-type="visual-explainer" data-theme="editorial-quiet">
    <section id="sec-01" data-section-id="sec-01">
      <h1>テスト文書</h1>
      <p>本文テキストです。</p>
      <svg viewBox="0 0 200 60" width="200" height="60">
        <g>
          <rect x="4" y="4" width="192" height="52" fill="var(--surface-elevated)" stroke="var(--border-strong)" />
          <text x="16" y="34" fill="var(--ink-primary)">SVG Label</text>
        </g>
      </svg>
    </section>
  </article>
  <script type="application/json" id="doc-manifest">
  {
    "schemaVersion": "1.0",
    "docType": "visual-explainer",
    "theme": "editorial-quiet",
    "sections": [{"id": "sec-01", "title": "テスト文書"}]
  }
  </script>
</body>
</html>
"""


class QaCheckTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def run_qa(self, html_text: str, *extra_args: str):
        p = self.tmp / "doc.html"
        p.write_text(html_text, encoding="utf-8")
        return _run_qa(p, *extra_args)

    def test_valid_html_static_returns_unverified_code_2(self):
        code, out, err = self.run_qa(VALID_HTML, "--driver", "static", "--json")
        self.assertEqual(code, 2, err)
        data = json.loads(out)
        self.assertEqual(data["verdict"], "UNVERIFIED_STATIC_ONLY")
        self.assertEqual(data["violations"], [])
        self.assertIn("実ブラウザ", data["warning"])

    def test_hardcoded_css_and_svg_hex_fail(self):
        bad = VALID_HTML.replace("color: var(--ink-primary);", "color: #123456;").replace(
            'fill="var(--ink-primary)"', 'fill="#abcdef"'
        )
        code, out, _ = self.run_qa(bad, "--driver", "static", "--json")
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertEqual(data["verdict"], "FAIL")
        self.assertIn("#123456", data["static"]["hardcodedCssHex"])
        self.assertIn("#abcdef", data["static"]["hardcodedSvgHex"])

    def test_external_cdn_and_unscoped_media_query_fail(self):
        bad = VALID_HTML.replace(
            "<title>Test Doc</title>",
            '<title>Test Doc</title><link rel="stylesheet" href="https://example.com/a.css">',
        ).replace("@media screen and (max-width: 680px)", "@media (max-width: 680px)")
        code, out, _ = self.run_qa(bad, "--driver", "static", "--json")
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertTrue(data["static"]["externalUrls"])
        self.assertTrue(data["static"]["unscopedMobileMediaQueries"])

    def test_missing_manifest_and_duplicate_section_id_fail(self):
        bad = VALID_HTML.replace('id="doc-manifest"', 'id="other"').replace(
            "</article>", '<section data-section-id="sec-01"></section></article>'
        )
        code, out, _ = self.run_qa(bad, "--driver", "static", "--json")
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertFalse(data["static"]["manifestValid"])
        self.assertEqual(data["static"]["duplicateSectionIds"], ["sec-01"])

    def test_fixture_visual_explainer_static_returns_unverified_code_2(self):
        code, out, err = _run_qa(FIXTURE_HTML, "--driver", "static", "--json")
        self.assertEqual(code, 2, err)
        data = json.loads(out)
        self.assertEqual(data["verdict"], "UNVERIFIED_STATIC_ONLY")
        self.assertEqual(data["violations"], [])
        self.assertTrue(data["static"]["hasArticleContract"])
        self.assertEqual(data["static"]["sectionCount"], 4)
        self.assertTrue(data["static"]["manifestValid"])


@unittest.skipUnless(_has_playwright(), "playwright not installed")
class PlaywrightQaTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_fixture_passes_playwright_desktop_and_mobile(self):
        shot_dir = self.tmp / "shots"
        code, out, err = _run_qa(
            FIXTURE_HTML, "--driver", "playwright", "--screenshot", str(shot_dir), "--json"
        )
        self.assertEqual(code, 0, f"{err}\n{out}")
        data = json.loads(out)
        self.assertEqual(data["verdict"], "PASS")
        self.assertEqual(data["driver"], "playwright")
        self.assertEqual(data["violations"], [])
        runs = {r["viewportLabel"]: r for r in data["browser"]}
        self.assertEqual(set(runs), {"desktop-1280", "mobile-390"})
        self.assertEqual(runs["desktop-1280"]["scrollWidth"], 1280)
        self.assertEqual(runs["mobile-390"]["scrollWidth"], 390)
        for run in runs.values():
            self.assertGreaterEqual(run["bodyContrast"], 4.5)
            self.assertEqual(run["tinyTextCount"], 0)
            self.assertEqual(run["svgIssueCount"], 0)
            shot = Path(run["screenshot"])
            self.assertTrue(shot.is_file(), f"missing screenshot: {shot}")
            self.assertGreater(shot.stat().st_size, 0)

    def test_mobile_overflow_fails_playwright(self):
        mutated = self.tmp / "overflow.html"
        html = FIXTURE_HTML.read_text(encoding="utf-8").replace(
            "</article>",
            '<div style="width:900px;height:10px;">overflow</div></article>',
            1,
        )
        mutated.write_text(html, encoding="utf-8")
        code, out, err = _run_qa(mutated, "--driver", "playwright", "--json")
        self.assertEqual(code, 1, f"{err}\n{out}")
        data = json.loads(out)
        self.assertEqual(data["verdict"], "FAIL")
        self.assertTrue(
            any("[mobile-390]" in v and "オーバーフロー" in v for v in data["violations"]),
            data["violations"],
        )

    def test_overlapping_svg_text_fails_playwright(self):
        mutated = self.tmp / "svg-overlap.html"
        target = '<text x="42" y="45" fill="var(--ink-primary)" font-size="14" font-weight="700">1. Edge メモリキャッシュ</text>'
        source = FIXTURE_HTML.read_text(encoding="utf-8")
        self.assertIn(target, source)
        html = source.replace(
            target,
            target + '<text x="42" y="45" fill="var(--ink-primary)" font-size="14">重複ラベル</text>',
            1,
        )
        mutated.write_text(html, encoding="utf-8")
        code, out, err = _run_qa(mutated, "--driver", "playwright", "--json")
        self.assertEqual(code, 1, f"{err}\n{out}")
        data = json.loads(out)
        self.assertEqual(data["verdict"], "FAIL")
        for run in data["browser"]:
            self.assertGreater(run["svgIssueCount"], 0)
            self.assertTrue(
                any(issue.get("issue") == "text-overlap" for issue in run["svgIssues"]),
                run["svgIssues"],
            )
        self.assertTrue(
            any("SVGレイアウト違反" in v for v in data["violations"]),
            data["violations"],
        )


class ReflexionTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.data_dir = self.tmp / "shitate-data"

    def tearDown(self):
        self._tmp.cleanup()

    def run_ref(self, *args: str, env_override: dict[str, str] | None = None):
        env = {
            "HOME": str(self.home),
            "PATH": os.environ.get("PATH", ""),
            "SHITATE_DATA_DIR": str(self.data_dir),
        }
        if env_override:
            env.update(env_override)
        res = subprocess.run(
            [sys.executable, "-I", str(REFLEXION_SCRIPT), *args],
            capture_output=True,
            text=True,
            env=env,
        )
        return res.returncode, res.stdout, res.stderr

    def test_themes_overlay_bundled_and_user_override(self):
        code, out, err = self.run_ref("themes", "--json")
        self.assertEqual(code, 0, err)
        names = {t["name"]: t["source"] for t in json.loads(out)}
        self.assertEqual(names["editorial-quiet"], "bundled")
        self.assertEqual(names["swiss-technical"], "bundled")
        self.assertNotIn("warm-paper", names)

        # Add user override and custom theme
        user_themes = self.data_dir / "themes"
        user_themes.mkdir(parents=True)
        (user_themes / "editorial-quiet.md").write_text("# override", encoding="utf-8")
        (user_themes / "midnight-ink.md").write_text("# custom", encoding="utf-8")

        code, out, err = self.run_ref("themes", "--json")
        self.assertEqual(code, 0, err)
        names = {t["name"]: t["source"] for t in json.loads(out)}
        self.assertEqual(names["editorial-quiet"], "override")
        self.assertEqual(names["midnight-ink"], "user")

        code, out, _ = self.run_ref("theme-path", "editorial-quiet")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), str(user_themes / "editorial-quiet.md"))

    def test_lessons_add_filter_limit_and_prune(self):
        for i in range(6):
            code, _, err = self.run_ref(
                "add-lesson",
                "--playbook",
                "visual-explainer",
                "--theme",
                "editorial-quiet",
                "--trigger",
                f"trigger {i}",
                "--before",
                f"before {i}",
                "--after",
                f"after {i}",
                "--rule",
                f"rule {i}",
            )
            self.assertEqual(code, 0, err)

        # Add one for decision-sheet
        code, out, err = self.run_ref(
            "add-lesson",
            "--playbook",
            "decision-sheet",
            "--theme",
            "all",
            "--trigger",
            "compare",
            "--before",
            "symbols only",
            "--after",
            "concrete criteria",
            "--rule",
            "always write concrete reasons in matrix",
        )
        self.assertEqual(code, 0, err)
        added_id = out.strip().split(": ")[1]

        # visual-explainer returns newest 5 only (not decision-sheet)
        code, out, err = self.run_ref("lessons", "--playbook", "visual-explainer", "--limit", "5", "--json")
        self.assertEqual(code, 0, err)
        items = json.loads(out)
        self.assertEqual(len(items), 5)
        self.assertEqual(items[0]["rule"], "rule 5")

        # Prune decision-sheet lesson
        code, _, err = self.run_ref("prune", "--id", added_id)
        self.assertEqual(code, 0, err)
        code, out, _ = self.run_ref("lessons", "--playbook", "decision-sheet", "--json")
        self.assertEqual(json.loads(out), [])

    def test_resolve_data_dir_from_oboro_config(self):
        cfg = self.tmp / "config.toml"
        cfg.write_text('[shitate]\ndata_dir = "~/my-shitate"\n', encoding="utf-8")
        env = {
            "HOME": str(self.home),
            "PATH": os.environ.get("PATH", ""),
            "OBORO_CONFIG": str(cfg),
        }
        res = subprocess.run(
            [sys.executable, "-I", str(REFLEXION_SCRIPT), "path"],
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(f"data_dir: {self.home / 'my-shitate'}", res.stdout)


if __name__ == "__main__":
    unittest.main()
