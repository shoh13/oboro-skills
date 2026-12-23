#!/usr/bin/env python3
"""Deck IR v2.0 → 単一 HTML の決定的コンパイラ。

入力 (deckIr, テーマトークン) が同じなら、出力 HTML はバイト単位で同じになる。
出力には読み取り専用の識別属性（data-section-id / data-slide-id / data-node-id / data-slot-id / data-step）
だけを書き、編集用属性は書かない。末尾に再生ランタイム、#doc-manifest、#deck-ir を置く。

使い方:
  python3 compile_deck.py <deck-ir.json | deck.html> -o <out.html> [--theme <name>]
"""

from __future__ import annotations

import argparse
import html
import json
import os
import sys
import tempfile
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import deck_chart as C  # noqa: E402
import deck_geometry as G  # noqa: E402
import deck_schema as S  # noqa: E402

RUNTIME_JS_PATH = SCRIPTS_DIR / "deck_runtime.js"
PRINT_SCALE = round((281 * 96 / 25.4) / 1280, 6)  # A4 横 281mm 幅へ 1280px を等比フィット

LAYER1_TOKENS = """  --container-max: 68rem;
  --rail-width: 15.25rem;
  --measure-prose: 42rem;
  --gutter-page: clamp(1rem, 4vw, 3.25rem);
  --space-xs: 0.5rem;
  --space-sm: 0.875rem;
  --space-md: 1.5rem;
  --space-lg: 2.5rem;
  --space-section: clamp(2.6rem, 5vw, 4.25rem);
  --leading-body: 1.84;
  --tracking-label: 0.08em;"""

DECK_CSS = """*, *::before, *::after { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  background: var(--surface-page);
  color: var(--ink-primary);
  font-family: var(--font-body);
  line-break: strict;
  word-break: normal;
  overflow-wrap: anywhere;
  hanging-punctuation: allow-end;
  font-feature-settings: "palt" 0;
}
.deck-shell { max-width: 72rem; margin: 0 auto; padding: var(--space-md) var(--gutter-page) 6rem; display: flex; flex-direction: column; gap: var(--space-lg); }
.slide { position: relative; background: var(--surface-elevated); border: 1px solid var(--border-subtle); }
.slide-viewport { position: relative; width: 100%; aspect-ratio: 16 / 9; container-type: inline-size; overflow: hidden; }
.slide-stage {
  position: absolute; left: 0; top: 0; width: 1280px; height: 720px;
  transform-origin: 0 0; transform: scale(var(--stage-scale, calc(100cqi / 1280px)));
  background: var(--slide-bg, var(--surface-elevated)); overflow: hidden;
}
.node, .chrome {
  position: absolute; left: calc(var(--x) * 1px); top: calc(var(--y) * 1px);
  width: calc(var(--w) * 1px); height: calc(var(--h) * 1px);
  z-index: var(--z, 1); transform: rotate(calc(var(--r, 0) * 1deg)); overflow: hidden; margin: 0;
}
.chrome-bar { background: var(--fill); }
.b {
  margin: 0; font-size: calc(var(--fs) * 1px); line-height: var(--lh); font-weight: var(--fw);
  color: var(--ink); font-family: var(--ff); letter-spacing: calc(var(--tr, 0) * 1em);
}
.b + .b { margin-top: 0.45em; }
h2.b, h3.b, .role-title .b, .role-coverTitle .b { font-feature-settings: "palt" 1; text-wrap: balance; }
ul.b, ol.b { padding-left: 1.3em; }
ul.b li + li, ol.b li + li { margin-top: 0.3em; }
.b code { font-family: var(--font-mono); font-size: 0.92em; background: var(--surface-code); padding: 0 0.2em; }
.b a { color: var(--accent); }
.align-center .b { text-align: center; }
.align-right .b { text-align: right; }
.chrome-text { margin: 0; }
.node-text, .node-kpi-card { display: flex; flex-direction: column; justify-content: var(--valign, flex-start); }
.node > svg { display: block; width: 100%; height: 100%; }
.node > svg.mobile-only { display: none; }
.svg-text { font-family: var(--font-body); }
.ledger { display: none; margin: 0.5rem 0 0; padding-left: 1.2em; }
.kpi { height: 100%; display: flex; flex-direction: column; gap: 0.35rem; padding: 18px 20px; border-top: 3px solid var(--kpi-accent, var(--accent)); background: var(--surface-subtle); }
.kpi-value { font-family: var(--font-display); font-weight: 700; color: var(--ink-primary); font-variant-numeric: tabular-nums; }
.kpi-delta { font-family: var(--font-mono); color: var(--kpi-accent, var(--accent)); font-weight: 700; }
.kpi-label { font-family: var(--font-mono); letter-spacing: var(--tracking-label); color: var(--ink-muted); }
.table-wrap { width: 100%; height: 100%; overflow: hidden; }
.table-wrap table { width: 100%; border-collapse: collapse; font-size: calc(var(--fs) * 1px); line-height: 1.5; color: var(--ink-secondary); }
.table-wrap th, .table-wrap td { text-align: left; padding: 9px 12px; border-bottom: 1px solid var(--border-subtle); vertical-align: top; }
.table-wrap th { font-family: var(--font-mono); font-size: 0.85em; color: var(--ink-muted); border-bottom: 2px solid var(--border-strong); }
.table-wrap .num { text-align: right; font-variant-numeric: tabular-nums; }
.table-wrap .center { text-align: center; }
.node-image img { width: 100%; height: 100%; object-fit: contain; display: block; }
.free-frame { position: absolute; inset: 0; }
.slide-connectors { position: absolute; left: 0; top: 0; width: 1280px; height: 720px; pointer-events: none; z-index: 50; }
.deck-controls {
  position: fixed; left: 0; right: 0; bottom: 0; display: flex; align-items: center; justify-content: center; gap: 0.75rem;
  padding: 0.55rem 1rem 0.8rem; background: var(--surface-elevated); border-top: 1px solid var(--border-subtle); font-family: var(--font-mono); z-index: 100;
}
.deck-controls button { font: inherit; font-size: 0.8125rem; padding: 0.35rem 0.8rem; background: var(--surface-subtle); color: var(--ink-primary); border: 1px solid var(--border-subtle); border-radius: var(--radius); cursor: pointer; }
.deck-counter { font-size: 0.8125rem; color: var(--ink-secondary); white-space: nowrap; font-variant-numeric: tabular-nums; }
.deck-progress { position: absolute; left: 0; right: 0; top: 0; height: 2px; background: var(--border-subtle); }
.deck-progress > span { display: block; height: 100%; width: 0; background: var(--accent); }
html.is-presenting .deck-shell { max-width: none; padding: 0; }
html.is-presenting .slide { display: none; }
html.is-presenting .slide.is-current { display: block; position: fixed; top: 50%; left: 50%; transform: translate(-50%, -50%); width: min(100vw, calc((100vh - 3.5rem) * 16 / 9)); border: none; }
html.is-presenting.deck-js .slide.is-current [data-step][data-effect="appear"]:not(.step-on) { opacity: 0; visibility: hidden; }
html.is-presenting.deck-js .slide.is-current .node[data-step][data-effect="emphasize"].step-on { outline: 3px solid var(--accent); outline-offset: 4px; }
html.is-presenting.deck-js .slide.is-current g[data-step][data-effect="emphasize"].step-on > rect { stroke: var(--accent); stroke-width: 3px; }
.step-hidden { opacity: 0.12; }
.step-emph { outline: 3px solid var(--accent); outline-offset: 4px; }
.presenter-view body { background: var(--surface-page); }
.pv-grid { display: grid; grid-template-columns: 1.6fr 1fr; gap: 1rem; padding: 1rem; }
.pv-side { display: flex; flex-direction: column; gap: 0.75rem; }
.pv-meta { margin: 0; font-family: var(--font-mono); font-size: 1rem; color: var(--ink-primary); }
.pv-notes { white-space: pre-wrap; font-size: 1.125rem; line-height: 1.7; color: var(--ink-primary); }
.pv-cur .slide, .pv-next .slide { display: block; }
html.sidecar-preview, html.sidecar-preview body { background: var(--surface-elevated); overflow: hidden; }
html.sidecar-preview .deck-shell { max-width: none; padding: 0; gap: 0; }
html.sidecar-preview .slide { border: none; }
html.sidecar-preview .slide-viewport { width: 1280px; height: 720px; aspect-ratio: auto; }
html.sidecar-preview .slide-stage { transform: none; }
@media screen and (max-width: 768px) {
  .deck-shell { padding: var(--space-sm) var(--gutter-page) var(--space-lg); gap: var(--space-md); }
  .slide-viewport { aspect-ratio: auto; container-type: normal; overflow: visible; }
  .slide-stage { position: static; transform: none; width: auto; height: auto; display: flex; flex-direction: column; gap: 14px; padding: 20px 18px 22px; overflow: visible; }
  .slide-stage > .node { position: static; width: auto; height: auto; order: var(--order); transform: none; overflow: visible; }
  .slide-stage > .chrome, .slide-connectors { display: none; }
  .b { font-size: clamp(12px, calc(var(--fs) * 0.62px + 4.6px), 34px); }
  .node > svg { height: auto; }
  .node > svg.desktop-only { display: none; }
  .node > svg.mobile-only { display: block; }
  .ledger { display: block; font-size: 0.875rem; line-height: 1.6; color: var(--ink-secondary); }
  .node-group.stack { display: flex; flex-direction: column; gap: 12px; }
  .node-group.stack > .node { position: static; width: auto; height: auto; transform: none; overflow: visible; }
  .node-group.free { aspect-ratio: var(--ar); container-type: inline-size; }
  .free-frame { width: calc(var(--w) * 1px); height: calc(var(--h) * 1px); transform-origin: 0 0; transform: scale(calc(100cqi / (var(--w) * 1px))); }
  .kpi { height: auto; }
  .kpi-value { font-size: clamp(26px, 8vw, 34px) !important; }
  .table-wrap { height: auto; overflow-x: auto; }
  .table-wrap table { font-size: 0.875rem; }
  .table-wrap[data-mobile="stack-cards"] thead, .table-wrap[data-mobile="stack-cards"] colgroup { display: none; }
  .table-wrap[data-mobile="stack-cards"] table, .table-wrap[data-mobile="stack-cards"] tbody { display: block; }
  .table-wrap[data-mobile="stack-cards"] tr { display: block; padding: 8px 0; border-bottom: 1px solid var(--border-subtle); }
  .table-wrap[data-mobile="stack-cards"] td { display: grid; grid-template-columns: 7.5em 1fr; gap: 8px; border: none; padding: 4px 0; text-align: left; }
  .table-wrap[data-mobile="stack-cards"] td::before { content: attr(data-label); font-family: var(--font-mono); font-size: 0.8125rem; color: var(--ink-muted); }
  .node-image img { height: auto; }
  .deck-controls { position: static; flex-wrap: wrap; gap: var(--space-xs); }
  html.is-presenting .slide.is-current { position: static; transform: none; width: auto; }
}
@page { size: A4 landscape; margin: 0; }
@media print {
  html, body { margin: 0; padding: 0; background: var(--surface-elevated); print-color-adjust: exact; -webkit-print-color-adjust: exact; }
  .deck-shell { max-width: none; margin: 0; padding: 0; gap: 0; display: block; }
  .deck-controls, .no-print { display: none !important; }
  .slide, html.is-presenting .slide, html.is-presenting .slide.is-current {
    display: flex !important; align-items: center; justify-content: center; position: static; transform: none;
    width: 297mm; height: 209.5mm; margin: 0; border: none; overflow: hidden;
    break-after: page; page-break-after: always; break-inside: avoid; page-break-inside: avoid;
  }
  .slide:last-of-type { break-after: auto; page-break-after: auto; }
  .slide-viewport { width: 281mm; height: 158.06mm; aspect-ratio: auto; container-type: normal; flex: none; }
  .slide-stage { transform: scale(PRINT_SCALE); }
  [data-step] { opacity: 1 !important; visibility: visible !important; }
  .ledger { display: none; }
}""".replace("PRINT_SCALE", str(PRINT_SCALE))


# ---------------------------------------------------------------- 小道具

def esc(text: object) -> str:
    return html.escape(str(text), quote=True)


def num(v: float) -> str:
    r = round(float(v), 2)
    return str(int(r)) if r == int(r) else f"{r:g}"


def token_css(value: str | None, fallback: str = "none") -> str:
    """token:--x → var(--x)。none や未指定は fallback。"""
    if not value or value == "none":
        return fallback
    m = S.TOKEN_REF_RE.match(value)
    return f"var({m.group(1)})" if m else fallback


def style_attr(pairs: list[tuple[str, object]]) -> str:
    return esc("; ".join(f"{k}: {v}" for k, v in pairs if v is not None))


def load_theme_tokens(theme: str, data_dir: Path | None = None) -> dict[str, str]:
    import workbench_io  # 遅延 import（reflexion を経由するため）

    for preset in workbench_io.load_theme_presets(data_dir):
        if preset.name == theme:
            return dict(preset.tokens)
    raise ValueError(f"theme not found: {theme!r}")


def runs_html(runs: list) -> str:
    out = []
    for r in runs or []:
        t = esc(r.get("text", ""))
        if r.get("code"):
            t = f"<code>{t}</code>"
        if r.get("bold"):
            t = f"<strong>{t}</strong>"
        if r.get("italic"):
            t = f"<em>{t}</em>"
        href = r.get("href")
        if isinstance(href, str) and href.startswith(("https://", "http://", "mailto:", "#")):
            t = f'<a href="{esc(href)}">{t}</a>'
        out.append(t)
    return "".join(out)


def typo_vars(spec: dict, scale: float = 1.0) -> list[tuple[str, object]]:
    return [
        ("--fs", num(spec["size"] * scale)), ("--lh", num(spec.get("leading", 1.6))), ("--fw", num(spec.get("weight", 400))),
        ("--ink", token_css(spec.get("ink"), "var(--ink-secondary)")), ("--ff", token_css(spec.get("font"), "var(--font-body)")),
        ("--tr", num(spec.get("tracking", 0)) if spec.get("tracking") else None),
    ]


class SlideCtx:
    def __init__(self, ir: dict, slide: dict, index: int, count: int, preview_step: int | None):
        self.ir = ir
        self.slide = slide
        self.layout = S.layout_by_id(ir)[slide["layoutId"]]
        self.master = S.master_by_id(ir)[slide.get("masterId") or self.layout["masterId"]]
        self.index = index
        self.count = count
        self.rects = G.resolve_slide(slide, self.layout, self.master)
        self.preview_step = preview_step
        self.steps: dict[str, tuple[int, str]] = {}
        self.item_steps: dict[str, tuple[int, str]] = {}
        for frag in slide.get("fragments", []) or []:
            for tgt in frag.get("targets", []) or []:
                pair = (int(frag["step"]), tgt.get("effect", "appear"))
                sub = tgt.get("subTarget")
                if sub and sub.startswith("item:"):
                    self.item_steps[sub[5:]] = pair
                else:
                    self.steps[tgt["nodeId"]] = pair
        self.warnings: list[str] = []
        self.fit: dict[str, float] = {}
        self.connectors: dict[str, dict] = {}
        self.geometry: dict[str, dict] = {}

    def step_attrs(self, pair: tuple[int, str] | None) -> tuple[str, list[str]]:
        if not pair:
            return "", []
        step, effect = pair
        classes = []
        if self.preview_step is not None:
            if step > self.preview_step and effect == "appear":
                classes.append("step-hidden")
            elif step <= self.preview_step and effect == "emphasize":
                classes.append("step-emph")
        return f' data-step="{step}" data-effect="{esc(effect)}"', classes


# ---------------------------------------------------------------- SVG 部品

def svg_text_block(node: dict, master: dict, rect: G.Rect, align: str = "center", valign: str = "middle") -> str:
    """図形ラベルを 1 つの <text> と行ごとの <tspan> にする（行どうしの重なり検出を避ける）。"""
    pad = 10
    width = max(10.0, rect.w - pad - G.LABEL_PAD)
    lines: list[tuple[str, dict]] = []
    for kind, spec, wrapped in G.block_lines(node, master, width):
        prefix = "・" if kind == "li" else ""
        for i, line in enumerate(wrapped):
            lines.append(((prefix if i == 0 else "") + line, spec))
    if not lines:
        return ""
    heights = [spec["size"] * spec.get("leading", 1.35) for _, spec in lines]
    total = sum(heights)
    y = rect.y + (rect.h - total) / 2 if valign == "middle" else rect.y + pad
    if align == "center":
        x, anchor = rect.cx, "middle"
    elif align == "right":
        x, anchor = rect.right - G.LABEL_PAD, "end"
    else:
        x, anchor = rect.x + pad, "start"
    spans = []
    for (text, spec), lh in zip(lines, heights):
        baseline = y + lh / 2 + spec["size"] * 0.36
        st = style_attr([
            ("font-size", f"{num(spec['size'])}px"), ("font-weight", num(spec.get("weight", 400))),
            ("fill", token_css(spec.get("ink"), "var(--ink-primary)")), ("font-family", token_css(spec.get("font"), "var(--font-body)")),
        ])
        spans.append(f'<tspan x="{num(x)}" y="{num(baseline)}" style="{st}">{esc(text)}</tspan>')
        y += lh
    return f'<text class="svg-text" text-anchor="{anchor}">{"".join(spans)}</text>'


def shape_svg(node: dict, rect: G.Rect) -> str:
    st = node.get("style", {}) or {}
    style = style_attr([
        ("fill", token_css(st.get("fill"), "var(--surface-elevated)")),
        ("stroke", token_css(st.get("stroke"), "var(--border-strong)")),
        ("stroke-width", num(st.get("strokeWidth", 1.5))),
    ])
    geo = node.get("geometry", "rect")
    if geo == "ellipse":
        return f'<ellipse cx="{num(rect.cx)}" cy="{num(rect.cy)}" rx="{num(rect.w / 2)}" ry="{num(rect.h / 2)}" style="{style}"/>'
    if geo == "diamond":
        pts = f"{num(rect.cx)},{num(rect.y)} {num(rect.right)},{num(rect.cy)} {num(rect.cx)},{num(rect.bottom)} {num(rect.x)},{num(rect.cy)}"
        return f'<polygon points="{pts}" style="{style}"/>'
    rx = {"roundRect": 10, "pill": rect.h / 2}.get(geo, 0)
    return f'<rect x="{num(rect.x)}" y="{num(rect.y)}" width="{num(rect.w)}" height="{num(rect.h)}" rx="{num(rx)}" style="{style}"/>'


def connector_svg(cn: dict, route: dict, prefix: str) -> str:
    st = cn.get("style", {}) or {}
    stroke = token_css(st.get("stroke"), "var(--border-strong)")
    dash = {"dashed": "7 5", "dotted": "2 4"}.get(st.get("dash", "solid"))
    mk_id = f"{prefix}-{cn['id']}"
    defs = []
    attrs = []
    for end, key in (("start", "markerStart"), ("end", "markerEnd")):
        kind = cn.get(key, "arrow" if end == "end" else "none")
        if kind == "none":
            continue
        mid = f"{mk_id}-{end}"
        if kind == "arrow":
            shape = '<path d="M0,0 L10,5 L0,10 z"' if end == "end" else '<path d="M10,0 L0,5 L10,10 z"'
        else:
            shape = '<circle cx="5" cy="5" r="4"'
        defs.append(f'<marker id="{mid}" viewBox="0 0 10 10" refX="{"10" if end == "end" and kind == "arrow" else "0" if kind == "arrow" else "5"}" refY="5" markerWidth="8" markerHeight="8" orient="auto">{shape} style="fill: {stroke}"/></marker>')
        attrs.append(f'marker-{end}="url(#{mid})"')
    d = "M" + " L".join(f"{num(x)},{num(y)}" for x, y in route["points"])
    style = style_attr([("fill", "none"), ("stroke", stroke), ("stroke-width", num(st.get("strokeWidth", 2))), ("stroke-dasharray", dash)])
    parts = [f'<g class="connector" data-connector-id="{esc(cn["id"])}">']
    if defs:
        parts.append(f"<defs>{''.join(defs)}</defs>")
    parts.append(f'<path d="{d}" style="{style}" {" ".join(attrs)}/>')
    if route.get("label"):
        lb = route["label"]
        size = 13
        tw = G.text_width(lb["text"], size)
        bx, by = lb["x"] - 6, lb["y"] - size / 2 - 5
        parts.append(
            f'<g class="cn-label"><rect x="{num(bx)}" y="{num(by)}" width="{num(tw + 6 + 2 * G.LABEL_PAD)}" height="{num(size + 10)}" style="fill: var(--surface-elevated); stroke: none"/>'
            f'<text class="svg-text" x="{num(lb["x"])}" y="{num(lb["y"] + size * 0.36)}" style="font-size: {size}px; font-family: var(--font-mono); fill: var(--ink-secondary)">{esc(lb["text"])}</text></g>'
        )
    parts.append("</g>")
    return "".join(parts)


def prims_svg(result: dict, prefix: str) -> str:
    defs = []
    pat_ids = {}
    for i, (kind, color) in enumerate(result["patterns"]):
        pid = f"{prefix}-pt{i}"
        pat_ids[(kind, color)] = pid
        c = token_css(color)
        if kind == "hatch":
            body = f'<rect width="8" height="8" style="fill: var(--surface-elevated)"/><path d="M-2,2 l4,-4 M0,8 l8,-8 M6,10 l4,-4" style="stroke: {c}; stroke-width: 2"/>'
        elif kind == "dots":
            body = f'<rect width="8" height="8" style="fill: var(--surface-elevated)"/><circle cx="4" cy="4" r="2" style="fill: {c}"/>'
        else:
            body = f'<rect width="8" height="8" style="fill: var(--surface-elevated)"/><path d="M0,4 h8 M4,0 v8" style="stroke: {c}; stroke-width: 1.5"/>'
        defs.append(f'<pattern id="{pid}" width="8" height="8" patternUnits="userSpaceOnUse">{body}</pattern>')
    out = [f"<defs>{''.join(defs)}</defs>"] if defs else []
    for p in result["prims"]:
        t = p["t"]
        if t == "rect":
            fill = f"url(#{pat_ids[(p['pattern'], p['fill'])]})" if p.get("pattern") else token_css(p.get("fill"))
            st = style_attr([("fill", fill), ("stroke", token_css(p.get("stroke"))), ("stroke-width", "1")])
            out.append(f'<rect x="{num(p["x"])}" y="{num(p["y"])}" width="{num(max(0, p["w"]))}" height="{num(max(0, p["h"]))}" style="{st}"/>')
        elif t == "line":
            st = style_attr([("stroke", token_css(p["stroke"])), ("stroke-width", num(p.get("width", 1))), ("stroke-dasharray", p.get("dash"))])
            out.append(f'<line x1="{num(p["x1"])}" y1="{num(p["y1"])}" x2="{num(p["x2"])}" y2="{num(p["y2"])}" style="{st}"/>')
        elif t in ("polyline", "polygon"):
            pts = " ".join(f"{num(x)},{num(y)}" for x, y in p["points"])
            if t == "polyline":
                st = style_attr([("fill", "none"), ("stroke", token_css(p["stroke"])), ("stroke-width", num(p.get("width", 2))), ("stroke-dasharray", p.get("dash"))])
            else:
                st = style_attr([("fill", token_css(p["fill"])), ("fill-opacity", p.get("opacity", 0.2)), ("stroke", "none")])
            out.append(f'<{t} points="{pts}" style="{st}"/>')
        elif t == "circle":
            st = style_attr([("fill", token_css(p.get("fill"))), ("stroke", token_css(p.get("stroke"))), ("stroke-width", "2")])
            out.append(f'<circle cx="{num(p["cx"])}" cy="{num(p["cy"])}" r="{num(p["r"])}" style="{st}"/>')
        elif t == "text":
            st = style_attr([("font-size", f"{num(p['size'])}px"), ("font-weight", p.get("weight", 400)), ("fill", token_css(p.get("fill"), "var(--ink-secondary)")), ("font-family", "var(--font-body)")])
            out.append(f'<text class="svg-text {esc(p.get("cls", ""))}" x="{num(p["x"])}" y="{num(p["y"])}" text-anchor="{p.get("anchor", "start")}" style="{st}">{esc(p["text"])}</text>')
    return "".join(out)


# ---------------------------------------------------------------- ノード

def node_open(ctx: SlideCtx, node: dict, rect: G.Rect, origin: tuple[float, float], extra_cls: list[str], extra_vars: list[tuple[str, object]], order: int | None) -> str:
    step, step_cls = ctx.step_attrs(ctx.steps.get(node["id"]))
    tf = node.get("transform", {})
    vars_ = [
        ("--x", num(rect.x - origin[0])), ("--y", num(rect.y - origin[1])), ("--w", num(rect.w)), ("--h", num(rect.h)),
        ("--z", int(node.get("zIndex", 1))), ("--r", num(tf.get("rotationDeg", 0)) if tf.get("rotationDeg") else None),
        ("--order", order), *extra_vars,
    ]
    cls = ["node", f"node-{node['kind']}", *extra_cls, *step_cls]
    if node.get("role"):
        cls.append(f"role-{esc(node['role'])}")
    if node.get("align") in ("center", "right"):
        cls.append(f"align-{node['align']}")
    attrs = f' data-node-id="{esc(node["id"])}" data-node-kind="{node["kind"]}"'
    if node.get("slotId"):
        attrs += f' data-slot-id="{esc(node["slotId"])}"'
    return f'<div class="{" ".join(cls)}"{attrs}{step} style="{style_attr(vars_)}">'


def text_blocks_html(ctx: SlideCtx, node: dict, scale: float) -> str:
    out = []
    role = node.get("role")
    for block in node.get("blocks", []) or []:
        spec = G.typography(ctx.master, block.get("styleRole") or role)
        st = style_attr(typo_vars(spec, scale))
        t = block.get("type")
        if t in ("bulletList", "numberList"):
            tag = "ul" if t == "bulletList" else "ol"
            items = []
            for item in block.get("items", []):
                step, step_cls = ctx.step_attrs(ctx.item_steps.get(item["itemId"]))
                cls = f' class="{" ".join(step_cls)}"' if step_cls else ""
                items.append(f'<li data-item-id="{esc(item["itemId"])}"{step}{cls}>{runs_html(item.get("runs"))}</li>')
            out.append(f'<{tag} class="b" style="{st}">{"".join(items)}</{tag}>')
        elif t == "h":
            out.append(f'<h2 class="b" style="{st}">{runs_html(block.get("runs"))}</h2>')
        else:
            out.append(f'<p class="b" style="{st}">{runs_html(block.get("runs"))}</p>')
    return "".join(out)


def render_node(ctx: SlideCtx, node: dict, origin: tuple[float, float], order: int | None) -> str:
    if node.get("visible", True) is False:
        return ""
    kind = node["kind"]
    rect = ctx.rects[node["id"]]
    ctx.geometry[node["id"]] = rect.as_dict()
    content_h = G.estimate_box_height(node, ctx.master, rect.w)
    if content_h is not None and content_h > rect.h + 2:
        ctx.warnings.append(f"{ctx.slide['slideId']}/{node['id']}: {kind} content may overflow its box ({num(content_h)}px > {num(rect.h)}px)")
    if kind == "text":
        scale, overset = G.fit_scale(node, ctx.master, rect)
        if scale != 1.0:
            ctx.fit[node["id"]] = scale
        if overset:
            ctx.warnings.append(f"{ctx.slide['slideId']}/{node['id']}: text may overflow its box (autoFit={node.get('autoFit', 'warn')})")
        valign = {"middle": "center", "bottom": "flex-end"}.get(node.get("valign", "top"))
        return node_open(ctx, node, rect, origin, [], [("--valign", valign)], order) + text_blocks_html(ctx, node, scale) + "</div>"
    if kind == "shape":
        local = G.Rect(0, 0, rect.w, rect.h)
        body = shape_svg(node, local.inflate(-1)) + svg_text_block(node, ctx.master, local, node.get("align", "center"))
        return node_open(ctx, node, rect, origin, [], [], order) + f'<svg viewBox="0 0 {num(rect.w)} {num(rect.h)}" role="img" aria-label="{esc(S.blocks_text(node.get("blocks", [])))}">{body}</svg></div>'
    if kind == "diagram-frame":
        return node_open(ctx, node, rect, origin, [], [], order) + diagram_svg(ctx, node, rect) + "</div>"
    if kind == "chart":
        res = C.chart_primitives(node["spec"], rect.w, rect.h)
        ctx.warnings.extend(f"{node['id']}: {w}" for w in res["warnings"])
        label = node["spec"].get("title") or "chart"
        # スマホでは等比縮小すると目盛りが 12px を大きく下回るため、幅 340 の版を別にコンパイルして出し分ける
        mw = 340.0
        mh = max(240.0, min(420.0, mw * rect.h / rect.w * 1.3))
        mres = C.chart_primitives(node["spec"], mw, mh)
        return (
            node_open(ctx, node, rect, origin, [], [], order)
            + f'<svg class="desktop-only" viewBox="0 0 {num(rect.w)} {num(rect.h)}" role="img" aria-label="{esc(label)}">{prims_svg(res, "ch-" + node["id"])}</svg>'
            + f'<svg class="mobile-only" viewBox="0 0 {num(mw)} {num(mh)}" role="img" aria-label="{esc(label)}">{prims_svg(mres, "chm-" + node["id"])}</svg></div>'
        )
    if kind == "kpi-card":
        accent = token_css(node.get("emphasisToken"), None) if node.get("emphasisToken") else None
        label_spec = G.typography(ctx.master, "caption")
        value_size = node.get("valueSize", 44)
        parts = [f'<div class="kpi"><p class="kpi-label b" style="{style_attr(typo_vars(label_spec))}">{esc(node["label"])}</p>',
                 f'<p class="kpi-value" style="font-size: {num(value_size)}px; line-height: 1.1; margin: 0">{esc(node["value"])}</p>']
        if node.get("delta"):
            parts.append(f'<p class="kpi-delta b" style="{style_attr(typo_vars(label_spec))}">{esc(node["delta"])}</p>')
        if node.get("description"):
            parts.append(f'<p class="kpi-desc b" style="{style_attr(typo_vars(G.typography(ctx.master, "body"), 0.9))}">{esc(node["description"])}</p>')
        parts.append("</div>")
        return node_open(ctx, node, rect, origin, [], [("--kpi-accent", accent)], order) + "".join(parts) + "</div>"
    if kind == "table":
        cols = node["columns"]
        spec = G.typography(ctx.master, "body")
        colgroup = "".join(f'<col style="width: {num(c.get("widthRatio", 1 / len(cols)) * 100)}%">' for c in cols)
        head = "".join(f'<th class="{_align_cls(c)}" scope="col">{esc(c.get("label", c.get("key", "")))}</th>' for c in cols)
        rows = "".join(
            "<tr>" + "".join(f'<td class="{_align_cls(c)}" data-label="{esc(c.get("label", ""))}">{esc("" if v is None else v)}</td>' for c, v in zip(cols, row)) + "</tr>"
            for row in node["rows"]
        )
        table = f'<div class="table-wrap" data-mobile="{esc(node.get("mobile", "stack-cards"))}"><table><colgroup>{colgroup}</colgroup><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>'
        return node_open(ctx, node, rect, origin, [], [("--fs", num(spec["size"] - 2))], order) + table + "</div>"
    if kind == "image":
        asset = ctx.ir["assets"][node["mediaId"]]
        return node_open(ctx, node, rect, origin, [], [], order) + f'<img src="{esc(asset["dataUri"])}" alt="{esc(node.get("alt", ""))}" width="{esc(asset.get("width", ""))}" height="{esc(asset.get("height", ""))}"></div>'
    if kind == "group":
        mode = node.get("layoutMode", "free")
        children = sorted((c for c in node.get("nodes", []) if c.get("visible", True) is not False), key=lambda c: c.get("zIndex", 1))
        inner = "".join(render_node(ctx, c, (rect.x, rect.y), None) for c in children)
        if mode == "free":
            inner = f'<div class="free-frame" style="--w: {num(rect.w)}; --h: {num(rect.h)}">{inner}</div>'
            return node_open(ctx, node, rect, origin, ["free"], [("--ar", f"{num(rect.w)} / {num(rect.h)}")], order) + inner + "</div>"
        return node_open(ctx, node, rect, origin, ["stack"], [], order) + inner + "</div>"
    return ""


def _align_cls(col: dict) -> str:
    if col.get("numeric"):
        return "num"
    return {"right": "num", "center": "center"}.get(col.get("align", "left"), "")


def diagram_svg(ctx: SlideCtx, frame: dict, rect: G.Rect) -> str:
    vb = frame.get("viewBox") or {"w": rect.w, "h": rect.h}
    st = frame.get("style", {}) or {}
    bg = style_attr([("fill", token_css(st.get("fill"), "none")), ("stroke", token_css(st.get("stroke"))), ("stroke-width", num(st.get("strokeWidth", 1)))])
    parts = [f'<svg class="diagram" viewBox="0 0 {num(vb["w"])} {num(vb["h"])}" role="img" aria-label="{esc(" ".join(frame.get("ledgerFallback", [])) or "diagram")}">',
             f'<rect class="frame-bg" x="0.5" y="0.5" width="{num(vb["w"] - 1)}" height="{num(vb["h"] - 1)}" style="{bg}"/>']
    children = sorted((c for c in frame.get("nodes", []) if c.get("visible", True) is not False), key=lambda c: c.get("zIndex", 1))
    fs, fx, fy = G.frame_fit(rect, vb)
    for c in children:
        r = ctx.rects[c["id"]]
        ctx.geometry[c["id"]] = G.Rect(fx + r.x * fs, fy + r.y * fs, r.w * fs, r.h * fs).as_dict()
        step, step_cls = ctx.step_attrs(ctx.steps.get(c["id"]))
        cls = f' class="{" ".join(step_cls)}"' if step_cls else ""
        rot = c.get("transform", {}).get("rotationDeg")
        tr = f' transform="rotate({num(rot)} {num(r.cx)} {num(r.cy)})"' if rot else ""
        if c["kind"] == "shape":
            body = shape_svg(c, r) + svg_text_block(c, ctx.master, r, c.get("align", "center"))
        elif c["kind"] == "text":
            body = svg_text_block(c, ctx.master, r, c.get("align", "left"), "top")
        else:
            ctx.warnings.append(f"{c['id']}: kind {c['kind']} is not supported inside diagram-frame")
            continue
        parts.append(f'<g data-node-id="{esc(c["id"])}" data-node-kind="{c["kind"]}"{step}{cls}{tr}>{body}</g>')
    siblings = [c["id"] for c in children]
    for cn in frame.get("connectors", []) or []:
        route = G.route_connector(cn, ctx.rects, siblings, G.Rect(0, 0, float(vb["w"]), float(vb["h"])))
        ctx.connectors[cn["id"]] = {"frame": frame["id"], **route}
        parts.append(connector_svg(cn, route, "cn-" + frame["id"]))
    parts.append("</svg>")
    ledger = frame.get("ledgerFallback") or []
    if ledger:
        parts.append('<ul class="ledger">' + "".join(f"<li>{esc(t)}</li>" for t in ledger) + "</ul>")
    return "".join(parts)


def chrome_html(ctx: SlideCtx) -> str:
    hidden = set(ctx.layout.get("hideChrome", []))
    overrides = ctx.slide.get("chromeOverrides", {}) or {}
    out = []
    values = {
        "slideFooter": ctx.slide.get("footerText") or ctx.ir["meta"].get("title", ""),
        "slideIndex": str(ctx.index), "slideCount": str(ctx.count),
        "slideIndexPadded": f"{ctx.index:02d}" if ctx.index else "--", "slideCountPadded": f"{ctx.count:02d}",
        "deckTitle": ctx.ir["meta"].get("title", ""), "date": ctx.ir["meta"].get("date", ""),
    }
    for ch in ctx.master.get("chrome", []):
        cid = ch["chromeId"]
        ov = overrides.get(cid, {}) or {}
        if cid in hidden and ov.get("visible") is not True:
            continue
        if ov.get("visible") is False:
            continue
        r = G.rect_of(ch["frame"])
        vars_ = [("--x", num(r.x)), ("--y", num(r.y)), ("--w", num(r.w)), ("--h", num(r.h))]
        if ch.get("kind") in ("bar", "rule"):
            vars_.append(("--fill", token_css(ch.get("fill"), "var(--border-subtle)")))
            out.append(f'<div class="chrome chrome-bar" data-chrome-id="{esc(cid)}" aria-hidden="true" style="{style_attr(vars_)}"></div>')
        elif ch.get("kind") == "template-text":
            text = ov.get("template", ch.get("template", ""))
            for k, v in values.items():
                text = text.replace("{{" + k + "}}", v)
            spec = G.typography(ctx.master, ch.get("role", "caption"))
            align = ch.get("align", "left")
            out.append(
                f'<div class="chrome{" align-" + esc(align) if align != "left" else ""}" data-chrome-id="{esc(cid)}" style="{style_attr(vars_)}">'
                f'<p class="chrome-text b" style="{style_attr(typo_vars(spec))}">{esc(text)}</p></div>'
            )
    return "".join(out)


def reading_order(ctx: SlideCtx, nodes: list[dict]) -> dict[str, int]:
    """スマホ縦積みの順序。スロットのノードは reflowOrder 順、自由配置は (floor(y/64), x) の読み順で差し込む。"""
    slots = {ph["slotId"]: ph for ph in ctx.layout.get("placeholders", [])}
    slotted = sorted(
        (n for n in nodes if n.get("slotId") in slots),
        key=lambda n: (slots[n["slotId"]]["reflowOrder"], ctx.rects[n["id"]].y, ctx.rects[n["id"]].x),
    )
    free = sorted((n for n in nodes if n.get("slotId") not in slots), key=lambda n: (int(ctx.rects[n["id"]].y // 64), ctx.rects[n["id"]].x))
    seq = list(slotted)
    for n in free:
        key = (int(ctx.rects[n["id"]].y // 64), ctx.rects[n["id"]].x)
        pos = next((i for i, m in enumerate(seq) if m.get("slotId") in slots and (int(ctx.rects[m["id"]].y // 64), ctx.rects[m["id"]].x) > key), len(seq))
        seq.insert(pos, n)
    return {n["id"]: i + 1 for i, n in enumerate(seq)}


def render_slide(ctx: SlideCtx) -> str:
    slide = ctx.slide
    nodes = [n for n in slide.get("nodes", []) if n.get("visible", True) is not False]
    order = reading_order(ctx, nodes)
    body = [chrome_html(ctx)]
    for n in sorted(nodes, key=lambda n: n.get("zIndex", 1)):
        body.append(render_node(ctx, n, (0, 0), order[n["id"]]))
    top_ids = [n["id"] for n in nodes]
    cns = slide.get("connectors", []) or []
    if cns:
        svg = ['<svg class="slide-connectors" viewBox="0 0 1280 720" aria-hidden="true">']
        for cn in cns:
            route = G.route_connector(cn, ctx.rects, top_ids, G.Rect(0, 0, 1280, 720))
            ctx.connectors[cn["id"]] = {"frame": None, **route}
            svg.append(connector_svg(cn, route, "cn-" + slide["slideId"]))
        svg.append("</svg>")
        body.append("".join(svg))
    bg = token_css(ctx.master.get("background"), "var(--surface-elevated)")
    attrs = (
        f'class="slide" id="{esc(slide["sectionId"])}" data-section-id="{esc(slide["sectionId"])}" data-slide-id="{esc(slide["slideId"])}"'
        f' data-slide-index="{ctx.index}" data-layout-id="{esc(slide["layoutId"])}"'
    )
    return (
        f'<section {attrs}><div class="slide-viewport"><div class="slide-stage" style="--slide-bg: {bg}">'
        + "".join(body)
        + "</div></div></section>"
    )


# ---------------------------------------------------------------- 文書全体

def root_css(ir: dict, theme_tokens: dict[str, str]) -> str:
    tokens = dict(theme_tokens)
    tokens.update(ir["meta"].get("tokenOverrides", {}) or {})
    lines = [LAYER1_TOKENS] + [f"  {k}: {tokens[k]};" for k in S.SWAPPABLE_TOKENS if k in tokens]
    return ":root {\n" + "\n".join(lines) + "\n}"


def compile_deck(ir: dict, theme_tokens: dict[str, str], *, mode: str = "artifact", slide_id: str | None = None,
                 preview_step: int | None = None) -> dict:
    """{html, geometry, connectors, fit, warnings} を返す純粋関数。mode=preview は 1 枚だけ素のステージで出す。"""
    S.ensure_valid(ir)
    missing = [t for t in S.SWAPPABLE_TOKENS if t not in theme_tokens and t not in (ir["meta"].get("tokenOverrides") or {})]
    if missing:
        raise ValueError(f"theme tokens missing: {missing}")
    visible = S.visible_slides(ir)
    index_of = {s["slideId"]: i + 1 for i, s in enumerate(visible)}
    if mode == "preview":
        targets = [s for s in ir["slides"] if s["slideId"] == slide_id] or ir["slides"][:1]
    else:
        targets = visible
    sections = []
    geometry: dict[str, dict] = {}
    connectors: dict[str, dict] = {}
    fit: dict[str, float] = {}
    warnings: list[str] = []
    for slide in targets:
        ctx = SlideCtx(ir, slide, index_of.get(slide["slideId"], 0), len(visible), preview_step if mode == "preview" else None)
        sections.append(render_slide(ctx))
        geometry[slide["slideId"]] = ctx.geometry
        connectors[slide["slideId"]] = {k: {"frame": v["frame"], "points": v["points"], "label": v["label"]} for k, v in ctx.connectors.items()}
        fit.update(ctx.fit)
        warnings.extend(ctx.warnings)
    meta = ir["meta"]
    theme = meta["theme"]
    title = esc(meta.get("title", ""))
    css = root_css(ir, theme_tokens) + "\n" + DECK_CSS
    html_cls = ' class="sidecar-preview"' if mode == "preview" else ""
    head = (
        f'<!doctype html>\n<html lang="ja"{html_cls}>\n<head>\n<meta charset="utf-8">\n'
        f'<meta name="viewport" content="width=device-width, initial-scale=1.0">\n<title>{title}</title>\n'
        f"<style>\n{css}\n</style>\n</head>\n<body>\n"
    )
    article = f'<article class="doc-shell deck-shell" data-doc-type="html-deck" data-theme="{esc(theme)}" data-ir-version="{S.IR_VERSION}">\n' + "\n".join(sections) + "\n</article>\n"
    if mode == "preview":
        doc = head + article + "</body>\n</html>\n"
    else:
        controls = (
            '<nav class="deck-controls no-print" aria-label="スライド操作"><div class="deck-progress"><span></span></div>'
            '<button type="button" data-deck-action="prev" aria-label="前へ">←</button><span class="deck-counter">'
            f'01 / {len(visible):02d}</span><button type="button" data-deck-action="next" aria-label="次へ">→</button>'
            '<button type="button" data-deck-action="overview">発表 / 一覧 (G)</button>'
            '<button type="button" data-deck-action="presenter">発表者ビュー (S)</button></nav>\n'
        )
        runtime = RUNTIME_JS_PATH.read_text(encoding="utf-8")
        sha = S.ir_sha256(ir)
        doc = (
            head + article + controls + f"<script>\n{runtime}</script>\n"
            + S.script_json("doc-manifest", S.build_manifest(ir, sha)) + "\n"
            + S.script_json("deck-ir", ir) + "\n</body>\n</html>\n"
        )
    return {"html": doc, "geometry": geometry, "connectors": connectors, "fit": fit, "warnings": warnings}


def write_atomic(target: Path, content: str) -> None:
    target = Path(target)
    fd, tmp = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def load_ir_from_path(path: Path) -> dict:
    text = Path(path).read_text(encoding="utf-8")
    if path.suffix.lower() in (".html", ".htm"):
        ir = S.extract_ir(text)
        if ir is None:
            raise ValueError(f"{path}: #deck-ir が見つかりません（v1.0 の html-deck は import_deck_v1.py で取り込んでください）")
        return ir
    return json.loads(text)


def compile_to_file(ir: dict, out: Path, theme: str | None = None, data_dir: Path | None = None) -> dict:
    tokens = load_theme_tokens(theme or ir["meta"]["theme"], data_dir)
    result = compile_deck(ir, tokens)
    write_atomic(out, result["html"])
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deck IR v2.0 を単一 HTML へコンパイルする")
    parser.add_argument("source", help="Deck IR の JSON、または v2.0 html-deck の HTML")
    parser.add_argument("-o", "--out", required=True, help="出力 HTML パス")
    parser.add_argument("--theme", help="テーマ名（既定: meta.theme）")
    parser.add_argument("--json", action="store_true", help="警告と幾何情報を JSON で出力する")
    args = parser.parse_args(argv)
    try:
        ir = load_ir_from_path(Path(args.source).expanduser())
        if args.theme:
            ir["meta"]["theme"] = args.theme
        result = compile_to_file(ir, Path(args.out).expanduser())
    except S.DeckIrError as exc:
        print(json.dumps({"ok": False, "errors": exc.errors}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"ok": True, "out": str(args.out), "warnings": result["warnings"], "fit": result["fit"]}, ensure_ascii=False, indent=2))
    else:
        print(f"compiled: {args.out}")
        for w in result["warnings"]:
            print(f"warning: {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
