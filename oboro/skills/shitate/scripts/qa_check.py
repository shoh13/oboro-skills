#!/usr/bin/env python3
"""shitate 生成HTMLの Fail-Closed 視覚・構造 QA スクリプト（Ports and Adapters）。

Port: 同じディレクトリの probe_layout.js（純粋JSレイアウト計測プローブ）
Adapters:
  - playwright : Playwright Chromium でデスクトップ(1280px)・タブレット(768px)・
                 スマホ(390px/375px)・A4印刷(@media print エミュレーション)・
                 実A4 PDF レンダリング結果を実測
  - orca       : Orca 内蔵ブラウザ CLI で現在ビューポートを実測
  - static     : ブラウザ未利用時の静的検査フォールバック（Fail-Closed 警告付き）

終了コード:
  0 : PASS（Playwright 全幅・A4印刷・実PDF検証＋静的検査の両方を違反ゼロで通過）
  1 : FAIL（1件以上の不変条件違反、または入力ファイル不正・ドライバ起動失敗）
  2 : PARTIAL_BROWSER_ONLY（orca で現在幅のみ通過、スマホ幅・A4 PDF 未計測）
      または UNVERIFIED_STATIC_ONLY（静的検査のみ通過、実ブラウザ未計測）
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

PROBE_JS_PATH = Path(__file__).with_name("probe_layout.js")
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import deck_schema  # noqa: E402

# Sidecar の旧版が書いた編集用属性・一時要素。タグの属性として残っていれば検出する（JS 文字列内の語は対象外）
EDITING_RESIDUE_RE = re.compile(
    r"""<[a-zA-Z][^<>]*?\s(contenteditable|data-wb-[a-zA-Z0-9-]+)(?=[\s=>/])|<[a-zA-Z][^<>]*?\sid\s*=\s*["'](__wb_[a-zA-Z0-9_-]*)["']""",
    re.S,
)


def run_deck_v2_checks(text: str) -> dict | None:
    """html-deck v2.0 の #deck-ir 契約（スキーマ・irSha256・セクション一致）を検査する。v2 以外は None。"""
    manifest = deck_schema.extract_manifest(text)
    if not manifest or manifest.get("schemaVersion") != deck_schema.IR_VERSION:
        return None
    res: dict = {"schemaErrors": [], "irSha256Match": False, "manifestSectionsMatch": False, "visibleSlideCount": None}
    try:
        ir = deck_schema.extract_ir(text)
    except (ValueError, json.JSONDecodeError) as exc:
        res["schemaErrors"] = [f"#deck-ir を JSON として読めません: {exc}"]
        return res
    if ir is None:
        res["schemaErrors"] = ["#deck-ir がありません（schemaVersion 2.0 では必須）"]
        return res
    res["schemaErrors"] = deck_schema.validate(ir)
    res["irSha256"] = deck_schema.ir_sha256(ir)
    res["irSha256Match"] = manifest.get("irSha256") == res["irSha256"]
    if isinstance(ir.get("slides"), list):
        res["visibleSlideCount"] = len(deck_schema.visible_slides(ir))
        want = [(s.get("sectionId"), s.get("slideId")) for s in ir["slides"] if isinstance(s, dict)]
        got = [(s.get("id"), s.get("slideId")) for s in manifest.get("sections", []) if isinstance(s, dict)]
        res["manifestSectionsMatch"] = want == got
    return res

REQUIRED_TOKENS = [
    "--surface-page",
    "--surface-elevated",
    "--surface-subtle",
    "--ink-primary",
    "--ink-muted",
    "--accent",
    "--status-positive",
    "--status-caution",
    "--border-subtle",
    "--border-strong",
    "--radius",
    "--font-display",
    "--font-body",
    "--font-mono",
]

HEX_RE = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\b")

# A4 sheet dimensions: 210mm x 297mm
A4_PORTRAIT_MM = (210.0, 297.0)
A4_LANDSCAPE_MM = (297.0, 210.0)
A4_PORTRAIT_PT = (595.28, 841.89)
A4_LANDSCAPE_PT = (841.89, 595.28)
A4_PT_TOLERANCE = 4.0
MM_TO_CSS_PX = 96.0 / 25.4


def _strip_css_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _strip_root_blocks(css: str) -> str:
    """Remove :root { ... } declarations so only component CSS rules remain."""
    out: list[str] = []
    i = 0
    n = len(css)
    while i < n:
        m = re.search(r":root\s*\{", css[i:])
        if not m:
            out.append(css[i:])
            break
        start = i + m.start()
        out.append(css[i:start])
        j = i + m.end()
        depth = 1
        while j < n and depth > 0:
            if css[j] == "{":
                depth += 1
            elif css[j] == "}":
                depth -= 1
            j += 1
        i = j
    return "".join(out)


def _length_to_mm(token: str) -> float | None:
    token = token.strip().lower()
    if token == "0":
        return 0.0
    m = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(mm|cm|in|px|pt)", token)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2)
    if unit == "mm":
        return val
    if unit == "cm":
        return val * 10.0
    if unit == "in":
        return val * 25.4
    if unit == "px":
        return val / MM_TO_CSS_PX
    if unit == "pt":
        return val * (25.4 / 72.0)
    return None


def _parse_page_rule(combined_css: str) -> tuple[bool, str | None, tuple[float, float, float, float] | None]:
    """Extract @page size and margin (top, right, bottom, left in mm) from CSS."""
    blocks = re.findall(r"@page\b[^{]*\{([^}]*)\}", combined_css, flags=re.I | re.S)
    if not blocks:
        return False, None, None
    merged = "\n".join(blocks)
    size_m = re.search(r"\bsize\s*:\s*([^;]+)", merged, re.I)
    page_size = " ".join(size_m.group(1).split()) if size_m else None

    margins: tuple[float, float, float, float] | None = None
    margin_m = re.search(r"\bmargin\s*:\s*([^;]+)", merged, re.I)
    if margin_m:
        parts = [_length_to_mm(p) for p in margin_m.group(1).split()]
        if parts and all(p is not None for p in parts):
            vals = [float(p) for p in parts if p is not None]
            if len(vals) == 1:
                margins = (vals[0], vals[0], vals[0], vals[0])
            elif len(vals) == 2:
                margins = (vals[0], vals[1], vals[0], vals[1])
            elif len(vals) == 3:
                margins = (vals[0], vals[1], vals[2], vals[1])
            elif len(vals) >= 4:
                margins = (vals[0], vals[1], vals[2], vals[3])
    return True, page_size, margins


UPPER_BOUND_WIDTH_RE = re.compile(
    r"(?:max-(?:width|inline-size)\s*:"
    r"|\b(?:width|inline-size)\s*<=?"
    r"|[0-9]+(?:\.[0-9]+)?\s*(?:px|em|rem|vw|vi|cm|mm|in|pt|ch|%)\s*>=?\s*(?:width|inline-size)\b)",
    re.I,
)
SCOPED_MEDIA_TYPE_RE = re.compile(r"^(?:only\s+)?(?:screen|print|speech)\b", re.I)


def _find_unscoped_width_media_queries(combined_css: str) -> tuple[bool, list[str]]:
    """Inspect @media prelude comma lists for upper-bound width queries that apply to print."""
    has_screen_responsive = False
    unscoped: list[str] = []
    for m in re.finditer(r"@media\b([^{]+)\{", combined_css, re.I):
        prelude = m.group(1)
        for raw_item in prelude.split(","):
            item = " ".join(raw_item.split())
            if not item:
                continue
            has_upper_bound = bool(UPPER_BOUND_WIDTH_RE.search(item))
            if not has_upper_bound:
                continue
            if re.match(r"^(?:only\s+)?screen\b", item, re.I):
                has_screen_responsive = True
                continue
            if SCOPED_MEDIA_TYPE_RE.match(item):
                continue
            unscoped.append(f"@media {item}")
    return has_screen_responsive, unscoped


def _has_viewport_meta(html_text: str) -> bool:
    for m in re.finditer(r"<meta\b[^>]*>", html_text, re.I | re.S):
        tag = m.group(0)
        if re.search(r'\bname\s*=\s*["\']viewport["\']', tag, re.I) and re.search(
            r'\bcontent\s*=\s*["\'][^"\']*width\s*=\s*device-width[^"\']*["\']',
            tag,
            re.I,
        ):
            return True
    return False


def _compute_print_viewport(expected_orientation: str, page_margins_mm: tuple[float, float, float, float] | None) -> dict[str, int]:
    if expected_orientation == "landscape":
        sheet_w, sheet_h = A4_LANDSCAPE_MM
        default_margins = (0.0, 0.0, 0.0, 0.0)
    else:
        sheet_w, sheet_h = A4_PORTRAIT_MM
        default_margins = (14.0, 14.0, 16.0, 14.0)
    top, right, bottom, left = page_margins_mm if page_margins_mm is not None else default_margins
    printable_w = max(sheet_w - left - right, 50.0)
    printable_h = max(sheet_h - top - bottom, 50.0)
    return {
        "width": round(printable_w * MM_TO_CSS_PX),
        "height": round(printable_h * MM_TO_CSS_PX),
    }


def inspect_pdf_bytes(
    pdf_bytes: bytes,
    expected_orientation: str,
    expected_slide_count: int | None = None,
) -> dict:
    """Inspect Chromium-generated PDF bytes using stdlib regex parsing (no third-party PDF lib)."""
    valid_header = pdf_bytes.startswith(b"%PDF-") and len(pdf_bytes) > 100
    page_count = len(re.findall(rb"/Type\s*/Page\b(?!s)", pdf_bytes))
    raw_boxes = re.findall(rb"/MediaBox\s*\[\s*([0-9.+\-\s]+)\]", pdf_bytes)

    media_boxes: list[dict[str, float]] = []
    for raw in raw_boxes:
        nums = raw.decode("ascii", errors="ignore").split()
        if len(nums) != 4:
            continue
        try:
            x0, y0, x1, y1 = (float(n) for n in nums)
        except ValueError:
            continue
        media_boxes.append({"widthPt": round(abs(x1 - x0), 2), "heightPt": round(abs(y1 - y0), 2)})

    exp_w, exp_h = A4_LANDSCAPE_PT if expected_orientation == "landscape" else A4_PORTRAIT_PT
    a4_size_valid = bool(media_boxes) and all(
        (
            (abs(b["widthPt"] - A4_PORTRAIT_PT[0]) <= A4_PT_TOLERANCE and abs(b["heightPt"] - A4_PORTRAIT_PT[1]) <= A4_PT_TOLERANCE)
            or (abs(b["widthPt"] - A4_LANDSCAPE_PT[0]) <= A4_PT_TOLERANCE and abs(b["heightPt"] - A4_LANDSCAPE_PT[1]) <= A4_PT_TOLERANCE)
        )
        for b in media_boxes
    )
    orientation_valid = bool(media_boxes) and all(
        abs(b["widthPt"] - exp_w) <= A4_PT_TOLERANCE and abs(b["heightPt"] - exp_h) <= A4_PT_TOLERANCE
        for b in media_boxes
    )

    slide_page_count_match: bool | None = None
    if expected_slide_count is not None and expected_slide_count > 0:
        slide_page_count_match = page_count == expected_slide_count

    return {
        "validPdfHeader": valid_header,
        "byteSize": len(pdf_bytes),
        "pageCount": page_count,
        "mediaBoxes": media_boxes,
        "expectedOrientation": expected_orientation,
        "a4SizeValid": a4_size_valid,
        "orientationValid": orientation_valid,
        "expectedSlideCount": expected_slide_count,
        "slidePageCountMatch": slide_page_count_match,
    }


def run_static_checks(html_path: Path) -> dict:
    text = html_path.read_text(encoding="utf-8")

    # External URLs in tags and style blocks
    external_urls: list[str] = []
    for m in re.finditer(r"""(?:href|src)\s*=\s*["']((?:https?:)?//[^"']+)["']""", text, re.I):
        url = m.group(1)
        # Allow ordinary anchor links (<a href="https://...">), disallow external assets
        tag_start = text.rfind("<", 0, m.start())
        tag_head = text[tag_start : m.start()].lower() if tag_start != -1 else ""
        if re.match(r"^<\s*(link|script|img|source|iframe|audio|video)\b", tag_head):
            external_urls.append(url)

    styles = re.findall(r"<style\b[^>]*>(.*?)</style>", text, flags=re.I | re.S)
    combined_css = _strip_css_comments("\n".join(styles))
    for m in re.finditer(
        r"""url\(\s*['"]?((?:https?:)?//[^)'"]+)['"]?\s*\)|@import\s+['"]?((?:https?:)?//[^;'"]+)""",
        combined_css,
        re.I,
    ):
        external_urls.append(m.group(1) or m.group(2))

    # Sidecar DOM contract
    article_match = re.search(r"<article\b[^>]*>", text, re.I | re.S)
    article_tag = article_match.group(0) if article_match else ""
    doc_type_m = re.search(r'data-doc-type\s*=\s*["\']([^"\']+)["\']', article_tag)
    theme_m = re.search(r'data-theme\s*=\s*["\']([^"\']+)["\']', article_tag)
    doc_type = doc_type_m.group(1) if doc_type_m else None
    has_article_contract = bool(doc_type_m and theme_m)

    section_ids = re.findall(r'data-section-id\s*=\s*["\']([^"\']+)["\']', text)
    seen: set[str] = set()
    duplicate_section_ids: list[str] = []
    for sid in section_ids:
        if sid in seen:
            duplicate_section_ids.append(sid)
        seen.add(sid)

    manifest_m = re.search(
        r'<script\b[^>]*id\s*=\s*["\']doc-manifest["\'][^>]*>(.*?)</script>',
        text,
        re.I | re.S,
    )
    manifest_valid = False
    if manifest_m:
        try:
            parsed = json.loads(manifest_m.group(1))
            manifest_valid = bool(
                isinstance(parsed, dict)
                and parsed.get("schemaVersion")
                and parsed.get("docType")
                and parsed.get("theme")
                and isinstance(parsed.get("sections"), list)
            )
        except json.JSONDecodeError:
            manifest_valid = False

    # Required semantic tokens in :root
    missing_tokens = [tok for tok in REQUIRED_TOKENS if f"{tok}:" not in combined_css]

    # Responsive viewport meta & screen-scoped mobile breakpoints
    has_viewport_meta = _has_viewport_meta(text)
    has_responsive_media_query, unscoped_mobile_queries = _find_unscoped_width_media_queries(combined_css)

    # Print media & @page A4 orientation contract
    has_print_media = bool(re.search(r"@media\s+print\b", combined_css, re.I))
    has_page_rule, page_size, page_margins_mm = _parse_page_rule(combined_css)
    expected_orientation = "landscape" if doc_type == "html-deck" else "portrait"
    page_orientation_valid = False
    if has_page_rule and page_size:
        low_size = page_size.lower()
        has_a4 = bool(re.search(r"\ba4\b", low_size))
        is_landscape = bool(re.search(r"\blandscape\b", low_size))
        if expected_orientation == "landscape":
            page_orientation_valid = has_a4 and is_landscape
        else:
            page_orientation_valid = has_a4 and not is_landscape

    has_print_color_adjust = bool(re.search(r"(?:-webkit-)?print-color-adjust\s*:\s*exact", combined_css, re.I))
    has_page_break_rules = bool(re.search(r"(?:page-)?break-(?:after|inside)\s*:", combined_css, re.I))

    # Hardcoded hex leaks in component CSS (outside :root) and inline SVG attributes
    component_css = _strip_root_blocks(combined_css)
    hardcoded_css_hex = sorted(set(HEX_RE.findall(component_css)))

    hardcoded_svg_hex: set[str] = set()
    for svg_block in re.findall(r"<svg\b[^>]*>.*?</svg>", text, flags=re.I | re.S):
        for attr_m in re.finditer(r"""\b(?:fill|stroke|stop-color|color)\s*=\s*["']([^"']+)["']""", svg_block, re.I):
            for hx in HEX_RE.findall(attr_m.group(1)):
                hardcoded_svg_hex.add(hx)
        for style_m in re.finditer(r"""\bstyle\s*=\s*["']([^"']+)["']""", svg_block, re.I):
            for hx in HEX_RE.findall(style_m.group(1)):
                hardcoded_svg_hex.add(hx)

    residue = sorted({m.group(1) or m.group(2) for m in EDITING_RESIDUE_RE.finditer(text)})

    return {
        "deckV2": run_deck_v2_checks(text),
        "editingResidue": residue,
        "externalUrls": sorted(set(external_urls)),
        "hasArticleContract": has_article_contract,
        "docType": doc_type,
        "theme": theme_m.group(1) if theme_m else None,
        "sectionCount": len(section_ids),
        "duplicateSectionIds": duplicate_section_ids,
        "manifestValid": manifest_valid,
        "missingTokens": missing_tokens,
        "hasViewportMeta": has_viewport_meta,
        "hasResponsiveMediaQuery": has_responsive_media_query,
        "hasPrintMedia": has_print_media,
        "hasPageRule": has_page_rule,
        "pageSize": page_size,
        "pageMarginsMm": list(page_margins_mm) if page_margins_mm is not None else None,
        "expectedPageOrientation": expected_orientation,
        "pageOrientationValid": page_orientation_valid,
        "hasPrintColorAdjust": has_print_color_adjust,
        "hasPageBreakRules": has_page_break_rules,
        "unscopedMobileMediaQueries": unscoped_mobile_queries,
        "hardcodedCssHex": hardcoded_css_hex,
        "hardcodedSvgHex": sorted(hardcoded_svg_hex),
    }


def _find_orca_cmd() -> str | None:
    env_cmd = os.environ.get("ORCA_CLI_COMMAND")
    if env_cmd and shutil.which(env_cmd):
        return env_cmd
    return shutil.which("orca")


def run_orca_driver(html_path: Path, screenshot_dir: Path | None) -> list[dict]:
    orca = _find_orca_cmd()
    if not orca:
        raise RuntimeError("orca CLI が見つかりません")
    probe_js = PROBE_JS_PATH.read_text(encoding="utf-8")
    url = html_path.resolve().as_uri()

    create = subprocess.run(
        [orca, "tab", "create", "--url", url, "--json"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if create.returncode != 0:
        raise RuntimeError(f"orca tab create 失敗: {create.stderr.strip() or create.stdout.strip()}")
    try:
        page_id = json.loads(create.stdout)["result"]["browserPageId"]
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        raise RuntimeError(f"orca tab create の応答を解釈できません: {e}") from None

    try:
        time.sleep(0.6)
        ev = subprocess.run(
            [orca, "eval", "--page", page_id, "--expression", probe_js, "--json"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if ev.returncode != 0:
            raise RuntimeError(f"orca eval 失敗: {ev.stderr.strip() or ev.stdout.strip()}")
        raw_result = json.loads(ev.stdout)["result"]["result"]
        result = json.loads(raw_result) if isinstance(raw_result, str) else raw_result
        if not isinstance(result, dict):
            raise RuntimeError(f"orca eval の結果がオブジェクトではありません: {type(result).__name__}")
        if screenshot_dir is not None:
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            shot = subprocess.run(
                [orca, "screenshot", "--page", page_id, "--json"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if shot.returncode == 0:
                shot_path = json.loads(shot.stdout).get("result", {}).get("path")
                if shot_path and Path(shot_path).is_file():
                    shot_out = screenshot_dir / f"{html_path.stem}-orca.png"
                    shutil.copy2(shot_path, shot_out)
                    result["screenshot"] = str(shot_out)
        result["viewportLabel"] = "orca-current"
        return [result]
    finally:
        subprocess.run(
            [orca, "tab", "close", "--page", page_id],
            capture_output=True,
            text=True,
            timeout=15,
        )


def run_playwright_driver(
    html_path: Path,
    screenshot_dir: Path | None,
    pdf_dir: Path | None = None,
    static_res: dict | None = None,
) -> tuple[list[dict], dict]:
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError as e:
        raise RuntimeError(f"playwright がインストールされていません: {e}") from None

    probe_js = PROBE_JS_PATH.read_text(encoding="utf-8")
    url = html_path.resolve().as_uri()
    results: list[dict] = []

    expected_orientation = (static_res or {}).get("expectedPageOrientation", "portrait")
    raw_margins = (static_res or {}).get("pageMarginsMm")
    margins_tuple = tuple(raw_margins) if isinstance(raw_margins, list) and len(raw_margins) == 4 else None
    print_vp = _compute_print_viewport(expected_orientation, margins_tuple)
    print_label = f"print-a4-{expected_orientation}"

    viewports = (
        ("desktop-1280", {"width": 1280, "height": 900}, "screen"),
        ("tablet-768", {"width": 768, "height": 1024}, "screen"),
        ("mobile-390", {"width": 390, "height": 844}, "screen"),
        ("mobile-375", {"width": 375, "height": 812}, "screen"),
        (print_label, print_vp, "print"),
    )

    pdf_res: dict = {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            slide_count_seen: int | None = None
            for label, vp, media in viewports:
                page = browser.new_page(viewport=vp)
                page.emulate_media(media=media)
                page.goto(url, wait_until="load")
                res = page.evaluate(probe_js)
                res["viewportLabel"] = label
                if res.get("docType") == "html-deck" and res.get("slideCount"):
                    slide_count_seen = int(res["slideCount"])
                deck_v2 = (static_res or {}).get("deckV2") or {}
                if deck_v2.get("visibleSlideCount"):
                    slide_count_seen = int(deck_v2["visibleSlideCount"])  # PDF は hidden: false の枚数と一致させる
                if screenshot_dir is not None:
                    screenshot_dir.mkdir(parents=True, exist_ok=True)
                    shot_out = screenshot_dir / f"{html_path.stem}-{label}.png"
                    page.screenshot(path=str(shot_out), full_page=True)
                    res["screenshot"] = str(shot_out)
                results.append(res)
                if media == "print":
                    pdf_bytes = page.pdf(prefer_css_page_size=True, print_background=True)
                    pdf_res = inspect_pdf_bytes(
                        pdf_bytes,
                        expected_orientation=expected_orientation,
                        expected_slide_count=slide_count_seen,
                    )
                    if pdf_dir is not None:
                        pdf_dir.mkdir(parents=True, exist_ok=True)
                        pdf_out = pdf_dir / f"{html_path.stem}.pdf"
                        pdf_out.write_bytes(pdf_bytes)
                        pdf_res["path"] = str(pdf_out)
                page.close()
        finally:
            browser.close()
    return results, pdf_res


def evaluate_violations(
    static_res: dict,
    browser_runs: list[dict],
    pdf_res: dict | None = None,
) -> list[str]:
    violations: list[str] = []

    deck = static_res.get("deckV2")
    if deck is not None:
        if deck["schemaErrors"]:
            violations.append(f"#deck-ir スキーマ違反: {deck['schemaErrors'][:5]}")
        elif not deck["irSha256Match"]:
            violations.append("#doc-manifest の irSha256 が #deck-ir の正規化 JSON と一致しません（IR の手編集または書き出し不整合）")
        if not deck["schemaErrors"] and not deck["manifestSectionsMatch"]:
            violations.append("#doc-manifest の sections が #deck-ir の slides と一致しません")
    if static_res.get("editingResidue"):
        violations.append(f"編集用の属性・一時要素が成果物に残っています: {static_res['editingResidue']}")
    if static_res["externalUrls"]:
        violations.append(f"外部リソース依存を検出: {static_res['externalUrls']}")
    if not static_res["hasArticleContract"]:
        violations.append("Sidecar契約不足: <article data-doc-type='...' data-theme='...'> がありません")
    if static_res["sectionCount"] == 0:
        violations.append("Sidecar契約不足: data-section-id を持つセクションが 0 件です")
    if static_res["duplicateSectionIds"]:
        violations.append(f"重複する data-section-id: {static_res['duplicateSectionIds']}")
    if not static_res["manifestValid"]:
        violations.append("Sidecar契約不足: #doc-manifest の JSON がないか必須キーが欠けています")
    if static_res["missingTokens"]:
        violations.append(f"必須セマンティックトークン不足: {static_res['missingTokens']}")
    if not static_res.get("hasViewportMeta", True):
        violations.append(
            "レスポンシブ契約不足: <meta name='viewport' content='width=device-width, initial-scale=1.0'> がありません"
        )
    if not static_res["hasPrintMedia"]:
        violations.append("@media print が定義されていません")
    if not static_res.get("hasPageRule", True):
        expected = static_res.get("expectedPageOrientation", "portrait")
        violations.append(
            f"@page ルールが定義されていません（size: A4 {expected} を指定してください）"
        )
    elif not static_res.get("pageOrientationValid", True):
        expected = static_res.get("expectedPageOrientation", "portrait")
        violations.append(
            f"@page の用紙サイズ/向きが用途({static_res.get('docType')})と一致しません: "
            f"actual={static_res.get('pageSize')!r}, expected='A4 {expected}'"
        )
    if static_res["unscopedMobileMediaQueries"]:
        violations.append(
            f"A4印刷で誤発火する screen 未指定の max-width メディアクエリ: {static_res['unscopedMobileMediaQueries']}"
        )
    if static_res["hardcodedCssHex"]:
        violations.append(f"コンポーネントCSS内に生のhex色が残っています: {static_res['hardcodedCssHex']}")
    if static_res["hardcodedSvgHex"]:
        violations.append(f"インラインSVG内に生のhex色が残っています: {static_res['hardcodedSvgHex']}")

    for run in browser_runs:
        tag = run.get("viewportLabel", "browser")
        if run.get("horizontalOverflow"):
            violations.append(
                f"[{tag}] 横方向オーバーフロー: scrollWidth={run.get('scrollWidth')} > viewportWidth={run.get('viewportWidth')}"
            )
        if run.get("overflowElementCount", 0) > 0:
            violations.append(
                f"[{tag}] 要素のはみ出し/印刷時見切れ: {run.get('overflowElementCount')}件 ({run.get('overflowElements', [])[:3]})"
            )
        if run.get("textOverlapCount", 0) > 0:
            violations.append(
                f"[{tag}] テキスト/要素の重なり: {run.get('textOverlapCount')}件 ({run.get('textOverlaps', [])[:3]})"
            )
        if run.get("externalUrls"):
            violations.append(f"[{tag}] 実DOMで外部リソースを検出: {run.get('externalUrls')}")
        if run.get("missingTokens"):
            violations.append(f"[{tag}] 計算済みトークン不足: {run.get('missingTokens')}")
        if run.get("tinyTextCount", 0) > 0:
            violations.append(f"[{tag}] 12px未満の極小テキスト: {run.get('tinyTextCount')}件 ({run.get('tinyText', [])[:3]})")
        if run.get("svgIssueCount", 0) > 0:
            violations.append(f"[{tag}] SVGレイアウト違反: {run.get('svgIssueCount')}件 ({run.get('svgIssues', [])[:4]})")
        if run.get("deckOverflowSlides"):
            violations.append(f"[{tag}] スライド枠オーバーフロー: {run.get('deckOverflowSlides')}")
        if run.get("hiddenSlidesInPrint"):
            violations.append(f"[{tag}] 印刷時に非表示になっているスライド: {run.get('hiddenSlidesInPrint')}")
        if run.get("printVisibleControls"):
            violations.append(f"[{tag}] 印刷時に非表示にすべき画面UIが残っています: {run.get('printVisibleControls')}")
        if run.get("nodeOversetCount", 0) > 0:
            violations.append(f"[{tag}] テキストノードの枠溢れ（Overset）: {run.get('nodeOversetCount')}件 ({run.get('nodeOverset', [])[:3]})")
        if run.get("printHiddenSteps"):
            violations.append(f"[{tag}] 印刷時に表示されない Fragments ステップ: {run.get('printHiddenSteps')}")
        if run.get("connectorLabelIssues"):
            violations.append(f"[{tag}] コネクタラベルが図形に重なっています: {run.get('connectorLabelIssues')[:3]}")
        if deck is not None and deck.get("visibleSlideCount") is not None and run.get("docType") == "html-deck" \
                and run.get("slideCount") != deck["visibleSlideCount"]:
            violations.append(f"[{tag}] 描画スライド数 {run.get('slideCount')} が hidden: false のスライド数 {deck['visibleSlideCount']} と一致しません")
        contrast = run.get("bodyContrast")
        if contrast is not None and contrast < 4.5:
            violations.append(f"[{tag}] 本文コントラスト比が WCAG AA 4.5:1 未満: {contrast}:1")

    if pdf_res:
        if not pdf_res.get("validPdfHeader") or pdf_res.get("pageCount", 0) < 1:
            violations.append(f"[pdf] 有効な PDF を生成できませんでした: {pdf_res}")
        else:
            if not pdf_res.get("a4SizeValid"):
                violations.append(f"[pdf] PDF 用紙サイズが A4 ではありません: mediaBoxes={pdf_res.get('mediaBoxes')}")
            elif not pdf_res.get("orientationValid"):
                violations.append(
                    f"[pdf] PDF 用紙向きが想定({pdf_res.get('expectedOrientation')})と一致しません: "
                    f"mediaBoxes={pdf_res.get('mediaBoxes')}"
                )
            if pdf_res.get("slidePageCountMatch") is False:
                violations.append(
                    f"[pdf] html-deck のスライド数({pdf_res.get('expectedSlideCount')})と "
                    f"PDF ページ数({pdf_res.get('pageCount')})が一致しません（空ページまたは溢れの可能性）"
                )

    return violations


def run_qa(
    html_path: Path,
    driver: str = "auto",
    screenshot_dir: Path | None = None,
    pdf_dir: Path | None = None,
) -> tuple[int, dict]:
    if not html_path.is_file():
        return 1, {"verdict": "FAIL", "error": f"ファイルが見つかりません: {html_path}"}

    static_res = run_static_checks(html_path)
    browser_runs: list[dict] = []
    pdf_res: dict | None = None
    used_driver = "static"
    driver_notes: list[str] = []

    if driver == "orca":
        try:
            browser_runs = run_orca_driver(html_path, screenshot_dir)
            used_driver = "orca"
        except Exception as e:
            return 1, {"verdict": "FAIL", "driver": "orca", "error": str(e), "static": static_res}
    elif driver == "playwright":
        try:
            browser_runs, pdf_res = run_playwright_driver(html_path, screenshot_dir, pdf_dir=pdf_dir, static_res=static_res)
            used_driver = "playwright"
        except Exception as e:
            return 1, {"verdict": "FAIL", "driver": "playwright", "error": str(e), "static": static_res}
    elif driver == "auto":
        try:
            browser_runs, pdf_res = run_playwright_driver(html_path, screenshot_dir, pdf_dir=pdf_dir, static_res=static_res)
            used_driver = "playwright"
        except Exception as e:
            driver_notes.append(f"playwright: {e}")
            try:
                browser_runs = run_orca_driver(html_path, screenshot_dir)
                used_driver = "orca"
                driver_notes.append("orca ドライバは現在ビューポートのみ実測します（スマホ幅・A4 PDF 実測は playwright で実行）")
            except Exception as e2:
                driver_notes.append(f"orca: {e2}")
    elif driver == "static":
        driver_notes.append("static ドライバが明示指定されました")

    violations = evaluate_violations(static_res, browser_runs, pdf_res=pdf_res)

    if violations:
        verdict = "FAIL"
        exit_code = 1
    elif used_driver == "static":
        verdict = "UNVERIFIED_STATIC_ONLY"
        exit_code = 2
    elif used_driver == "orca":
        verdict = "PARTIAL_BROWSER_ONLY"
        exit_code = 2
    else:
        verdict = "PASS"
        exit_code = 0

    report = {
        "verdict": verdict,
        "driver": used_driver,
        "html": str(html_path.resolve()),
        "violations": violations,
        "static": static_res,
        "browser": browser_runs,
        "pdf": pdf_res,
        "driverNotes": driver_notes,
    }
    if verdict == "UNVERIFIED_STATIC_ONLY":
        report["warning"] = (
            "静的検査のみ通過しました。実ブラウザでの描画計測（デスクトップ/スマホ幅のはみ出し・SVG重なり・A4印刷/PDF検証・実測コントラスト比）は未実施です。"
        )
    elif verdict == "PARTIAL_BROWSER_ONLY":
        report["warning"] = (
            "Orca ドライバで現在ビューポートのみ実測しました。スマホ幅（375px/390px）・タブレット幅・A4 印刷エミュレーション・実 A4 PDF 検証は未実施です。完全検証には --driver playwright を実行してください。"
        )
    return exit_code, report


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="shitate 単一HTMLの Fail-Closed 視覚・構造QAを実行する")
    parser.add_argument("html", help="検証対象のHTMLファイルパス")
    parser.add_argument(
        "--driver",
        choices=("auto", "playwright", "orca", "static"),
        default="auto",
        help="ブラウザ実行ドライバ（既定: auto → playwright → orca → static）",
    )
    parser.add_argument("--screenshot", help="スクリーンショットを保存するディレクトリ（任意）")
    parser.add_argument("--pdf", help="A4 PDF 出力結果を保存するディレクトリ（playwright 実行時・任意）")
    parser.add_argument("--json", action="store_true", help="詳細JSONを出力する")
    args = parser.parse_args(argv)

    shot_dir = Path(args.screenshot).expanduser() if args.screenshot else None
    pdf_dir = Path(args.pdf).expanduser() if args.pdf else None
    code, report = run_qa(
        Path(args.html).expanduser(),
        driver=args.driver,
        screenshot_dir=shot_dir,
        pdf_dir=pdf_dir,
    )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"verdict: {report['verdict']}")
        print(f"driver: {report.get('driver', '-')}")
        if report.get("error"):
            print(f"error: {report['error']}")
        if report.get("warning"):
            print(f"warning: {report['warning']}")
        for run in report.get("browser", []):
            print(
                f"measure[{run.get('viewportLabel')}]: "
                f"width={run.get('scrollWidth')}/{run.get('viewportWidth')} "
                f"contrast={run.get('bodyContrast')}:1 "
                f"tinyText={run.get('tinyTextCount')} "
                f"svgIssues={run.get('svgIssueCount')} "
                f"overflowEl={run.get('overflowElementCount', 0)} "
                f"overlaps={run.get('textOverlapCount', 0)}"
            )
        pdf_info = report.get("pdf")
        if pdf_info:
            print(
                f"pdf: pages={pdf_info.get('pageCount')} "
                f"orientation={pdf_info.get('expectedOrientation')} "
                f"a4={pdf_info.get('a4SizeValid') and pdf_info.get('orientationValid')} "
                f"bytes={pdf_info.get('byteSize')}"
            )
        if report.get("violations"):
            print(f"violations ({len(report['violations'])}):")
            for v in report["violations"]:
                print(f"  - {v}")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
