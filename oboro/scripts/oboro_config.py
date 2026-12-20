#!/usr/bin/env python3
"""oboro の設定ファイルを読み、検証する。外部依存なし（Python 3.11 以上の tomllib を使う）。

設定ファイルは OBORO_CONFIG（あれば、そのパス）、なければ ~/.config/oboro/config.toml。
キーの一覧は setup-oboro の表が正本で、ここの ALLOWED と同じにする。

  oboro_config.py path                 設定ファイルのパスを出す
  oboro_config.py check                 ファイルの状態を出し、TOML の構文・未知のキー・型を検査する
  oboro_config.py get SECTION.KEY       値を出す（パスの値は ~ を展開する）
  oboro_config.py show SECTION          節のキーと値を「キー = 値」で出す

終了コード: 0 は正常（設定ファイルがないのも正常。状態は「なし」と出す）。1 は設定ファイルが壊れている、
またはキーが表にない・型が違う。使うスキルは、1 のときに設定がないものとして続けるか、ユーザーに伝えるかを決める。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python 3.10 以下。読めないことは load で伝える。
    tomllib = None

# 節 → キー → 型。"str" は空でない文字列、"str-list" は空でない文字列の配列。
ALLOWED = {
    "org": {
        "dir": "str",
        "memo_dir": "str",
        "capture_config": "str",
        "memo_template": "str",
        "node_template": "str",
        "shell_init": "str-list",
    },
    "destination": {"adr_dir": "str"},
    "kataribe": {"char_sources": "str", "output_dir": "str"},
    "shitate": {"data_dir": "str"},
}

# 値をパスとして読み、~ を展開するキー。テンプレートのキー（m、d など）は含めない。
PATH_KEYS = {
    ("org", "dir"),
    ("org", "memo_dir"),
    ("org", "capture_config"),
    ("org", "shell_init"),
    ("destination", "adr_dir"),
    ("kataribe", "char_sources"),
    ("kataribe", "output_dir"),
    ("shitate", "data_dir"),
}


class ConfigError(Exception):
    pass


def config_path() -> Path:
    return Path(os.environ.get("OBORO_CONFIG") or Path.home() / ".config" / "oboro" / "config.toml").expanduser()


def load(path: Path) -> dict | None:
    """設定を読んで検証する。ファイルがなければ None。壊れていれば ConfigError。"""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        raise ConfigError(f"設定ファイルを読めません: {path}（{e}）") from None
    if tomllib is None:
        raise ConfigError("Python 3.11 以上が必要です（tomllib がありません）。python3 を 3.11 以上にしてください")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"TOML の構文が正しくありません: {path}（{e}）") from None
    errors = []
    for section, body in data.items():
        if section not in ALLOWED:
            errors.append(f"表にない節です: [{section}]")
            continue
        if not isinstance(body, dict):
            errors.append(f"[{section}] は表にしてください")
            continue
        for key, value in body.items():
            kind = ALLOWED[section].get(key)
            if kind is None:
                errors.append(f"表にないキーです: {section}.{key}")
            elif kind == "str" and not (isinstance(value, str) and value):
                errors.append(f"{section}.{key} は空でない文字列にしてください")
            elif kind == "str-list" and not (
                isinstance(value, list) and value and all(isinstance(v, str) and v for v in value)
            ):
                errors.append(f"{section}.{key} は空でない文字列の配列にしてください")
    if errors:
        raise ConfigError(f"設定ファイルの検査で見つかった問題（{path}）:\n  - " + "\n  - ".join(errors))
    return data


def expand(section: str, key: str, value):
    if (section, key) not in PATH_KEYS:
        return value
    if isinstance(value, list):
        return [str(Path(v).expanduser()) for v in value]
    return str(Path(value).expanduser())


def cmd_get(data, dotted: str) -> list[str]:
    section, _, key = dotted.partition(".")
    if not key or section not in ALLOWED or key not in ALLOWED[section]:
        raise ConfigError(f"表にないキーです: {dotted}")
    value = None if data is None else (data.get(section) or {}).get(key)
    if value is None:
        return []
    value = expand(section, key, value)
    return value if isinstance(value, list) else [value]


def cmd_show(data, section: str) -> list[str]:
    if section not in ALLOWED:
        raise ConfigError(f"表にない節です: [{section}]")
    body = {} if data is None else (data.get(section) or {})
    lines = []
    for key in ALLOWED[section]:
        if key not in body:
            continue
        value = expand(section, key, body[key])
        if isinstance(value, list):
            lines.append(f"{key} = {', '.join(value)}")
        else:
            lines.append(f"{key} = {value}")
    return lines


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("path", "check", "get", "show") or (argv[0] in ("get", "show") and len(argv) != 2):
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        print("使い方: oboro_config.py path | check | get SECTION.KEY | show SECTION", file=sys.stderr)
        return 1
    cmd, path = argv[0], config_path()
    if cmd == "path":  # 設定の中身を読まないので、壊れた設定でもパスは出せる
        print(path)
        return 0
    try:
        data = load(path)
        if cmd == "check":
            if data is None:
                print(f"状態: なし（{path} がありません。setup-oboro で作れます）")
            else:
                print(f"状態: あり（{path}）")
                print("検査: OK（TOML の構文、表にないキー、型）")
        elif cmd == "get":
            for line in cmd_get(data, argv[1]):
                print(line)
        elif cmd == "show":
            for line in cmd_show(data, argv[1]):
                print(line)
    except ConfigError as e:
        print(f"エラー: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # 想定外でもトレースバックは出さず、終了コードで伝える
        print(f"エラー: 設定を処理できませんでした（{type(e).__name__}: {e}）", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
