#!/usr/bin/env python3
from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import tempfile

import reflexion

TOKEN_NAME_RE = re.compile(r"--[a-zA-Z0-9-]+")
THEME_NAME_RE = re.compile(r"[a-zA-Z0-9_-]+")
HEX_COLOR_RE = re.compile(r"#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})")
EXTERNAL_URL_RE = re.compile(r"(?:https?:)?//", re.I)
FENCED_CSS_RE = re.compile(r"```css\s*\n(.*?)```", re.I | re.S)
STYLE_BLOCK_RE = re.compile(r"<style\b[^>]*>(.*?)</style>", re.I | re.S)
HTML_RAW_SKIP_RE = re.compile(
    r"<!--.*?-->|<script\b[^>]*>.*?</script>|<style\b[^>]*>.*?</style>",
    re.I | re.S,
)
EPHEMERAL_WB_BLOCK_RE = re.compile(
    r"<style\b[^>]*\bid\s*=\s*[\"']__wb_ephemeral[\"'][^>]*>.*?</style>"
    r"|<script\b[^>]*\bid\s*=\s*[\"']__wb_[^\"']*[\"'][^>]*>.*?</script>",
    re.I | re.S,
)
TAG_TOKEN_RE = re.compile(
    r"(<!--.*?-->)"
    r"|(<script\b[^>]*>.*?</script>)"
    r"|(<style\b[^>]*>.*?</style>)"
    r"|(<[a-zA-Z][a-zA-Z0-9:-]*(?:\s+[^\"'<>=/\s]+(?:\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s\"'=<>`]+))?)*\s*/?>)",
    re.I | re.S,
)
WB_ATTR_RE = re.compile(
    r"\s+(?:contenteditable|spellcheck|data-wb-[a-zA-Z0-9_-]*)"
    r"(?:\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s\"'=<>`]+))?",
    re.I,
)
DATA_THEME_ATTR_RE = re.compile(
    r"(\bdata-theme\s*=\s*)(?:\"[^\"]*\"|'[^']*'|[^\s\"'=<>`]+)",
    re.I,
)
VOID_ELEMENTS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})


@dataclass(frozen=True)
class ThemePreset:
    name: str
    source: str
    path: str
    tokens: dict[str, str]


@dataclass(frozen=True)
class SectionInfo:
    id: str
    title: str


@dataclass(frozen=True)
class DocumentSnapshot:
    file_path: str
    file_name: str
    doc_type: str | None
    theme: str | None
    manifest: dict
    sections: tuple[SectionInfo, ...]
    tokens: dict[str, str]
    presets: tuple[ThemePreset, ...]


@dataclass(frozen=True)
class WriteBackPatch:
    tokens: dict[str, str]
    sections: dict[str, str]
    theme: str | None = None


@dataclass(frozen=True)
class WriteBackResult:
    path: str
    bytes_written: int
    updated_tokens: tuple[str, ...]
    updated_sections: tuple[str, ...]
    theme: str | None


def _linearize_channel(byte_val: int) -> float:
    s = byte_val / 255.0
    if s <= 0.04045:
        return s / 12.92
    return ((s + 0.055) / 1.055) ** 2.4


def _relative_luminance(hex_color: str) -> float | None:
    match = HEX_COLOR_RE.fullmatch(hex_color.strip())
    if not match:
        return None
    raw = match.group(1)
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    r = _linearize_channel(int(raw[0:2], 16))
    g = _linearize_channel(int(raw[2:4], 16))
    b = _linearize_channel(int(raw[4:6], 16))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(hex1: str, hex2: str) -> float | None:
    lum1 = _relative_luminance(hex1)
    lum2 = _relative_luminance(hex2)
    if lum1 is None or lum2 is None:
        return None
    lighter = max(lum1, lum2)
    darker = min(lum1, lum2)
    return round((lighter + 0.05) / (darker + 0.05), 2)


def _skip_css_trivia(css: str, i: int) -> int:
    n = len(css)
    while i < n:
        if css[i].isspace():
            i += 1
        elif css.startswith("/*", i):
            end = css.find("*/", i + 2)
            return n if end == -1 else end + 2
        else:
            break
    return i


def _skip_css_string(css: str, i: int) -> int:
    quote = css[i]
    i += 1
    n = len(css)
    while i < n:
        if css[i] == "\\":
            i += 2
            continue
        if css[i] == quote:
            return i + 1
        i += 1
    return n


def _find_primary_root_span_in_css(css: str) -> tuple[int, int] | None:
    n = len(css)
    i = 0
    depth = 0
    while i < n:
        ch = css[i]
        if css.startswith("/*", i):
            end = css.find("*/", i + 2)
            if end == -1:
                return None
            i = end + 2
            continue
        if ch in ("\"", "'"):
            i = _skip_css_string(css, i)
            continue
        if ch == "{":
            depth += 1
            i += 1
            continue
        if ch == "}":
            if depth > 0:
                depth -= 1
            i += 1
            continue
        if depth == 0 and css.startswith(":root", i):
            prev_ch = css[i - 1] if i > 0 else ""
            if prev_ch and (prev_ch.isalnum() or prev_ch in ("_", "-", ":")):
                i += 1
                continue
            after = i + 5
            if after < n and (css[after].isalnum() or css[after] in ("_", "-")):
                i += 5
                continue
            brace = _skip_css_trivia(css, after)
            if brace < n and css[brace] == "{":
                j = brace + 1
                inner_depth = 1
                while j < n and inner_depth > 0:
                    if css.startswith("/*", j):
                        end = css.find("*/", j + 2)
                        if end == -1:
                            return None
                        j = end + 2
                        continue
                    if css[j] in ("\"", "'"):
                        j = _skip_css_string(css, j)
                        continue
                    if css[j] == "{":
                        inner_depth += 1
                    elif css[j] == "}":
                        inner_depth -= 1
                    j += 1
                if inner_depth == 0:
                    return (i, j)
                return None
        i += 1
    return None


def find_primary_root_span(html_text: str) -> tuple[int, int] | None:
    cursor = 0
    n = len(html_text)
    while cursor < n:
        comment_start = html_text.find("<!--", cursor)
        style_match = STYLE_BLOCK_RE.search(html_text, cursor)
        if style_match is None:
            return None
        if comment_start != -1 and comment_start < style_match.start():
            comment_end = html_text.find("-->", comment_start + 4)
            if comment_end == -1:
                return None
            cursor = comment_end + 3
            continue
        css_start = style_match.start(1)
        span = _find_primary_root_span_in_css(style_match.group(1))
        if span is not None:
            return (css_start + span[0], css_start + span[1])
        cursor = style_match.end()
    return None


def _scan_css_declarations(body: str) -> list[tuple[str, int, int, str]]:
    decls: list[tuple[str, int, int, str]] = []
    n = len(body)
    i = 0
    while i < n:
        i = _skip_css_trivia(body, i)
        if i >= n:
            break
        if body[i] == ";":
            i += 1
            continue
        name_start = i
        while i < n and body[i] not in (":", ";", "{", "}") and not body.startswith("/*", i):
            i += 1
        raw_name = body[name_start:i].strip()
        i = _skip_css_trivia(body, i)
        if i >= n or body[i] != ":":
            while i < n and body[i] != ";":
                if body.startswith("/*", i):
                    end = body.find("*/", i + 2)
                    i = n if end == -1 else end + 2
                elif body[i] in ("\"", "'"):
                    i = _skip_css_string(body, i)
                else:
                    i += 1
            continue
        val_start = _skip_css_trivia(body, i + 1)
        j = val_start
        val_end = val_start
        while j < n and body[j] != ";":
            if body.startswith("/*", j):
                end = body.find("*/", j + 2)
                j = n if end == -1 else end + 2
                continue
            if body[j] in ("\"", "'"):
                j = _skip_css_string(body, j)
                val_end = j
                continue
            if not body[j].isspace():
                val_end = j + 1
            j += 1
        if TOKEN_NAME_RE.fullmatch(raw_name):
            decls.append((raw_name, val_start, val_end, body[val_start:val_end].strip()))
        i = j + 1 if j < n else n
    return decls


def _parse_root_tokens_from_span(css_text: str, span: tuple[int, int] | None) -> dict[str, str]:
    if span is None:
        return {}
    block = css_text[span[0] : span[1]]
    open_idx = block.find("{")
    if open_idx == -1:
        return {}
    body = block[open_idx + 1 : -1]
    return {name: value for name, _, _, value in _scan_css_declarations(body)}


def parse_root_tokens(html_text: str) -> dict[str, str]:
    return _parse_root_tokens_from_span(html_text, find_primary_root_span(html_text))


def parse_theme_markdown_tokens(md_text: str) -> dict[str, str]:
    css_blocks = [m.group(1) for m in FENCED_CSS_RE.finditer(md_text)]
    if not css_blocks:
        css_blocks = [md_text]
    for css in css_blocks:
        span = _find_primary_root_span_in_css(css)
        if span is not None:
            return _parse_root_tokens_from_span(css, span)
    return {}


def load_theme_presets(data_dir: Path | None = None) -> tuple[ThemePreset, ...]:
    resolved_dir = data_dir if data_dir is not None else reflexion.resolve_data_dir()
    presets: list[ThemePreset] = []
    for entry in reflexion.list_themes(resolved_dir):
        theme_path = Path(entry["path"])
        tokens = parse_theme_markdown_tokens(theme_path.read_text(encoding="utf-8"))
        presets.append(
            ThemePreset(
                name=entry["name"],
                source=entry["source"],
                path=entry["path"],
                tokens=tokens,
            )
        )
    return tuple(presets)


def _build_line_starts(text: str) -> list[int]:
    starts = [0]
    offset = 0
    for line in text.splitlines(keepends=True):
        offset += len(line)
        starts.append(offset)
    return starts


def _abs_pos(line_starts: list[int], lineno: int, col: int) -> int:
    return line_starts[lineno - 1] + col


class _DocumentStructureParser(HTMLParser):
    def __init__(self, html_text: str) -> None:
        super().__init__(convert_charrefs=True)
        self._line_starts = _build_line_starts(html_text)
        self._stack: list[dict] = []
        self.section_spans: dict[str, tuple[int, int]] = {}
        self.section_order: list[str] = []
        self.section_titles: dict[str, str] = {}
        self.article_tag_span: tuple[int, int] | None = None
        self.article_attrs: dict[str, str] = {}

    def _current_offset(self) -> int:
        lineno, col = self.getpos()
        return _abs_pos(self._line_starts, lineno, col)

    def _push_frame(self, tag: str, attrs_map: dict[str, str], inner_start: int) -> None:
        section_id = attrs_map.get("data-section-id")
        if section_id and section_id not in self.section_order:
            self.section_order.append(section_id)
        frame: dict = {
            "tag": tag,
            "section_id": section_id,
            "inner_start": inner_start,
            "in_heading": False,
            "heading_parts": [],
        }
        if tag in HEADING_TAGS:
            for open_frame in reversed(self._stack):
                if open_frame["section_id"]:
                    if open_frame["section_id"] not in self.section_titles:
                        frame["in_heading"] = True
                        frame["heading_owner"] = open_frame["section_id"]
                    break
        self._stack.append(frame)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        tag_start = self._current_offset()
        raw_tag = self.get_starttag_text() or ""
        inner_start = tag_start + len(raw_tag)
        attrs_map = {k.lower(): ("" if v is None else v) for k, v in attrs}

        if tag_lower == "article" and self.article_tag_span is None:
            self.article_tag_span = (tag_start, inner_start)
            self.article_attrs = attrs_map

        if tag_lower in VOID_ELEMENTS:
            return
        self._push_frame(tag_lower, attrs_map, inner_start)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        if tag_lower == "article" and self.article_tag_span is None:
            tag_start = self._current_offset()
            raw_tag = self.get_starttag_text() or ""
            self.article_tag_span = (tag_start, tag_start + len(raw_tag))
            self.article_attrs = {k.lower(): ("" if v is None else v) for k, v in attrs}

    def handle_data(self, data: str) -> None:
        for frame in reversed(self._stack):
            if frame["in_heading"]:
                frame["heading_parts"].append(data)
                break

    def handle_endtag(self, tag: str) -> None:
        tag_lower = tag.lower()
        end_pos = self._current_offset()
        match_idx = -1
        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx]["tag"] == tag_lower:
                match_idx = idx
                break
        if match_idx == -1:
            return
        while len(self._stack) > match_idx:
            frame = self._stack.pop()
            if frame["in_heading"]:
                title = " ".join("".join(frame["heading_parts"]).split())
                owner = frame["heading_owner"]
                if title and owner not in self.section_titles:
                    self.section_titles[owner] = title
            sid = frame["section_id"]
            if sid and sid not in self.section_spans:
                self.section_spans[sid] = (frame["inner_start"], end_pos)


def _find_manifest_span(html_text: str) -> tuple[int, int] | None:
    pattern = re.compile(r"<script\b([^>]*)>(.*?)</script>", re.I | re.S)
    cursor = 0
    while cursor < len(html_text):
        skip_match = HTML_RAW_SKIP_RE.search(html_text, cursor)
        script_match = pattern.search(html_text, cursor)
        if script_match is None:
            return None
        if skip_match and skip_match.start() < script_match.start():
            if not skip_match.group(0).lower().startswith("<script"):
                cursor = skip_match.end()
                continue
        attrs_raw = script_match.group(1)
        id_m = re.search(r"\bid\s*=\s*([\"'])(.*?)\1", attrs_raw, re.I)
        type_m = re.search(r"\btype\s*=\s*([\"'])(.*?)\1", attrs_raw, re.I)
        if (
            id_m
            and id_m.group(2) == "doc-manifest"
            and type_m
            and type_m.group(2).strip().lower() == "application/json"
        ):
            return (script_match.start(2), script_match.end(2))
        cursor = script_match.end()
    return None


def _parse_document_structure(html_text: str) -> _DocumentStructureParser:
    parser = _DocumentStructureParser(html_text)
    parser.feed(html_text)
    parser.close()
    return parser


def parse_manifest(html_text: str) -> dict:
    span = _find_manifest_span(html_text)
    if span is None:
        return {}
    try:
        parsed = json.loads(html_text[span[0] : span[1]])
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def list_sections(html_text: str, manifest: dict | None = None) -> tuple[SectionInfo, ...]:
    resolved_manifest = parse_manifest(html_text) if manifest is None else manifest
    raw_sections = resolved_manifest.get("sections")
    if isinstance(raw_sections, list):
        from_manifest: list[SectionInfo] = []
        for item in raw_sections:
            if not isinstance(item, dict):
                continue
            sid = item.get("id")
            if isinstance(sid, str) and sid:
                title = item.get("title")
                from_manifest.append(SectionInfo(id=sid, title=title if isinstance(title, str) and title else sid))
        if from_manifest:
            return tuple(from_manifest)

    parsed = _parse_document_structure(html_text)
    return tuple(
        SectionInfo(id=sid, title=parsed.section_titles.get(sid, sid))
        for sid in parsed.section_order
    )


def sanitize_section_html(fragment: str) -> str:
    cleaned = EPHEMERAL_WB_BLOCK_RE.sub("", fragment)

    def _clean_tag(match: re.Match[str]) -> str:
        open_tag = match.group(4)
        if open_tag is None:
            return match.group(0)
        return WB_ATTR_RE.sub("", open_tag)

    return TAG_TOKEN_RE.sub(_clean_tag, cleaned)


def validate_patch(html_text: str, patch: WriteBackPatch) -> None:
    for name, value in patch.tokens.items():
        if not isinstance(name, str) or not TOKEN_NAME_RE.fullmatch(name):
            raise ValueError(f"invalid CSS token name: {name!r}")
        if not isinstance(value, str):
            raise ValueError(f"invalid CSS token value type for {name}: {type(value).__name__}")
        stripped = value.strip()
        if not stripped:
            raise ValueError(f"empty CSS token value for {name}")
        if any(ch in value for ch in ("{", "}", ";", "\n", "\r")):
            raise ValueError(f"disallowed character in CSS token value for {name}")
        if EXTERNAL_URL_RE.search(value):
            raise ValueError(f"external URL disallowed in CSS token value for {name}")

    if patch.theme is not None:
        if not isinstance(patch.theme, str) or not THEME_NAME_RE.fullmatch(patch.theme):
            raise ValueError(f"invalid theme name: {patch.theme!r}")

    if patch.sections:
        parsed = _parse_document_structure(html_text)
        for sid, fragment in patch.sections.items():
            if sid not in parsed.section_spans:
                raise ValueError(f"unknown section_id: {sid!r}")
            if not isinstance(fragment, str):
                raise ValueError(f"invalid section HTML type for {sid}: {type(fragment).__name__}")


def _update_root_tokens(html_text: str, changed_tokens: dict[str, str]) -> str:
    span = find_primary_root_span(html_text)
    if span is None:
        raise ValueError("primary :root block not found")

    block = html_text[span[0] : span[1]]
    open_idx = block.find("{")
    body = block[open_idx + 1 : -1]
    decls = _scan_css_declarations(body)

    edits: list[tuple[int, int, str]] = []
    present: set[str] = set()
    for name, val_start, val_end, _ in decls:
        if name in changed_tokens:
            present.add(name)
            edits.append((val_start, val_end, changed_tokens[name]))

    updated_body = body
    for start, end, replacement in sorted(edits, key=lambda item: item[0], reverse=True):
        updated_body = updated_body[:start] + replacement + updated_body[end:]

    missing = [(k, v) for k, v in changed_tokens.items() if k not in present]
    if missing:
        indent_match = re.search(r"\n([ \t]+)--", updated_body)
        indent = indent_match.group(1) if indent_match else "  "
        trailing_ws = updated_body[len(updated_body.rstrip()) :]
        core = updated_body.rstrip()
        if core and not core.endswith(";"):
            core += ";"
        appended = "".join(f"\n{indent}{name}: {value};" for name, value in missing)
        updated_body = core + appended + (trailing_ws if trailing_ws else "\n")

    updated_block = block[: open_idx + 1] + updated_body + "}"
    return html_text[: span[0]] + updated_block + html_text[span[1] :]


def _update_theme(html_text: str, theme: str) -> str:
    updated = html_text
    parsed = _parse_document_structure(updated)
    if parsed.article_tag_span is not None:
        tag_start, tag_end = parsed.article_tag_span
        article_tag = updated[tag_start:tag_end]
        if DATA_THEME_ATTR_RE.search(article_tag):
            new_tag = DATA_THEME_ATTR_RE.sub(lambda m: f'{m.group(1)}"{theme}"', article_tag, count=1)
        else:
            close_pos = article_tag.rfind("/>")
            if close_pos == -1:
                close_pos = article_tag.rfind(">")
            new_tag = article_tag[:close_pos] + f' data-theme="{theme}"' + article_tag[close_pos:]
        updated = updated[:tag_start] + new_tag + updated[tag_end:]

    manifest_span = _find_manifest_span(updated)
    if manifest_span is not None:
        raw_manifest = updated[manifest_span[0] : manifest_span[1]]
        try:
            manifest_obj = json.loads(raw_manifest)
        except json.JSONDecodeError:
            manifest_obj = None
        if isinstance(manifest_obj, dict):
            manifest_obj["theme"] = theme
            serialized = json.dumps(manifest_obj, ensure_ascii=False, indent=2)
            leading_ws = "\n" if raw_manifest.startswith("\n") else ""
            trailing_indent = raw_manifest[raw_manifest.rfind("\n") + 1 :] if "\n" in raw_manifest else ""
            trailing_ws = f"\n{trailing_indent}" if "\n" in raw_manifest else ""
            updated = (
                updated[: manifest_span[0]]
                + f"{leading_ws}{serialized}{trailing_ws}"
                + updated[manifest_span[1] :]
            )
    return updated


def apply_patch(html_text: str, patch: WriteBackPatch) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    validate_patch(html_text, patch)

    current_tokens = parse_root_tokens(html_text)
    changed_tokens = {
        name: value.strip()
        for name, value in patch.tokens.items()
        if current_tokens.get(name) != value.strip()
    }
    updated_tokens = tuple(changed_tokens.keys())

    updated_html = html_text
    if changed_tokens:
        updated_html = _update_root_tokens(updated_html, changed_tokens)

    if patch.theme is not None:
        updated_html = _update_theme(updated_html, patch.theme)

    updated_sections: list[str] = []
    if patch.sections:
        parsed = _parse_document_structure(updated_html)
        replacements: list[tuple[int, int, str, str]] = []
        for sid, fragment in patch.sections.items():
            start, end = parsed.section_spans[sid]
            sanitized = sanitize_section_html(fragment)
            if sanitized != updated_html[start:end]:
                replacements.append((start, end, sid, sanitized))

        selected: list[tuple[int, int, str, str]] = []
        for item in sorted(replacements, key=lambda r: (r[0], -r[1])):
            if selected and item[0] >= selected[-1][0] and item[1] <= selected[-1][1]:
                continue
            selected.append(item)

        for start, end, sid, sanitized in sorted(selected, key=lambda r: r[0], reverse=True):
            updated_html = updated_html[:start] + sanitized + updated_html[end:]
            updated_sections.append(sid)
        updated_sections = [sid for sid in patch.sections if sid in set(updated_sections)]

    return updated_html, updated_tokens, tuple(updated_sections)


def load_document_snapshot(html_path: Path, data_dir: Path | None = None) -> DocumentSnapshot:
    html_text = html_path.read_text(encoding="utf-8")
    manifest = parse_manifest(html_text)
    parsed = _parse_document_structure(html_text)
    doc_type = parsed.article_attrs.get("data-doc-type") or (
        manifest.get("docType") if isinstance(manifest.get("docType"), str) else None
    )
    theme = parsed.article_attrs.get("data-theme") or (
        manifest.get("theme") if isinstance(manifest.get("theme"), str) else None
    )
    return DocumentSnapshot(
        file_path=str(html_path.resolve()),
        file_name=html_path.name,
        doc_type=doc_type,
        theme=theme,
        manifest=manifest,
        sections=list_sections(html_text, manifest),
        tokens=parse_root_tokens(html_text),
        presets=load_theme_presets(data_dir),
    )


def write_back(html_path: Path, patch: WriteBackPatch) -> WriteBackResult:
    html_text = html_path.read_text(encoding="utf-8")
    updated_html, updated_tokens, updated_sections = apply_patch(html_text, patch)
    payload = updated_html.encode("utf-8")
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=html_path.parent,
            prefix=f".{html_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(payload)
        tmp_path.replace(html_path)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
    return WriteBackResult(
        path=str(html_path),
        bytes_written=len(payload),
        updated_tokens=updated_tokens,
        updated_sections=updated_sections,
        theme=patch.theme,
    )
