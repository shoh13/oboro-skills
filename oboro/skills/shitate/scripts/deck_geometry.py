#!/usr/bin/env python3
"""Deck IR の幾何計算: 文字幅の推定、Auto Layout、Bound Connector の直交ルーティング。

compile_deck.py（HTML/SVG）と export_pptx.py（PresentationML）が同じ結果を使うため、
座標はすべて論理 1280x720 空間の float で返し、描画形式には依存しない。
"""

from __future__ import annotations

import heapq
import math
import unicodedata
from dataclasses import dataclass

import deck_schema as S

SAFETY = 1.10  # OS 間のフォント幅差（5〜10%）を吸収する安全率
LABEL_PAD = 12  # SVG 図形内ラベルの右端に確保する余白


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    def inflate(self, m: float) -> "Rect":
        return Rect(self.x - m, self.y - m, self.w + 2 * m, self.h + 2 * m)

    def as_dict(self) -> dict:
        return {"x": round(self.x, 2), "y": round(self.y, 2), "w": round(self.w, 2), "h": round(self.h, 2)}


def rect_of(frame: dict) -> Rect:
    return Rect(float(frame.get("x", 0)), float(frame.get("y", 0)), float(frame.get("w", 0)), float(frame.get("h", 0)))


# ---------------------------------------------------------------- 文字幅の推定

def char_em(ch: str) -> float:
    if ch == " ":
        return 0.3
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 1.0
    if ch.isdigit():
        return 0.6
    if ch.isupper():
        return 0.66
    if ch.islower():
        return 0.54
    return 0.5


def text_width(text: str, size: float, weight: int = 400, tracking: float = 0.0) -> float:
    base = sum(char_em(c) for c in text) * size
    if weight >= 600:
        base *= 1.05
    return (base + tracking * size * len(text)) * SAFETY


def _tokens(text: str) -> list[str]:
    """改行候補で区切る。和文は 1 文字ごと、欧文は語ごと。"""
    out: list[str] = []
    buf = ""
    for ch in text:
        if unicodedata.east_asian_width(ch) in ("W", "F"):
            if buf:
                out.append(buf)
                buf = ""
            out.append(ch)
        elif ch == " ":
            buf += ch
            out.append(buf)
            buf = ""
        else:
            buf += ch
    if buf:
        out.append(buf)
    return out


def wrap_text(text: str, width: float, size: float, weight: int = 400, tracking: float = 0.0) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        line = ""
        for tok in _tokens(para):
            cand = line + tok
            if line and text_width(cand.rstrip(), size, weight, tracking) > width:
                lines.append(line.rstrip())
                line = tok.lstrip()
            else:
                line = cand
        lines.append(line.rstrip())
    return lines


def typography(master: dict, role: str | None) -> dict:
    typo = master.get("typography", {})
    key = S.ROLE_TYPOGRAPHY.get(role or "body", role or "body")
    spec = typo.get(key) or typo.get("body") or {"size": 17, "weight": 400, "leading": 1.6}
    return {"size": 17, "weight": 400, "leading": 1.6, "tracking": 0, **spec}


def runs_text(runs: list) -> str:
    return "".join(r.get("text", "") for r in runs or [])


def block_lines(node: dict, master: dict, width: float, scale: float = 1.0) -> list[tuple[str, dict, list[str]]]:
    """テキストノードの各段落を (種類, 書式, 折り返し済み行) にする。"""
    role = node.get("role")
    out = []
    for block in node.get("blocks", []) or []:
        spec = typography(master, block.get("styleRole") or role)
        size = spec["size"] * scale
        if block.get("type") in ("bulletList", "numberList"):
            for item in block.get("items", []):
                out.append(("li", spec, wrap_text(runs_text(item.get("runs")), width - size * 1.3, size, spec["weight"], spec.get("tracking", 0))))
        else:
            out.append(("p", spec, wrap_text(runs_text(block.get("runs")), width, size, spec["weight"], spec.get("tracking", 0))))
    return out


def estimate_text_height(node: dict, master: dict, width: float, scale: float = 1.0) -> float:
    total = 0.0
    parts = block_lines(node, master, width, scale)
    for i, (_kind, spec, lines) in enumerate(parts):
        size = spec["size"] * scale
        total += len(lines) * size * spec.get("leading", 1.6)
        if i:
            total += size * 0.45
    return total


def fit_scale(node: dict, master: dict, rect: Rect) -> tuple[float, bool]:
    """autoFit に従って (文字倍率, 溢れ予測) を返す。shrink-text は 100→92→85%（下限 13px）。"""
    if node.get("kind") not in ("text", "shape") or not node.get("blocks"):
        return 1.0, False
    if estimate_text_height(node, master, rect.w) <= rect.h:
        return 1.0, False
    if node.get("autoFit") == "shrink-text":
        for s in (0.92, 0.85):
            min_size = min(typography(master, b.get("styleRole") or node.get("role"))["size"] for b in node["blocks"])
            if min_size * s < 13:
                break
            if estimate_text_height(node, master, rect.w, s) <= rect.h:
                return s, False
        return 0.85, True
    return 1.0, node.get("autoFit") != "grow-box"


def estimate_box_height(node: dict, master: dict, w: float) -> float | None:
    """表と KPI カードの内容の高さを compile_deck.py の CSS に合わせて見積もる。それ以外は None。"""
    def lines(text: object, width: float, size: float, weight: int = 400) -> int:
        return len(wrap_text("" if text is None else str(text), max(width, size), size, weight))

    if node.get("kind") == "table":
        fs = typography(master, "body")["size"] - 2
        cols = node.get("columns", [])
        widths = [c.get("widthRatio", 1 / max(len(cols), 1)) * w - 24 for c in cols]
        head = max((lines(c.get("label", c.get("key", "")), cw, fs * 0.85) for c, cw in zip(cols, widths)), default=1)
        total = head * fs * 0.85 * 1.5 + 18 + 2
        for row in node.get("rows", []):
            total += max((lines(v, cw, fs) for v, cw in zip(row, widths)), default=1) * fs * 1.5 + 18 + 1
        return total
    if node.get("kind") == "kpi-card":
        cap, body = typography(master, "caption"), typography(master, "body")
        inner = w - 40
        parts = [lines(node.get("label"), inner, cap["size"]) * cap["size"] * cap["leading"],
                 lines(node.get("value"), inner, node.get("valueSize", 44), 700) * node.get("valueSize", 44) * 1.1]
        if node.get("delta"):
            parts.append(lines(node["delta"], inner, cap["size"]) * cap["size"] * cap["leading"])
        if node.get("description"):
            size = body["size"] * 0.9
            parts.append(lines(node["description"], inner, size) * size * body["leading"])
        return sum(parts) + 5.6 * (len(parts) - 1) + 36 + 3
    return None


# ---------------------------------------------------------------- Auto Layout

def _content_size(node: dict, master: dict, w: float) -> float:
    if node.get("kind") in ("text", "shape") and node.get("blocks"):
        return estimate_text_height(node, master, w) + 4
    return float(node.get("transform", {}).get("h", 0))


def stack(container: Rect, children: list[dict], master: dict, direction: str, gap: float, padding: float = 0,
          justify: str = "start", align: str = "stretch") -> dict[str, Rect]:
    """stack-v / stack-h の配置。子の constraints（fixed/hug/fill）で主軸の寸法を決める。"""
    inner = Rect(container.x + padding, container.y + padding, max(0, container.w - 2 * padding), max(0, container.h - 2 * padding))
    vertical = direction in ("vertical", "stack-v")
    main_total = inner.h if vertical else inner.w
    sizes: list[float | None] = []
    for child in children:
        tf = child.get("transform", {})
        cons = child.get("constraints", {}) or {}
        sizing = cons.get("sizingY" if vertical else "sizingX", "fixed")
        if sizing == "fill":
            sizes.append(None)
        elif sizing == "hug" or child.get("autoFit") == "grow-box":
            cross = inner.w if vertical else float(tf.get("w", 0))
            size = _content_size(child, master, cross) if vertical else float(tf.get("w", 0))
            if vertical and child.get("autoFit") == "grow-box":
                size = max(size, float(tf.get("h", 0)))
            sizes.append(max(size, float(cons.get("minH" if vertical else "minW", 0))))
        else:
            sizes.append(float(tf.get("h" if vertical else "w", 0)))
    fixed = sum(s for s in sizes if s is not None) + gap * max(0, len(children) - 1)
    fills = sizes.count(None)
    fill_size = max(0.0, (main_total - fixed) / fills) if fills else 0.0
    resolved = [fill_size if s is None else s for s in sizes]
    used = sum(resolved) + gap * max(0, len(children) - 1)
    offset = 0.0
    if not fills:
        if justify == "center":
            offset = max(0.0, (main_total - used) / 2)
        elif justify == "end":
            offset = max(0.0, main_total - used)
    out: dict[str, Rect] = {}
    cursor = (inner.y if vertical else inner.x) + offset
    for child, size in zip(children, resolved):
        tf = child.get("transform", {})
        cons = child.get("constraints", {}) or {}
        if vertical:
            cw = inner.w if align == "stretch" or cons.get("sizingX") == "fill" else float(tf.get("w", inner.w))
            cx = inner.x + ((inner.w - cw) / 2 if align == "center" else (inner.w - cw) if align == "end" else 0)
            out[child["id"]] = Rect(cx, cursor, cw, size)
        else:
            ch = inner.h if align == "stretch" or cons.get("sizingY") == "fill" else float(tf.get("h", inner.h))
            cy = inner.y + ((inner.h - ch) / 2 if align == "center" else (inner.h - ch) if align == "end" else 0)
            out[child["id"]] = Rect(cursor, cy, size, ch)
        cursor += size + gap
    return out


def grid(container: Rect, children: list[dict], columns: int, gap: float, padding: float = 0) -> dict[str, Rect]:
    columns = max(1, int(columns or 2))
    inner = Rect(container.x + padding, container.y + padding, container.w - 2 * padding, container.h - 2 * padding)
    rows = max(1, math.ceil(len(children) / columns))
    cw = (inner.w - gap * (columns - 1)) / columns
    rh = (inner.h - gap * (rows - 1)) / rows
    return {
        c["id"]: Rect(inner.x + (i % columns) * (cw + gap), inner.y + (i // columns) * (rh + gap), cw, rh)
        for i, c in enumerate(children)
    }


def layout_children(group: dict, rect: Rect, master: dict) -> dict[str, Rect]:
    """group の子を絶対座標で返す。free では子の transform を group 原点からの相対座標とみなす。"""
    children = [c for c in group.get("nodes", []) if c.get("visible", True) is not False]
    mode = group.get("layoutMode", "free")
    pad = float(group.get("padding", 0))
    gap = float(group.get("gap", 12))
    if mode in ("stack-v", "stack-h"):
        return stack(rect, children, master, mode, gap, pad, group.get("distribute", "start"), group.get("align", "stretch"))
    if mode == "grid":
        return grid(rect, children, group.get("columns", 2), gap, pad)
    return {c["id"]: Rect(rect.x + rect_of(c["transform"]).x, rect.y + rect_of(c["transform"]).y, rect_of(c["transform"]).w, rect_of(c["transform"]).h) for c in children}


def resolve_slide(slide: dict, layout: dict, master: dict) -> dict[str, Rect]:
    """スライド上の全ノードの論理矩形（絶対座標）。diagram-frame の子は frame の viewBox 座標系で返す。"""
    nodes = [n for n in slide.get("nodes", []) if n.get("visible", True) is not False]
    out: dict[str, Rect] = {n["id"]: rect_of(n["transform"]) for n in nodes}
    slots = {ph["slotId"]: ph for ph in layout.get("placeholders", [])}
    by_slot: dict[str, list[dict]] = {}
    for n in nodes:
        if n.get("slotId") in slots:
            by_slot.setdefault(n["slotId"], []).append(n)
    for slot_id, members in by_slot.items():
        ph = slots[slot_id]
        auto = ph.get("autoLayout")
        if not auto:
            continue
        frame = rect_of(ph["frame"])
        if auto.get("direction") == "horizontal" and all(m.get("kind") == "kpi-card" for m in members):
            members_fill = [{**m, "constraints": {**(m.get("constraints") or {}), "sizingX": "fill"}} for m in members]
            out.update(stack(frame, members_fill, master, "horizontal", float(auto.get("gap", 16)), 0, auto.get("justify", "start")))
        else:
            out.update(stack(frame, members, master, auto.get("direction", "vertical"), float(auto.get("gap", 16)), 0, auto.get("justify", "start")))
    for n in nodes:
        _resolve_children(n, out[n["id"]], master, out)
    return out


def _resolve_children(node: dict, rect: Rect, master: dict, out: dict[str, Rect]) -> None:
    if node.get("kind") == "group":
        placed = layout_children(node, rect, master)
        out.update(placed)
        for c in node.get("nodes", []):
            if c["id"] in placed:
                _resolve_children(c, placed[c["id"]], master, out)
    elif node.get("kind") == "diagram-frame":
        for c, _ in S.iter_nodes(node.get("nodes", [])):
            out[c["id"]] = rect_of(c["transform"])


def frame_fit(rect: Rect, view_box: dict | None) -> tuple[float, float, float]:
    """diagram-frame の viewBox を枠へ縦横比を保って収める（SVG の xMidYMid meet と同じ）。(倍率, x 原点, y 原点)。"""
    vb = view_box or {"w": rect.w, "h": rect.h}
    vw, vh = float(vb.get("w") or rect.w or 1), float(vb.get("h") or rect.h or 1)
    s = min(rect.w / vw, rect.h / vh) if vw and vh else 1.0
    return s, rect.x + (rect.w - vw * s) / 2, rect.y + (rect.h - vh * s) / 2


# ---------------------------------------------------------------- Bound Connectors

DIRS = {"top": (0, -1), "bottom": (0, 1), "left": (-1, 0), "right": (1, 0)}


def anchor_point(rect: Rect, side: str, t: float) -> tuple[float, float]:
    if side == "top":
        return rect.x + rect.w * t, rect.y
    if side == "bottom":
        return rect.x + rect.w * t, rect.bottom
    if side == "left":
        return rect.x, rect.y + rect.h * t
    return rect.right, rect.y + rect.h * t


def auto_side(a: Rect, b: Rect) -> str:
    dx, dy = b.cx - a.cx, b.cy - a.cy
    if abs(dx) * a.h > abs(dy) * a.w:
        return "right" if dx > 0 else "left"
    return "bottom" if dy > 0 else "top"


def _seg_hits(p: tuple[float, float], q: tuple[float, float], r: Rect) -> bool:
    """軸平行の線分 pq が矩形 r の内部を通るか（辺上は通過可）。"""
    eps = 1e-6
    if abs(p[1] - q[1]) < eps:
        y = p[1]
        lo, hi = sorted((p[0], q[0]))
        return r.y + eps < y < r.bottom - eps and lo < r.right - eps and hi > r.x + eps
    x = p[0]
    lo, hi = sorted((p[1], q[1]))
    return r.x + eps < x < r.right - eps and lo < r.bottom - eps and hi > r.y + eps


def _inside(pt: tuple[float, float], r: Rect) -> bool:
    return r.x < pt[0] < r.right and r.y < pt[1] < r.bottom


def route_orthogonal(start: tuple[float, float], start_side: str, end: tuple[float, float], end_side: str,
                     obstacles: list[Rect], margin: float = 14, bend_penalty: float = 40) -> list[tuple[float, float]]:
    """障害物を避ける直交経路。候補格子（障害物の辺±余白と端点）上を、曲がり回数のペナルティ付き A* で探す。"""
    sd, ed = DIRS[start_side], DIRS[end_side]
    s_stub = (start[0] + sd[0] * margin, start[1] + sd[1] * margin)
    e_stub = (end[0] + ed[0] * margin, end[1] + ed[1] * margin)
    inflated = [o.inflate(margin - 1) for o in obstacles]
    xs = {s_stub[0], e_stub[0], (s_stub[0] + e_stub[0]) / 2}
    ys = {s_stub[1], e_stub[1], (s_stub[1] + e_stub[1]) / 2}
    for o in obstacles:
        xs.update((o.x - margin, o.right + margin))
        ys.update((o.y - margin, o.bottom + margin))
    xs_l, ys_l = sorted(round(x, 3) for x in xs), sorted(round(y, 3) for y in ys)
    s_key = (round(s_stub[0], 3), round(s_stub[1], 3))
    e_key = (round(e_stub[0], 3), round(e_stub[1], 3))
    points = {(x, y) for x in xs_l for y in ys_l if not any(_inside((x, y), r) for r in inflated)}
    points.update((s_key, e_key))

    def neighbors(pt):
        x, y = pt
        ix, iy = xs_l.index(x), ys_l.index(y)
        for dx, dy, nx, ny in (
            (1, 0, xs_l[ix + 1] if ix + 1 < len(xs_l) else None, y),
            (-1, 0, xs_l[ix - 1] if ix > 0 else None, y),
            (0, 1, x, ys_l[iy + 1] if iy + 1 < len(ys_l) else None),
            (0, -1, x, ys_l[iy - 1] if iy > 0 else None),
        ):
            if nx is None or ny is None:
                continue
            q = (nx, ny)
            if q in points and not any(_seg_hits(pt, q, r) for r in inflated):
                yield (dx, dy), q

    def h(pt):
        return abs(pt[0] - e_key[0]) + abs(pt[1] - e_key[1])

    seq = 0
    heap = [(h(s_key), 0.0, seq, s_key, sd, None)]
    best: dict = {(s_key, sd): 0.0}
    parents: dict = {}
    found = None
    while heap:
        _f, g, _s, pt, d, parent = heapq.heappop(heap)
        if pt == "GOAL":
            found = parent
            break
        if (pt, d) in parents:
            continue
        parents[(pt, d)] = parent
        if pt == e_key:
            # 端点の外向き方向と逆向きに入れば最後の線分が曲がらない。曲がるならペナルティを足して目的地候補にする
            seq += 1
            heapq.heappush(heap, (g + (0 if d == (-ed[0], -ed[1]) else bend_penalty), g, seq, "GOAL", d, (pt, d)))
        for nd, q in neighbors(pt):
            if nd == (-d[0], -d[1]):
                continue
            cost = g + abs(q[0] - pt[0]) + abs(q[1] - pt[1]) + (bend_penalty if nd != d else 0)
            if cost < best.get((q, nd), float("inf")):
                best[(q, nd)] = cost
                seq += 1
                heapq.heappush(heap, (cost + h(q), cost, seq, q, nd, (pt, d)))
    if found is None:
        mid = (s_stub[0], e_stub[1]) if start_side in ("top", "bottom") else (e_stub[0], s_stub[1])
        return simplify([start, s_stub, mid, e_stub, end])
    chain = []
    cur = found
    while cur is not None:
        chain.append(cur[0])
        cur = parents.get(cur)
    chain.reverse()
    return simplify([start] + chain + [end])


def simplify(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for p in points:
        p = (round(p[0], 2), round(p[1], 2))
        if out and p == out[-1]:
            continue
        if len(out) >= 2:
            a, b = out[-2], out[-1]
            if (abs(a[0] - b[0]) < 1e-6 and abs(b[0] - p[0]) < 1e-6) or (abs(a[1] - b[1]) < 1e-6 and abs(b[1] - p[1]) < 1e-6):
                out[-1] = p
                continue
        out.append(p)
    return out


def point_at(points: list[tuple[float, float]], t: float) -> tuple[float, float, bool]:
    """折れ線上の割合 t の位置と、その区間が水平かどうか。"""
    lengths = [math.dist(points[i], points[i + 1]) for i in range(len(points) - 1)]
    total = sum(lengths) or 1.0
    target = total * max(0.0, min(1.0, t))
    for i, seg in enumerate(lengths):
        if target <= seg or i == len(lengths) - 1:
            a, b = points[i], points[i + 1]
            r = 0 if seg == 0 else min(1.0, target / seg)
            return a[0] + (b[0] - a[0]) * r, a[1] + (b[1] - a[1]) * r, abs(a[1] - b[1]) < 1e-6
        target -= seg
    return points[-1][0], points[-1][1], True


def place_label(spec: dict, points: list[tuple[float, float]], obstacles: list[Rect], bounds: Rect | None) -> dict:
    """ラベルを、指定の位置 t から順に経路上の候補と線の両側を試し、図形にも枠外にもかからない位置へ置く。"""
    text = spec["text"]
    off = spec.get("offset") or {}
    bg_w = text_width(text, 13) + 6 + 2 * LABEL_PAD
    t0 = float(spec.get("t", 0.5))
    fallback = None
    for t in (t0, 0.5, 0.3, 0.7, 0.15, 0.85):
        px, py, horizontal = point_at(points, t)
        dx = float(off.get("dx", 0 if horizontal else 10))
        dy = float(off.get("dy", -10 if horizontal else 0))
        for side in (1, -1):
            x = px + dx if side > 0 or horizontal else px - abs(dx) - bg_w + 6
            y = py + (dy if side > 0 or not horizontal else -dy + 4)
            box = Rect(x - 6, y - 13 / 2 - 5, bg_w, 23)
            if bounds is not None and (box.x < bounds.x + 2 or box.right > bounds.right - 2 or box.y < bounds.y + 2 or box.bottom > bounds.bottom - 2):
                continue
            cand = {"x": x, "y": y, "text": text}
            fallback = fallback or cand
            if not any(not (box.right <= o.x or o.right <= box.x or box.bottom <= o.y or o.bottom <= box.y) for o in obstacles):
                return cand
    if fallback:
        return fallback
    px, py, horizontal = point_at(points, t0)
    x, y = px + float(off.get("dx", 0 if horizontal else 10)), py + float(off.get("dy", -10 if horizontal else 0))
    if bounds is not None:
        x = max(bounds.x + 8, min(bounds.right - bg_w + 4, x))
        y = max(bounds.y + 14, min(bounds.bottom - 8, y))
    return {"x": x, "y": y, "text": text}


def route_connector(cn: dict, rects: dict[str, Rect], siblings: list[str], bounds: Rect | None = None) -> dict:
    """コネクタ 1 本の経路とラベル位置を求める。"""
    a = rects[cn["from"]["nodeId"]]
    b = rects[cn["to"]["nodeId"]]
    fa = cn["from"].get("anchor") or {}
    ta = cn["to"].get("anchor") or {}
    s_side = fa.get("side", "auto")
    e_side = ta.get("side", "auto")
    if s_side == "auto":
        s_side = auto_side(a, b)
    if e_side == "auto":
        e_side = auto_side(b, a)
    start = anchor_point(a, s_side, float(fa.get("t", 0.5)))
    end = anchor_point(b, e_side, float(ta.get("t", 0.5)))
    routing = cn.get("routing", "orthogonal")
    waypoints = [(float(w["x"]), float(w["y"])) for w in cn.get("waypoints", []) or []]
    if routing == "straight":
        points = [start] + waypoints + [end]
    elif routing == "elbow" or waypoints:
        mid = [(end[0], start[1])] if s_side in ("left", "right") else [(start[0], end[1])]
        points = simplify([start] + (waypoints or mid) + [end])
    else:
        obstacles = [rects[i] for i in siblings if i in rects and i not in (cn["from"]["nodeId"], cn["to"]["nodeId"])]
        points = route_orthogonal(start, s_side, end, e_side, obstacles)
    label = None
    if cn.get("label") and cn["label"].get("text"):
        label = place_label(cn["label"], points, [rects[i] for i in siblings if i in rects], bounds)
    return {"points": points, "label": label, "startSide": s_side, "endSide": e_side}
