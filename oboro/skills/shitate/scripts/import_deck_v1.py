#!/usr/bin/env python3
"""v1.0 の html-deck（手書き HTML）を Deck IR v2.0 へ取り込み、v2.0 の単一 HTML を作る。

各 <section class="slide"> の構造から組み込みレイアウトを選び、本文をノードへ写す。
- h1（表紙）→ ly_cover、.slide-kpis → ly_kpi_strip、<svg> → ly_visual_split、.slide-cols → ly_two_column、
  <table> → ly_table_matrix、それ以外 → ly_statement
- <svg> は shitate の図解規約（<g> の中に <rect> と <text>）に沿っていれば、図形とコネクタを持つ
  diagram-frame へ変換して編集できるようにする。規約外の要素を含む SVG は、:root の色を埋めた画像として残す。
- :root のトークンがテーマ既定と違えば meta.tokenOverrides へ移す。

使い方:
  python3 import_deck_v1.py <v1.html> -o <v2.html> [--json]
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import re
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import compile_deck  # noqa: E402
import deck_schema as S  # noqa: E402
import workbench_io  # noqa: E402

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
VAR_RE = re.compile(r"^\s*var\((--[a-z0-9-]+)\)\s*$")
XML_ENTITIES = {"amp", "lt", "gt", "quot", "apos"}
# 取り込み漏れを検出する対象。これらが変換に使われずに残ったら警告する
CONTENT_TAGS = {"p", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "table", "svg", "img", "figure", "dl"}


class El:
    def __init__(self, tag: str, attrs: dict, parent: "El | None"):
        self.tag, self.attrs, self.parent = tag, attrs, parent
        self.children: list[El | str] = []
        self.start: int | None = None  # 元の HTML での開始・終了位置（SVG をそのまま切り出すため）
        self.end: int | None = None

    def cls(self) -> set[str]:
        return set((self.attrs.get("class") or "").split())

    def find_all(self, pred) -> list["El"]:
        out = []
        for c in self.children:
            if isinstance(c, El):
                if pred(c):
                    out.append(c)
                out.extend(c.find_all(pred))
        return out

    def find(self, pred) -> "El | None":
        found = self.find_all(pred)
        return found[0] if found else None

    def text(self) -> str:
        return " ".join("".join(c if isinstance(c, str) else c.text() for c in self.children).split())

    def runs(self) -> list[dict]:
        out: list[dict] = []

        def walk(el: El, bold: bool, code: bool, href: str | None) -> None:
            for c in el.children:
                if isinstance(c, str):
                    if c:
                        out.append({"text": c, **({"bold": True} if bold else {}), **({"code": True} if code else {}), **({"href": href} if href else {})})
                else:
                    walk(c, bold or c.tag in ("strong", "b"), code or c.tag == "code", c.attrs.get("href") if c.tag == "a" else href)

        walk(self, False, False, None)
        merged: list[dict] = []
        for r in out:
            r["text"] = re.sub(r"\s+", " ", r["text"])
            if merged and {k: v for k, v in merged[-1].items() if k != "text"} == {k: v for k, v in r.items() if k != "text"}:
                merged[-1]["text"] += r["text"]
            else:
                merged.append(r)
        if merged:
            merged[0]["text"] = merged[0]["text"].lstrip()
            merged[-1]["text"] = merged[-1]["text"].rstrip()
        return [r for r in merged if r["text"]] or [{"text": ""}]


class TreeBuilder(HTMLParser):
    def __init__(self, text: str = ""):
        super().__init__(convert_charrefs=True)
        self.line_starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self.source = text
        self.root = El("#root", {}, None)
        self.cur = self.root
        self.raw: dict[str, list[str]] = {"style": [], "script": []}
        self._raw_tag: str | None = None

    def handle_starttag(self, tag, attrs):
        el = El(tag, {k: (v or "") for k, v in attrs}, self.cur)
        el.start = self._offset()
        self.cur.children.append(el)
        if tag in ("style", "script"):
            self._raw_tag = tag
            self.raw[tag].append("")
        if tag not in VOID:
            self.cur = el

    def handle_startendtag(self, tag, attrs):
        self.cur.children.append(El(tag, {k: (v or "") for k, v in attrs}, self.cur))

    def handle_endtag(self, tag):
        self._raw_tag = None if tag in ("style", "script") else self._raw_tag
        node = self.cur
        while node is not None and node.tag != tag:
            node = node.parent
        if node is not None and node.parent is not None:
            pos = self._offset()
            node.end = self.source.find(">", pos) + 1 if pos is not None else None
            self.cur = node.parent

    def _offset(self) -> int | None:
        if not self.source:
            return None
        line, col = self.getpos()
        return self.line_starts[line - 1] + col

    def handle_data(self, data):
        if self._raw_tag:
            self.raw[self._raw_tag][-1] += data
            return
        self.cur.children.append(data)


def parse_html(text: str) -> TreeBuilder:
    tb = TreeBuilder(text)
    tb.feed(text)
    tb.close()
    return tb


def _token(value: str | None, default: str) -> str:
    m = VAR_RE.match(value or "")
    return f"token:{m.group(1)}" if m and m.group(1) in S.SWAPPABLE_TOKENS else default


class Importer:
    def __init__(self, text: str):
        self.text = text
        self.tree = parse_html(text)
        self.root_tokens = workbench_io.parse_root_tokens(text)
        self.warnings: list[str] = []
        self.ids: set[str] = set()
        self.assets: dict[str, dict] = {}
        self.used: set[int] = set()

    def use(self, *els: "El | None") -> None:
        self.used.update(id(e) for e in els if e is not None)

    def covered(self, el: El) -> bool:
        cur: El | None = el
        while cur is not None:
            if id(cur) in self.used:
                return True
            cur = cur.parent
        return False

    def report_unused(self, sec: El, sid: str) -> None:
        """変換に使われなかった本文要素を警告に出す（無言で内容が消えないようにする）。"""
        covered = self.covered
        reported: list[El] = []
        for el in sec.find_all(lambda e: e.tag in CONTENT_TAGS or "kpi-card" in e.cls()):
            if covered(el) or any(_is_ancestor(r, el) for r in reported):
                continue
            if el.tag not in ("svg", "img", "table") and not el.text():
                continue
            reported.append(el)
            label = el.text()[:40] or el.attrs.get("aria-label", "") or el.attrs.get("alt", "")
            self.warnings.append(f"{sid}: <{el.tag}> を取り込めませんでした（{label}）")
        # 上の要素に入っていない文字（div 直下の結論ボックスなど）も、タグの種類を問わず警告に出す
        for el in [sec] + sec.find_all(lambda e: True):
            loose = " ".join(" ".join(c.split()) for c in el.children if isinstance(c, str) and c.strip())
            if not loose or covered(el) or any(r is el or _is_ancestor(r, el) for r in reported):
                continue
            reported.append(el)
            self.warnings.append(f"{sid}: <{el.tag}> の文字を取り込めませんでした（{loose[:40]}）")

    def nid(self, base: str) -> str:
        base = re.sub(r"[^A-Za-z0-9_-]", "_", base)[:40]
        cand = base
        n = 2
        while cand in self.ids:
            cand = f"{base}_{n}"
            n += 1
        self.ids.add(cand)
        return cand

    # ------------------------------------------------------------ 本文 → ブロック
    def blocks_of(self, els: list[El]) -> list[dict]:
        blocks = []
        for el in els:
            if self.covered(el):  # blockquote の中の p など、取り込み済みの要素の子孫は二重に写さない
                continue
            if el.tag in ("ul", "ol"):
                items = [{"itemId": self.nid("li"), "runs": li.runs()} for li in el.children if isinstance(li, El) and li.tag == "li"]
                if items:
                    blocks.append({"type": "bulletList" if el.tag == "ul" else "numberList", "items": items})
                    self.use(el)
            elif el.tag in ("h2", "h3", "h4", "h5", "h6"):
                blocks.append({"type": "h", "styleRole": "labelStrong", "runs": el.runs()})
                self.use(el)
            elif el.tag == "pre" and el.text():
                # 段落の中の改行は表示で 1 行につながるため、pre は行ごとに段落へ分ける
                for line in _raw_text(el).strip("\n").split("\n"):
                    blocks.append({"type": "p", "runs": [{"text": line.rstrip() or " ", "code": True}]})
                self.use(el)
            elif el.tag in ("p", "blockquote") and el.text():
                blocks.append({"type": "p", "runs": el.runs()})
                self.use(el)
        return blocks

    def text_node(self, sid: str, slot: dict, blocks: list[dict], role: str | None = None, **extra) -> dict:
        node = {"id": self.nid(f"nd_{sid}_{slot['slotId']}"), "kind": "text", "slotId": slot["slotId"], "role": role or slot["role"],
                "transform": {**slot["frame"], "rotationDeg": 0}, "zIndex": 1, "locked": False, "visible": True, "autoFit": "warn",
                "blocks": blocks or [{"type": "p", "runs": [{"text": ""}]}], "provenance": {"authoredBy": "ai", "pinnedProps": [], "humanOverrides": {}}}
        node.update(extra)
        return node

    # ------------------------------------------------------------ SVG → diagram-frame
    def diagram(self, svg: El, sid: str, slot: dict) -> dict:
        vb = [float(v) for v in re.split(r"[\s,]+", svg.attrs.get("viewbox", "").strip()) if v] if svg.attrs.get("viewbox") else []
        if len(vb) != 4:
            vb = [0, 0, slot["frame"]["w"], slot["frame"]["h"]]
        vw, vh = vb[2], vb[3]
        # 枠と同じ縦横比の viewBox にして、元の図を中央に置く（縦横の倍率を一致させる）
        fw, fh = slot["frame"]["w"], slot["frame"]["h"]
        if vw / vh > fw / fh:
            nw, nh = vw, vw * fh / fw
        else:
            nw, nh = vh * fw / fh, vh
        ox, oy = (nw - vw) / 2 - vb[0], (nh - vh) / 2 - vb[1]
        frame = {"id": self.nid(f"nd_{sid}_diagram"), "kind": "diagram-frame", "slotId": slot["slotId"], "transform": {**slot["frame"], "rotationDeg": 0},
                 "zIndex": 2, "locked": False, "visible": True, "style": {"fill": "none", "stroke": "none", "strokeWidth": 0},
                 "viewBox": {"w": round(nw, 2), "h": round(nh, 2)}, "nodes": [], "connectors": [],
                 "ledgerFallback": [svg.attrs.get("aria-label")] if svg.attrs.get("aria-label") else [],
                 "provenance": {"authoredBy": "ai", "pinnedProps": [], "humanOverrides": {}}}
        supported = all(isinstance(c, str) and not c.strip() or (isinstance(c, El) and c.tag in ("g", "line", "title", "desc", "defs")) for c in svg.children)
        groups = [c for c in svg.children if isinstance(c, El) and c.tag == "g"]
        if not supported or not groups:
            return self.svg_image(svg, sid, slot)
        rects: dict[str, tuple[float, float, float, float]] = {}
        for g in groups:
            rect = next((c for c in g.children if isinstance(c, El) and c.tag == "rect"), None)
            texts = [c for c in g.children if isinstance(c, El) and c.tag == "text"]
            if rect is None or any(isinstance(c, El) and c.tag not in ("rect", "text") for c in g.children):
                return self.svg_image(svg, sid, slot)
            x, y, w, h = (float(rect.attrs.get(k, 0)) for k in ("x", "y", "width", "height"))
            blocks = [{"type": "p", "styleRole": "labelStrong" if t.attrs.get("font-weight") in ("700", "bold") else "caption", "runs": [{"text": t.text()}]} for t in texts]
            align = "left" if texts and texts[0].attrs.get("text-anchor", "start") == "start" else "center"
            node_id = self.nid(f"nd_{sid}_box")
            frame["nodes"].append({"id": node_id, "kind": "shape", "geometry": "roundRect" if rect.attrs.get("rx") else "rect",
                                   "transform": {"x": round(x + ox, 2), "y": round(y + oy, 2), "w": w, "h": h, "rotationDeg": 0}, "zIndex": len(frame["nodes"]) + 1,
                                   "style": {"fill": _token(rect.attrs.get("fill"), "token:--surface-elevated"), "stroke": _token(rect.attrs.get("stroke"), "token:--border-strong"),
                                             "strokeWidth": float(rect.attrs.get("stroke-width", 1.5))},
                                   "align": align, "autoFit": "warn", "blocks": blocks or [{"type": "p", "runs": [{"text": ""}]}],
                                   "provenance": {"authoredBy": "ai", "pinnedProps": [], "humanOverrides": {}}})
            rects[node_id] = (x + ox, y + oy, w, h)
        for line in (c for c in svg.children if isinstance(c, El) and c.tag == "line"):
            x1, y1, x2, y2 = (float(line.attrs.get(k, 0)) + (ox if k.startswith("x") else oy) for k in ("x1", "y1", "x2", "y2"))
            a = self._touching(rects, x1, y1)
            b = self._touching(rects, x2, y2)
            if a and b and a != b:
                frame["connectors"].append({"id": self.nid(f"cn_{sid}"), "from": {"nodeId": a[0], "anchor": {"side": a[1], "t": 0.5}},
                                            "to": {"nodeId": b[0], "anchor": {"side": b[1], "t": 0.5}}, "routing": "orthogonal", "waypoints": [],
                                            "markerStart": "none", "markerEnd": "arrow" if line.attrs.get("marker-end") else "none",
                                            "style": {"stroke": _token(line.attrs.get("stroke"), "token:--border-strong"), "strokeWidth": float(line.attrs.get("stroke-width", 2)), "dash": "dashed" if line.attrs.get("stroke-dasharray") else "solid"}})
            else:
                self.warnings.append(f"{sid}: 図形どうしを結ばない線は取り込みませんでした ({x1},{y1})-({x2},{y2})")
        return frame

    @staticmethod
    def _touching(rects: dict, px: float, py: float) -> tuple[str, str] | None:
        for nid, (x, y, w, h) in rects.items():
            if x - 2 <= px <= x + w + 2 and y - 2 <= py <= y + h + 2:
                d = {"top": abs(py - y), "bottom": abs(py - (y + h)), "left": abs(px - x), "right": abs(px - (x + w))}
                return nid, min(d, key=d.get)
        return None

    def svg_image(self, svg: El, sid: str, slot: dict) -> dict:
        """規約外の SVG は、:root の色を埋めた画像アセットとして残す（テーマ切替には追従しない）。"""
        src = self._svg_source(svg)
        src = re.sub(r"var\((--[a-z0-9-]+)\)", lambda m: self.root_tokens.get(m.group(1), "currentColor"), src)
        if "xmlns=" not in src[:200]:
            src = src.replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"', 1)
        aid = self.nid(f"img_{sid}")
        self.assets[aid] = {"mime": "image/svg+xml", "dataUri": "data:image/svg+xml;base64," + base64.b64encode(src.encode("utf-8")).decode("ascii")}
        self.warnings.append(f"{sid}: 図解の規約外の SVG を画像として取り込みました（テーマ切替の色には追従しません）")
        return {"id": self.nid(f"nd_{sid}_image"), "kind": "image", "slotId": slot["slotId"], "mediaId": aid, "alt": svg.attrs.get("aria-label", ""),
                "transform": {**slot["frame"], "rotationDeg": 0}, "zIndex": 2, "locked": False, "visible": True,
                "provenance": {"authoredBy": "ai", "pinnedProps": [], "humanOverrides": {}}}

    def _svg_source(self, svg: El) -> str:
        """元の HTML から SVG の範囲をそのまま切り出す（markerWidth などの大文字小文字を保つ）。XML として読めなければ木から組み立て直す。"""
        if svg.start is not None and svg.end:
            raw = self.text[svg.start:svg.end]
            raw = re.sub(r"&(?!#\d+;|#x[0-9a-fA-F]+;|[A-Za-z][A-Za-z0-9]*;)", "&amp;", raw)
            raw = re.sub(r"&([A-Za-z][A-Za-z0-9]*);", lambda m: m.group(0) if m.group(1) in XML_ENTITIES
                         else "".join(f"&#{ord(ch)};" for ch in html.unescape(m.group(0))) if html.unescape(m.group(0)) != m.group(0) else f"&amp;{m.group(1)};", raw)
            try:
                ET.fromstring(raw.replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"', 1) if "xmlns=" not in raw[:200] else raw)
                return raw
            except ET.ParseError:
                pass
        return self._serialize(svg)

    def _serialize(self, el: El) -> str:
        attrs = "".join(f' {k}="{compile_deck.esc(v)}"' for k, v in el.attrs.items())
        if el.tag == "svg" and "viewbox" in el.attrs:
            attrs = attrs.replace(" viewbox=", " viewBox=")
        inner = "".join(compile_deck.esc(c) if isinstance(c, str) else self._serialize(c) for c in el.children)
        return f"<{el.tag}{attrs}>{inner}</{el.tag}>"

    # ------------------------------------------------------------ スライド
    def slide(self, sec: El, layouts: dict, index: int) -> dict:
        sid = f"sl_{index:02d}"
        sec_id = sec.attrs.get("data-section-id") or f"sec-{index:02d}"
        has = lambda pred: sec.find(pred)  # noqa: E731
        kicker = has(lambda e: "slide-kicker" in e.cls())
        footer = has(lambda e: e.tag == "footer" or "slide-footer" in e.cls())
        footer_text = ""
        if footer:
            spans = [c for c in footer.children if isinstance(c, El)]
            footer_text = spans[0].text() if spans else footer.text()
        h1 = has(lambda e: e.tag == "h1")
        title = h1 or has(lambda e: e.tag == "h2")
        body_root = has(lambda e: "slide-body" in e.cls()) or sec
        self.use(kicker, footer, title)
        flow = ("p", "ul", "ol", "blockquote", "pre", "h3", "h4", "h5", "h6")
        # まだ使っていない本文要素（リストの中の段落は親のリストと一緒に写す）
        free = lambda root, *skip: [e for e in root.find_all(lambda e: e.tag in flow and not _inside_list(e) and not any(_inside(e, k) for k in skip)) if not self.covered(e)]  # noqa: E731
        nodes: list[dict] = []
        if h1:
            ly = layouts["ly_cover"]
        elif has(lambda e: "slide-kpis" in e.cls() or "kpi-card" in e.cls()):
            ly = layouts["ly_kpi_strip"]
        elif has(lambda e: e.tag == "svg"):
            ly = layouts["ly_visual_split"]
        elif has(lambda e: "slide-cols" in e.cls()):
            ly = layouts["ly_two_column"]
        elif has(lambda e: e.tag == "table"):
            ly = layouts["ly_table_matrix"]
        else:
            ly = layouts["ly_statement"]
        slots = {p["slotId"]: p for p in ly["placeholders"]}
        if kicker:
            nodes.append(self.text_node(sid, slots["kicker"], [{"type": "p", "runs": kicker.runs()}]))
        if title:
            nodes.append(self.text_node(sid, slots["title"], [{"type": "p", "runs": title.runs()}]))
        lid = ly["layoutId"]
        if lid == "ly_cover":
            lead = has(lambda e: "slide-lead" in e.cls())
            self.use(lead)
            if lead:
                nodes.append(self.text_node(sid, slots["lead"], [{"type": "p", "runs": lead.runs()}]))
            if footer_text:
                nodes.append(self.text_node(sid, slots["meta"], [{"type": "p", "runs": [{"text": footer_text}]}]))
                footer_text = ""
        elif lid == "ly_kpi_strip":
            cards = sec.find_all(lambda e: "kpi-card" in e.cls() or "kpi-cell" in e.cls())
            self.use(*cards[:4])
            for card in cards[:4]:
                get = lambda *names: next((e.text() for e in card.find_all(lambda e: e.cls() & set(names))), "")  # noqa: E731
                nodes.append({"id": self.nid(f"nd_{sid}_kpi"), "kind": "kpi-card", "slotId": "kpis", "transform": {**slots["kpis"]["frame"], "rotationDeg": 0},
                              "zIndex": 1, "locked": False, "visible": True, "label": get("kpi-label"), "value": get("kpi-num", "kpi-value"),
                              "delta": get("kpi-delta"), "description": get("kpi-desc"), "emphasisToken": "token:--accent",
                              "provenance": {"authoredBy": "ai", "pinnedProps": [], "humanOverrides": {}}})
            rest = free(body_root, "kpi-card", "kpi-cell")
            if rest:
                nodes.append(self.text_node(sid, slots["note"], self.blocks_of(rest)))
        elif lid == "ly_visual_split":
            svg = sec.find(lambda e: e.tag == "svg")
            self.use(svg)
            nodes.append(self.diagram(svg, sid, slots["visual"]))
            body = free(body_root, "svg")
            nodes.append(self.text_node(sid, slots["body"], self.blocks_of(body), constraints={"sizingX": "fill", "sizingY": "hug"}))
        elif lid == "ly_two_column":
            cols = [c for c in has(lambda e: "slide-cols" in e.cls()).children if isinstance(c, El)]
            for col, slot in zip(cols[:2], ("primary", "secondary")):
                parts = free(col)
                nodes.append(self.text_node(sid, slots[slot], self.blocks_of(parts)))
        elif lid == "ly_table_matrix":
            table = has(lambda e: e.tag == "table")
            self.use(table)
            head = [th.text() for th in table.find_all(lambda e: e.tag == "th" and _inside(e, "thead"))]
            body_rows = [[td.text() for td in tr.find_all(lambda e: e.tag in ("td", "th"))] for tr in table.find_all(lambda e: e.tag == "tr" and not _inside(e, "thead"))]
            if not head and body_rows:
                head, body_rows = body_rows[0], body_rows[1:]
            width = max([len(head)] + [len(r) for r in body_rows]) or 1
            head = (head + [""] * width)[:width]
            cols = [{"key": f"c{i + 1}", "label": h or f"列 {i + 1}", "widthRatio": round(1 / width, 4),
                     **({"numeric": True} if body_rows and all(re.fullmatch(r"[-+]?[\d,.]+%?", r[i] if i < len(r) else "x") for r in body_rows) else {})} for i, h in enumerate(head)]
            nodes.append({"id": self.nid(f"nd_{sid}_table"), "kind": "table", "slotId": "table", "transform": {**slots["table"]["frame"], "rotationDeg": 0}, "zIndex": 2,
                          "locked": False, "visible": True, "mobile": "stack-cards", "columns": cols, "rows": [(r + [""] * width)[:width] for r in body_rows],
                          "provenance": {"authoredBy": "ai", "pinnedProps": [], "humanOverrides": {}}})
            rest = free(body_root, "table")
            if rest:
                nodes.append(self.text_node(sid, slots["note"], self.blocks_of(rest)))
        else:
            paras = free(body_root)
            if paras:
                nodes.append(self.text_node(sid, slots["statement"], self.blocks_of(paras[:1])))
                if paras[1:]:
                    nodes.append(self.text_node(sid, slots["evidence"], self.blocks_of(paras[1:])))
        self.report_unused(sec, sid)
        return {"slideId": sid, "sectionId": sec_id if S.SECTION_ID_RE.match(sec_id) else f"sec-{index:02d}", "layoutId": lid, "hidden": False,
                "footerText": footer_text, "chromeOverrides": {}, "nodes": nodes, "connectors": [], "fragments": [],
                "speakerNotes": {"markdown": "", "estimatedSeconds": 0}}

    def run(self, data_dir: Path | None = None) -> dict:
        manifest = S.extract_manifest(self.text) or {}
        if manifest.get("schemaVersion") == S.IR_VERSION:
            raise ValueError("すでに v2.0 の html-deck です")
        article = self.tree.root.find(lambda e: e.tag == "article" and e.attrs.get("data-doc-type"))
        if not article or article.attrs.get("data-doc-type") != "html-deck":
            raise ValueError("data-doc-type=\"html-deck\" の article が見つかりません（v1.0 の html-deck だけを取り込めます）")
        theme = article.attrs.get("data-theme") or manifest.get("theme") or "editorial-quiet"
        title_el = self.tree.root.find(lambda e: e.tag == "title")
        ir = S.empty_deck(self.nid("dk_imported"), manifest.get("title") or (title_el.text() if title_el else "imported deck"), theme, manifest.get("createdAt") or "")
        ir["meta"]["revision"] = manifest.get("revision", "v1")
        try:
            base = compile_deck.load_theme_tokens(theme, data_dir)
        except ValueError:
            self.warnings.append(f"テーマ {theme!r} が見つからないため editorial-quiet に切り替えました")
            theme = ir["meta"]["theme"] = "editorial-quiet"
            base = compile_deck.load_theme_tokens(theme, data_dir)
        ir["meta"]["tokenOverrides"] = {k: v for k, v in sorted(self.root_tokens.items()) if k in S.SWAPPABLE_TOKENS and base.get(k) != v and not S.validate_token_value(v)}
        layouts = {ly["layoutId"]: ly for ly in ir["layouts"]}
        sections = article.find_all(lambda e: e.tag == "section" and ("slide" in e.cls() or "data-slide-index" in e.attrs))
        ir["slides"] = [self.slide(sec, layouts, i + 1) for i, sec in enumerate(sections)]
        ir["assets"] = self.assets
        S.ensure_valid(ir)
        return ir


def _inside(el: El, tag_or_cls: str) -> bool:
    cur = el.parent
    while cur is not None:
        if cur.tag == tag_or_cls or tag_or_cls in cur.cls():
            return True
        cur = cur.parent
    return False


def _inside_list(el: El) -> bool:
    return _inside(el, "li")


def _is_ancestor(anc: El, el: El) -> bool:
    cur = el.parent
    while cur is not None:
        if cur is anc:
            return True
        cur = cur.parent
    return False


def _raw_text(el: El) -> str:
    """pre の中身を、改行と字下げを保ったまま取り出す。"""
    return "".join(c if isinstance(c, str) else _raw_text(c) for c in el.children)


def import_v1(text: str, data_dir: Path | None = None) -> tuple[dict, list[str]]:
    imp = Importer(text)
    return imp.run(data_dir), imp.warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="v1.0 の html-deck を Deck IR v2.0 の html-deck へ取り込む")
    parser.add_argument("source", help="v1.0 の html-deck HTML")
    parser.add_argument("-o", "--out", required=True, help="出力する v2.0 HTML（元ファイルは上書きしない）")
    parser.add_argument("--json", action="store_true", help="IR と警告を JSON で出力する")
    args = parser.parse_args(argv)
    src = Path(args.source).expanduser()
    out = Path(args.out).expanduser()
    if out.resolve() == src.resolve():
        print("error: 出力先は元ファイルと別のパスにしてください", file=sys.stderr)
        return 1
    try:
        ir, warnings = import_v1(src.read_text(encoding="utf-8"))
        compile_deck.compile_to_file(ir, out)
    except S.DeckIrError as exc:
        print(f"error: 取り込んだ IR がスキーマに違反します: {exc.errors[:5]}", file=sys.stderr)
        return 1
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"ok": True, "out": str(out), "slides": len(ir["slides"]), "warnings": warnings}, ensure_ascii=False, indent=2))
    else:
        print(f"imported: {out} ({len(ir['slides'])} slides)")
        for w in warnings:
            print(f"warning: {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
