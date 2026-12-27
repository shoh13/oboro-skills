#!/usr/bin/env python3
"""Deck IR v2.0 → .pptx（PresentationML）の片方向エクスポータ（標準ライブラリのみ）。

- 論理 1280x720 px を 16:9 標準の 12192000x6858000 EMU（1px = 9525 EMU）へ写す。
- 色は token:--* をテーマのトークン値（+ tokenOverrides）で解決して srgbClr にする。
- diagram-frame は viewBox を子座標系に持つグループ図形、チャートは compile_deck と同じ
  deck_chart のプリミティブから図形群、コネクタは deck_geometry の経路から自由曲線にする。
- 表は a:tbl、画像は p:pic、発表者ノートはノートページ、hidden: true のスライドは show="0" で出す。
- .pptx の再取り込みは対象外（片方向）。日本語組版（palt・ぶら下げ）は PowerPoint 側で完全には一致しない。

使い方:
  python3 export_pptx.py <deck.html | deck-ir.json> -o <out.pptx>
"""

from __future__ import annotations

import argparse
import base64
import io
import re
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import compile_deck  # noqa: E402
import deck_chart as C  # noqa: E402
import deck_geometry as G  # noqa: E402
import deck_schema as S  # noqa: E402

EMU = 9525
SLIDE_W, SLIDE_H = 1280 * EMU, 720 * EMU
NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PATTERN_PRESET = {"hatch": "wdUpDiag", "dots": "pct25", "cross": "smGrid"}
DASH = {"dashed": "dash", "dotted": "sysDot"}
GEOM = {"rect": "rect", "roundRect": "roundRect", "ellipse": "ellipse", "diamond": "diamond", "pill": "roundRect"}


def emu(v: float) -> int:
    return int(round(float(v) * EMU))


# XML 1.0 で書けない制御文字。残すとパーツ全体が XML として解析できなくなる
XML_INVALID_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def x(text: object) -> str:
    return escape(XML_INVALID_RE.sub("", str(text)), {'"': "&quot;"})


class Ctx:
    def __init__(self, ir: dict, tokens: dict[str, str]):
        self.ir = ir
        self.tokens = {**tokens, **(ir["meta"].get("tokenOverrides") or {})}
        self.next_id = 2
        self.media: list[tuple[str, bytes, str]] = []
        self.rels: list[tuple[str, str, str]] = []

    def sid(self) -> int:
        self.next_id += 1
        return self.next_id

    def color(self, ref: str | None, fallback: str = "000000") -> str | None:
        if not ref or ref == "none":
            return None
        m = S.TOKEN_REF_RE.match(ref)
        val = self.tokens.get(m.group(1), "") if m else ""
        hx = re.fullmatch(r"\s*#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\s*", val)
        if not hx:
            return fallback
        h = hx.group(1)
        return (h if len(h) == 6 else "".join(c * 2 for c in h)).upper()

    def font(self, ref: str | None) -> str:
        m = S.TOKEN_REF_RE.match(ref or "")
        stack = self.tokens.get(m.group(1) if m else "--font-body", "")
        first = stack.split(",")[0].strip().strip("\"'") if stack else ""
        return first or "Yu Gothic"


def fill_xml(ctx: Ctx, ref: str | None, pattern: str | None = None, alpha: float | None = None) -> str:
    c = ctx.color(ref)
    if c is None:
        return "<a:noFill/>"
    if pattern:
        bg = ctx.color("token:--surface-elevated", "FFFFFF")
        return f'<a:pattFill prst="{PATTERN_PRESET.get(pattern, "pct25")}"><a:fgClr><a:srgbClr val="{c}"/></a:fgClr><a:bgClr><a:srgbClr val="{bg}"/></a:bgClr></a:pattFill>'
    a = f'<a:alpha val="{int(alpha * 100000)}"/>' if alpha is not None else ""
    return f'<a:solidFill><a:srgbClr val="{c}">{a}</a:srgbClr></a:solidFill>'


def line_xml(ctx: Ctx, ref: str | None, width: float = 1, dash: str | None = None, head: str | None = None, tail: str | None = None) -> str:
    c = ctx.color(ref)
    if c is None:
        return "<a:ln><a:noFill/></a:ln>"
    d = f'<a:prstDash val="{dash}"/>' if dash else ""
    ends = ""
    if head:
        ends += f'<a:headEnd type="{head}"/>'
    if tail:
        ends += f'<a:tailEnd type="{tail}"/>'
    return f'<a:ln w="{emu(width)}"><a:solidFill><a:srgbClr val="{c}"/></a:solidFill>{d}{ends}</a:ln>'


def xfrm(r: G.Rect, rot: float = 0, tag: str = "a:xfrm") -> str:
    rot_attr = f' rot="{int(rot * 60000)}"' if rot else ""
    return f'<{tag}{rot_attr}><a:off x="{emu(r.x)}" y="{emu(r.y)}"/><a:ext cx="{emu(max(r.w, 0.5))}" cy="{emu(max(r.h, 0.5))}"/></{tag}>'


def run_xml(ctx: Ctx, text: str, spec: dict, bold: bool = False, italic: bool = False, scale: float = 1.0) -> str:
    size = int(round(spec.get("size", 17) * scale * 0.75 * 100))
    ink = ctx.color(spec.get("ink"), "222222") or "222222"
    face = x(ctx.font(spec.get("font")))
    b = ' b="1"' if bold or spec.get("weight", 400) >= 600 else ""
    i = ' i="1"' if italic else ""
    return (f'<a:r><a:rPr lang="ja-JP" altLang="en-US" sz="{size}"{b}{i} dirty="0"><a:solidFill><a:srgbClr val="{ink}"/></a:solidFill>'
            f'<a:latin typeface="{face}"/><a:ea typeface="{face}"/></a:rPr><a:t>{x(text)}</a:t></a:r>')


def paras_xml(ctx: Ctx, node: dict, master: dict, align: str, scale: float = 1.0) -> str:
    algn = {"left": "l", "center": "ctr", "right": "r"}.get(align, "l")
    out = []
    for block in node.get("blocks", []) or []:
        spec = G.typography(master, block.get("styleRole") or node.get("role"))
        lh = int(spec.get("leading", 1.5) * 100000 * 0.85)
        if block.get("type") in ("bulletList", "numberList"):
            bu = '<a:buFont typeface="Arial"/><a:buChar char="•"/>' if block["type"] == "bulletList" else '<a:buAutoNum type="arabicPeriod"/>'
            for item in block.get("items", []):
                runs = "".join(run_xml(ctx, r.get("text", ""), spec, r.get("bold", False), r.get("italic", False), scale) for r in item.get("runs", []))
                out.append(f'<a:p><a:pPr marL="{emu(22)}" indent="-{emu(18)}" algn="{algn}"><a:lnSpc><a:spcPct val="{lh}"/></a:lnSpc><a:spcBef><a:spcPts val="400"/></a:spcBef>{bu}</a:pPr>{runs}</a:p>')
        else:
            runs = "".join(run_xml(ctx, r.get("text", ""), spec, r.get("bold", False), r.get("italic", False), scale) for r in block.get("runs", []))
            out.append(f'<a:p><a:pPr algn="{algn}"><a:lnSpc><a:spcPct val="{lh}"/></a:lnSpc><a:buNone/></a:pPr>{runs or "<a:endParaRPr/>"}</a:p>')
    return "".join(out) or "<a:p><a:endParaRPr/></a:p>"


def sp_xml(ctx: Ctx, name: str, r: G.Rect, geom: str, fill: str, line: str, body: str = "", anchor: str = "t", rot: float = 0, txbox: bool = False, autofit: str = "") -> str:
    sid = ctx.sid()
    tx = (f'<p:txBody><a:bodyPr wrap="square" lIns="{emu(4)}" tIns="{emu(2)}" rIns="{emu(4)}" bIns="{emu(2)}" anchor="{anchor}" rtlCol="0">{autofit}</a:bodyPr>'
          f"<a:lstStyle/>{body}</p:txBody>") if body else ""
    nv = '<p:cNvSpPr txBox="1"/>' if txbox else "<p:cNvSpPr/>"
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="{x(name)}"/>{nv}<p:nvPr/></p:nvSpPr>'
            f'<p:spPr>{xfrm(r, rot)}<a:prstGeom prst="{geom}"><a:avLst/></a:prstGeom>{fill}{line}</p:spPr>{tx}</p:sp>')


def path_xml(ctx: Ctx, name: str, points: list[tuple[float, float]], line: str, fill: str = "<a:noFill/>", closed: bool = False) -> str:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    bx, by = min(xs), min(ys)
    w, h = max(max(xs) - bx, 0.5), max(max(ys) - by, 0.5)
    pts = "".join(
        f'<a:{"moveTo" if i == 0 else "lnTo"}><a:pt x="{emu(px - bx)}" y="{emu(py - by)}"/></a:{"moveTo" if i == 0 else "lnTo"}>'
        for i, (px, py) in enumerate(points)
    )
    close = "<a:close/>" if closed else ""
    sid = ctx.sid()
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="{x(name)}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr>{xfrm(G.Rect(bx, by, w, h))}'
            f'<a:custGeom><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/><a:pathLst><a:path w="{emu(w)}" h="{emu(h)}">{pts}{close}</a:path></a:pathLst></a:custGeom>'
            f"{fill}{line}</p:spPr></p:sp>")


def text_box(ctx: Ctx, text: str, x0: float, y0: float, size: float, anchor: str, ink: str | None, bold: bool = False, mono: bool = False) -> str:
    """SVG の text（ベースライン基準・text-anchor）を同じ位置のテキストボックスにする。"""
    w = G.text_width(text, size) + 8
    left = x0 - (w / 2 if anchor == "middle" else w if anchor == "end" else 0)
    r = G.Rect(left, y0 - size * 1.05, w, size * 1.45)
    spec = {"size": size, "weight": 700 if bold else 400, "ink": ink or "token:--ink-secondary", "font": "token:--font-mono" if mono else "token:--font-body"}
    algn = {"middle": "ctr", "end": "r"}.get(anchor, "l")
    sid = ctx.sid()
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="label"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr>{xfrm(r)}<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
            f'<p:txBody><a:bodyPr wrap="none" lIns="0" tIns="0" rIns="0" bIns="0" anchor="ctr"/><a:lstStyle/><a:p><a:pPr algn="{algn}"/>{run_xml(ctx, text, spec)}</a:p></p:txBody></p:sp>')


def prims_xml(ctx: Ctx, prims: list[dict], ox: float, oy: float) -> str:
    out = []
    for p in prims:
        t = p["t"]
        if t == "rect":
            out.append(sp_xml(ctx, "chart-rect", G.Rect(ox + p["x"], oy + p["y"], max(p["w"], 0.5), max(p["h"], 0.5)), "rect",
                              fill_xml(ctx, p.get("fill"), p.get("pattern")), line_xml(ctx, p.get("stroke"), 0.75)))
        elif t == "line":
            out.append(path_xml(ctx, "chart-line", [(ox + p["x1"], oy + p["y1"]), (ox + p["x2"], oy + p["y2"])],
                                line_xml(ctx, p["stroke"], p.get("width", 1), "dash" if p.get("dash") else None)))
        elif t == "polyline":
            out.append(path_xml(ctx, "chart-series", [(ox + a, oy + b) for a, b in p["points"]], line_xml(ctx, p["stroke"], p.get("width", 2), "dash" if p.get("dash") else None)))
        elif t == "polygon":
            out.append(path_xml(ctx, "chart-area", [(ox + a, oy + b) for a, b in p["points"]], "<a:ln><a:noFill/></a:ln>", fill_xml(ctx, p["fill"], alpha=p.get("opacity", 0.2)), True))
        elif t == "circle":
            r = p["r"]
            out.append(sp_xml(ctx, "chart-point", G.Rect(ox + p["cx"] - r, oy + p["cy"] - r, 2 * r, 2 * r), "ellipse", fill_xml(ctx, p.get("fill")), line_xml(ctx, p.get("stroke"), 1.5)))
        elif t == "text":
            out.append(text_box(ctx, p["text"], ox + p["x"], oy + p["y"], p["size"], p.get("anchor", "start"), p.get("fill"), p.get("weight", 400) >= 600))
    return "".join(out)


def group_xml(ctx: Ctx, name: str, r: G.Rect, child_w: float, child_h: float, inner: str) -> str:
    sid = ctx.sid()
    return (f'<p:grpSp><p:nvGrpSpPr><p:cNvPr id="{sid}" name="{x(name)}"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm>'
            f'<a:off x="{emu(r.x)}" y="{emu(r.y)}"/><a:ext cx="{emu(r.w)}" cy="{emu(r.h)}"/><a:chOff x="0" y="0"/><a:chExt cx="{emu(child_w)}" cy="{emu(child_h)}"/></a:xfrm></p:grpSpPr>{inner}</p:grpSp>')


def connector_shapes(ctx: Ctx, cn: dict, route: dict, ox: float = 0, oy: float = 0) -> str:
    st = cn.get("style", {}) or {}
    head = {"arrow": "triangle", "dot": "oval"}.get(cn.get("markerStart", "none"))
    tail = {"arrow": "triangle", "dot": "oval"}.get(cn.get("markerEnd", "arrow"))
    pts = [(ox + a, oy + b) for a, b in route["points"]]
    out = path_xml(ctx, f"connector {cn['id']}", pts, line_xml(ctx, st.get("stroke", "token:--border-strong"), st.get("strokeWidth", 2), DASH.get(st.get("dash", "solid")), head, tail))
    if route.get("label"):
        lb = route["label"]
        out += text_box(ctx, lb["text"], ox + lb["x"], oy + lb["y"] + 13 * 0.36, 13, "start", "token:--ink-secondary", mono=True)
    return out


def node_xml(ctx: Ctx, node: dict, rect: G.Rect, master: dict, rects: dict[str, G.Rect]) -> str:
    kind = node["kind"]
    rot = (node.get("transform") or {}).get("rotationDeg", 0) or 0
    name = f"{kind} {node['id']}"
    if kind == "text":
        autofit = "<a:normAutofit/>" if node.get("autoFit") == "shrink-text" else ""
        valign = {"middle": "ctr", "bottom": "b"}.get(node.get("valign", "top"), "t")
        return sp_xml(ctx, name, rect, "rect", "<a:noFill/>", "<a:ln><a:noFill/></a:ln>", paras_xml(ctx, node, master, node.get("align", "left")), valign, rot, True, autofit)
    if kind == "shape":
        st = node.get("style", {}) or {}
        return sp_xml(ctx, name, rect, GEOM.get(node.get("geometry", "rect"), "rect"), fill_xml(ctx, st.get("fill", "token:--surface-elevated")),
                      line_xml(ctx, st.get("stroke", "token:--border-strong"), st.get("strokeWidth", 1.5)), paras_xml(ctx, node, master, node.get("align", "center")), "ctr", rot)
    if kind == "diagram-frame":
        vb = node.get("viewBox") or {"w": rect.w, "h": rect.h}
        st = node.get("style", {}) or {}
        inner = [sp_xml(ctx, "frame-bg", G.Rect(0, 0, vb["w"], vb["h"]), "rect", fill_xml(ctx, st.get("fill")), line_xml(ctx, st.get("stroke"), st.get("strokeWidth", 1)))]
        children = sorted((c for c in node.get("nodes", []) if c.get("visible", True) is not False), key=lambda c: c.get("zIndex", 1))
        for c in children:
            inner.append(node_xml(ctx, c, rects[c["id"]], master, rects))
        for cn in node.get("connectors", []) or []:
            inner.append(connector_shapes(ctx, cn, G.route_connector(cn, rects, [c["id"] for c in children], G.Rect(0, 0, float(vb["w"]), float(vb["h"])))))
        fs, fx, fy = G.frame_fit(rect, vb)
        return group_xml(ctx, name, G.Rect(fx, fy, vb["w"] * fs, vb["h"] * fs), vb["w"], vb["h"], "".join(inner))
    if kind == "chart":
        res = C.chart_primitives(node["spec"], rect.w, rect.h)
        return group_xml(ctx, name, rect, rect.w, rect.h, prims_xml(ctx, res["prims"], 0, 0))
    if kind == "kpi-card":
        cap = G.typography(master, "caption")
        body = G.typography(master, "body")
        paras = [f'<a:p>{run_xml(ctx, node["label"], cap)}</a:p>',
                 f'<a:p>{run_xml(ctx, node["value"], {"size": node.get("valueSize", 44), "weight": 700, "ink": "token:--ink-primary", "font": "token:--font-display"})}</a:p>']
        if node.get("delta"):
            paras.append(f'<a:p>{run_xml(ctx, node["delta"], {**cap, "weight": 700, "ink": node.get("emphasisToken", "token:--accent")})}</a:p>')
        if node.get("description"):
            paras.append(f'<a:p>{run_xml(ctx, node["description"], body, scale=0.9)}</a:p>')
        bar = sp_xml(ctx, "kpi-accent", G.Rect(rect.x, rect.y, rect.w, 3), "rect", fill_xml(ctx, node.get("emphasisToken", "token:--accent")), "<a:ln><a:noFill/></a:ln>")
        return sp_xml(ctx, name, rect, "rect", fill_xml(ctx, "token:--surface-subtle"), "<a:ln><a:noFill/></a:ln>", "".join(paras), "t") + bar
    if kind == "table":
        cols = node["columns"]
        spec = {**G.typography(master, "body"), "size": G.typography(master, "body")["size"] - 2}
        head_spec = {**G.typography(master, "caption"), "weight": 700}
        grid = "".join(f'<a:gridCol w="{emu(rect.w * c.get("widthRatio", 1 / len(cols)))}"/>' for c in cols)
        row_h = emu(min(48, rect.h / (len(node["rows"]) + 1)))

        def cell(text: str, sp: dict, align: str) -> str:
            return (f'<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:pPr algn="{align}"/>{run_xml(ctx, text, sp)}</a:p></a:txBody>'
                    f'<a:tcPr marL="{emu(8)}" marR="{emu(8)}" marT="{emu(4)}" marB="{emu(4)}"><a:lnB w="{emu(1)}"><a:solidFill><a:srgbClr val="{ctx.color("token:--border-subtle", "CCCCCC")}"/></a:solidFill></a:lnB></a:tcPr></a:tc>')

        rows = [f'<a:tr h="{row_h}">' + "".join(cell(c.get("label", c["key"]), head_spec, "l") for c in cols) + "</a:tr>"]
        for row in node["rows"]:
            rows.append(f'<a:tr h="{row_h}">' + "".join(cell("" if v is None else str(v), spec, "r" if c.get("numeric") else "l") for c, v in zip(cols, row)) + "</a:tr>")
        sid = ctx.sid()
        return (f'<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="{sid}" name="{x(name)}"/><p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>'
                f'{xfrm(rect, tag="p:xfrm")}<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table"><a:tbl><a:tblPr firstRow="1"/><a:tblGrid>{grid}</a:tblGrid>{"".join(rows)}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>')
    if kind == "image":
        asset = ctx.ir["assets"][node["mediaId"]]
        m = re.match(r"data:(image/(png|jpeg|gif|webp));base64,(.*)$", asset["dataUri"], re.S)
        if not m:
            # shortcut: SVG 画像は PowerPoint が PNG の代替画像を要求するため、代替テキスト付きの枠で出す。ラスタライザを同梱するときに差し替える
            return sp_xml(ctx, name, rect, "rect", "<a:noFill/>", line_xml(ctx, "token:--border-subtle"), f'<a:p>{run_xml(ctx, node.get("alt") or "画像", G.typography(master, "caption"))}</a:p>', "ctr")
        ext = {"jpeg": "jpg"}.get(m.group(2), m.group(2))
        media_name = f"image{len(ctx.media) + 1}.{ext}"
        ctx.media.append((media_name, base64.b64decode(m.group(3)), m.group(1)))
        rid = f"rId{len(ctx.rels) + 2}"
        ctx.rels.append((rid, f"{REL}/image", f"../media/{media_name}"))
        sid = ctx.sid()
        return (f'<p:pic><p:nvPicPr><p:cNvPr id="{sid}" name="{x(name)}" descr="{x(node.get("alt", ""))}"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
                f'<p:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr>{xfrm(rect, rot)}<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>')
    if kind == "group":
        children = sorted((c for c in node.get("nodes", []) if c.get("visible", True) is not False), key=lambda c: c.get("zIndex", 1))
        inner = "".join(node_xml(ctx, c, G.Rect(rects[c["id"]].x - rect.x, rects[c["id"]].y - rect.y, rects[c["id"]].w, rects[c["id"]].h), master, rects) for c in children)
        return group_xml(ctx, name, rect, rect.w, rect.h, inner)
    return ""


def slide_xml(ctx: Ctx, slide: dict, index: int, count: int) -> str:
    sctx = compile_deck.SlideCtx(ctx.ir, slide, index, count, None)
    master = sctx.master
    shapes = []
    hidden = set(sctx.layout.get("hideChrome", []))
    overrides = slide.get("chromeOverrides", {}) or {}
    values = {"slideFooter": slide.get("footerText") or ctx.ir["meta"].get("title", ""), "slideIndex": str(index), "slideCount": str(count),
              "slideIndexPadded": f"{index:02d}" if index else "--", "slideCountPadded": f"{count:02d}", "deckTitle": ctx.ir["meta"].get("title", ""), "date": ctx.ir["meta"].get("date", "")}
    for ch in master.get("chrome", []):
        ov = overrides.get(ch["chromeId"], {}) or {}
        if (ch["chromeId"] in hidden and ov.get("visible") is not True) or ov.get("visible") is False:
            continue
        r = G.rect_of(ch["frame"])
        if ch.get("kind") in ("bar", "rule"):
            shapes.append(sp_xml(ctx, ch["chromeId"], r, "rect", fill_xml(ctx, ch.get("fill", "token:--border-subtle")), "<a:ln><a:noFill/></a:ln>"))
        elif ch.get("kind") == "template-text":
            text = ov.get("template", ch.get("template", ""))
            for k, v in values.items():
                text = text.replace("{{" + k + "}}", v)
            node = {"role": ch.get("role", "caption"), "blocks": [{"type": "p", "runs": [{"text": text}]}]}
            shapes.append(sp_xml(ctx, ch["chromeId"], r, "rect", "<a:noFill/>", "<a:ln><a:noFill/></a:ln>", paras_xml(ctx, node, master, ch.get("align", "left")), "t", txbox=True))
    nodes = sorted((n for n in slide.get("nodes", []) if n.get("visible", True) is not False), key=lambda n: n.get("zIndex", 1))
    for n in nodes:
        shapes.append(node_xml(ctx, n, sctx.rects[n["id"]], master, sctx.rects))
    for cn in slide.get("connectors", []) or []:
        shapes.append(connector_shapes(ctx, cn, G.route_connector(cn, sctx.rects, [n["id"] for n in nodes], G.Rect(0, 0, 1280, 720))))
    bg = ctx.color(master.get("background", "token:--surface-elevated"), "FFFFFF")
    show = ' show="0"' if slide.get("hidden") else ""
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:sld {NS}{show}><p:cSld><p:bg><p:bgPr><a:solidFill><a:srgbClr val="{bg}"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>'
            f'<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            f'{"".join(shapes)}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>')


def theme_xml(ctx: Ctx) -> str:
    c = lambda t, d: ctx.color(f"token:{t}", d)  # noqa: E731
    font = x(ctx.font("token:--font-body"))
    head = x(ctx.font("token:--font-display"))
    fills = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>' * 3
    lines = '<a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>' * 3
    effects = "<a:effectStyle><a:effectLst/></a:effectStyle>" * 3
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="shitate">'
            f'<a:themeElements><a:clrScheme name="shitate">'
            f'<a:dk1><a:srgbClr val="{c("--ink-primary", "111111")}"/></a:dk1><a:lt1><a:srgbClr val="{c("--surface-elevated", "FFFFFF")}"/></a:lt1>'
            f'<a:dk2><a:srgbClr val="{c("--ink-secondary", "333333")}"/></a:dk2><a:lt2><a:srgbClr val="{c("--surface-subtle", "EEEEEE")}"/></a:lt2>'
            f'<a:accent1><a:srgbClr val="{c("--accent", "1F5FBF")}"/></a:accent1><a:accent2><a:srgbClr val="{c("--border-strong", "111111")}"/></a:accent2>'
            f'<a:accent3><a:srgbClr val="{c("--status-positive", "1F7A4A")}"/></a:accent3><a:accent4><a:srgbClr val="{c("--status-caution", "9A5B00")}"/></a:accent4>'
            f'<a:accent5><a:srgbClr val="{c("--ink-muted", "666666")}"/></a:accent5><a:accent6><a:srgbClr val="{c("--border-subtle", "CCCCCC")}"/></a:accent6>'
            f'<a:hlink><a:srgbClr val="{c("--accent", "1F5FBF")}"/></a:hlink><a:folHlink><a:srgbClr val="{c("--ink-muted", "666666")}"/></a:folHlink></a:clrScheme>'
            f'<a:fontScheme name="shitate"><a:majorFont><a:latin typeface="{head}"/><a:ea typeface="{head}"/><a:cs typeface=""/></a:majorFont>'
            f'<a:minorFont><a:latin typeface="{font}"/><a:ea typeface="{font}"/><a:cs typeface=""/></a:minorFont></a:fontScheme>'
            f'<a:fmtScheme name="shitate"><a:fillStyleLst>{fills}</a:fillStyleLst><a:lnStyleLst>{lines}</a:lnStyleLst>'
            f'<a:effectStyleLst>{effects}</a:effectStyleLst><a:bgFillStyleLst>{fills}</a:bgFillStyleLst></a:fmtScheme></a:themeElements>'
            '<a:objectDefaults/><a:extraClrSchemeLst/></a:theme>')


EMPTY_TREE = ('<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
              '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>{}</p:spTree>')
CLR_MAP = '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'


def _rels(items: list[tuple[str, str, str]]) -> str:
    body = "".join(f'<Relationship Id="{i}" Type="{t}" Target="{x(target)}"/>' for i, t, target in items)
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{body}</Relationships>'


def _notes_xml(ctx: Ctx, slide: dict) -> str:
    text = ((slide.get("speakerNotes") or {}).get("markdown") or "").strip()
    paras = "".join(f'<a:p><a:r><a:rPr lang="ja-JP" sz="1200"/><a:t>{x(line)}</a:t></a:r></a:p>' for line in text.splitlines()) or "<a:p><a:endParaRPr/></a:p>"
    body = ('<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide Image"/><p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr><p:nvPr><p:ph type="sldImg"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp>'
            f'<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/>'
            f'<p:txBody><a:bodyPr/><a:lstStyle/>{paras}</p:txBody></p:sp>')
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:notes {NS}><p:cSld>{EMPTY_TREE.format(body)}</p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>'


def export_pptx_bytes(ir: dict, theme_tokens: dict[str, str]) -> bytes:
    """Deck IR から .pptx のバイト列を作る（同じ入力なら同じ内容。ZIP の時刻は固定する）。"""
    S.ensure_valid(ir)
    ctx = Ctx(ir, theme_tokens)
    visible = S.visible_slides(ir)
    index_of = {s["slideId"]: i + 1 for i, s in enumerate(visible)}
    parts: dict[str, str | bytes] = {}
    slide_entries = []
    for n, slide in enumerate(ir["slides"], start=1):
        ctx.rels = []
        ctx.next_id = 2
        parts[f"ppt/slides/slide{n}.xml"] = slide_xml(ctx, slide, index_of.get(slide["slideId"], 0), len(visible))
        rels = [("rId1", f"{REL}/slideLayout", "../slideLayouts/slideLayout1.xml"), *ctx.rels,
                (f"rId{len(ctx.rels) + 2}", f"{REL}/notesSlide", f"../notesSlides/notesSlide{n}.xml")]
        parts[f"ppt/slides/_rels/slide{n}.xml.rels"] = _rels(rels)
        parts[f"ppt/notesSlides/notesSlide{n}.xml"] = _notes_xml(ctx, slide)
        parts[f"ppt/notesSlides/_rels/notesSlide{n}.xml.rels"] = _rels([("rId1", f"{REL}/notesMaster", "../notesMasters/notesMaster1.xml"), ("rId2", f"{REL}/slide", f"../slides/slide{n}.xml")])
        slide_entries.append(n)
    for name, data, _mime in ctx.media:
        parts[f"ppt/media/{name}"] = data
    theme = theme_xml(ctx)
    parts["ppt/theme/theme1.xml"] = theme
    parts["ppt/theme/theme2.xml"] = theme
    parts["ppt/slideMasters/slideMaster1.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:sldMaster {NS}><p:cSld>{EMPTY_TREE.format("")}</p:cSld>{CLR_MAP}'
        '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>'
        '<p:txStyles><p:titleStyle><a:lvl1pPr><a:defRPr lang="ja-JP"/></a:lvl1pPr></p:titleStyle><p:bodyStyle><a:lvl1pPr><a:defRPr lang="ja-JP"/></a:lvl1pPr></p:bodyStyle>'
        '<p:otherStyle><a:lvl1pPr><a:defRPr lang="ja-JP"/></a:lvl1pPr></p:otherStyle></p:txStyles></p:sldMaster>')
    parts["ppt/slideMasters/_rels/slideMaster1.xml.rels"] = _rels([("rId1", f"{REL}/slideLayout", "../slideLayouts/slideLayout1.xml"), ("rId2", f"{REL}/theme", "../theme/theme1.xml")])
    parts["ppt/slideLayouts/slideLayout1.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:sldLayout {NS} type="blank" preserve="1"><p:cSld name="Blank">{EMPTY_TREE.format("")}</p:cSld>'
        '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>')
    parts["ppt/slideLayouts/_rels/slideLayout1.xml.rels"] = _rels([("rId1", f"{REL}/slideMaster", "../slideMasters/slideMaster1.xml")])
    parts["ppt/notesMasters/notesMaster1.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:notesMaster {NS}><p:cSld>{EMPTY_TREE.format("")}</p:cSld>{CLR_MAP}</p:notesMaster>')
    parts["ppt/notesMasters/_rels/notesMaster1.xml.rels"] = _rels([("rId1", f"{REL}/theme", "../theme/theme2.xml")])
    pres_rels = [("rId1", f"{REL}/slideMaster", "slideMasters/slideMaster1.xml"), ("rId2", f"{REL}/notesMaster", "notesMasters/notesMaster1.xml"),
                 ("rId3", f"{REL}/theme", "theme/theme1.xml"), ("rId4", f"{REL}/presProps", "presProps.xml"), ("rId5", f"{REL}/viewProps", "viewProps.xml"),
                 ("rId6", f"{REL}/tableStyles", "tableStyles.xml")]
    pres_rels += [(f"rId{10 + n}", f"{REL}/slide", f"slides/slide{n}.xml") for n in slide_entries]
    parts["ppt/_rels/presentation.xml.rels"] = _rels(pres_rels)
    sld_ids = "".join(f'<p:sldId id="{255 + n}" r:id="rId{10 + n}"/>' for n in slide_entries)
    parts["ppt/presentation.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:presentation {NS} saveSubsetFonts="1">'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst><p:notesMasterIdLst><p:notesMasterId r:id="rId2"/></p:notesMasterIdLst>'
        f'<p:sldIdLst>{sld_ids}</p:sldIdLst><p:sldSz cx="{SLIDE_W}" cy="{SLIDE_H}"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>')
    parts["ppt/presProps.xml"] = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:presentationPr {NS}/>'
    parts["ppt/viewProps.xml"] = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:viewPr {NS}><p:gridSpacing cx="76200" cy="76200"/></p:viewPr>'
    parts["ppt/tableStyles.xml"] = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<a:tblStyleLst xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                                    'def="{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"/>')
    title = x(ir["meta"].get("title", ""))
    parts["docProps/core.xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        f'<dc:title>{title}</dc:title><dc:creator>{x(ir["meta"].get("author", "") or "shitate")}</dc:creator></cp:coreProperties>')
    parts["docProps/app.xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
        f'<Application>shitate export_pptx</Application><Slides>{len(slide_entries)}</Slides></Properties>')
    parts["_rels/.rels"] = _rels([("rId1", f"{REL}/officeDocument", "ppt/presentation.xml"),
                                  ("rId2", "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties", "docProps/core.xml"),
                                  ("rId3", f"{REL}/extended-properties", "docProps/app.xml")])
    ct = "application/vnd.openxmlformats-officedocument."
    overrides = {
        "/ppt/presentation.xml": ct + "presentationml.presentation.main+xml",
        "/ppt/slideMasters/slideMaster1.xml": ct + "presentationml.slideMaster+xml",
        "/ppt/slideLayouts/slideLayout1.xml": ct + "presentationml.slideLayout+xml",
        "/ppt/notesMasters/notesMaster1.xml": ct + "presentationml.notesMaster+xml",
        "/ppt/theme/theme1.xml": ct + "theme+xml", "/ppt/theme/theme2.xml": ct + "theme+xml",
        "/ppt/presProps.xml": ct + "presentationml.presProps+xml", "/ppt/viewProps.xml": ct + "presentationml.viewProps+xml",
        "/ppt/tableStyles.xml": ct + "presentationml.tableStyles+xml",
        "/docProps/core.xml": "application/vnd.openxmlformats-package.core-properties+xml", "/docProps/app.xml": ct + "extended-properties+xml",
    }
    for n in slide_entries:
        overrides[f"/ppt/slides/slide{n}.xml"] = ct + "presentationml.slide+xml"
        overrides[f"/ppt/notesSlides/notesSlide{n}.xml"] = ct + "presentationml.notesSlide+xml"
    defaults = {"rels": "application/vnd.openxmlformats-package.relationships+xml", "xml": "application/xml", "png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}
    parts["[Content_Types].xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        + "".join(f'<Default Extension="{k}" ContentType="{v}"/>' for k, v in defaults.items())
        + "".join(f'<Override PartName="{k}" ContentType="{v}"/>' for k, v in overrides.items()) + "</Types>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ["[Content_Types].xml", "_rels/.rels"] + sorted(k for k in parts if k not in ("[Content_Types].xml", "_rels/.rels")):
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            data = parts[name]
            z.writestr(info, data if isinstance(data, bytes) else data.encode("utf-8"))
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deck IR v2.0 を .pptx へ片方向で書き出す")
    parser.add_argument("source", help="v2.0 html-deck の HTML、または Deck IR の JSON")
    parser.add_argument("-o", "--out", required=True, help="出力 .pptx パス")
    args = parser.parse_args(argv)
    try:
        ir = compile_deck.load_ir_from_path(Path(args.source).expanduser())
        data = export_pptx_bytes(ir, compile_deck.load_theme_tokens(ir["meta"]["theme"]))
        Path(args.out).expanduser().write_bytes(data)
    except S.DeckIrError as exc:
        print(f"error: Deck IR schema violation: {exc.errors[:5]}", file=sys.stderr)
        return 1
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"exported: {args.out} ({len(data)} bytes, {len(ir['slides'])} slides)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
