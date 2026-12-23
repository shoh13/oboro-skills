#!/usr/bin/env python3
"""Deck IR v2.0 の検証・正規化・HTML 埋め込み契約（標準ライブラリのみ）。

Deck IR は html-deck v2.0 の元になるデータで、HTML/CSS/SVG はすべて compile_deck.py が
この IR から作る。ここでは次を 1 か所で定める。

- スキーマ検証（必須フィールド、安定 ID の一意性、token:--* 以外の色指定ゼロ、外部 URL ゼロ）
- 正規化 JSON と irSha256（キー昇順・UTF-8・区切り "," ":"）
- #doc-manifest / #deck-ir の埋め込みと取り出し（</ と U+2028/2029 のエスケープ）
- 組み込みの標準マスターと 9 レイアウト
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any

IR_VERSION = "2.0"
IR_FORMAT = "shitate-deck-ir/2.0"
LOGICAL_W, LOGICAL_H = 1280, 720

ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
SECTION_ID_RE = re.compile(r"^sec-[A-Za-z0-9_-]{1,60}$")
TOKEN_REF_RE = re.compile(r"^token:(--[a-z0-9-]+)$")
TOKEN_NAME_RE = re.compile(r"^--[a-z0-9-]+$")
HEX_RE = re.compile(r"#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\b")
RAW_HEX_VALUE_RE = re.compile(r"(?:^\s*|[:(,]\s*)(#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8}))\s*(?:$|[;),])")
EXTERNAL_URL_RE = re.compile(r"^\s*(?:[a-z][a-z0-9+.-]*:)?//", re.I)

NODE_KINDS = ("text", "shape", "diagram-frame", "group", "table", "chart", "kpi-card", "image")
GEOMETRIES = ("rect", "roundRect", "ellipse", "diamond", "pill")
AUTO_FIT = ("warn", "shrink-text", "grow-box")
LAYOUT_MODES = ("free", "stack-v", "stack-h", "grid")
ALIGN_VALUES = ("left", "center", "right", "start", "end", "stretch")
SIZING = ("fixed", "hug", "fill")
CHART_TYPES = ("bar", "bar-horizontal", "stacked-bar", "line", "area", "scatter", "waterfall")
ROUTINGS = ("orthogonal", "straight", "elbow")
MARKERS = ("none", "arrow", "dot")
SIDES = ("top", "right", "bottom", "left")
FRAGMENT_EFFECTS = ("appear", "emphasize")
BLOCK_TYPES = ("p", "h", "bulletList", "numberList")
# 色を受け取るフィールド。値は token:--* か none だけを許す
COLOR_FIELDS = frozenset({"fill", "stroke", "ink", "background", "emphasisToken"})
# 生の hex を許す場所（:root へ出力するトークン値と、埋め込み画像の本体）
HEX_ALLOWED_PREFIXES = (("meta", "tokenOverrides"), ("assets",))
# 文章として描画され CSS に入らない値。"修正 (#128)" のような番号を色と誤判定しないよう hex 検査から外す
PROSE_KEYS = frozenset({
    "text", "markdown", "label", "title", "description", "footerText", "delta", "value", "unit", "name", "author",
    "category", "ledgerFallback", "rows", "header", "columns", "caption", "alt", "labels", "series",
})

# 配列の要素を識別するキー。Step のパスと 3-Way マージはこの順で ID を探す
ID_KEYS = ("slideId", "masterId", "layoutId", "id", "chromeId", "slotId", "itemId")

SWAPPABLE_TOKENS = (
    "--surface-page", "--surface-elevated", "--surface-subtle", "--surface-code",
    "--ink-primary", "--ink-secondary", "--ink-muted", "--ink-inverse",
    "--accent", "--accent-soft", "--status-positive", "--status-positive-soft",
    "--status-caution", "--status-caution-soft", "--border-subtle", "--border-strong",
    "--border-ink", "--radius", "--font-display", "--font-body", "--font-mono",
)
IMMUTABLE_BASE_TOKENS = ("--container-max", "--rail-width", "--measure-prose", "--leading-body", "--space-section")

# 役割名 → マスターの typography キー
ROLE_TYPOGRAPHY = {
    "kicker": "kicker", "title": "slideTitle", "coverTitle": "coverTitle", "lead": "lead",
    "body": "body", "statement": "statement", "meta": "caption", "note": "caption",
    "caption": "caption", "takeaway": "body", "primary": "body", "secondary": "body",
    "evidence": "body", "label": "labelStrong", "labelStrong": "labelStrong",
}


class DeckIrError(ValueError):
    """IR がスキーマに違反しているときに送出する。errors に全違反を持つ。"""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors[:8]) + (f" (+{len(errors) - 8})" if len(errors) > 8 else ""))


# ---------------------------------------------------------------- 正規化・ハッシュ・埋め込み

def canonical_json(ir: Any) -> str:
    return json.dumps(ir, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def ir_sha256(ir: Any) -> str:
    return hashlib.sha256(canonical_json(ir).encode("utf-8")).hexdigest()


def escape_script_json(text: str) -> str:
    """<script type=application/json> の中で HTML 構文を壊さないようにする。"""
    # "<" をすべて逃がす。"<!--" や "<script" が script 要素の終端判定を変えるため（JSON の値は変わらない）
    return text.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def script_json(element_id: str, payload: Any) -> str:
    body = escape_script_json(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=1))
    return f'<script type="application/json" id="{element_id}">\n{body}\n</script>'


def _script_block(html_text: str, element_id: str) -> str | None:
    m = re.search(
        r'<script\b[^>]*\bid\s*=\s*["\']' + re.escape(element_id) + r'["\'][^>]*>(.*?)</script>',
        html_text,
        re.I | re.S,
    )
    return m.group(1) if m else None


def extract_manifest(html_text: str) -> dict | None:
    raw = _script_block(html_text, "doc-manifest")
    if raw is None:
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def extract_ir(html_text: str) -> dict | None:
    raw = _script_block(html_text, "deck-ir")
    if raw is None:
        return None
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise DeckIrError(["#deck-ir must be a JSON object"])
    return parsed


def is_deck_v2(html_text: str) -> bool:
    manifest = extract_manifest(html_text) or {}
    return manifest.get("schemaVersion") == IR_VERSION and manifest.get("docType") == "html-deck"


# ---------------------------------------------------------------- 組み込みマスター・レイアウト

def _ph(slot: str, role: str, x: int, y: int, w: int, h: int, order: int, kinds: list[str], auto: dict | None = None) -> dict:
    ph: dict = {"slotId": slot, "role": role, "frame": {"x": x, "y": y, "w": w, "h": h}, "reflowOrder": order, "allowedKinds": kinds}
    if auto:
        ph["autoLayout"] = auto
    return ph


def default_master() -> dict:
    return {
        "masterId": "ms_default",
        "name": "標準マスター",
        "background": "token:--surface-elevated",
        "safeMargins": {"top": 40, "right": 56, "bottom": 56, "left": 56},
        "typography": {
            "kicker": {"font": "token:--font-mono", "size": 13, "weight": 700, "leading": 1.4, "tracking": 0.08, "ink": "token:--accent"},
            "coverTitle": {"font": "token:--font-display", "size": 46, "weight": 700, "leading": 1.24, "ink": "token:--ink-primary"},
            "slideTitle": {"font": "token:--font-display", "size": 32, "weight": 700, "leading": 1.3, "ink": "token:--ink-primary"},
            "statement": {"font": "token:--font-display", "size": 30, "weight": 700, "leading": 1.4, "ink": "token:--ink-primary"},
            "lead": {"font": "token:--font-body", "size": 18, "weight": 400, "leading": 1.55, "ink": "token:--ink-secondary"},
            "body": {"font": "token:--font-body", "size": 17, "weight": 400, "leading": 1.65, "ink": "token:--ink-secondary"},
            "labelStrong": {"font": "token:--font-body", "size": 15, "weight": 700, "leading": 1.35, "ink": "token:--ink-primary"},
            "caption": {"font": "token:--font-mono", "size": 13, "weight": 400, "leading": 1.4, "ink": "token:--ink-muted"},
        },
        "chrome": [
            {"chromeId": "top-rule", "kind": "bar", "frame": {"x": 0, "y": 0, "w": 1280, "h": 4}, "fill": "token:--border-ink"},
            {"chromeId": "footer-rule", "kind": "rule", "frame": {"x": 56, "y": 664, "w": 1168, "h": 1}, "fill": "token:--border-subtle"},
            {"chromeId": "footer-left", "kind": "template-text", "frame": {"x": 56, "y": 674, "w": 840, "h": 24}, "template": "{{slideFooter}}", "role": "caption"},
            {"chromeId": "footer-page", "kind": "template-text", "frame": {"x": 1064, "y": 674, "w": 160, "h": 24}, "align": "right", "template": "{{slideIndexPadded}} / {{slideCountPadded}}", "role": "caption"},
        ],
    }


def builtin_layouts() -> list[dict]:
    kicker = _ph("kicker", "kicker", 56, 40, 1168, 20, 10, ["text"])
    title = _ph("title", "title", 56, 66, 1168, 48, 20, ["text"])
    txt = ["text", "group", "kpi-card"]
    visual = ["diagram-frame", "chart", "image", "table", "group"]
    return [
        {"layoutId": "ly_cover", "masterId": "ms_default", "name": "表紙", "hideChrome": ["footer-left", "footer-page", "footer-rule"], "placeholders": [
            _ph("kicker", "kicker", 56, 196, 1168, 24, 10, ["text"]),
            _ph("title", "coverTitle", 56, 232, 1168, 132, 20, ["text"]),
            _ph("lead", "lead", 56, 384, 1000, 84, 30, ["text"]),
            _ph("meta", "meta", 56, 560, 1168, 28, 40, ["text"]),
        ]},
        {"layoutId": "ly_divider", "masterId": "ms_default", "name": "章扉", "hideChrome": ["footer-left"], "placeholders": [
            _ph("kicker", "kicker", 56, 256, 1168, 24, 10, ["text"]),
            _ph("title", "coverTitle", 56, 292, 1168, 120, 20, ["text"]),
            _ph("lead", "lead", 56, 428, 1000, 64, 30, ["text"]),
        ]},
        {"layoutId": "ly_statement", "masterId": "ms_default", "name": "1 文主張＋根拠", "placeholders": [
            kicker, title,
            _ph("statement", "statement", 56, 140, 1168, 150, 30, ["text"]),
            _ph("evidence", "evidence", 56, 318, 1168, 314, 40, txt, {"direction": "horizontal", "gap": 24, "justify": "start"}),
        ]},
        {"layoutId": "ly_two_column", "masterId": "ms_default", "name": "2 カラム比較", "placeholders": [
            kicker, title,
            _ph("primary", "primary", 56, 140, 568, 492, 30, txt + visual),
            _ph("secondary", "secondary", 656, 140, 568, 492, 40, txt + visual),
        ]},
        {"layoutId": "ly_visual_split", "masterId": "ms_default", "name": "図解 60% ＋ 要点 40%", "placeholders": [
            kicker, title,
            _ph("visual", "visual", 56, 140, 680, 492, 30, visual),
            _ph("body", "body", 768, 140, 456, 492, 40, txt, {"direction": "vertical", "gap": 16, "justify": "center"}),
        ]},
        {"layoutId": "ly_kpi_strip", "masterId": "ms_default", "name": "大型数値 KPI", "placeholders": [
            kicker, title,
            _ph("kpis", "kpis", 56, 150, 1168, 290, 30, ["kpi-card", "group"], {"direction": "horizontal", "gap": 24, "justify": "start"}),
            _ph("note", "note", 56, 468, 1168, 164, 40, ["text"]),
        ]},
        {"layoutId": "ly_data_chart", "masterId": "ms_default", "name": "チャート主役", "placeholders": [
            kicker, title,
            _ph("chart", "visual", 56, 140, 816, 492, 30, ["chart", "image", "table"]),
            _ph("takeaway", "takeaway", 904, 140, 320, 492, 40, ["text", "kpi-card"], {"direction": "vertical", "gap": 16, "justify": "center"}),
        ]},
        {"layoutId": "ly_table_matrix", "masterId": "ms_default", "name": "比較表主役", "placeholders": [
            kicker, title,
            _ph("table", "visual", 56, 140, 1168, 404, 30, ["table"]),
            _ph("note", "note", 56, 564, 1168, 68, 40, ["text"]),
        ]},
        {"layoutId": "ly_blank_canvas", "masterId": "ms_default", "name": "自由図解キャンバス", "placeholders": [
            kicker, title,
            _ph("canvas", "visual", 56, 140, 1168, 492, 30, ["diagram-frame", "group", "chart", "image"]),
        ]},
    ]


def empty_deck(deck_id: str, title: str, theme: str, date: str) -> dict:
    return {
        "irVersion": IR_VERSION,
        "deckId": deck_id,
        "meta": {
            "title": title, "author": "", "date": date, "theme": theme, "revision": "v1",
            "tokenOverrides": {},
            "logicalSize": {"width": LOGICAL_W, "height": LOGICAL_H},
            "projection": {"mobile": "hybrid-reflow", "print": "a4-landscape-fit-16x9"},
        },
        "assets": {},
        "masters": [default_master()],
        "layouts": builtin_layouts(),
        "slides": [],
    }


# ---------------------------------------------------------------- 走査ヘルパ

def iter_nodes(nodes: list, parents: tuple = ()):
    """ノードを深さ優先で (node, parents) として返す。parents は外側のノードの組。"""
    for node in nodes or []:
        if not isinstance(node, dict):
            continue
        yield node, parents
        children = node.get("nodes")
        if isinstance(children, list):
            yield from iter_nodes(children, parents + (node,))


def visible_slides(ir: dict) -> list[dict]:
    return [s for s in ir.get("slides", []) if not s.get("hidden")]


def layout_by_id(ir: dict) -> dict[str, dict]:
    return {ly.get("layoutId"): ly for ly in ir.get("layouts", []) if isinstance(ly, dict)}


def master_by_id(ir: dict) -> dict[str, dict]:
    return {ms.get("masterId"): ms for ms in ir.get("masters", []) if isinstance(ms, dict)}


def build_manifest(ir: dict, sha: str) -> dict:
    meta = ir.get("meta", {})
    sections = []
    for slide in ir.get("slides", []):
        sections.append({
            "id": slide.get("sectionId"),
            "slideId": slide.get("slideId"),
            "title": slide_title(slide),
            "hidden": bool(slide.get("hidden")),
        })
    return {
        "schemaVersion": IR_VERSION,
        "docType": "html-deck",
        "theme": meta.get("theme"),
        "title": meta.get("title"),
        "createdAt": meta.get("date"),
        "revision": meta.get("revision", "v1"),
        "offlineSelfContained": True,
        "irFormat": IR_FORMAT,
        "irElementId": "deck-ir",
        "irSha256": sha,
        "logicalSize": {"width": LOGICAL_W, "height": LOGICAL_H},
        "projection": meta.get("projection", {"mobile": "hybrid-reflow", "print": "a4-landscape-fit-16x9"}),
        "sections": sections,
        "tokenContract": {"immutableBase": list(IMMUTABLE_BASE_TOKENS), "swappableTheme": list(SWAPPABLE_TOKENS)},
    }


def blocks_text(blocks: list) -> str:
    parts: list[str] = []
    for block in blocks or []:
        if not isinstance(block, dict):
            continue
        if block.get("type") in ("bulletList", "numberList"):
            for item in block.get("items", []):
                parts.append("".join(r.get("text", "") for r in item.get("runs", [])))
        else:
            parts.append("".join(r.get("text", "") for r in block.get("runs", [])))
    return "\n".join(parts)


def slide_title(slide: dict) -> str:
    for node, _ in iter_nodes(slide.get("nodes", [])):
        if node.get("slotId") == "title" or node.get("role") in ("title", "coverTitle"):
            text = blocks_text(node.get("blocks", [])).strip()
            if text:
                return text.splitlines()[0]
    return slide.get("title") or slide.get("slideId", "")


# ---------------------------------------------------------------- 検証

def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_frame(frame: Any, path: str, errors: list[str], keys=("x", "y", "w", "h")) -> None:
    if not isinstance(frame, dict):
        errors.append(f"{path}: must be an object with {', '.join(keys)}")
        return
    for k in keys:
        if not _is_num(frame.get(k)):
            errors.append(f"{path}.{k}: must be a number")
    for k in ("w", "h"):
        if k in keys and _is_num(frame.get(k)) and frame[k] < 0:
            errors.append(f"{path}.{k}: must be >= 0")


def _check_color(value: Any, path: str, errors: list[str]) -> None:
    if value is None or value == "none":
        return
    if not isinstance(value, str) or not TOKEN_REF_RE.match(value):
        errors.append(f"{path}: color must be 'token:--name' or 'none' (got {value!r})")


def _scan_strings(obj: Any, path: tuple, errors: list[str]) -> None:
    """全文字列について raw hex と外部 URL を検出する（許可された場所は除く）。"""
    if any(path[: len(p)] == p for p in HEX_ALLOWED_PREFIXES):
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            where = "/".join(map(str, path + (k,)))
            if isinstance(k, str) and k in COLOR_FIELDS:
                _check_color(v, where, errors)
            # クラス名・属性値・CSS に入る値は、許可した語か数値だけを通す。
            # provenance の下は人の変更の記録（{value, updatedAt, txId}）で、出力に使わないため対象外にする
            if "provenance" in path:
                pass
            elif k in ("role", "styleRole") and not (isinstance(v, str) and ID_RE.match(v)):
                errors.append(f"{where}: must be an identifier")
            elif k == "align" and v not in ALIGN_VALUES:
                errors.append(f"{where}: must be one of {ALIGN_VALUES}")
            elif k == "weight" and not (_is_num(v) and 100 <= v <= 1000):
                errors.append(f"{where}: must be a number within 100..1000")
            _scan_strings(v, path + (k,), errors)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _scan_strings(v, path + (i,), errors)
    elif isinstance(obj, str):
        # 値そのものが色の hex か、CSS 宣言に hex を書いたものだけを拒否する
        if any(k in PROSE_KEYS for k in path if isinstance(k, str)):
            return
        m = RAW_HEX_VALUE_RE.search(obj)
        if m:
            errors.append(f"{'/'.join(map(str, path))}: raw hex color {m.group(1)!r} is not allowed (use token:--*)")


def _check_runs(runs: Any, path: str, errors: list[str]) -> None:
    if not isinstance(runs, list):
        errors.append(f"{path}: runs must be a list")
        return
    for i, run in enumerate(runs):
        if not isinstance(run, dict) or not isinstance(run.get("text"), str):
            errors.append(f"{path}[{i}]: run must have text")
        elif "href" in run and run["href"] is not None and not isinstance(run["href"], str):
            errors.append(f"{path}[{i}].href: must be a string")


def _check_blocks(blocks: Any, path: str, errors: list[str], item_ids: set[str]) -> None:
    if not isinstance(blocks, list):
        errors.append(f"{path}: blocks must be a list")
        return
    for i, block in enumerate(blocks):
        bp = f"{path}[{i}]"
        if not isinstance(block, dict) or block.get("type") not in BLOCK_TYPES:
            errors.append(f"{bp}: block.type must be one of {BLOCK_TYPES}")
            continue
        if block["type"] in ("bulletList", "numberList"):
            items = block.get("items")
            if not isinstance(items, list):
                errors.append(f"{bp}.items: must be a list")
                continue
            for j, item in enumerate(items):
                if not isinstance(item, dict) or not isinstance(item.get("itemId"), str) or not ID_RE.match(item["itemId"]):
                    errors.append(f"{bp}.items[{j}].itemId: invalid")
                    continue
                if item["itemId"] in item_ids:
                    errors.append(f"{bp}.items[{j}].itemId: duplicate {item['itemId']!r}")
                item_ids.add(item["itemId"])
                _check_runs(item.get("runs"), f"{bp}.items[{j}].runs", errors)
        else:
            _check_runs(block.get("runs"), f"{bp}.runs", errors)


def _check_chart(spec: Any, path: str, errors: list[str]) -> None:
    if not isinstance(spec, dict):
        errors.append(f"{path}: spec must be an object")
        return
    if spec.get("chartType") not in CHART_TYPES:
        errors.append(f"{path}.chartType: must be one of {CHART_TYPES}")
    data = spec.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("columns"), list) or not isinstance(data.get("rows"), list):
        errors.append(f"{path}.data: must have columns and rows lists")
        return
    keys = [c.get("key") for c in data["columns"] if isinstance(c, dict)]
    if len(keys) != len(data["columns"]) or len(set(keys)) != len(keys) or not all(isinstance(k, str) for k in keys):
        errors.append(f"{path}.data.columns: each column needs a unique key")
    for i, row in enumerate(data["rows"]):
        if not isinstance(row, list) or len(row) != len(keys):
            errors.append(f"{path}.data.rows[{i}]: must have {len(keys)} cells")
    enc = spec.get("encoding")
    if not isinstance(enc, dict) or enc.get("category") not in keys:
        errors.append(f"{path}.encoding.category: must name a column key")
    elif not isinstance(enc.get("values"), list) or not enc["values"] or any(v not in keys for v in enc["values"]):
        errors.append(f"{path}.encoding.values: must list column keys")
    else:
        idx = [keys.index(v) for v in enc["values"]]
        for i, row in enumerate(data["rows"]):
            if isinstance(row, list) and len(row) == len(keys):
                for j in idx:
                    if row[j] is not None and not _is_num(row[j]):
                        errors.append(f"{path}.data.rows[{i}][{j}]: value must be a number or null")
        for j, c in enumerate((enc or {}).get("palette", []) or []):
            _check_color(c, f"{path}.encoding.palette[{j}]", errors)
    for j, ann in enumerate(spec.get("annotations", []) or []):
        if not isinstance(ann, dict) or ann.get("type") != "threshold" or not _is_num(ann.get("value")):
            errors.append(f"{path}.annotations[{j}]: only threshold annotations with numeric value are supported")


def _check_connector(cn: Any, path: str, node_ids: set[str], errors: list[str]) -> None:
    if not isinstance(cn, dict) or not isinstance(cn.get("id"), str) or not ID_RE.match(cn["id"]):
        errors.append(f"{path}.id: invalid connector id")
        return
    for end in ("from", "to"):
        ep = cn.get(end)
        if not isinstance(ep, dict) or ep.get("nodeId") not in node_ids:
            errors.append(f"{path}.{end}.nodeId: must reference a sibling node")
            continue
        anchor = ep.get("anchor") or {}
        if anchor.get("side", "auto") not in SIDES + ("auto",):
            errors.append(f"{path}.{end}.anchor.side: invalid")
        t = anchor.get("t", 0.5)
        if not _is_num(t) or not 0 <= t <= 1:
            errors.append(f"{path}.{end}.anchor.t: must be within 0..1")
    if cn.get("routing", "orthogonal") not in ROUTINGS:
        errors.append(f"{path}.routing: must be one of {ROUTINGS}")
    for m in ("markerStart", "markerEnd"):
        if cn.get(m, "none") not in MARKERS:
            errors.append(f"{path}.{m}: must be one of {MARKERS}")
    for i, wp in enumerate(cn.get("waypoints", []) or []):
        _check_frame(wp, f"{path}.waypoints[{i}]", errors, keys=("x", "y"))


def _check_nodes(nodes: Any, path: str, ir: dict, ids: set[str], item_ids: set[str], errors: list[str]) -> None:
    if not isinstance(nodes, list):
        errors.append(f"{path}: nodes must be a list")
        return
    local_ids: set[str] = set()
    for i, node in enumerate(nodes):
        np = f"{path}[{i}]"
        if not isinstance(node, dict):
            errors.append(f"{np}: node must be an object")
            continue
        nid = node.get("id")
        if not isinstance(nid, str) or not ID_RE.match(nid):
            errors.append(f"{np}.id: invalid node id {nid!r}")
        elif nid in ids:
            errors.append(f"{np}.id: duplicate id {nid!r}")
        else:
            ids.add(nid)
            local_ids.add(nid)
        kind = node.get("kind")
        if kind not in NODE_KINDS:
            errors.append(f"{np}.kind: must be one of {NODE_KINDS}")
            continue
        tf = node.get("transform")
        _check_frame(tf, f"{np}.transform", errors)
        if isinstance(tf, dict) and "rotationDeg" in tf and not _is_num(tf["rotationDeg"]):
            errors.append(f"{np}.transform.rotationDeg: must be a number")
        if node.get("autoFit", "warn") not in AUTO_FIT:
            errors.append(f"{np}.autoFit: must be one of {AUTO_FIT}")
        cons = node.get("constraints")
        if cons is not None:
            if not isinstance(cons, dict):
                errors.append(f"{np}.constraints: must be an object")
            else:
                for axis in ("sizingX", "sizingY"):
                    if cons.get(axis, "fixed") not in SIZING:
                        errors.append(f"{np}.constraints.{axis}: must be one of {SIZING}")
        prov = node.get("provenance")
        if prov is not None:
            if not isinstance(prov, dict) or not isinstance(prov.get("pinnedProps", []), list) or not isinstance(prov.get("humanOverrides", {}), dict):
                errors.append(f"{np}.provenance: pinnedProps must be a list and humanOverrides an object")
        if "blocks" in node:
            _check_blocks(node["blocks"], f"{np}.blocks", errors, item_ids)
        if kind == "text" and "blocks" not in node:
            errors.append(f"{np}.blocks: text nodes need blocks")
        if kind == "shape" and node.get("geometry", "rect") not in GEOMETRIES:
            errors.append(f"{np}.geometry: must be one of {GEOMETRIES}")
        if kind in ("group", "diagram-frame"):
            if kind == "group" and node.get("layoutMode", "free") not in LAYOUT_MODES:
                errors.append(f"{np}.layoutMode: must be one of {LAYOUT_MODES}")
            if kind == "diagram-frame":
                vb = node.get("viewBox")
                _check_frame(vb, f"{np}.viewBox", errors, keys=("w", "h"))
            _check_nodes(node.get("nodes", []), f"{np}.nodes", ir, ids, item_ids, errors)
            child_ids = {c.get("id") for c in node.get("nodes", []) if isinstance(c, dict)}
            for j, cn in enumerate(node.get("connectors", []) or []):
                _check_connector(cn, f"{np}.connectors[{j}]", child_ids, errors)
                if isinstance(cn, dict) and isinstance(cn.get("id"), str):
                    if cn["id"] in ids:
                        errors.append(f"{np}.connectors[{j}].id: duplicate id {cn['id']!r}")
                    ids.add(cn["id"])
            if "ledgerFallback" in node and not (isinstance(node["ledgerFallback"], list) and all(isinstance(s, str) for s in node["ledgerFallback"])):
                errors.append(f"{np}.ledgerFallback: must be a list of strings")
        if kind == "table":
            cols = node.get("columns")
            rows = node.get("rows")
            if not isinstance(cols, list) or not cols or not isinstance(rows, list):
                errors.append(f"{np}: table needs columns and rows")
            else:
                for j, row in enumerate(rows):
                    if not isinstance(row, list) or len(row) != len(cols):
                        errors.append(f"{np}.rows[{j}]: must have {len(cols)} cells")
            if node.get("mobile", "stack-cards") not in ("stack-cards", "scroll"):
                errors.append(f"{np}.mobile: must be stack-cards or scroll")
        if kind == "chart":
            _check_chart(node.get("spec"), f"{np}.spec", errors)
        if kind == "kpi-card":
            for field in ("label", "value"):
                if not isinstance(node.get(field), str):
                    errors.append(f"{np}.{field}: kpi-card needs a string {field}")
        if kind == "image":
            if node.get("mediaId") not in (ir.get("assets") or {}):
                errors.append(f"{np}.mediaId: must reference assets")


def validate_token_value(value: Any) -> str | None:
    """:root へ書くトークン値として危険なら理由を返す（CSS の区切り文字・外部 URL・url() を拒否）。"""
    if not isinstance(value, str) or not value.strip():
        return "must be a non-empty string"
    if any(c in value for c in ";{}<>\n\r") or EXTERNAL_URL_RE.search(value) or "//" in value or "url(" in value.lower():
        return "contains a disallowed character or URL"
    return None


def validate(ir: Any) -> list[str]:
    """IR を検証し、違反の一覧を返す（空なら合格）。"""
    errors: list[str] = []
    if not isinstance(ir, dict):
        return ["IR root must be an object"]
    if ir.get("irVersion") != IR_VERSION:
        errors.append(f"irVersion must be {IR_VERSION!r}")
    if not isinstance(ir.get("deckId"), str) or not ID_RE.match(ir.get("deckId", "")):
        errors.append("deckId: invalid id")
    meta = ir.get("meta")
    if not isinstance(meta, dict):
        errors.append("meta: must be an object")
        meta = {}
    for k in ("title", "theme"):
        if not isinstance(meta.get(k), str) or not meta.get(k):
            errors.append(f"meta.{k}: must be a non-empty string")
    if isinstance(meta.get("theme"), str) and not re.fullmatch(r"[a-zA-Z0-9_-]+", meta["theme"]):
        errors.append("meta.theme: invalid theme name")
    overrides = meta.get("tokenOverrides", {})
    if not isinstance(overrides, dict):
        errors.append("meta.tokenOverrides: must be an object")
    else:
        for name, value in overrides.items():
            if not TOKEN_NAME_RE.match(name) or name not in SWAPPABLE_TOKENS:
                errors.append(f"meta.tokenOverrides: {name!r} is not a swappable theme token")
            if validate_token_value(value):
                errors.append(f"meta.tokenOverrides.{name}: unsafe value {value!r}")
    size = meta.get("logicalSize", {"width": LOGICAL_W, "height": LOGICAL_H})
    if size != {"width": LOGICAL_W, "height": LOGICAL_H}:
        errors.append("meta.logicalSize: must be 1280x720")

    assets = ir.get("assets", {})
    if not isinstance(assets, dict):
        errors.append("assets: must be an object")
        assets = {}
    for aid, asset in assets.items():
        if not ID_RE.match(aid) or not isinstance(asset, dict):
            errors.append(f"assets.{aid}: invalid asset")
            continue
        uri = asset.get("dataUri")
        if not isinstance(uri, str) or not uri.startswith("data:"):
            errors.append(f"assets.{aid}.dataUri: must be a data: URI (external URLs are not allowed)")
        if not re.fullmatch(r"image/(png|jpeg|gif|webp|svg\+xml)", str(asset.get("mime", ""))):
            errors.append(f"assets.{aid}.mime: unsupported mime")
        for dim in ("width", "height"):
            if dim in asset and not (_is_num(asset[dim]) and asset[dim] > 0):
                errors.append(f"assets.{aid}.{dim}: must be a positive number")

    masters = ir.get("masters")
    if not isinstance(masters, list) or not masters:
        errors.append("masters: must be a non-empty list")
        masters = []
    master_ids: set[str] = set()
    for i, ms in enumerate(masters):
        if not isinstance(ms, dict) or not isinstance(ms.get("masterId"), str):
            errors.append(f"masters[{i}].masterId: required")
            continue
        if ms["masterId"] in master_ids:
            errors.append(f"masters[{i}].masterId: duplicate")
        master_ids.add(ms["masterId"])
        if not isinstance(ms.get("typography"), dict):
            errors.append(f"masters[{i}].typography: required")
        for j, ch in enumerate(ms.get("chrome", []) or []):
            if not isinstance(ch, dict) or not isinstance(ch.get("chromeId"), str):
                errors.append(f"masters[{i}].chrome[{j}].chromeId: required")
                continue
            _check_frame(ch.get("frame"), f"masters[{i}].chrome[{j}].frame", errors)

    layouts = ir.get("layouts")
    if not isinstance(layouts, list) or not layouts:
        errors.append("layouts: must be a non-empty list")
        layouts = []
    layout_ids: set[str] = set()
    for i, ly in enumerate(layouts):
        if not isinstance(ly, dict) or not isinstance(ly.get("layoutId"), str):
            errors.append(f"layouts[{i}].layoutId: required")
            continue
        if ly["layoutId"] in layout_ids:
            errors.append(f"layouts[{i}].layoutId: duplicate")
        layout_ids.add(ly["layoutId"])
        if ly.get("masterId") not in master_ids:
            errors.append(f"layouts[{i}].masterId: unknown master {ly.get('masterId')!r}")
        slots: set[str] = set()
        for j, ph in enumerate(ly.get("placeholders", []) or []):
            if not isinstance(ph, dict) or not isinstance(ph.get("slotId"), str):
                errors.append(f"layouts[{i}].placeholders[{j}].slotId: required")
                continue
            if ph["slotId"] in slots:
                errors.append(f"layouts[{i}].placeholders[{j}].slotId: duplicate")
            slots.add(ph["slotId"])
            _check_frame(ph.get("frame"), f"layouts[{i}].placeholders[{j}].frame", errors)
            if not _is_num(ph.get("reflowOrder")):
                errors.append(f"layouts[{i}].placeholders[{j}].reflowOrder: must be a number")

    slides = ir.get("slides")
    if not isinstance(slides, list):
        errors.append("slides: must be a list")
        slides = []
    ids: set[str] = set()
    section_ids: set[str] = set()
    item_ids: set[str] = set()
    for i, slide in enumerate(slides):
        sp = f"slides[{i}]"
        if not isinstance(slide, dict):
            errors.append(f"{sp}: must be an object")
            continue
        sid = slide.get("slideId")
        if not isinstance(sid, str) or not ID_RE.match(sid):
            errors.append(f"{sp}.slideId: invalid")
        elif sid in ids:
            errors.append(f"{sp}.slideId: duplicate {sid!r}")
        else:
            ids.add(sid)
        sec = slide.get("sectionId")
        if not isinstance(sec, str) or not SECTION_ID_RE.match(sec):
            errors.append(f"{sp}.sectionId: must look like sec-01")
        elif sec in section_ids:
            errors.append(f"{sp}.sectionId: duplicate {sec!r}")
        else:
            section_ids.add(sec)
        if slide.get("layoutId") not in layout_ids:
            errors.append(f"{sp}.layoutId: unknown layout {slide.get('layoutId')!r}")
        if "masterId" in slide and slide["masterId"] not in master_ids:
            errors.append(f"{sp}.masterId: unknown master {slide.get('masterId')!r}")
        _check_nodes(slide.get("nodes", []), f"{sp}.nodes", ir, ids, item_ids, errors)
        top_ids = {n.get("id") for n in slide.get("nodes", []) if isinstance(n, dict)}
        for j, cn in enumerate(slide.get("connectors", []) or []):
            _check_connector(cn, f"{sp}.connectors[{j}]", top_ids, errors)
            if isinstance(cn, dict) and isinstance(cn.get("id"), str):
                if cn["id"] in ids:
                    errors.append(f"{sp}.connectors[{j}].id: duplicate id {cn['id']!r}")
                ids.add(cn["id"])
        all_ids = {n.get("id") for n, _ in iter_nodes(slide.get("nodes", []))}
        slide_items = {
            it.get("itemId")
            for n, _ in iter_nodes(slide.get("nodes", []))
            for b in n.get("blocks", []) or [] if isinstance(b, dict)
            for it in b.get("items", []) or [] if isinstance(it, dict)
        }
        for j, frag in enumerate(slide.get("fragments", []) or []):
            if not isinstance(frag, dict) or not isinstance(frag.get("step"), int) or frag["step"] < 1:
                errors.append(f"{sp}.fragments[{j}].step: must be an integer >= 1")
                continue
            for k, tgt in enumerate(frag.get("targets", []) or []):
                if not isinstance(tgt, dict) or tgt.get("nodeId") not in all_ids:
                    errors.append(f"{sp}.fragments[{j}].targets[{k}].nodeId: unknown node")
                    continue
                if tgt.get("effect", "appear") not in FRAGMENT_EFFECTS:
                    errors.append(f"{sp}.fragments[{j}].targets[{k}].effect: must be one of {FRAGMENT_EFFECTS}")
                sub = tgt.get("subTarget")
                if sub is not None and (not isinstance(sub, str) or not sub.startswith("item:") or sub[5:] not in slide_items):
                    errors.append(f"{sp}.fragments[{j}].targets[{k}].subTarget: must be item:<itemId>")
        notes = slide.get("speakerNotes")
        if notes is not None and (not isinstance(notes, dict) or not isinstance(notes.get("markdown", ""), str)):
            errors.append(f"{sp}.speakerNotes: must be an object with markdown")
    _scan_strings(ir, (), errors)
    return errors


def ensure_valid(ir: Any) -> dict:
    errors = validate(ir)
    if errors:
        raise DeckIrError(errors)
    return ir


def clone(ir: dict) -> dict:
    return copy.deepcopy(ir)
