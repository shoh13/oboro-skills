"""立ち絵の定義（characters/*.json）の読み込み。許可リスト（voices）と立ち絵（art）の両方が使う。

1人の話者に、素材の版ごとの定義を複数置ける（同じ speaker、別の id）。どの版を使うかは、手元にある素材で決める。
"""

import json
import os
from importlib import resources
from pathlib import Path


def load_versions() -> dict[str, list[dict]]:
    """話者の名前 → 素材の版ごとの定義（priority の大きい順）。KATARIBE_CHAR_DEFS があれば、そのディレクトリの定義を使う（開発・テスト用）。"""
    configured = os.environ.get("KATARIBE_CHAR_DEFS")
    directory = Path(configured) if configured else resources.files("kataribe") / "characters"
    versions: dict[str, list[dict]] = {}
    for path in sorted(directory.iterdir(), key=lambda p: p.name):
        if path.name.endswith(".json"):
            definition = json.loads(path.read_text(encoding="utf-8"))
            versions.setdefault(definition["speaker"], []).append(definition)
    return {speaker: sorted(items, key=lambda d: -d.get("priority", 0)) for speaker, items in versions.items()}


def load_definitions() -> dict[str, dict]:
    """話者の名前 → 使う版の定義。素材（キャッシュ、zip、PSD）が手元にある版のうち priority の最も大きいもの。

    どの版の素材もなければ、priority の最も大きい版（入手の案内はその版を示す）。版が1つの話者は、素材を探さない。
    """
    from kataribe.art import has_asset  # art がこのモジュールを読むので、ここで読む

    return {
        speaker: versions[0] if len(versions) == 1 else next((d for d in versions if has_asset(d)), versions[0])
        for speaker, versions in load_versions().items()
    }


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
