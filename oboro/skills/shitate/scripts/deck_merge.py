#!/usr/bin/env python3
"""Deck IR の 3-Way セマンティックマージ（slideId・nodeId・プロパティパス単位）。

base（Sidecar が読み込んだ版）、local（Sidecar の編集後）、remote（ディスク上の外部更新後）を比べる。
- 片方だけが変えた値はその値を採る。
- ID を持つ配列（slides / nodes / connectors ...）は ID ごとに再帰的にマージし、並び順も統合する。
- 両方が同じ場所を別の値に変えたときだけ衝突として返す。

衝突の解決（resolutions）は {衝突キー: "local" | "remote" | "both"}。"both" は remote を採ったうえで、
local 側の要素（ノードまたはスライド）を新しい ID で複製して隣に残す。
"""

from __future__ import annotations

import copy
from typing import Any

import deck_schema as S

MISSING = object()


def _cp(v: Any) -> Any:
    return v if v is MISSING else copy.deepcopy(v)  # 番兵は deepcopy すると別物になる


def _id_key(items: list) -> str | None:
    """全要素が同じ ID キーを持つ配列なら、そのキーを返す。"""
    if not items or not all(isinstance(x, dict) for x in items):
        return None
    for k in S.ID_KEYS:
        if all(isinstance(x.get(k), str) for x in items):
            ids = [x[k] for x in items]
            if len(set(ids)) == len(ids):
                return k
    return None


def _keyed(*lists: Any) -> str | None:
    present = [x for x in lists if x is not MISSING]
    if not all(isinstance(x, list) for x in present):
        return None
    keys = {_id_key(x) for x in present if x}
    keys.discard(None)
    if len(keys) != 1:
        return None
    key = keys.pop()
    for x in present:
        if x and _id_key(x) != key:
            return None
    return key


def _merge_order(b: list[str], l: list[str], r: list[str]) -> list[str]:
    if l == b:
        return list(r)
    if r == b:
        return list(l)
    out = list(l)
    for i, x in enumerate(r):
        if x not in out:
            prev = r[i - 1] if i else None
            out.insert(out.index(prev) + 1 if prev in out else len(out), x)
    return out


class _Merger:
    def __init__(self, resolutions: dict[str, str]):
        self.resolutions = resolutions
        self.conflicts: list[dict] = []
        self.duplicates: list[tuple[list, Any]] = []

    def merge(self, b: Any, l: Any, r: Any, path: list) -> Any:
        if l == r:
            return _cp(l)
        if l == b:
            return _cp(r)
        if r == b:
            return _cp(l)
        if all(isinstance(x, dict) for x in (b, l, r) if x is not MISSING) and l is not MISSING and r is not MISSING:
            bb = b if isinstance(b, dict) else {}
            out = {}
            for k in sorted(set(bb) | set(l) | set(r)):
                v = self.merge(bb.get(k, MISSING), l.get(k, MISSING), r.get(k, MISSING), path + [k])
                if v is not MISSING:
                    out[k] = v
            return out
        key = _keyed(b, l, r) if l is not MISSING and r is not MISSING else None
        if key:
            bl = b if isinstance(b, list) else []
            idx = lambda xs: {x[key]: x for x in xs}  # noqa: E731
            bi, li, ri = idx(bl), idx(l), idx(r)
            merged = {}
            for i in list(li) + [x for x in ri if x not in li] + [x for x in bi if x not in li and x not in ri]:
                v = self.merge(bi.get(i, MISSING), li.get(i, MISSING), ri.get(i, MISSING), path + [i])
                if v is not MISSING:
                    merged[i] = v
            order = _merge_order([x[key] for x in bl], [x[key] for x in l], [x[key] for x in r])
            order = [i for i in order if i in merged] + [i for i in merged if i not in order]
            return [merged[i] for i in order]
        return self.conflict(b, l, r, path)

    def conflict(self, b: Any, l: Any, r: Any, path: list) -> Any:
        ckey = "/".join(str(p) for p in path)
        plain = lambda v: None if v is MISSING else v  # noqa: E731
        choice = self.resolutions.get(ckey)
        if choice == "remote":
            return _cp(r)
        if choice == "local":
            return _cp(l)
        if choice == "both":
            self.duplicates.append((path, l))
            return _cp(r)
        self.conflicts.append({
            "key": ckey, "path": path, "entity": _entity_path(path),
            "base": plain(b), "local": plain(l), "remote": plain(r),
        })
        return _cp(l)  # 未解決の間は local を仮置きする（保存はしない）


def _entity_path(path: list) -> list:
    """衝突パスを含む最も内側のノードまたはスライドのパス。"""
    best: list = []
    for i in range(1, len(path)):
        if path[i - 1] in ("nodes", "slides"):
            best = path[: i + 1]
    return best


def _get(root: Any, path: list) -> Any:
    cur = root
    for seg in path:
        if isinstance(cur, list):
            cur = next((x for x in cur if isinstance(x, dict) and any(x.get(k) == seg for k in S.ID_KEYS)), MISSING)
        elif isinstance(cur, dict):
            cur = cur.get(seg, MISSING)
        if cur is MISSING:
            return MISSING
    return cur


def _fresh_ids(entity: dict, taken: set[str]) -> dict:
    """複製した要素と子孫に、既存と重ならない ID を付け直す。"""
    clone = copy.deepcopy(entity)

    def fresh(old: str) -> str:
        n = 1
        while f"{old}_l{n}" in taken:
            n += 1
        taken.add(f"{old}_l{n}")
        return f"{old}_l{n}"

    remap: dict[str, str] = {}
    for node, _ in S.iter_nodes(clone.get("nodes", []) if "slideId" in clone else [clone]):
        remap[node["id"]] = fresh(node["id"])
        node["id"] = remap[node["id"]]
        for block in node.get("blocks", []) or []:
            for item in block.get("items", []) or [] if isinstance(block, dict) else []:
                old = item["itemId"]
                item["itemId"] = fresh(old)
                remap[f"item:{old}"] = f"item:{item['itemId']}"
    if "slideId" in clone:
        clone["slideId"] = fresh(clone["slideId"])
        sec = clone.get("sectionId", "sec-x")
        n = 2
        while f"{sec}-{n}" in taken:
            n += 1
        clone["sectionId"] = f"{sec}-{n}"
        taken.add(clone["sectionId"])
    for holder, _ in S.iter_nodes(clone.get("nodes", []) if "slideId" in clone else [clone]):
        for cn in holder.get("connectors", []) or []:
            cn["id"] = fresh(cn["id"])
            for end in ("from", "to"):
                cn[end]["nodeId"] = remap.get(cn[end]["nodeId"], cn[end]["nodeId"])
    for cn in clone.get("connectors", []) or [] if "slideId" in clone else []:
        cn["id"] = fresh(cn["id"])
        for end in ("from", "to"):
            cn[end]["nodeId"] = remap.get(cn[end]["nodeId"], cn[end]["nodeId"])
    if "slideId" in clone:
        clone["fragments"] = [
            {**f, "targets": [
                {**t, "nodeId": remap.get(t["nodeId"], t["nodeId"]), **({"subTarget": remap.get(t["subTarget"], t["subTarget"])} if "subTarget" in t else {})}
                for t in f.get("targets", [])
            ]}
            for f in clone.get("fragments", []) or []
        ]
    return clone


def _all_ids(ir: dict) -> set[str]:
    ids: set[str] = set()
    for s in ir.get("slides", []):
        ids.update((s.get("slideId", ""), s.get("sectionId", "")))
        for n, _ in S.iter_nodes(s.get("nodes", [])):
            ids.add(n["id"])
            ids.update(it.get("itemId", "") for b in n.get("blocks", []) or [] for it in b.get("items", []) or [])
            ids.update(c.get("id", "") for c in n.get("connectors", []) or [])
        ids.update(c.get("id", "") for c in s.get("connectors", []) or [])
    return ids


def merge3(base: dict, local: dict, remote: dict, resolutions: dict[str, str] | None = None) -> dict:
    """{merged, conflicts, autoMerged} を返す。conflicts が空なら merged を保存できる。"""
    m = _Merger(dict(resolutions or {}))
    merged = m.merge(base, local, remote, [])
    taken = _all_ids(merged)
    for path, _local_value in m.duplicates:
        ent = _entity_path(path)
        if not ent:
            continue
        local_entity = _get(local, ent)
        container = _get(merged, ent[:-1])
        if local_entity is MISSING or not isinstance(container, list):
            continue
        copy_ = _fresh_ids(local_entity, taken)
        pos = next((i for i, x in enumerate(container) if any(x.get(k) == ent[-1] for k in S.ID_KEYS)), len(container) - 1)
        container.insert(pos + 1, copy_)
    # 両側が別々に同じ ID を足した場合などはスキーマ違反になるため、保存前に止められるよう返す
    errors = [] if m.conflicts else S.validate(merged)
    return {"merged": merged, "conflicts": m.conflicts, "errors": errors, "autoMerged": not m.conflicts and not errors}
