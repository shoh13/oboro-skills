#!/usr/bin/env python3
"""shitate のテーマ二層解決・教訓(lessons.jsonl)管理・剪定を行うスクリプト（標準ライブラリのみ）。

ユーザーデータディレクトリの解決順:
  1. 環境変数 SHITATE_DATA_DIR
  2. oboro の設定ファイル（OBORO_CONFIG または ~/.config/oboro/config.toml）の shitate.data_dir
  3. ~/.config/oboro/shitate

サブコマンド:
  path                                 解決済みデータディレクトリと収録テーマディレクトリを表示
  themes [--json]                      同梱＋ユーザーの二層重ね合わせテーマ一覧を表示
  theme-path <name>                    指定テーマの実ファイルパスを表示（ユーザー側優先）
  lessons [--playbook P] [--theme T] [--limit N] [--json]
                                       条件に合う最新の教訓を表示（既定 5 件）
  add-lesson --playbook P --theme T --trigger ... --before ... --after ... --rule ...
                                       新しい教訓を lessons.jsonl に 1 件追記
  prune --id <lesson-id>               指定 ID の教訓を削除
  stats [--json]                       テーマ・参考資料・教訓件数と肥大化警告を表示
  ingest <html-path> --name <theme> [--write] [--json]
                                       参照 HTML から Layer 2 テーマトークンを抽出・検証
"""

from __future__ import annotations

import argparse
import datetime as dt
from html.parser import HTMLParser
import json
import os
import re
import secrets
import sys
import tempfile
from collections import Counter
from pathlib import Path

try:
    import tomllib
except ImportError:
    tomllib = None

SKILL_DIR = Path(__file__).resolve().parent.parent
BUNDLED_THEMES_DIR = SKILL_DIR / "references" / "themes"
VALID_PLAYBOOKS = ("agent-dashboard", "visual-explainer", "decision-sheet", "html-deck", "all")
BLOAT_THRESHOLD = 30
AA_MIN_CONTRAST = 4.5
LAYER2_TOKENS: tuple[str, ...] = (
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
CONTRAST_PAIRS: tuple[tuple[str, str], ...] = (
    ("--ink-primary", "--surface-page"),
    ("--ink-muted", "--surface-subtle"),
    ("--accent", "--surface-page"),
)
CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
HEX_COLOR_SEARCH_RE = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
CSS_URL_RE = re.compile(r"url\(\s*(?:\"([^\"]*)\"|'([^']*)'|([^)\s]+))\s*\)", re.I)
CSS_IMPORT_RE = re.compile(
    r"@import\s+(?:url\(\s*(?:\"([^\"]*)\"|'([^']*)'|([^)\s]+))\s*\)|\"([^\"]*)\"|'([^']*)')[^;]*;?",
    re.I,
)
RAW_EXT_URL_RE = re.compile(r"(?:https?:)?//[^\s\"'),;]+", re.I)
REPEATED_COMMA_RE = re.compile(r",\s*,+")


def _load_workbench_io():
    existing = sys.modules.get("workbench_io")
    if existing is not None:
        return existing
    scripts_dir = str(Path(__file__).resolve().parent)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import workbench_io

    return workbench_io


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


class _StyleAndResourceParser(HTMLParser):
    def __init__(self, external_url_re: re.Pattern[str]) -> None:
        super().__init__(convert_charrefs=True)
        self._external_url_re = external_url_re
        self._in_style = False
        self._style_chunks: list[str] = []
        self.style_blocks: list[str] = []
        self.external_urls: list[str] = []

    def _check_external_attrs(self, tag_lower: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag_lower in ("link", "script", "img"):
            for key, value in attrs:
                if key.lower() in ("href", "src") and value:
                    candidate = value.strip()
                    if self._external_url_re.search(candidate):
                        self.external_urls.append(candidate)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        if tag_lower == "style":
            self._in_style = True
            self._style_chunks = []
            return
        self._check_external_attrs(tag_lower, attrs)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._check_external_attrs(tag.lower(), attrs)

    def handle_data(self, data: str) -> None:
        if self._in_style:
            self._style_chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "style" and self._in_style:
            self.style_blocks.append("".join(self._style_chunks))
            self._style_chunks = []
            self._in_style = False


def _match_url(match: re.Match[str]) -> str:
    for group in match.groups():
        if group is not None:
            return group.strip()
    return ""


def _extract_css_external_urls(css: str, external_url_re: re.Pattern[str]) -> list[str]:
    stripped = CSS_COMMENT_RE.sub("", css)
    urls: list[str] = []
    for match in CSS_IMPORT_RE.finditer(stripped):
        candidate = _match_url(match)
        if candidate and external_url_re.search(candidate):
            urls.append(candidate)
    for match in CSS_URL_RE.finditer(stripped):
        candidate = _match_url(match)
        if candidate and external_url_re.search(candidate):
            urls.append(candidate)
    return urls


def _sanitize_token_value(value: str, external_url_re: re.Pattern[str]) -> tuple[str, list[str]]:
    excluded: list[str] = []

    def _drop_import(match: re.Match[str]) -> str:
        candidate = _match_url(match)
        if candidate and external_url_re.search(candidate):
            excluded.append(candidate)
        return ""

    def _drop_url(match: re.Match[str]) -> str:
        candidate = _match_url(match)
        if candidate and external_url_re.search(candidate):
            excluded.append(candidate)
            return ""
        return match.group(0)

    def _drop_raw(match: re.Match[str]) -> str:
        excluded.append(match.group(0))
        return ""

    cleaned = CSS_IMPORT_RE.sub(_drop_import, value)
    cleaned = CSS_URL_RE.sub(_drop_url, cleaned)
    cleaned = RAW_EXT_URL_RE.sub(_drop_raw, cleaned)
    cleaned = REPEATED_COMMA_RE.sub(", ", cleaned)
    cleaned = " ".join(cleaned.split()).strip(" ,")
    if any(ch in cleaned for ch in ("{", "}", ";")):
        return "", excluded
    return cleaned, excluded


def _split_css_declarations(body: str) -> dict[str, str]:
    decls: dict[str, str] = {}
    parts: list[str] = []
    start = 0
    quote: str | None = None
    paren_depth = 0
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if quote is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ("\"", "'"):
            quote = ch
        elif ch == "(":
            paren_depth += 1
        elif ch == ")" and paren_depth > 0:
            paren_depth -= 1
        elif ch == ";" and paren_depth == 0:
            parts.append(body[start:i])
            start = i + 1
        i += 1
    parts.append(body[start:])
    for part in parts:
        prop, sep, val = part.partition(":")
        if sep:
            prop_name = prop.strip().lower()
            val_text = val.strip()
            if prop_name and val_text:
                decls[prop_name] = val_text
    return decls


def _extract_top_level_rules(css: str) -> list[tuple[str, dict[str, str]]]:
    stripped = CSS_COMMENT_RE.sub("", css)
    rules: list[tuple[str, dict[str, str]]] = []
    n = len(stripped)
    i = 0
    sel_start = 0
    quote: str | None = None
    while i < n:
        ch = stripped[i]
        if quote is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("\"", "'"):
            quote = ch
            i += 1
            continue
        if ch == ";":
            sel_start = i + 1
            i += 1
            continue
        if ch == "{":
            selector = stripped[sel_start:i].strip()
            depth = 1
            j = i + 1
            inner_quote: str | None = None
            while j < n and depth > 0:
                c = stripped[j]
                if inner_quote is not None:
                    if c == "\\":
                        j += 2
                        continue
                    if c == inner_quote:
                        inner_quote = None
                elif c in ("\"", "'"):
                    inner_quote = c
                elif c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                j += 1
            if selector and not selector.startswith("@") and depth == 0:
                rules.append((selector, _split_css_declarations(stripped[i + 1 : j - 1])))
            sel_start = j
            i = j
            continue
        i += 1
    return rules


def _extract_fallback_tokens(style_blocks: list[str], wb) -> tuple[dict[str, str], list[str], list[str]]:
    props_by_priority: dict[str, tuple[int, str]] = {}
    excluded: list[str] = []
    color_counts: Counter[str] = Counter()
    priority_map = {"html": 1, "body": 2}

    def _record(token: str, priority: int, raw_value: str, prefer_hex: bool = False) -> None:
        cleaned, dropped = _sanitize_token_value(raw_value, wb.EXTERNAL_URL_RE)
        excluded.extend(dropped)
        if not cleaned or cleaned.lower().startswith("var("):
            return
        if prefer_hex:
            hex_match = HEX_COLOR_SEARCH_RE.search(cleaned)
            if hex_match:
                cleaned = hex_match.group(0)
        prev = props_by_priority.get(token)
        if prev is None or priority >= prev[0]:
            props_by_priority[token] = (priority, cleaned)

    for css in style_blocks:
        stripped = CSS_COMMENT_RE.sub("", css)
        for match in HEX_COLOR_SEARCH_RE.finditer(stripped):
            color_counts[match.group(0).upper()] += 1
        for selector, decls in _extract_top_level_rules(stripped):
            parts = [p.strip().lower() for p in selector.split(",")]
            matched = [priority_map[p] for p in parts if p in priority_map]
            if not matched:
                continue
            prio = max(matched)
            if "background-color" in decls:
                _record("--surface-page", prio, decls["background-color"], prefer_hex=True)
            elif "background" in decls:
                _record("--surface-page", prio, decls["background"], prefer_hex=True)
            if "color" in decls:
                _record("--ink-primary", prio, decls["color"], prefer_hex=True)
            if "font-family" in decls:
                _record("--font-body", prio, decls["font-family"])

    fallback = {tok: val for tok, (_, val) in props_by_priority.items()}
    detected_colors = [color for color, _ in color_counts.most_common(12)]
    return fallback, detected_colors, excluded


def ingest_html_theme(html_text: str, name: str, source_path: str, wb) -> dict:
    parser = _StyleAndResourceParser(wb.EXTERNAL_URL_RE)
    parser.feed(html_text)
    parser.close()

    excluded_urls = list(parser.external_urls)
    for css in parser.style_blocks:
        excluded_urls.extend(_extract_css_external_urls(css, wb.EXTERNAL_URL_RE))

    raw_root = wb.parse_root_tokens(html_text)
    tokens: dict[str, str] = {}
    for tok_name, raw_val in raw_root.items():
        cleaned, dropped = _sanitize_token_value(raw_val, wb.EXTERNAL_URL_RE)
        excluded_urls.extend(dropped)
        if tok_name in LAYER2_TOKENS and cleaned:
            tokens[tok_name] = cleaned

    fallback_tokens, detected_colors, fallback_excluded = _extract_fallback_tokens(parser.style_blocks, wb)
    excluded_urls.extend(fallback_excluded)
    for tok_name, fallback_val in fallback_tokens.items():
        if tok_name not in tokens:
            tokens[tok_name] = fallback_val

    ordered_tokens = {tok: tokens[tok] for tok in LAYER2_TOKENS if tok in tokens}
    missing_tokens = [tok for tok in LAYER2_TOKENS if tok not in ordered_tokens]
    excluded_urls = _dedupe(excluded_urls)

    contrast: list[dict] = []
    contrast_warnings: list[str] = []
    for fg_tok, bg_tok in CONTRAST_PAIRS:
        fg = ordered_tokens.get(fg_tok)
        bg = ordered_tokens.get(bg_tok)
        if not fg or not bg:
            continue
        ratio = wb.contrast_ratio(fg, bg)
        if ratio is None:
            continue
        aa_pass = ratio >= AA_MIN_CONTRAST
        contrast.append(
            {
                "fg": fg_tok,
                "bg": bg_tok,
                "fg_value": fg,
                "bg_value": bg,
                "ratio": ratio,
                "aa_pass": aa_pass,
            }
        )
        if not aa_pass:
            contrast_warnings.append(
                f"コントラスト比不足 (WCAG 2.2 AA {AA_MIN_CONTRAST}:1 未満): "
                f"{fg_tok} ({fg}) on {bg_tok} ({bg}) = {ratio}:1"
            )

    warnings = list(contrast_warnings)
    if missing_tokens:
        warnings.append(f"不足トークン ({len(missing_tokens)} 件): {', '.join(missing_tokens)}")
    if excluded_urls:
        warnings.append(f"外部リソースを除外しました ({len(excluded_urls)} 件): {', '.join(excluded_urls)}")

    markdown = render_theme_markdown(
        name=name,
        source_path=source_path,
        tokens=ordered_tokens,
        missing_tokens=missing_tokens,
        contrast=contrast,
        excluded_urls=excluded_urls,
    )
    return {
        "name": name,
        "source_path": source_path,
        "extracted_count": len(ordered_tokens),
        "total_tokens": len(LAYER2_TOKENS),
        "tokens": ordered_tokens,
        "missing_tokens": missing_tokens,
        "detected_colors": detected_colors,
        "contrast": contrast,
        "contrast_warnings": contrast_warnings,
        "excluded_external_urls": excluded_urls,
        "warnings": warnings,
        "markdown": markdown,
    }


def render_theme_markdown(
    name: str,
    source_path: str,
    tokens: dict[str, str],
    missing_tokens: list[str],
    contrast: list[dict],
    excluded_urls: list[str],
) -> str:
    lines = [
        f"# Theme: `{name}`",
        "",
        f"`{source_path}` から抽出した Layer 2 テーマ定義です。",
        "",
        "## 適用が向く場面",
        "",
        "- （取り込み後に用途を追記）",
        "",
        "## Layer 2 セマンティックトークン定義",
        "",
        f"`:root` に抽出済みの Layer 2 トークン（{len(tokens)}/{len(LAYER2_TOKENS)} 件）を定義します。",
        "",
        "```css",
        ":root {",
    ]
    for tok, value in tokens.items():
        lines.append(f"  {tok}: {value};")
    lines.extend(["}", "```"])

    if contrast:
        lines.extend(["", "## コントラスト確認（WCAG 2.2 AA: 4.5:1 以上）", ""])
        for item in contrast:
            status = "PASS" if item["aa_pass"] else "WARN（AA 未達）"
            lines.append(
                f"- `{item['fg']}` (`{item['fg_value']}`) on `{item['bg']}` (`{item['bg_value']}`): "
                f"{item['ratio']}:1 [{status}]"
            )

    if missing_tokens:
        lines.extend(["", "## 不足トークン", ""])
        for tok in missing_tokens:
            lines.append(f"- `{tok}`")

    if excluded_urls:
        lines.extend(["", "## 除外した外部リソース", ""])
        for url in excluded_urls:
            lines.append(f"- `{url}`")

    lines.extend(
        [
            "",
            "## テーマ固有のビジュアル文法",
            "",
            "- （元資料の観察結果をもとに追記）",
            "",
            "## 避ける表現（このテーマで禁止）",
            "",
            "- 外部 Web フォント・外部 CSS への依存（オフライン完結のため除外済み）",
            "",
        ]
    )
    return "\n".join(lines)


def _write_atomic(target: Path, content: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = content.encode("utf-8")
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(payload)
        tmp_path.replace(target)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _read_oboro_shitate_data_dir() -> Path | None:
    cfg = Path(os.environ.get("OBORO_CONFIG") or Path.home() / ".config" / "oboro" / "config.toml").expanduser()
    if not cfg.is_file() or tomllib is None:
        return None
    try:
        data = tomllib.loads(cfg.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    val = (data.get("shitate") or {}).get("data_dir")
    if isinstance(val, str) and val.strip():
        return Path(val).expanduser()
    return None


def resolve_data_dir() -> Path:
    env_dir = os.environ.get("SHITATE_DATA_DIR")
    if env_dir and env_dir.strip():
        return Path(env_dir).expanduser()
    cfg_dir = _read_oboro_shitate_data_dir()
    if cfg_dir is not None:
        return cfg_dir
    return Path.home() / ".config" / "oboro" / "shitate"


def list_themes(data_dir: Path, bundled_dir: Path = BUNDLED_THEMES_DIR) -> list[dict]:
    merged: dict[str, dict] = {}
    if bundled_dir.is_dir():
        for p in sorted(bundled_dir.glob("*.md")):
            merged[p.stem] = {"name": p.stem, "source": "bundled", "path": str(p)}
    user_themes_dir = data_dir / "themes"
    if user_themes_dir.is_dir():
        for p in sorted(user_themes_dir.glob("*.md")):
            src = "override" if p.stem in merged else "user"
            merged[p.stem] = {"name": p.stem, "source": src, "path": str(p)}
    return [merged[k] for k in sorted(merged)]


def load_lessons(data_dir: Path) -> list[dict]:
    path = data_dir / "lessons.jsonl"
    if not path.is_file():
        return []
    records: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                records.append(obj)
        except json.JSONDecodeError:
            continue
    return records


def save_lessons(data_dir: Path, records: list[dict]) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "lessons.jsonl"
    tmp = data_dir / f".lessons.{os.getpid()}.tmp"
    content = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)


def filter_lessons(
    records: list[dict],
    playbook: str | None = None,
    theme: str | None = None,
    limit: int = 5,
) -> list[dict]:
    matched = []
    for rec in records:
        rec_pb = rec.get("playbook", "all")
        rec_th = rec.get("theme", "all")
        if playbook and playbook != "all" and rec_pb not in (playbook, "all"):
            continue
        if theme and theme != "all" and rec_th not in (theme, "all"):
            continue
        matched.append(rec)
    # Newest first, capped at limit
    matched.reverse()
    return matched[: max(0, limit)]


def cmd_path(data_dir: Path) -> int:
    print(f"data_dir: {data_dir}")
    print(f"bundled_themes_dir: {BUNDLED_THEMES_DIR}")
    return 0


def cmd_themes(data_dir: Path, as_json: bool) -> int:
    themes = list_themes(data_dir)
    if as_json:
        print(json.dumps(themes, ensure_ascii=False, indent=2))
    else:
        for t in themes:
            print(f"{t['name']} [{t['source']}] {t['path']}")
    return 0


def cmd_theme_path(data_dir: Path, name: str) -> int:
    for t in list_themes(data_dir):
        if t["name"] == name:
            print(t["path"])
            return 0
    print(f"エラー: テーマが見つかりません: {name}", file=sys.stderr)
    return 1


def cmd_lessons(data_dir: Path, playbook: str | None, theme: str | None, limit: int, as_json: bool) -> int:
    records = filter_lessons(load_lessons(data_dir), playbook=playbook, theme=theme, limit=limit)
    if as_json:
        print(json.dumps(records, ensure_ascii=False, indent=2))
    elif not records:
        print("該当する教訓はありません（0件）。")
    else:
        for r in records:
            print(f"- [{r.get('id', '?')}] ({r.get('playbook', 'all')}/{r.get('theme', 'all')}) {r.get('rule', '')}")
            if r.get("trigger"):
                print(f"  場面: {r['trigger']}")
            if r.get("before") or r.get("after"):
                print(f"  変更: {r.get('before', '')} -> {r.get('after', '')}")
    return 0


def cmd_add_lesson(data_dir: Path, args: argparse.Namespace) -> int:
    now = dt.datetime.now(dt.timezone.utc).astimezone()
    lesson_id = f"les-{now.strftime('%Y%m%d')}-{secrets.token_hex(3)}"
    record = {
        "id": lesson_id,
        "created_at": now.isoformat(timespec="seconds"),
        "playbook": args.playbook,
        "theme": args.theme,
        "trigger": args.trigger.strip(),
        "before": args.before.strip(),
        "after": args.after.strip(),
        "rule": args.rule.strip(),
    }
    records = load_lessons(data_dir)
    records.append(record)
    save_lessons(data_dir, records)
    print(f"追加しました: {lesson_id}")
    if len(records) > BLOAT_THRESHOLD:
        print(
            f"警告: 教訓が {len(records)} 件になりました（上限目安 {BLOAT_THRESHOLD} 件）。重複の統合や剪定を検討してください。",
            file=sys.stderr,
        )
    return 0


def cmd_prune(data_dir: Path, lesson_id: str) -> int:
    records = load_lessons(data_dir)
    kept = [r for r in records if r.get("id") != lesson_id]
    if len(kept) == len(records):
        print(f"エラー: 指定 ID の教訓が見つかりません: {lesson_id}", file=sys.stderr)
        return 1
    save_lessons(data_dir, kept)
    print(f"削除しました: {lesson_id}（残り {len(kept)} 件）")
    return 0


def cmd_stats(data_dir: Path, as_json: bool) -> int:
    themes = list_themes(data_dir)
    refs_dir = data_dir / "references"
    ref_count = len(list(refs_dir.glob("*.md"))) if refs_dir.is_dir() else 0
    records = load_lessons(data_dir)
    by_pb: dict[str, int] = {}
    for r in records:
        pb = r.get("playbook", "all")
        by_pb[pb] = by_pb.get(pb, 0) + 1
    info = {
        "data_dir": str(data_dir),
        "themes": {
            "total": len(themes),
            "bundled": sum(1 for t in themes if t["source"] == "bundled"),
            "user": sum(1 for t in themes if t["source"] == "user"),
            "override": sum(1 for t in themes if t["source"] == "override"),
        },
        "references": ref_count,
        "lessons": {
            "total": len(records),
            "by_playbook": by_pb,
            "bloat_warning": len(records) > BLOAT_THRESHOLD,
        },
    }
    if as_json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
    else:
        print(f"data_dir: {info['data_dir']}")
        print(
            f"themes: total={info['themes']['total']} "
            f"(bundled={info['themes']['bundled']}, user={info['themes']['user']}, override={info['themes']['override']})"
        )
        print(f"references: {ref_count}")
        print(f"lessons: total={len(records)} {by_pb}")
        if info["lessons"]["bloat_warning"]:
            print(f"警告: 教訓が {BLOAT_THRESHOLD} 件を超えています。prune またはテーマ昇格で整理してください。")
    return 0


def cmd_ingest(data_dir: Path, html_path_str: str, name: str, write: bool, as_json: bool) -> int:
    wb = _load_workbench_io()
    if not wb.THEME_NAME_RE.fullmatch(name):
        print(
            f"エラー: テーマ名には英数字・ハイフン・アンダースコアのみ指定できます: {name}",
            file=sys.stderr,
        )
        return 1
    html_path = Path(html_path_str).expanduser()
    if not html_path.is_file():
        print(f"エラー: HTML ファイルが見つかりません: {html_path}", file=sys.stderr)
        return 1
    try:
        html_text = html_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"エラー: HTML ファイルを読み込めません: {exc}", file=sys.stderr)
        return 1

    result = ingest_html_theme(html_text, name=name, source_path=str(html_path), wb=wb)
    output_path: Path | None = None
    if write:
        output_path = data_dir / "themes" / f"{name}.md"
        _write_atomic(output_path, result["markdown"])
    result["written"] = write
    result["output_path"] = str(output_path) if output_path is not None else None

    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    for warning in result["warnings"]:
        print(f"警告: {warning}", file=sys.stderr)
    if write and output_path is not None:
        print(f"保存しました: {output_path}（抽出 {result['extracted_count']}/{result['total_tokens']} 件）")
        if result["warnings"]:
            print(f"警告件数: {len(result['warnings'])} 件")
    else:
        print(result["markdown"], end="")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="shitate のテーマと教訓を管理する")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("path", help="データディレクトリを表示する")

    p_themes = sub.add_parser("themes", help="利用可能なテーマ一覧を表示する")
    p_themes.add_argument("--json", action="store_true")

    p_tp = sub.add_parser("theme-path", help="指定テーマのファイルパスを表示する")
    p_tp.add_argument("name")

    p_les = sub.add_parser("lessons", help="条件に合う最新の教訓を表示する")
    p_les.add_argument("--playbook", choices=VALID_PLAYBOOKS, default=None)
    p_les.add_argument("--theme", default=None)
    p_les.add_argument("--limit", type=int, default=5)
    p_les.add_argument("--json", action="store_true")

    p_add = sub.add_parser("add-lesson", help="教訓を1件追記する")
    p_add.add_argument("--playbook", choices=VALID_PLAYBOOKS, required=True)
    p_add.add_argument("--theme", default="all")
    p_add.add_argument("--trigger", required=True)
    p_add.add_argument("--before", required=True)
    p_add.add_argument("--after", required=True)
    p_add.add_argument("--rule", required=True)

    p_prune = sub.add_parser("prune", help="指定IDの教訓を削除する")
    p_prune.add_argument("--id", required=True, dest="lesson_id")

    p_stats = sub.add_parser("stats", help="テーマと教訓の統計を表示する")
    p_stats.add_argument("--json", action="store_true")

    p_ingest = sub.add_parser("ingest", help="参照 HTML から Layer 2 テーマトークンを抽出する")
    p_ingest.add_argument("html_path", help="参照 HTML ファイルのパス")
    p_ingest.add_argument("--name", required=True, help="テーマ名（英数字・ハイフン・アンダースコア）")
    p_ingest.add_argument("--write", action="store_true", help="<data_dir>/themes/<name>.md に保存する")
    p_ingest.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    data_dir = resolve_data_dir()

    if args.cmd == "path":
        return cmd_path(data_dir)
    if args.cmd == "themes":
        return cmd_themes(data_dir, args.json)
    if args.cmd == "theme-path":
        return cmd_theme_path(data_dir, args.name)
    if args.cmd == "lessons":
        return cmd_lessons(data_dir, args.playbook, args.theme, args.limit, args.json)
    if args.cmd == "add-lesson":
        return cmd_add_lesson(data_dir, args)
    if args.cmd == "prune":
        return cmd_prune(data_dir, args.lesson_id)
    if args.cmd == "stats":
        return cmd_stats(data_dir, args.json)
    if args.cmd == "ingest":
        return cmd_ingest(data_dir, args.html_path, args.name, args.write, args.json)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
