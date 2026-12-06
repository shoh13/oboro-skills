"""立ち絵の定義（characters/*.json）の読み込み。許可リスト（voices）と立ち絵（art）の両方が使う。"""

import json
import os
from importlib import resources
from pathlib import Path


def load_definitions() -> dict[str, dict]:
    """話者の名前 → 定義。KATARIBE_CHAR_DEFS があれば、そのディレクトリの定義を使う（開発・テスト用）。"""
    configured = os.environ.get("KATARIBE_CHAR_DEFS")
    directory = Path(configured) if configured else resources.files("kataribe") / "characters"
    definitions = {}
    for path in sorted(directory.iterdir(), key=lambda p: p.name):
        if path.name.endswith(".json"):
            definition = json.loads(path.read_text(encoding="utf-8"))
            definitions[definition["speaker"]] = definition
    return definitions


def art_credits(voices: tuple[str, ...], definitions: dict[str, dict] | None = None) -> list[str]:
    """使った話者の立ち絵クレジット（source.credit）を、初めて出た順に重複なく返す。"""
    defs = load_definitions() if definitions is None else definitions
    credits: list[str] = []
    for voice in voices:
        definition = defs.get(voice)
        if not definition:
            continue
        credit = definition.get("source", {}).get("credit")
        if credit and credit not in credits:
            credits.append(credit)
    return credits


def art_terms(voices: tuple[str, ...], definitions: dict[str, dict] | None = None) -> list[tuple[str, str]]:
    """使った話者の立ち絵規約（source.terms）を、初めて出た順に重複なく返す。"""
    defs = load_definitions() if definitions is None else definitions
    terms: list[tuple[str, str]] = []
    for voice in voices:
        definition = defs.get(voice)
        if not definition:
            continue
        for term in definition.get("source", {}).get("terms", []):
            pair = (term["title"], term["url"])
            if pair not in terms:
                terms.append(pair)
    return terms
