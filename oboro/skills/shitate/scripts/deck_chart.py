#!/usr/bin/env python3
"""Declarative Chart: ChartSpec（宣言的 JSON）を描画プリミティブ列へ変換する。

プリミティブは SVG（compile_deck.py）と PresentationML（export_pptx.py）の両方へ書き出せる形
（rect / line / polyline / polygon / circle / text、色は token:--*）で返す。
モノクロ印刷でも系列を区別できるよう、2 系列目以降は塗りパターン（hatch / dots / cross）と破線を併用する。
"""

from __future__ import annotations

import math

import deck_geometry as G

DEFAULT_PALETTE = ["token:--accent", "token:--border-strong", "token:--status-positive", "token:--status-caution"]
PATTERNS = [None, "hatch", "dots", "cross"]
DASHES = [None, "7 4", "2 3", "10 4 2 4"]
AXIS = "token:--border-subtle"
INK = "token:--ink-secondary"
MUTED = "token:--ink-muted"
LABEL_SIZE = 13
TITLE_SIZE = 15


def nice_step(span: float, target: int = 5) -> float:
    if span <= 0:
        return 1.0
    raw = span / target
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def fmt(v: float, unit: str = "") -> str:
    text = f"{v:,.0f}" if abs(v - round(v)) < 1e-9 else f"{v:,.1f}"
    return text + unit


def _series(spec: dict) -> tuple[list[str], list[dict], list[list[float | None]], str]:
    data = spec["data"]
    keys = [c["key"] for c in data["columns"]]
    cols = {c["key"]: c for c in data["columns"]}
    enc = spec["encoding"]
    ci = keys.index(enc["category"])
    cats = [str(r[ci]) for r in data["rows"]]
    vals = [[r[keys.index(v)] for r in data["rows"]] for v in enc["values"]]
    unit = cols[enc["values"][0]].get("unit", "") if enc["values"] else ""
    return cats, [cols[v] for v in enc["values"]], vals, unit


def chart_primitives(spec: dict, w: float, h: float) -> dict:
    """{prims, patterns, warnings} を返す。座標はチャート枠の左上原点。"""
    ctype = spec["chartType"]
    opts = spec.get("options", {}) or {}
    palette = (spec.get("encoding", {}).get("palette") or DEFAULT_PALETTE)
    cats, series_cols, vals, unit = _series(spec)
    prims: list[dict] = []
    patterns: list[tuple[str, str]] = []
    warnings: list[str] = []

    def color(i: int) -> str:
        return palette[i % len(palette)]

    def fill_for(i: int) -> dict:
        pat = PATTERNS[i % len(PATTERNS)]
        if pat:
            patterns.append((pat, color(i)))
            return {"fill": color(i), "pattern": pat}
        return {"fill": color(i)}

    top = 8.0
    if spec.get("title"):
        prims.append({"t": "text", "x": 0, "y": top + TITLE_SIZE, "text": spec["title"], "size": TITLE_SIZE, "weight": 700, "fill": "token:--ink-primary", "anchor": "start", "cls": "chart-title"})
        top += TITLE_SIZE + 14
    multi = len(series_cols) > 1 and ctype != "scatter"
    if multi and opts.get("legendPosition", "top") != "none":
        lx = 0.0
        for i, col in enumerate(series_cols):
            prims.append({"t": "rect", "x": lx, "y": top, "w": 14, "h": 14, "stroke": color(i), **fill_for(i)})
            prims.append({"t": "text", "x": lx + 20, "y": top + 12, "text": col.get("label", col["key"]), "size": LABEL_SIZE, "fill": INK, "anchor": "start", "cls": "chart-legend"})
            lx += 20 + G.text_width(col.get("label", col["key"]), LABEL_SIZE) + 18
        top += 28

    all_vals = [v for s in vals for v in s if v is not None]
    if ctype == "stacked-bar":
        sums = [sum((s[i] or 0) for s in vals) for i in range(len(cats))]
        all_vals = sums + [0]
    if ctype == "waterfall":
        run, totals = 0.0, [0.0]
        for v in vals[0]:
            run += v or 0
            totals.append(run)
        all_vals = totals
    scatter_x = vals[0] if ctype == "scatter" else None
    if ctype == "scatter":
        all_vals = [v for v in (vals[1] if len(vals) > 1 else vals[0]) if v is not None]
    for ann in spec.get("annotations", []) or []:
        all_vals.append(float(ann["value"]))
    lo = min([0.0] + all_vals)
    hi = max([0.0] + all_vals) or 1.0
    if opts.get("valueDomain"):
        lo, hi = float(opts["valueDomain"][0]), float(opts["valueDomain"][1])
    step = nice_step(hi - lo)
    lo = math.floor(lo / step) * step
    hi = math.ceil(hi / step) * step
    ticks = []
    v = lo
    while v <= hi + step / 1000:
        ticks.append(round(v, 10))
        v += step

    horizontal = ctype == "bar-horizontal"
    tick_w = max(G.text_width(fmt(t, unit), LABEL_SIZE) for t in ticks)
    if horizontal:
        cat_w = min(w * 0.38, max(G.text_width(c, LABEL_SIZE) for c in cats) + 10) if cats else 40
        plot = G.Rect(cat_w + 8, top + 4, w - cat_w - 8 - tick_w / 2 - 4, h - top - 4 - LABEL_SIZE - 14)
    else:
        bottom_label = LABEL_SIZE * 2 * 1.3 + 10
        plot = G.Rect(tick_w + 10, top + 8, w - tick_w - 10 - 6, h - top - 8 - bottom_label)
    if plot.w < 40 or plot.h < 40:
        warnings.append("chart area too small")
        return {"prims": prims, "patterns": patterns, "warnings": warnings}

    def vpos(val: float) -> float:
        r = (val - lo) / (hi - lo) if hi != lo else 0
        return plot.x + r * plot.w if horizontal else plot.bottom - r * plot.h

    # 格子線と値の目盛り
    for t in ticks:
        p = vpos(t)
        if opts.get("showGrid", True):
            line = (p, plot.y, p, plot.bottom) if horizontal else (plot.x, p, plot.right, p)
            prims.append({"t": "line", "x1": line[0], "y1": line[1], "x2": line[2], "y2": line[3], "stroke": AXIS, "width": 1})
        if horizontal:
            prims.append({"t": "text", "x": p, "y": plot.bottom + LABEL_SIZE + 8, "text": fmt(t, unit), "size": LABEL_SIZE, "fill": MUTED, "anchor": "middle", "cls": "chart-tick"})
        else:
            prims.append({"t": "text", "x": plot.x - 8, "y": p + LABEL_SIZE * 0.35, "text": fmt(t, unit), "size": LABEL_SIZE, "fill": MUTED, "anchor": "end", "cls": "chart-tick"})
    zero = vpos(max(lo, 0.0))
    axis = (zero, plot.y, zero, plot.bottom) if horizontal else (plot.x, zero, plot.right, zero)
    prims.append({"t": "line", "x1": axis[0], "y1": axis[1], "x2": axis[2], "y2": axis[3], "stroke": "token:--border-strong", "width": 1.5})

    n = max(1, len(cats))
    band = (plot.h if horizontal else plot.w) / n
    labels: list[G.Rect] = []

    def data_label(x: float, y: float, text: str, anchor: str = "middle") -> None:
        if not opts.get("showDataLabels", True):
            return
        tw = G.text_width(text, LABEL_SIZE)
        lx = x - tw / 2 if anchor == "middle" else x if anchor == "start" else x - tw
        r = G.Rect(lx, y - LABEL_SIZE, tw, LABEL_SIZE + 2)
        if any(not (r.right < o.x or o.right < r.x or r.bottom < o.y or o.bottom < r.y) for o in labels):
            return  # 重なるラベルは出さない
        labels.append(r)
        prims.append({"t": "text", "x": x, "y": y, "text": text, "size": LABEL_SIZE, "weight": 700, "fill": "token:--ink-primary", "anchor": anchor, "cls": "chart-data-label"})

    # カテゴリ軸ラベル
    if ctype != "scatter":
        for i, c in enumerate(cats):
            mid = (plot.y if horizontal else plot.x) + band * (i + 0.5)
            if horizontal:
                prims.append({"t": "text", "x": plot.x - 10, "y": mid + LABEL_SIZE * 0.35, "text": c, "size": LABEL_SIZE, "fill": INK, "anchor": "end", "cls": "chart-cat"})
            else:
                lines = G.wrap_text(c, band - 6, LABEL_SIZE)[:2]
                for k, line in enumerate(lines):
                    prims.append({"t": "text", "x": mid, "y": plot.bottom + LABEL_SIZE + 6 + k * LABEL_SIZE * 1.3, "text": line, "size": LABEL_SIZE, "fill": INK, "anchor": "middle", "cls": "chart-cat"})

    if ctype in ("bar", "bar-horizontal"):
        k = len(vals)
        inner = band * 0.7
        bw = inner / k
        for si, s in enumerate(vals):
            for i, v in enumerate(s):
                if v is None:
                    continue
                start = (plot.y if horizontal else plot.x) + band * i + (band - inner) / 2 + bw * si
                a, b = sorted((vpos(0 if lo <= 0 else lo), vpos(v)))
                if horizontal:
                    prims.append({"t": "rect", "x": a, "y": start, "w": b - a, "h": bw - 2, **fill_for(si), "stroke": color(si)})
                    data_label(b + 6 if v >= 0 else a - 6, start + bw / 2 + LABEL_SIZE * 0.35, fmt(v, unit), "start" if v >= 0 else "end")
                else:
                    prims.append({"t": "rect", "x": start, "y": a, "w": bw - 2, "h": b - a, **fill_for(si), "stroke": color(si)})
                    data_label(start + bw / 2 - 1, (a - 6) if v >= 0 else (b + LABEL_SIZE + 4), fmt(v, unit))
    elif ctype == "stacked-bar":
        bw = band * 0.6
        for i in range(len(cats)):
            acc = 0.0
            x = plot.x + band * i + (band - bw) / 2
            for si, s in enumerate(vals):
                v = s[i] or 0
                y0, y1 = vpos(acc), vpos(acc + v)
                prims.append({"t": "rect", "x": x, "y": min(y0, y1), "w": bw, "h": abs(y0 - y1), **fill_for(si), "stroke": "token:--surface-elevated"})
                acc += v
            data_label(x + bw / 2, vpos(acc) - 6, fmt(acc, unit))
    elif ctype == "waterfall":
        bw = band * 0.6
        run = 0.0
        prev_y = None
        for i, v in enumerate(vals[0]):
            v = v or 0
            y0, y1 = vpos(run), vpos(run + v)
            x = plot.x + band * i + (band - bw) / 2
            tone = color(0) if v >= 0 else "token:--status-caution"
            prims.append({"t": "rect", "x": x, "y": min(y0, y1), "w": bw, "h": max(1.0, abs(y0 - y1)), "fill": tone, "stroke": tone, **({"pattern": "hatch"} if v < 0 else {})})
            if v < 0:
                patterns.append(("hatch", tone))
            if prev_y is not None:
                prims.append({"t": "line", "x1": x - (band - bw), "y1": prev_y, "x2": x, "y2": prev_y, "stroke": MUTED, "width": 1, "dash": "3 3"})
            run += v
            prev_y = y1
            data_label(x + bw / 2, min(y0, y1) - 6, ("+" if v > 0 else "") + fmt(v, unit))
    elif ctype in ("line", "area"):
        for si, s in enumerate(vals):
            pts = [(plot.x + band * (i + 0.5), vpos(v)) for i, v in enumerate(s) if v is not None]
            if not pts:
                continue
            if ctype == "area":
                poly = [(pts[0][0], vpos(max(lo, 0)))] + pts + [(pts[-1][0], vpos(max(lo, 0)))]
                prims.append({"t": "polygon", "points": poly, "fill": color(si), "opacity": 0.16})
            prims.append({"t": "polyline", "points": pts, "stroke": color(si), "width": 2.5, "dash": DASHES[si % len(DASHES)]})
            for (x, y), v in zip(pts, [v for v in s if v is not None]):
                prims.append({"t": "circle", "cx": x, "cy": y, "r": 4, "fill": "token:--surface-elevated", "stroke": color(si)})
                if si == 0 or len(vals) == 1:
                    data_label(x, y - 10, fmt(v, unit))
    elif ctype == "scatter":
        xs = [v for v in scatter_x if v is not None] or [0]
        xlo, xhi = min(0.0, min(xs)), max(xs) or 1.0
        ys = vals[1] if len(vals) > 1 else vals[0]
        for i, (xv, yv) in enumerate(zip(scatter_x, ys)):
            if xv is None or yv is None:
                continue
            x = plot.x + (xv - xlo) / ((xhi - xlo) or 1) * plot.w
            y = vpos(yv)
            prims.append({"t": "circle", "cx": x, "cy": y, "r": 5, "fill": color(0), "stroke": color(0)})
            data_label(x + 8, y - 6, cats[i], "start")

    for ann in spec.get("annotations", []) or []:
        p = vpos(float(ann["value"]))
        stroke = ann.get("stroke", "token:--status-caution")
        if horizontal:
            prims.append({"t": "line", "x1": p, "y1": plot.y - 4, "x2": p, "y2": plot.bottom, "stroke": stroke, "width": 2, "dash": "6 4"})
            text = ann.get("label", fmt(ann["value"], unit))
            tw = G.text_width(text, LABEL_SIZE)
            # 線の右、入らなければ左、どちらも入らなければ枠内に収まる位置へ寄せる
            if p + 6 + tw <= w:
                label_x, anchor = p + 6, "start"
            elif p - 6 - tw >= 0:
                label_x, anchor = p - 6, "end"
            else:
                label_x, anchor = max(tw / 2, min(w - tw / 2, p)), "middle"
            prims.append({"t": "text", "x": label_x, "y": plot.y + LABEL_SIZE, "text": text, "size": LABEL_SIZE, "weight": 700, "fill": stroke, "anchor": anchor, "cls": "chart-threshold"})
        else:
            prims.append({"t": "line", "x1": plot.x, "y1": p, "x2": plot.right, "y2": p, "stroke": stroke, "width": 2, "dash": "6 4"})
            prims.append({"t": "text", "x": plot.right, "y": p - 6, "text": ann.get("label", fmt(ann["value"], unit)), "size": LABEL_SIZE, "weight": 700, "fill": stroke, "anchor": "end", "cls": "chart-threshold"})
    uniq: list[tuple[str, str]] = []
    for p in patterns:
        if p not in uniq:
            uniq.append(p)
    return {"prims": prims, "patterns": uniq, "warnings": warnings}
