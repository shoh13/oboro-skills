#!/usr/bin/env python3
"""Deck IR パッチ（Sidecar の Step と同じ形）の適用と Local Override 保護。

Step は ID でパスを指す汎用操作で、Sidecar（web/model.js）と同じ規則で適用・反転する。

  {"op": "set",    "path": ["slides", "sl_03", "nodes", "nd_x", "transform", "x"], "value": 40}
  {"op": "unset",  "path": [... , "label"]}
  {"op": "insert", "path": ["slides", "sl_03", "nodes"], "index": 2, "value": {...node}}
  {"op": "remove", "path": ["slides", "sl_03", "nodes", "nd_x"]}
  {"op": "move",   "path": ["slides", "sl_03"], "index": 0}

配列の要素は deck_schema.ID_KEYS（slideId, id, itemId ...）の値で指す。整数なら添字で指す。

AI（actor=ai）のパッチは、要素の provenance.pinnedProps と provenance.humanOverrides に登録された
プロパティを変えようとすると OverrideProtectedError で拒否される。--allow-override <nodeId> を
付けたときだけ、その要素への上書きを許す。

使い方:
  python3 deck_patch.py <deck.html> <patch.json> [--allow-override nd_x] [--base-ir-sha <sha>] [--dry-run]
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import deck_schema as S  # noqa: E402

OPS = ("set", "unset", "insert", "remove", "move")


class PatchError(ValueError):
    pass


class OverrideProtectedError(PatchError):
    def __init__(self, conflicts: list[dict]):
        self.conflicts = conflicts
        super().__init__("; ".join(f"{c['entityId']}.{c['prop']}" for c in conflicts))


# ---------------------------------------------------------------- パス解決

def item_id(item: Any) -> str | None:
    if isinstance(item, dict):
        for k in S.ID_KEYS:
            if isinstance(item.get(k), str):
                return item[k]
    return None


def _index(container: list, seg: Any) -> int:
    if isinstance(seg, int) and not isinstance(seg, bool):
        if not 0 <= seg < len(container):
            raise PatchError(f"index out of range: {seg}")
        return seg
    for i, item in enumerate(container):
        if item_id(item) == seg:
            return i
    raise PatchError(f"no item with id {seg!r}")


def get_at(root: Any, path: list) -> Any:
    cur = root
    for seg in path:
        if isinstance(cur, list):
            cur = cur[_index(cur, seg)]
        elif isinstance(cur, dict):
            if seg not in cur:
                raise PatchError(f"missing key {seg!r} in path {path!r}")
            cur = cur[seg]
        else:
            raise PatchError(f"cannot descend into {type(cur).__name__} at {seg!r}")
    return cur


def _check_op(op: Any) -> dict:
    if not isinstance(op, dict) or op.get("op") not in OPS or not isinstance(op.get("path"), list) or not op["path"]:
        raise PatchError(f"invalid step: {op!r}")
    for seg in op["path"]:
        if not isinstance(seg, (str, int)) or isinstance(seg, bool):
            raise PatchError(f"invalid path segment: {seg!r}")
    if op["op"] in ("set", "insert") and "value" not in op:
        raise PatchError(f"{op['op']} needs value")
    return op


def apply_op(root: dict, op: dict) -> dict:
    """op を root に破壊的に適用し、逆操作を返す。"""
    _check_op(op)
    kind, path = op["op"], op["path"]
    if kind == "insert":
        target = get_at(root, path)
        if not isinstance(target, list):
            raise PatchError("insert target must be a list")
        value = copy.deepcopy(op["value"])
        new_id = item_id(value)
        if new_id is not None and any(item_id(x) == new_id for x in target):
            raise PatchError(f"duplicate id {new_id!r}")
        index = op.get("index")
        index = len(target) if index is None else max(0, min(len(target), int(index)))
        target.insert(index, value)
        return {"op": "remove", "path": path + [new_id if new_id is not None else index]}
    parent = get_at(root, path[:-1])
    key = path[-1]
    if isinstance(parent, list):
        i = _index(parent, key)
        if kind == "set":
            old = parent[i]
            parent[i] = copy.deepcopy(op["value"])
            return {"op": "set", "path": path[:-1] + [item_id(parent[i]) if item_id(parent[i]) is not None else i], "value": old}
        if kind in ("remove", "unset"):
            old = parent.pop(i)
            return {"op": "insert", "path": path[:-1], "index": i, "value": old}
        if kind == "move":
            item = parent.pop(i)
            to = max(0, min(len(parent), int(op.get("index", 0))))
            parent.insert(to, item)
            return {"op": "move", "path": path, "index": i}
    if not isinstance(parent, dict):
        raise PatchError(f"cannot apply {kind} under {type(parent).__name__}")
    if kind == "set":
        existed = key in parent
        old = parent.get(key)
        parent[key] = copy.deepcopy(op["value"])
        return {"op": "set", "path": path, "value": old} if existed else {"op": "unset", "path": path}
    if kind in ("unset", "remove"):
        if key not in parent:
            raise PatchError(f"missing key {key!r}")
        return {"op": "set", "path": path, "value": parent.pop(key)}
    raise PatchError(f"{kind} needs a list item path")


def apply_ops(root: dict, ops: list) -> list:
    """全 op を順に適用し、逆順に並べた逆操作列を返す（途中で失敗したら適用済みを巻き戻す）。"""
    inverses: list = []
    try:
        for op in ops:
            inverses.append(apply_op(root, op))
    except Exception:
        for inv in reversed(inverses):
            apply_op(root, inv)
        raise
    return list(reversed(inverses))


# ---------------------------------------------------------------- Override 保護

def protected_props(entity: dict) -> set[str]:
    prov = entity.get("provenance") or {}
    return set(prov.get("pinnedProps", []) or []) | set((prov.get("humanOverrides", {}) or {}).keys())


_MISSING = object()


def _dig(obj: Any, dotted: str) -> Any:
    cur = obj
    for part in dotted.split(".") if dotted else []:
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return _MISSING
    return cur


def _protected_entities(root: Any, out: dict | None = None) -> dict[str, dict]:
    """provenance を持つ ID 付き要素を ID で引ける形にする。"""
    out = {} if out is None else out
    if isinstance(root, dict):
        if isinstance(root.get("provenance"), dict) and item_id(root) is not None:
            out[item_id(root)] = root
        for v in root.values():
            _protected_entities(v, out)
    elif isinstance(root, list):
        for v in root:
            _protected_entities(v, out)
    return out


def _plain(v: Any) -> Any:
    return None if v is _MISSING else v


def override_conflicts(root: dict, op: dict) -> list[dict]:
    """op をコピーへ試しに適用し、人間の保護プロパティ（pinnedProps / humanOverrides）や provenance が変わるかを調べる。"""
    before = _protected_entities(root)
    if not before:
        return []
    trial = copy.deepcopy(root)
    apply_op(trial, op)
    after = _protected_entities(trial)
    out: list[dict] = []
    for eid, old in before.items():
        props = protected_props(old)
        new = after.get(eid)
        if new is None:
            if props:
                out.append({"entityId": eid, "prop": "*", "human": "(exists)", "ai": "(removed)"})
            continue
        if new.get("provenance") != old.get("provenance"):
            out.append({"entityId": eid, "prop": "provenance", "human": old.get("provenance"), "ai": new.get("provenance")})
            continue
        for p in sorted(props):
            if p == "*":
                strip = lambda e: {k: v for k, v in e.items() if k != "provenance"}  # noqa: E731
                if strip(old) != strip(new):
                    out.append({"entityId": eid, "prop": "*", "human": "(pinned)", "ai": "(changed)"})
                break
            if _dig(old, p) != _dig(new, p):
                out.append({"entityId": eid, "prop": p, "human": _plain(_dig(old, p)), "ai": _plain(_dig(new, p))})
    return out


def apply_patch(ir: dict, steps: list, *, actor: str = "ai", allow_override: tuple[str, ...] = (), protect: bool = True) -> tuple[dict, list]:
    """IR のコピーへ steps を適用し、(新しい IR, 逆操作列) を返す。結果は deck_schema で検証する。"""
    if not isinstance(steps, list):
        raise PatchError("steps must be a list")
    work = copy.deepcopy(ir)
    inverses: list = []
    for op in steps:
        _check_op(op)
        if actor == "ai" and protect:
            conflicts = [c for c in override_conflicts(work, op) if c["entityId"] not in allow_override]
            if conflicts:
                raise OverrideProtectedError(conflicts)
        inverses.append(apply_op(work, op))
    S.ensure_valid(work)
    return work, list(reversed(inverses))


def load_patch(path: Path) -> list:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    steps = data.get("steps") if isinstance(data, dict) else data
    if not isinstance(steps, list):
        raise PatchError("patch JSON must be a list of steps or an object with steps")
    return steps


def main(argv: list[str] | None = None) -> int:
    import compile_deck

    parser = argparse.ArgumentParser(description="html-deck v2.0 へ IR パッチを適用し、決定的に再コンパイルする")
    parser.add_argument("html", help="対象の v2.0 html-deck")
    parser.add_argument("patch", help="Step の配列、または {steps: [...]} の JSON")
    parser.add_argument("--actor", choices=("ai", "human"), default="ai")
    parser.add_argument("--allow-override", action="append", default=[], metavar="ID", help="利用者が上書きを承認した要素 ID")
    parser.add_argument("--no-protect", action="store_true", help="Override 保護を無効にする（利用者の明示承認時のみ）")
    parser.add_argument("--base-ir-sha", help="パッチ作成時の irSha256。現在の IR と違えば適用しない")
    parser.add_argument("--dry-run", action="store_true", help="書き込まずに結果だけ出力する")
    args = parser.parse_args(argv)
    target = Path(args.html).expanduser()
    try:
        text = target.read_text(encoding="utf-8")
        ir = S.extract_ir(text)
        if ir is None:
            raise PatchError("#deck-ir がありません（v2.0 の html-deck だけに適用できます）")
        current_sha = S.ir_sha256(ir)
        if args.base_ir_sha and args.base_ir_sha != current_sha:
            print(json.dumps({"ok": False, "error": "base-ir-sha-mismatch", "currentIrSha256": current_sha}, ensure_ascii=False), file=sys.stderr)
            return 4
        new_ir, inverse = apply_patch(ir, load_patch(Path(args.patch)), actor=args.actor,
                                      allow_override=tuple(args.allow_override), protect=not args.no_protect)
        if not args.dry_run:
            compile_deck.compile_to_file(new_ir, target)
    except OverrideProtectedError as exc:
        print(json.dumps({"ok": False, "error": "OverrideProtectedError", "conflicts": exc.conflicts}, ensure_ascii=False, indent=2, default=str), file=sys.stderr)
        return 3
    except S.DeckIrError as exc:
        print(json.dumps({"ok": False, "error": "DeckIrError", "errors": exc.errors}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    except (PatchError, ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, "dryRun": args.dry_run, "irSha256": S.ir_sha256(new_ir), "inverseSteps": inverse}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
