"""shitate の qa_check.py と reflexion.py の試験。

実行: python3 -m unittest discover -s oboro/skills/shitate/scripts -p 'test_*.py' -v
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import qa_check  # noqa: E402
import workbench_io  # noqa: E402

QA_SCRIPT = SCRIPTS_DIR / "qa_check.py"
REFLEXION_SCRIPT = SCRIPTS_DIR / "reflexion.py"
FIXTURE_HTML = SCRIPTS_DIR / "fixtures" / "visual-explainer-sample.html"
DECK_FIXTURE_HTML = SCRIPTS_DIR / "fixtures" / "html-deck-sample.html"
EXPECTED_LAYER2_TOKENS = (
    "--surface-page",
    "--surface-elevated",
    "--surface-subtle",
    "--surface-code",
    "--ink-primary",
    "--ink-secondary",
    "--ink-muted",
    "--ink-inverse",
    "--accent",
    "--accent-soft",
    "--status-positive",
    "--status-positive-soft",
    "--status-caution",
    "--status-caution-soft",
    "--border-subtle",
    "--border-strong",
    "--border-ink",
    "--radius",
    "--font-display",
    "--font-body",
    "--font-mono",
)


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
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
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
    @page {
      size: A4 portrait;
      margin: 14mm 14mm 16mm;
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
        self.assertTrue(data["static"]["hasViewportMeta"])
        self.assertTrue(data["static"]["hasPageRule"])
        self.assertEqual(data["static"]["expectedPageOrientation"], "portrait")
        self.assertTrue(data["static"]["pageOrientationValid"])

    def test_fixture_html_deck_static_returns_unverified_code_2(self):
        code, out, err = _run_qa(DECK_FIXTURE_HTML, "--driver", "static", "--json")
        self.assertEqual(code, 2, err)
        data = json.loads(out)
        self.assertEqual(data["verdict"], "UNVERIFIED_STATIC_ONLY")
        self.assertEqual(data["violations"], [])
        self.assertEqual(data["static"]["docType"], "html-deck")
        self.assertEqual(data["static"]["expectedPageOrientation"], "landscape")
        self.assertTrue(data["static"]["pageOrientationValid"])
        self.assertEqual(data["static"]["sectionCount"], 4)

    def test_missing_viewport_meta_and_page_rule_fail(self):
        bad = VALID_HTML.replace(
            '<meta name="viewport" content="width=device-width, initial-scale=1.0">', ""
        ).replace("@page {\n      size: A4 portrait;\n      margin: 14mm 14mm 16mm;\n    }", "")
        code, out, _ = self.run_qa(bad, "--driver", "static", "--json")
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertFalse(data["static"]["hasViewportMeta"])
        self.assertFalse(data["static"]["hasPageRule"])
        self.assertTrue(any("viewport" in v for v in data["violations"]))
        self.assertTrue(any("@page" in v for v in data["violations"]))

    def test_wrong_page_orientation_and_level4_unscoped_media_fail(self):
        # Document playbook with landscape @page + unscoped range query
        bad_doc = VALID_HTML.replace("size: A4 portrait;", "size: A4 landscape;").replace(
            "@media screen and (max-width: 680px)", "@media (width <= 680px)"
        )
        code, out, _ = self.run_qa(bad_doc, "--driver", "static", "--json")
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertFalse(data["static"]["pageOrientationValid"])
        self.assertTrue(data["static"]["unscopedMobileMediaQueries"])

        # html-deck with portrait @page
        bad_deck = VALID_HTML.replace('data-doc-type="visual-explainer"', 'data-doc-type="html-deck"').replace(
            '"docType": "visual-explainer"', '"docType": "html-deck"'
        )
        code, out, _ = self.run_qa(bad_deck, "--driver", "static", "--json")
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertEqual(data["static"]["expectedPageOrientation"], "landscape")
        self.assertFalse(data["static"]["pageOrientationValid"])

    def test_inspect_pdf_bytes_validates_a4_size_orientation_and_slide_count(self):
        portrait_pdf = (
            b"%PDF-1.4\n"
            + b"1 0 obj << /Type /Page /MediaBox [0 0 594.96 841.92] >> endobj\n"
            + b"2 0 obj << /Type /Page /MediaBox [0 0 594.96 841.92] >> endobj\n"
            + b" " * 80
        )
        ok_p = qa_check.inspect_pdf_bytes(portrait_pdf, expected_orientation="portrait")
        self.assertTrue(ok_p["validPdfHeader"])
        self.assertEqual(ok_p["pageCount"], 2)
        self.assertTrue(ok_p["a4SizeValid"])
        self.assertTrue(ok_p["orientationValid"])

        wrong_orient = qa_check.inspect_pdf_bytes(portrait_pdf, expected_orientation="landscape")
        self.assertTrue(wrong_orient["a4SizeValid"])
        self.assertFalse(wrong_orient["orientationValid"])

        landscape_pdf = (
            b"%PDF-1.4\n"
            + b"1 0 obj << /Type /Page /MediaBox [0 0 841.92 594.96] >> endobj\n"
            + b"2 0 obj << /Type /Page /MediaBox [0 0 841.92 594.96] >> endobj\n"
            + b"3 0 obj << /Type /Page /MediaBox [0 0 841.92 594.96] >> endobj\n"
            + b" " * 80
        )
        ok_l = qa_check.inspect_pdf_bytes(landscape_pdf, expected_orientation="landscape", expected_slide_count=3)
        self.assertTrue(ok_l["a4SizeValid"])
        self.assertTrue(ok_l["orientationValid"])
        self.assertTrue(ok_l["slidePageCountMatch"])

        mismatch_l = qa_check.inspect_pdf_bytes(landscape_pdf, expected_orientation="landscape", expected_slide_count=2)
        self.assertFalse(mismatch_l["slidePageCountMatch"])

        letter_pdf = b"%PDF-1.4\n1 0 obj << /Type /Page /MediaBox [0 0 612 792] >> endobj\n" + b" " * 80
        bad_size = qa_check.inspect_pdf_bytes(letter_pdf, expected_orientation="portrait")
        self.assertFalse(bad_size["a4SizeValid"])
        self.assertFalse(bad_size["orientationValid"])

    def test_unscoped_width_media_queries_cover_compound_range_and_comma_lists(self):
        bad_queries = [
            "@media (min-width: 1px) and (max-width: 680px)",
            "@media (width < 680px)",
            "@media only screen and (max-width: 680px), (max-width: 400px)",
            "@media (680px >= width)",
            "@media not screen and (max-width: 680px)",
            "@media all and (max-width: 680px)",
        ]
        for query in bad_queries:
            with self.subTest(query=query):
                html = VALID_HTML.replace("@media screen and (max-width: 680px)", query)
                code, out, _ = self.run_qa(html, "--driver", "static", "--json")
                self.assertEqual(code, 1)
                data = json.loads(out)
                self.assertTrue(data["static"]["unscopedMobileMediaQueries"], query)

        ok_queries = [
            "@media only screen and (max-width: 680px)",
            "@media screen and (width < 680px)",
            "@media screen and (min-width: 1px) and (max-width: 680px)",
            "@media (prefers-reduced-motion: reduce)",
            "@media print and (max-width: 700px)",
        ]
        for query in ok_queries:
            with self.subTest(ok_query=query):
                html = VALID_HTML.replace("@media screen and (max-width: 680px)", query)
                code, out, _ = self.run_qa(html, "--driver", "static", "--json")
                self.assertEqual(code, 2, out)
                data = json.loads(out)
                self.assertEqual(data["static"]["unscopedMobileMediaQueries"], [])

    def test_orca_fallback_returns_partial_browser_only_exit_2(self):
        clean_orca_run = [
            {
                "viewportLabel": "orca-current",
                "viewportWidth": 1280,
                "scrollWidth": 1280,
                "horizontalOverflow": False,
                "externalUrls": [],
                "missingTokens": [],
                "tinyTextCount": 0,
                "svgIssueCount": 0,
                "overflowElementCount": 0,
                "textOverlapCount": 0,
                "deckOverflowSlides": [],
                "hiddenSlidesInPrint": [],
                "printVisibleControls": [],
                "bodyContrast": 16.54,
            }
        ]
        with patch.object(qa_check, "run_playwright_driver", side_effect=RuntimeError("playwright missing")), patch.object(
            qa_check, "run_orca_driver", return_value=clean_orca_run
        ):
            code, report = qa_check.run_qa(FIXTURE_HTML, driver="auto")

        self.assertEqual(code, 2)
        self.assertEqual(report["verdict"], "PARTIAL_BROWSER_ONLY")
        self.assertEqual(report["driver"], "orca")
        self.assertEqual(report["violations"], [])
        self.assertIn("スマホ幅", report["warning"])
        self.assertIn("A4 PDF", report["warning"])

        # Explicit orca driver with a real violation still fails (exit 1)
        bad_orca_run = [{**clean_orca_run[0], "scrollWidth": 1500, "horizontalOverflow": True}]
        with patch.object(qa_check, "run_orca_driver", return_value=bad_orca_run):
            code_bad, report_bad = qa_check.run_qa(FIXTURE_HTML, driver="orca")
        self.assertEqual(code_bad, 1)
        self.assertEqual(report_bad["verdict"], "FAIL")


@unittest.skipUnless(_has_playwright(), "playwright not installed")
class PlaywrightQaTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_fixture_passes_playwright_responsive_and_a4_portrait_pdf(self):
        shot_dir = self.tmp / "shots"
        pdf_dir = self.tmp / "pdfs"
        code, out, err = _run_qa(
            FIXTURE_HTML,
            "--driver",
            "playwright",
            "--screenshot",
            str(shot_dir),
            "--pdf",
            str(pdf_dir),
            "--json",
        )
        self.assertEqual(code, 0, f"{err}\n{out}")
        data = json.loads(out)
        self.assertEqual(data["verdict"], "PASS")
        self.assertEqual(data["driver"], "playwright")
        self.assertEqual(data["violations"], [])
        runs = {r["viewportLabel"]: r for r in data["browser"]}
        self.assertEqual(
            set(runs),
            {"desktop-1280", "tablet-768", "mobile-390", "mobile-375", "print-a4-portrait"},
        )
        self.assertEqual(runs["desktop-1280"]["scrollWidth"], 1280)
        self.assertEqual(runs["tablet-768"]["scrollWidth"], 768)
        self.assertEqual(runs["mobile-390"]["scrollWidth"], 390)
        self.assertEqual(runs["mobile-375"]["scrollWidth"], 375)
        self.assertEqual(runs["print-a4-portrait"]["mediaType"], "print")
        self.assertFalse(runs["print-a4-portrait"]["horizontalOverflow"])
        for run in runs.values():
            self.assertGreaterEqual(run["bodyContrast"], 4.5)
            self.assertEqual(run["tinyTextCount"], 0)
            self.assertEqual(run["svgIssueCount"], 0)
            self.assertEqual(run["overflowElementCount"], 0)
            self.assertEqual(run["textOverlapCount"], 0)
            shot = Path(run["screenshot"])
            self.assertTrue(shot.is_file(), f"missing screenshot: {shot}")
            self.assertGreater(shot.stat().st_size, 0)

        pdf = data["pdf"]
        self.assertTrue(pdf["validPdfHeader"])
        self.assertTrue(pdf["a4SizeValid"])
        self.assertTrue(pdf["orientationValid"])
        self.assertEqual(pdf["expectedOrientation"], "portrait")
        self.assertGreaterEqual(pdf["pageCount"], 1)
        pdf_path = Path(pdf["path"])
        self.assertTrue(pdf_path.is_file())
        self.assertGreater(pdf_path.stat().st_size, 1000)

    def test_html_deck_passes_playwright_responsive_and_a4_landscape_pdf(self):
        pdf_dir = self.tmp / "deck-pdfs"
        code, out, err = _run_qa(
            DECK_FIXTURE_HTML,
            "--driver",
            "playwright",
            "--pdf",
            str(pdf_dir),
            "--json",
        )
        self.assertEqual(code, 0, f"{err}\n{out}")
        data = json.loads(out)
        self.assertEqual(data["verdict"], "PASS")
        self.assertEqual(data["violations"], [])
        runs = {r["viewportLabel"]: r for r in data["browser"]}
        self.assertEqual(
            set(runs),
            {"desktop-1280", "tablet-768", "mobile-390", "mobile-375", "print-a4-landscape"},
        )
        self.assertEqual(runs["print-a4-landscape"]["hiddenSlidesInPrint"], [])
        self.assertEqual(runs["print-a4-landscape"]["printVisibleControls"], [])
        for run in runs.values():
            self.assertFalse(run["horizontalOverflow"])
            self.assertEqual(run["deckOverflowSlides"], [])
            self.assertEqual(run["overflowElementCount"], 0)
            self.assertEqual(run["textOverlapCount"], 0)
            self.assertEqual(run["svgIssueCount"], 0)

        pdf = data["pdf"]
        self.assertTrue(pdf["a4SizeValid"])
        self.assertTrue(pdf["orientationValid"])
        self.assertEqual(pdf["expectedOrientation"], "landscape")
        self.assertEqual(pdf["pageCount"], 4)
        self.assertTrue(pdf["slidePageCountMatch"])
        self.assertTrue(Path(pdf["path"]).is_file())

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
        self.assertTrue(
            any("[mobile-375]" in v and "オーバーフロー" in v for v in data["violations"]),
            data["violations"],
        )
        self.assertTrue(
            any("[print-a4-portrait]" in v and "オーバーフロー" in v for v in data["violations"]),
            data["violations"],
        )

    def test_print_pre_clipping_and_visible_toc_fail_playwright(self):
        mutated = self.tmp / "print-broken.html"
        html = (
            FIXTURE_HTML.read_text(encoding="utf-8")
            .replace("white-space: pre-wrap;", "white-space: pre;")
            .replace("overflow: visible;", "overflow: hidden;")
            .replace(".toc, .no-print {\n        display: none !important;\n      }", "")
        )
        mutated.write_text(html, encoding="utf-8")
        code, out, err = _run_qa(mutated, "--driver", "playwright", "--json")
        self.assertEqual(code, 1, f"{err}\n{out}")
        data = json.loads(out)
        self.assertEqual(data["verdict"], "FAIL")
        self.assertTrue(
            any("[print-a4-portrait]" in v and "印刷時見切れ" in v for v in data["violations"]),
            data["violations"],
        )
        self.assertTrue(
            any("[print-a4-portrait]" in v and "非表示にすべき画面UI" in v for v in data["violations"]),
            data["violations"],
        )

    def test_non_svg_text_overlap_fails_playwright(self):
        mutated = self.tmp / "text-overlap.html"
        html = FIXTURE_HTML.read_text(encoding="utf-8").replace(
            "</article>",
            '<div style="position:relative;"><p style="margin:0;">上段テキスト</p>'
            '<p style="margin-top:-20px;">重なるテキスト</p></div></article>',
            1,
        )
        mutated.write_text(html, encoding="utf-8")
        code, out, err = _run_qa(mutated, "--driver", "playwright", "--json")
        self.assertEqual(code, 1, f"{err}\n{out}")
        data = json.loads(out)
        self.assertEqual(data["verdict"], "FAIL")
        self.assertTrue(
            any("テキスト/要素の重なり" in v for v in data["violations"]),
            data["violations"],
        )

    def test_table_wrap_and_svg_scroll_container_pass_screen_without_false_positive(self):
        mutated = self.tmp / "scroll-containers.html"
        extra_css = """
        .scroll-wide-table { min-width: 560px; width: 100%; border-collapse: collapse; }
        .scroll-wide-table th, .scroll-wide-table td { padding: 8px; border: 1px solid var(--border-subtle); }
        .svg-scroll-wrap { width: 100%; overflow-x: auto; }
        .svg-scroll-wrap svg { width: 560px; max-width: none; height: auto; display: block; }
        @media print {
          .scroll-wide-table { min-width: 0; width: 100%; }
          .svg-scroll-wrap { overflow: visible; }
          .svg-scroll-wrap svg { width: 100%; max-width: 100%; }
        }
        """
        extra_html = """
        <section class="doc-section" id="sec-05" data-section-id="sec-05">
          <h2>横スクロール枠テスト</h2>
          <div class="table-wrap">
            <table class="scroll-wide-table">
              <thead><tr><th>項目</th><th>案A</th><th>案B</th><th>案C</th></tr></thead>
              <tbody><tr><td>応答性能</td><td>12ms</td><td>45ms</td><td>90ms</td></tr></tbody>
            </table>
          </div>
          <div class="svg-scroll-wrap">
            <svg viewBox="0 0 560 80" role="img" aria-label="スクロール枠内SVG">
              <g>
                <rect x="8" y="8" width="544" height="64" fill="var(--surface-elevated)" stroke="var(--border-strong)" />
                <text x="24" y="46" fill="var(--ink-primary)" font-size="14">スクロール枠内の図解ノード</text>
              </g>
            </svg>
          </div>
        </section>
        """
        html = (
            FIXTURE_HTML.read_text(encoding="utf-8")
            .replace("</style>", extra_css + "\n  </style>", 1)
            .replace("</article>", extra_html + "\n  </article>", 1)
        )
        mutated.write_text(html, encoding="utf-8")
        code, out, err = _run_qa(mutated, "--driver", "playwright", "--json")
        self.assertEqual(code, 0, f"{err}\n{out}")
        data = json.loads(out)
        self.assertEqual(data["verdict"], "PASS")
        self.assertEqual(data["violations"], [])

    def test_html_body_overflow_hidden_clipping_fails_playwright(self):
        mutated = self.tmp / "hidden-clipping.html"
        html = (
            FIXTURE_HTML.read_text(encoding="utf-8")
            .replace("html, body {", "html, body {\n      overflow-x: hidden;", 1)
            .replace(
                "</article>",
                '<p style="width:600px;">固定幅600pxの段落が html, body の overflow-x: hidden で右端から見切れます。</p></article>',
                1,
            )
        )
        mutated.write_text(html, encoding="utf-8")
        code, out, err = _run_qa(mutated, "--driver", "playwright", "--json")
        self.assertEqual(code, 1, f"{err}\n{out}")
        data = json.loads(out)
        self.assertEqual(data["verdict"], "FAIL")
        runs = {r["viewportLabel"]: r for r in data["browser"]}
        for label in ("mobile-390", "mobile-375"):
            self.assertFalse(runs[label]["horizontalOverflow"])
            self.assertGreater(runs[label]["overflowElementCount"], 0)
            self.assertTrue(
                any(item.get("issue") == "exceeds-viewport" for item in runs[label]["overflowElements"]),
                runs[label]["overflowElements"],
            )
        self.assertTrue(
            any("[mobile-375]" in v and "要素のはみ出し" in v for v in data["violations"]),
            data["violations"],
        )

    def test_article_overflow_auto_fixed_width_paragraph_fails_playwright(self):
        mutated = self.tmp / "article-overflow-auto.html"
        html = (
            FIXTURE_HTML.read_text(encoding="utf-8")
            .replace(".doc-shell {", ".doc-shell {\n      overflow-x: auto;", 1)
            .replace(
                "</article>",
                '<p style="width:600px;">article の overflow-x: auto 枠内でも固定幅600pxの段落はスマホ幅で違反になります。</p></article>',
                1,
            )
        )
        mutated.write_text(html, encoding="utf-8")
        code, out, err = _run_qa(mutated, "--driver", "playwright", "--json")
        self.assertEqual(code, 1, f"{err}\n{out}")
        data = json.loads(out)
        self.assertEqual(data["verdict"], "FAIL")
        runs = {r["viewportLabel"]: r for r in data["browser"]}
        for label in ("mobile-390", "mobile-375"):
            self.assertGreater(runs[label]["overflowElementCount"], 0)
            self.assertTrue(
                any(
                    item.get("element") == "p" and item.get("issue") == "exceeds-viewport"
                    for item in runs[label]["overflowElements"]
                ),
                runs[label]["overflowElements"],
            )
        self.assertTrue(
            any("[mobile-375]" in v and "要素のはみ出し" in v for v in data["violations"]),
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

    def test_ingest_preview_outputs_all_layer2_tokens_without_writing(self):
        code, out, err = self.run_ref("ingest", str(FIXTURE_HTML), "--name", "sample-preview")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertFalse((self.data_dir / "themes").exists())
        self.assertIn("# Theme: `sample-preview`", out)
        tokens = workbench_io.parse_theme_markdown_tokens(out)
        for token in EXPECTED_LAYER2_TOKENS:
            self.assertIn(token, tokens)
        self.assertEqual(tokens["--surface-page"], "#F8F8F6")
        self.assertEqual(tokens["--ink-primary"], "#18191B")
        self.assertEqual(tokens["--accent"], "#2B485C")

    def test_ingest_write_registers_user_theme_loadable_by_workbench_io(self):
        code, out, err = self.run_ref(
            "ingest", str(FIXTURE_HTML), "--name", "sample-saved", "--write", "--json"
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertTrue(payload["written"])
        expected_path = self.data_dir / "themes" / "sample-saved.md"
        self.assertEqual(Path(payload["output_path"]), expected_path)
        self.assertTrue(expected_path.is_file())
        self.assertEqual(payload["missing_tokens"], [])
        self.assertEqual(payload["excluded_external_urls"], [])

        code, themes_out, err = self.run_ref("themes", "--json")
        self.assertEqual(code, 0, err)
        sources = {t["name"]: t["source"] for t in json.loads(themes_out)}
        self.assertEqual(sources["sample-saved"], "user")

        presets = {p.name: p for p in workbench_io.load_theme_presets(self.data_dir)}
        self.assertEqual(presets["sample-saved"].source, "user")
        fixture_root = workbench_io.parse_root_tokens(FIXTURE_HTML.read_text(encoding="utf-8"))
        for token in EXPECTED_LAYER2_TOKENS:
            self.assertEqual(presets["sample-saved"].tokens[token], fixture_root[token])

    def test_ingest_warns_low_contrast_and_strips_external_urls(self):
        html = """<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter">
  <style>
    @import url("https://cdn.example.com/extra.css");
    :root {
      --surface-page: #FFFFFF;
      --ink-primary: #CCCCCC;
      --font-body: url(https://fonts.example.com/body.woff2), "Hiragino Sans", sans-serif;
    }
  </style>
</head>
<body><p>text</p></body>
</html>
"""
        src = self.tmp / "low-contrast.html"
        src.write_text(html, encoding="utf-8")

        code, out, err = self.run_ref("ingest", str(src), "--name", "warn-theme", "--json")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertTrue(data["contrast_warnings"])
        self.assertEqual(data["contrast"][0]["ratio"], 1.61)
        self.assertFalse(data["contrast"][0]["aa_pass"])
        self.assertIn("https://fonts.googleapis.com/css2?family=Inter", data["excluded_external_urls"])
        self.assertIn("https://cdn.example.com/extra.css", data["excluded_external_urls"])
        self.assertIn("https://fonts.example.com/body.woff2", data["excluded_external_urls"])

        css_match = re.search(r"```css\s*\n(.*?)```", data["markdown"], re.S)
        self.assertIsNotNone(css_match)
        css_block = css_match.group(1)
        self.assertNotIn("https://", css_block)
        self.assertNotIn("http://", css_block)
        self.assertEqual(data["tokens"]["--font-body"], '"Hiragino Sans", sans-serif')

        code, md_out, stderr_out = self.run_ref("ingest", str(src), "--name", "warn-theme")
        self.assertEqual(code, 0)
        self.assertIn("コントラスト比不足", stderr_out)
        self.assertIn("外部リソースを除外しました", stderr_out)
        md_css = re.search(r"```css\s*\n(.*?)```", md_out, re.S)
        self.assertIsNotNone(md_css)
        self.assertNotIn("https://", md_css.group(1))

    def test_ingest_plain_html_extracts_body_fallback_and_reports_missing_tokens(self):
        html = """<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <style>
    @media print {
      body { background: #000000; color: #FFFFFF; }
    }
    body {
      background-color: #FAF9F5;
      color: #222222;
      font-family: Georgia, "Hiragino Mincho ProN", serif;
    }
    a { color: #1D4ED8; }
  </style>
</head>
<body><p>plain page</p></body>
</html>
"""
        src = self.tmp / "plain.html"
        src.write_text(html, encoding="utf-8")

        code, out, err = self.run_ref("ingest", str(src), "--name", "plain-theme", "--json")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["tokens"]["--surface-page"], "#FAF9F5")
        self.assertEqual(data["tokens"]["--ink-primary"], "#222222")
        self.assertEqual(data["tokens"]["--font-body"], 'Georgia, "Hiragino Mincho ProN", serif')
        self.assertIn("--accent", data["missing_tokens"])
        self.assertIn("--surface-elevated", data["missing_tokens"])
        self.assertIn("--font-mono", data["missing_tokens"])
        self.assertEqual(len(data["missing_tokens"]), len(EXPECTED_LAYER2_TOKENS) - 3)
        self.assertIn("#1D4ED8", data["detected_colors"])

    def test_ingest_rejects_invalid_name_and_missing_file(self):
        code, _, err = self.run_ref("ingest", str(FIXTURE_HTML), "--name", "../evil", "--write")
        self.assertEqual(code, 1)
        self.assertIn("テーマ名", err)
        self.assertFalse((self.data_dir / "evil.md").exists())

        missing = self.tmp / "does-not-exist.html"
        code, _, err = self.run_ref("ingest", str(missing), "--name", "valid-name")
        self.assertEqual(code, 1)
        self.assertIn("見つかりません", err)


if __name__ == "__main__":
    unittest.main()
