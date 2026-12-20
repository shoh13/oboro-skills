#!/usr/bin/env python3
"""shitate のテーマ二層解決・教訓(lessons.jsonl)管理・剪定を行うスクリプト（標準ライブラリのみ）。

ユーザーデータディレクトリの解決順:
  1. 環境変数 SHITATE_DATA_DIR
  2. oboro の設定ファイル（OBORO_CONFIG または ~/.config/oboro/config.toml）の shitate.data_dir
  3. ~/.config/oboro/shitate

サブコマンド:
  path                                 解決済みデータディレクトリと収録テーマディレクトリを表示
  themes [--json]                      同梱＋ユーザーの二層重ね合わせテーマ一覧を表示
  theme-path <name>                    指定テーマの実ファイルパスを表示（ユーザー側優先）
  lessons [--playbook P] [--theme T] [--limit N] [--json]
                                       条件に合う最新の教訓を表示（既定 5 件）
  add-lesson --playbook P --theme T --trigger ... --before ... --after ... --rule ...
                                       新しい教訓を lessons.jsonl に 1 件追記
  prune --id <lesson-id>               指定 ID の教訓を削除
  stats [--json]                       テーマ・参考資料・教訓件数と肥大化警告を表示
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import secrets
import sys
from pathlib import Path

try:
    import tomllib
except ImportError:
    tomllib = None

SKILL_DIR = Path(__file__).resolve().parent.parent
BUNDLED_THEMES_DIR = SKILL_DIR / "references" / "themes"
VALID_PLAYBOOKS = ("agent-dashboard", "visual-explainer", "decision-sheet", "html-deck", "all")
BLOAT_THRESHOLD = 30


def _read_oboro_shitate_data_dir() -> Path | None:
    cfg = Path(os.environ.get("OBORO_CONFIG") or Path.home() / ".config" / "oboro" / "config.toml").expanduser()
    if not cfg.is_file() or tomllib is None:
        return None
    try:
        data = tomllib.loads(cfg.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    val = (data.get("shitate") or {}).get("data_dir")
    if isinstance(val, str) and val.strip():
        return Path(val).expanduser()
    return None


def resolve_data_dir() -> Path:
    env_dir = os.environ.get("SHITATE_DATA_DIR")
    if env_dir and env_dir.strip():
        return Path(env_dir).expanduser()
    cfg_dir = _read_oboro_shitate_data_dir()
    if cfg_dir is not None:
        return cfg_dir
    return Path.home() / ".config" / "oboro" / "shitate"


def list_themes(data_dir: Path, bundled_dir: Path = BUNDLED_THEMES_DIR) -> list[dict]:
    merged: dict[str, dict] = {}
    if bundled_dir.is_dir():
        for p in sorted(bundled_dir.glob("*.md")):
            merged[p.stem] = {"name": p.stem, "source": "bundled", "path": str(p)}
    user_themes_dir = data_dir / "themes"
    if user_themes_dir.is_dir():
        for p in sorted(user_themes_dir.glob("*.md")):
            src = "override" if p.stem in merged else "user"
            merged[p.stem] = {"name": p.stem, "source": src, "path": str(p)}
    return [merged[k] for k in sorted(merged)]


def load_lessons(data_dir: Path) -> list[dict]:
    path = data_dir / "lessons.jsonl"
    if not path.is_file():
        return []
    records: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                records.append(obj)
        except json.JSONDecodeError:
            continue
    return records


def save_lessons(data_dir: Path, records: list[dict]) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "lessons.jsonl"
    tmp = data_dir / f".lessons.{os.getpid()}.tmp"
    content = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)


def filter_lessons(
    records: list[dict],
    playbook: str | None = None,
    theme: str | None = None,
    limit: int = 5,
) -> list[dict]:
    matched = []
    for rec in records:
        rec_pb = rec.get("playbook", "all")
        rec_th = rec.get("theme", "all")
        if playbook and playbook != "all" and rec_pb not in (playbook, "all"):
            continue
        if theme and theme != "all" and rec_th not in (theme, "all"):
            continue
        matched.append(rec)
    # Newest first, capped at limit
    matched.reverse()
    return matched[: max(0, limit)]


def cmd_path(data_dir: Path) -> int:
    print(f"data_dir: {data_dir}")
    print(f"bundled_themes_dir: {BUNDLED_THEMES_DIR}")
    return 0


def cmd_themes(data_dir: Path, as_json: bool) -> int:
    themes = list_themes(data_dir)
    if as_json:
        print(json.dumps(themes, ensure_ascii=False, indent=2))
    else:
        for t in themes:
            print(f"{t['name']} [{t['source']}] {t['path']}")
    return 0


def cmd_theme_path(data_dir: Path, name: str) -> int:
    for t in list_themes(data_dir):
        if t["name"] == name:
            print(t["path"])
            return 0
    print(f"エラー: テーマが見つかりません: {name}", file=sys.stderr)
    return 1


def cmd_lessons(data_dir: Path, playbook: str | None, theme: str | None, limit: int, as_json: bool) -> int:
    records = filter_lessons(load_lessons(data_dir), playbook=playbook, theme=theme, limit=limit)
    if as_json:
        print(json.dumps(records, ensure_ascii=False, indent=2))
    elif not records:
        print("該当する教訓はありません（0件）。")
    else:
        for r in records:
            print(f"- [{r.get('id', '?')}] ({r.get('playbook', 'all')}/{r.get('theme', 'all')}) {r.get('rule', '')}")
            if r.get("trigger"):
                print(f"  場面: {r['trigger']}")
            if r.get("before") or r.get("after"):
                print(f"  変更: {r.get('before', '')} -> {r.get('after', '')}")
    return 0


def cmd_add_lesson(data_dir: Path, args: argparse.Namespace) -> int:
    now = dt.datetime.now(dt.timezone.utc).astimezone()
    lesson_id = f"les-{now.strftime('%Y%m%d')}-{secrets.token_hex(3)}"
    record = {
        "id": lesson_id,
        "created_at": now.isoformat(timespec="seconds"),
        "playbook": args.playbook,
        "theme": args.theme,
        "trigger": args.trigger.strip(),
        "before": args.before.strip(),
        "after": args.after.strip(),
        "rule": args.rule.strip(),
    }
    records = load_lessons(data_dir)
    records.append(record)
    save_lessons(data_dir, records)
    print(f"追加しました: {lesson_id}")
    if len(records) > BLOAT_THRESHOLD:
        print(
            f"警告: 教訓が {len(records)} 件になりました（上限目安 {BLOAT_THRESHOLD} 件）。重複の統合や剪定を検討してください。",
            file=sys.stderr,
        )
    return 0


def cmd_prune(data_dir: Path, lesson_id: str) -> int:
    records = load_lessons(data_dir)
    kept = [r for r in records if r.get("id") != lesson_id]
    if len(kept) == len(records):
        print(f"エラー: 指定 ID の教訓が見つかりません: {lesson_id}", file=sys.stderr)
        return 1
    save_lessons(data_dir, kept)
    print(f"削除しました: {lesson_id}（残り {len(kept)} 件）")
    return 0


def cmd_stats(data_dir: Path, as_json: bool) -> int:
    themes = list_themes(data_dir)
    refs_dir = data_dir / "references"
    ref_count = len(list(refs_dir.glob("*.md"))) if refs_dir.is_dir() else 0
    records = load_lessons(data_dir)
    by_pb: dict[str, int] = {}
    for r in records:
        pb = r.get("playbook", "all")
        by_pb[pb] = by_pb.get(pb, 0) + 1
    info = {
        "data_dir": str(data_dir),
        "themes": {
            "total": len(themes),
            "bundled": sum(1 for t in themes if t["source"] == "bundled"),
            "user": sum(1 for t in themes if t["source"] == "user"),
            "override": sum(1 for t in themes if t["source"] == "override"),
        },
        "references": ref_count,
        "lessons": {
            "total": len(records),
            "by_playbook": by_pb,
            "bloat_warning": len(records) > BLOAT_THRESHOLD,
        },
    }
    if as_json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
    else:
        print(f"data_dir: {info['data_dir']}")
        print(
            f"themes: total={info['themes']['total']} "
            f"(bundled={info['themes']['bundled']}, user={info['themes']['user']}, override={info['themes']['override']})"
        )
        print(f"references: {ref_count}")
        print(f"lessons: total={len(records)} {by_pb}")
        if info["lessons"]["bloat_warning"]:
            print(f"警告: 教訓が {BLOAT_THRESHOLD} 件を超えています。prune またはテーマ昇格で整理してください。")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="shitate のテーマと教訓を管理する")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("path", help="データディレクトリを表示する")

    p_themes = sub.add_parser("themes", help="利用可能なテーマ一覧を表示する")
    p_themes.add_argument("--json", action="store_true")

    p_tp = sub.add_parser("theme-path", help="指定テーマのファイルパスを表示する")
    p_tp.add_argument("name")

    p_les = sub.add_parser("lessons", help="条件に合う最新の教訓を表示する")
    p_les.add_argument("--playbook", choices=VALID_PLAYBOOKS, default=None)
    p_les.add_argument("--theme", default=None)
    p_les.add_argument("--limit", type=int, default=5)
    p_les.add_argument("--json", action="store_true")

    p_add = sub.add_parser("add-lesson", help="教訓を1件追記する")
    p_add.add_argument("--playbook", choices=VALID_PLAYBOOKS, required=True)
    p_add.add_argument("--theme", default="all")
    p_add.add_argument("--trigger", required=True)
    p_add.add_argument("--before", required=True)
    p_add.add_argument("--after", required=True)
    p_add.add_argument("--rule", required=True)

    p_prune = sub.add_parser("prune", help="指定IDの教訓を削除する")
    p_prune.add_argument("--id", required=True, dest="lesson_id")

    p_stats = sub.add_parser("stats", help="テーマと教訓の統計を表示する")
    p_stats.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    data_dir = resolve_data_dir()

    if args.cmd == "path":
        return cmd_path(data_dir)
    if args.cmd == "themes":
        return cmd_themes(data_dir, args.json)
    if args.cmd == "theme-path":
        return cmd_theme_path(data_dir, args.name)
    if args.cmd == "lessons":
        return cmd_lessons(data_dir, args.playbook, args.theme, args.limit, args.json)
    if args.cmd == "add-lesson":
        return cmd_add_lesson(data_dir, args)
    if args.cmd == "prune":
        return cmd_prune(data_dir, args.lesson_id)
    if args.cmd == "stats":
        return cmd_stats(data_dir, args.json)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
