#!/usr/bin/env python3
"""shitate 生成HTMLの Fail-Closed 視覚・構造 QA スクリプト（Ports and Adapters）。

Port: 同じディレクトリの probe_layout.js（純粋JSレイアウト計測プローブ）
Adapters:
  - orca       : Orca 内蔵ブラウザ CLI で実測（必要に応じてスクリーンショット取得）
  - playwright : Playwright Chromium でデスクトップ(1280px)＋狭幅(390px)実測
  - static     : ブラウザ未利用時の静的検査フォールバック（Fail-Closed 警告付き）

終了コード:
  0 : PASS（実ブラウザ計測＋静的検査の両方を違反ゼロで通過）
  1 : FAIL（1件以上の不変条件違反、または入力ファイル不正）
  2 : UNVERIFIED_STATIC_ONLY（静的検査は通過したが実ブラウザ未計測）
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
    for m in re.finditer(r"""url\(\s*['"]?((?:https?:)?//[^)'"]+)['"]?\s*\)|@import\s+['"]?((?:https?:)?//[^;'"]+)""", combined_css, re.I):
        external_urls.append(m.group(1) or m.group(2))

    # Sidecar DOM contract
    article_match = re.search(r"<article\b[^>]*>", text, re.I | re.S)
    article_tag = article_match.group(0) if article_match else ""
    doc_type_m = re.search(r'data-doc-type\s*=\s*["\']([^"\']+)["\']', article_tag)
    theme_m = re.search(r'data-theme\s*=\s*["\']([^"\']+)["\']', article_tag)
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

    # Print media & screen-scoped mobile breakpoints
    has_print_media = bool(re.search(r"@media\s+print\b", combined_css, re.I))
    unscoped_mobile_queries = [
        m.group(0).strip()
        for m in re.finditer(r"@media\s*\(\s*max-width\s*:[^)]+\)", combined_css, re.I)
    ]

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

    return {
        "externalUrls": sorted(set(external_urls)),
        "hasArticleContract": has_article_contract,
        "docType": doc_type_m.group(1) if doc_type_m else None,
        "theme": theme_m.group(1) if theme_m else None,
        "sectionCount": len(section_ids),
        "duplicateSectionIds": duplicate_section_ids,
        "manifestValid": manifest_valid,
        "missingTokens": missing_tokens,
        "hasPrintMedia": has_print_media,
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


def run_playwright_driver(html_path: Path, screenshot_dir: Path | None) -> list[dict]:
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError as e:
        raise RuntimeError(f"playwright がインストールされていません: {e}") from None

    probe_js = PROBE_JS_PATH.read_text(encoding="utf-8")
    url = html_path.resolve().as_uri()
    results: list[dict] = []

    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            for label, vp in (("desktop-1280", {"width": 1280, "height": 900}), ("mobile-390", {"width": 390, "height": 844})):
                page = browser.new_page(viewport=vp)
                page.goto(url, wait_until="load")
                res = page.evaluate(probe_js)
                res["viewportLabel"] = label
                if screenshot_dir is not None:
                    screenshot_dir.mkdir(parents=True, exist_ok=True)
                    shot_out = screenshot_dir / f"{html_path.stem}-{label}.png"
                    page.screenshot(path=str(shot_out), full_page=True)
                    res["screenshot"] = str(shot_out)
                results.append(res)
                page.close()
        finally:
            browser.close()
    return results


def evaluate_violations(static_res: dict, browser_runs: list[dict]) -> list[str]:
    violations: list[str] = []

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
    if not static_res["hasPrintMedia"]:
        violations.append("@media print が定義されていません")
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
        contrast = run.get("bodyContrast")
        if contrast is not None and contrast < 4.5:
            violations.append(f"[{tag}] 本文コントラスト比が WCAG AA 4.5:1 未満: {contrast}:1")

    return violations


def run_qa(html_path: Path, driver: str = "auto", screenshot_dir: Path | None = None) -> tuple[int, dict]:
    if not html_path.is_file():
        return 1, {"verdict": "FAIL", "error": f"ファイルが見つかりません: {html_path}"}

    static_res = run_static_checks(html_path)
    browser_runs: list[dict] = []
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
            browser_runs = run_playwright_driver(html_path, screenshot_dir)
            used_driver = "playwright"
        except Exception as e:
            return 1, {"verdict": "FAIL", "driver": "playwright", "error": str(e), "static": static_res}
    elif driver == "auto":
        for name, fn in (("orca", run_orca_driver), ("playwright", run_playwright_driver)):
            try:
                browser_runs = fn(html_path, screenshot_dir)
                used_driver = name
                break
            except Exception as e:
                driver_notes.append(f"{name}: {e}")
    elif driver == "static":
        driver_notes.append("static ドライバが明示指定されました")

    violations = evaluate_violations(static_res, browser_runs)

    if violations:
        verdict = "FAIL"
        exit_code = 1
    elif used_driver == "static":
        verdict = "UNVERIFIED_STATIC_ONLY"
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
        "driverNotes": driver_notes,
    }
    if verdict == "UNVERIFIED_STATIC_ONLY":
        report["warning"] = (
            "静的検査のみ通過しました。実ブラウザでの描画計測（はみ出し・SVG重なり・実測コントラスト比）は未実施です。"
        )
    return exit_code, report


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="shitate 単一HTMLの Fail-Closed 視覚・構造QAを実行する")
    parser.add_argument("html", help="検証対象のHTMLファイルパス")
    parser.add_argument(
        "--driver",
        choices=("auto", "orca", "playwright", "static"),
        default="auto",
        help="ブラウザ実行ドライバ（既定: auto → orca → playwright → static）",
    )
    parser.add_argument("--screenshot", help="スクリーンショットを保存するディレクトリ（任意）")
    parser.add_argument("--json", action="store_true", help="詳細JSONを出力する")
    args = parser.parse_args(argv)

    shot_dir = Path(args.screenshot).expanduser() if args.screenshot else None
    code, report = run_qa(Path(args.html).expanduser(), driver=args.driver, screenshot_dir=shot_dir)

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
                f"svgIssues={run.get('svgIssueCount')}"
            )
        if report.get("violations"):
            print(f"violations ({len(report['violations'])}):")
            for v in report["violations"]:
                print(f"  - {v}")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
