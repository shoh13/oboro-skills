#!/usr/bin/env python3
"""Semantic Lesson Extractor: 保存済みの Transaction 列から、再利用できる編集傾向を教訓候補にする。

候補は下書きで、登録はしない。利用者が rule を確認して Sidecar の「登録」を押したものだけが
POST /api/lesson で lessons.jsonl に書かれる（reflexion-protocol.md の安全策）。

検知するパターン:
- chart-horizontal : 2 枚以上のチャートを bar → bar-horizontal に変えた
- overset-trim     : 2 枚以上のスライドで箇条書きを減らした、または autoFit を shrink-text にした
- visual-split     : ly_statement / ly_two_column から ly_visual_split へ切り替えた
- token-contrast   : :root トークン（色）を変えた。コントラスト比が分かれば併記する
"""

from __future__ import annotations

import json
import re

import deck_schema as S

CONTRAST_BASE = {"--ink-muted": "--surface-subtle", "--ink-secondary": "--surface-elevated", "--ink-primary": "--surface-elevated",
                 "--accent": "--surface-elevated", "--status-caution": "--surface-elevated", "--status-positive": "--surface-elevated"}


def _contrast(a: str, b: str) -> float | None:
    import workbench_io

    return workbench_io.contrast_ratio(a, b) if a and b else None


def _pairs(tx: dict):
    """(step, 変更前の値) を返す。inverseSteps は steps と逆順で 1 対 1 に並ぶ（model.js / deck_patch.apply_ops と同じ）。"""
    steps = [st for st in tx.get("steps", []) or [] if isinstance(st, dict) and isinstance(st.get("path"), list)]
    inverses = list(reversed(tx.get("inverseSteps", []) or []))
    if len(inverses) != len(steps):
        inverses = [None] * len(steps)
    first_old: dict[str, object] = {}
    for st, inv in zip(steps, inverses):
        key = json.dumps(st["path"], ensure_ascii=False)
        old = inv.get("value") if isinstance(inv, dict) and inv.get("op") == "set" else None
        # 同じ場所を 1 つの Transaction で何度も変えたとき（結合された入力など）は、最初の変更前の値を使う
        yield st, first_old.setdefault(key, old)


def _find_node(ir: dict | None, node_id: str) -> dict | None:
    if not ir:
        return None
    for slide in ir.get("slides", []):
        for n, _ in S.iter_nodes(slide.get("nodes", [])):
            if n.get("id") == node_id:
                return n
    return None


def _list_len(blocks) -> int:
    return sum(len(b.get("items", [])) for b in blocks or [] if isinstance(b, dict) and b.get("type") in ("bulletList", "numberList"))


def extract_candidates(transactions: list, ir: dict | None = None) -> list[dict]:
    charts: dict[str, dict] = {}
    trims: dict[str, dict] = {}
    switches: list[tuple[str, str, str]] = []
    tokens: dict[str, list] = {}
    for tx in transactions:
        if not isinstance(tx, dict) or tx.get("actor", "human") != "human":
            continue
        for st, old in _pairs(tx):
            path = st["path"]
            new = st.get("value")
            if path[-2:] == ["spec", "chartType"] and old == "bar" and new == "bar-horizontal":
                charts[path[-3]] = {"slide": path[1] if len(path) > 1 else None}
            elif path[-1] == "spec" and isinstance(old, dict) and isinstance(new, dict) and old.get("chartType") == "bar" and new.get("chartType") == "bar-horizontal":
                charts[path[-2]] = {"slide": path[1] if len(path) > 1 else None}
            elif path[-1] == "autoFit" and new == "shrink-text":
                trims[str(path[1])] = {"kind": "shrink", "node": path[-2]}
            elif path[-1] == "blocks" and _list_len(old) > _list_len(new) > 0:
                trims[str(path[1])] = {"kind": "trim", "node": path[-2], "before": _list_len(old), "after": _list_len(new)}
            elif len(path) == 3 and path[0] == "slides" and path[2] == "layoutId" and new == "ly_visual_split" and old in ("ly_statement", "ly_two_column"):
                switches.append((path[1], old, new))
            elif len(path) == 3 and path[:2] == ["meta", "tokenOverrides"] and isinstance(new, str):
                tokens.setdefault(path[2], []).append((old, new))
    out: list[dict] = []
    if len(charts) >= 2:
        labels = []
        for nid in charts:
            node = _find_node(ir, nid)
            if node and node.get("kind") == "chart":
                spec = node["spec"]
                keys = [c["key"] for c in spec["data"]["columns"]]
                ci = keys.index(spec["encoding"]["category"])
                labels.extend(str(r[ci]) for r in spec["data"]["rows"])
        longest = max((len(x) for x in labels), default=0)
        per = round(len(labels) / len(charts)) if labels else 0
        out.append({
            "pattern": "chart-horizontal", "evidence": f"{len(charts)} 件のチャート",
            "trigger": "html-deck で日本語カテゴリの棒グラフを作るとき",
            "before": f"chartType: bar（日本語カテゴリ最長 {longest} 文字×{per} 本）" if labels else "chartType: bar",
            "after": "chartType: bar-horizontal",
            "rule": "日本語ラベルが 5 文字以上または 5 項目以上の棒グラフは、最初から水平棒グラフ（bar-horizontal）を選ぶ。",
        })
    if len(trims) >= 2:
        counts = [t for t in trims.values() if t["kind"] == "trim"]
        before = max((t["before"] for t in counts), default=0)
        after = max((t["after"] for t in counts), default=0)
        layouts = set()
        for sid in trims:
            slide = next((s for s in (ir or {}).get("slides", []) if s.get("slideId") == sid), None)
            if slide:
                layouts.add(slide.get("layoutId"))
        where = "・".join(sorted(x for x in layouts if x)) or "本文欄"
        out.append({
            "pattern": "overset-trim", "evidence": f"{len(trims)} 枚のスライド",
            "trigger": f"{where} の本文に箇条書きを入れるとき",
            "before": f"1 スライドの箇条書き {before} 項目（枠溢れ）" if before else "枠溢れを autoFit: shrink-text で縮小",
            "after": f"箇条書き {after} 項目以内" if after else "箇条書きを減らして標準サイズで収める",
            "rule": f"{where} の本文欄は箇条書き {after or 4} 項目・各 35 文字以内を上限とし、超えるときはスライドを分割する。",
        })
    if switches:
        olds = sorted({o for _, o, _ in switches})
        out.append({
            "pattern": "visual-split", "evidence": f"{len(switches)} 枚のスライド",
            "trigger": "構成要素の因果関係やデータ経路を説明するスライドを作るとき",
            "before": f"layoutId: {' / '.join(olds)}（テキストのみ）", "after": "layoutId: ly_visual_split（図解＋要点）",
            "rule": "構成要素の因果関係やデータ経路を説明するスライドは、2 カラム本文ではなく ly_visual_split の図解を割り当てる。",
        })
    theme_tokens = {}
    if ir:
        try:
            import compile_deck

            theme_tokens = {**compile_deck.load_theme_tokens(ir["meta"]["theme"]), **(ir["meta"].get("tokenOverrides") or {})}
        except (ValueError, KeyError, OSError):
            theme_tokens = dict((ir.get("meta") or {}).get("tokenOverrides") or {})
    for name, changes in sorted(tokens.items()):
        first_old = changes[0][0]
        last_new = changes[-1][1]
        if first_old == last_new or not re.fullmatch(r"#[0-9a-fA-F]{6}", str(last_new).strip()):
            continue
        base = CONTRAST_BASE.get(name)
        bg = theme_tokens.get(base, "") if base else ""
        r_old = _contrast(str(first_old or ""), bg) if first_old and bg else None
        r_new = _contrast(last_new, bg) if bg else None
        fmt = lambda v, r: f"{name}: {v}" + (f" ({r:.2f}:1)" if r else "")  # noqa: E731
        rule = (f"{name} は {base} 上でコントラスト比 {max(4.5, round((r_new or 4.5) - 0.5, 1))}:1 以上を確保する。" if r_new
                else f"{name} はテーマ全体のトークンとして調整し、ノード単位の色指定にしない。")
        out.append({
            "pattern": "token-contrast", "evidence": f"{name} を {len(changes)} 回調整",
            "trigger": f"{name} を決めるとき", "before": fmt(first_old or "(テーマ既定)", r_old), "after": fmt(last_new, r_new), "rule": rule,
        })
    return out


def _bigrams(text: str) -> set[str]:
    t = re.sub(r"\s+", "", text or "")
    return {t[i:i + 2] for i in range(len(t) - 1)}


def attach_duplicates(candidates: list[dict], existing: list[dict], threshold: float = 0.5) -> list[dict]:
    """既存の教訓と rule が似ている候補に duplicateOf（置き換え提案）を付ける。"""
    out = []
    for c in candidates:
        cb = _bigrams(c["rule"])
        best = None
        for rec in existing:
            rb = _bigrams(rec.get("rule", ""))
            if not cb or not rb:
                continue
            score = len(cb & rb) / len(cb | rb)
            if score >= threshold and (best is None or score > best[0]):
                best = (score, rec)
        out.append({**c, **({"duplicateOf": {"id": best[1].get("id"), "rule": best[1].get("rule"), "similarity": round(best[0], 2)}} if best else {})})
    return out
