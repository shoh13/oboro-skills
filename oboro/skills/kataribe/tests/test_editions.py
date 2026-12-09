"""1人の話者の、素材の版ごとの定義（同じ speaker、別の id）と、PSDTool の「:flipx」の扱い。"""
import json
import shutil
import zipfile
from pathlib import Path

import pytest
from conftest import make_project, run_build, run_lint
from fake_art import FACES, PSD_NAME, fake_art_env, make_zip, psd_md5_of
from test_art import cast_of

from kataribe import art
from kataribe.cli import main
from kataribe.definitions import load_definitions, load_versions

REPO = Path(__file__).resolve().parents[1]
TSUMUGI3_LAYERS = Path(__file__).parent / "data" / "tsumugi3_layers.txt"  # 3.0 の PSD のレイヤー名だけ（画像は含めない）


def one_line(speaker: str) -> dict:
    return {"title": "t", "chapters": [{"id": "c1", "title": "章", "scenes": [{"id": "s1", "lines": [{"speaker": speaker, "text": "こんにちは"}]}]}]}


# ---------- 版の切り替え ----------


@pytest.fixture
def editions(tmp_path, monkeypatch):
    """ずんだもんに、新しい版（priority 1、new.psd）と古い版（old.psd）の定義を置く。素材は置かない。"""
    archive = make_zip(tmp_path / "zip")
    with zipfile.ZipFile(archive) as z:
        psd = z.read(f"素材/{PSD_NAME}")
    zips = {}
    for name in ("new", "old"):
        zips[name] = tmp_path / "zip" / f"{name}.zip"
        with zipfile.ZipFile(zips[name], "w") as z:
            z.writestr(f"素材/{name}.psd", psd)
    definitions = tmp_path / "definitions"
    definitions.mkdir()
    for name, priority in (("new", 1), ("old", 0)):
        definition = {
            "id": f"fake-{name}",
            "edition": f"{name} 版",
            "priority": priority,
            "speaker": "ずんだもん",
            "side": "right",
            "facing": "left",
            "source": {
                "page": f"https://example.com/{name}",
                "file": f"{name}.zip",
                "psd": f"{name}.psd",
                "psd_md5": psd_md5_of(zips[name], f"{name}.psd"),
                "credit": f"立ち絵: {name} 版",
                "terms": [{"title": f"{name} 版の規約", "url": f"https://example.com/{name}-terms"}],
            },
            "scale": 0.5,
            "base": ["!body"],
            "faces": FACES,
        }
        (definitions / f"{name}.json").write_text(json.dumps(definition, ensure_ascii=False), encoding="utf-8")
    env = {"KATARIBE_CHAR_DEFS": str(definitions), "KATARIBE_CHAR_CACHE": str(tmp_path / "cache"), "KATARIBE_CHAR_SOURCES": str(tmp_path / "assets")}
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    (tmp_path / "assets").mkdir()

    def place(name: str) -> None:
        shutil.copyfile(zips[name], tmp_path / "assets" / f"{name}.zip")

    return env, place


def test_古い版の素材だけを置くと_古い版が選ばれ_buildもその版のクレジットとキャッシュを使う(editions, tmp_path):
    env, place = editions
    place("old")

    assert load_definitions()["ずんだもん"]["id"] == "fake-old"
    project = make_project(tmp_path / "p", script=one_line("ずんだもん"))
    result = run_build(project, extra_env=env)
    assert result.returncode == 0, result.stderr
    assert "立ち絵: old 版" in (project / "out" / "video.html").read_text(encoding="utf-8")
    assert [p.name for p in (tmp_path / "cache").iterdir() if not p.name.startswith(".")] == ["fake-old"]


def test_新しい版の素材だけを置くと_新しい版が選ばれる(editions):
    _, place = editions
    place("new")

    assert load_definitions()["ずんだもん"]["id"] == "fake-new"


def test_両方を置くと_priority_の大きい版が選ばれ_版ごとに別のキャッシュになる(editions, tmp_path):
    env, place = editions
    place("old")
    project = make_project(tmp_path / "p", script=one_line("ずんだもん"))
    assert run_build(project, extra_env=env).returncode == 0
    place("new")

    assert load_definitions()["ずんだもん"]["id"] == "fake-new"
    assert run_build(project, extra_env=env).returncode == 0
    assert "立ち絵: new 版" in (project / "out" / "video.html").read_text(encoding="utf-8")
    cached = sorted(p.name for p in (tmp_path / "cache").iterdir() if not p.name.startswith("."))
    assert cached == ["fake-new", "fake-old"]
    assert art.asset_state(load_versions()["ずんだもん"][1]) == art.ASSET_CACHED  # 古い版のキャッシュは消えない


def test_キャッシュだけが残る古い版も_素材のない新しい版より先に選ばれる(editions, tmp_path):
    env, place = editions
    place("old")
    project = make_project(tmp_path / "p", script=one_line("ずんだもん"))
    assert run_build(project, extra_env=env).returncode == 0
    (tmp_path / "assets" / "old.zip").unlink()

    assert load_definitions()["ずんだもん"]["id"] == "fake-old"


def test_assets_は版ごとに1行を出し_使う版に印を付ける(editions, capsys):
    _, place = editions
    place("old")

    assert main(["assets"]) == 0

    lines = capsys.readouterr().out.splitlines()[:-1]
    assert lines[0].startswith("ずんだもん（new 版）: 素材なし（警告: https://example.com/new から「new.zip」")
    assert lines[1] == "ずんだもん（old 版）: zip あり（この版を使います）"


def test_どの版の素材もなければ_lint_は全部の版の入手方法を示して警告する(editions, tmp_path):
    project = make_project(tmp_path / "p", script=one_line("ずんだもん"))

    result = run_lint(project)

    assert result.returncode == 0, result.stderr
    assert "https://example.com/new から「new.zip」" in result.stderr
    assert "または、https://example.com/old から「old.zip」" in result.stderr
    assert load_definitions()["ずんだもん"]["id"] == "fake-new"  # 案内と build の失敗は priority の大きい版で


# ---------- :flipx ----------


def test_中央を向くよう反転する立ち絵は_flipx_のレイヤーに替え_反転しない立ち絵は元のレイヤーを使う(tmp_path):
    # テスト用の定義は、ずんだもんが右に立ち、めたんが左に立つ。どちらも左を向く（左に立つめたんを反転する）
    env = fake_art_env(tmp_path / "art", base=["!body", "!tail"])
    script = {"title": "t", "chapters": [{"id": "c1", "title": "章", "scenes": [{"id": "s1", "lines": [
        {"speaker": "ずんだもん", "text": "はじめるのだ"}, {"speaker": "四国めたん", "text": "よろしくね"}]}]}]}
    project = make_project(tmp_path / "p", script=script)

    result = run_build(project, extra_env=env)

    assert result.returncode == 0, result.stderr
    zundamon, metan = cast_of(project)
    assert zundamon["side"] != zundamon["facing"]
    assert zundamon["base"] == ["!body", "!tail"]
    assert "!tail" in zundamon["layers"] and "!tail:flipx" not in zundamon["layers"]
    assert metan["side"] == metan["facing"]
    assert metan["base"] == ["!body", "!tail:flipx"]
    assert "!tail:flipx" in metan["layers"] and "!tail" not in metan["layers"]


# ---------- 同梱の 春日部つむぎ 3.0 の定義 ----------


def bundled_versions(monkeypatch) -> dict[str, list[dict]]:
    monkeypatch.delenv("KATARIBE_CHAR_DEFS", raising=False)
    return load_versions()


def test_同梱の定義で版が複数ある話者は_版ごとに別の_id_と版の名前を持ち_3_0_を先に選ぶ(monkeypatch):
    versions = bundled_versions(monkeypatch)

    for items in versions.values():
        if len(items) > 1:
            assert len({d["id"] for d in items}) == len(items)
            assert all(d.get("edition") for d in items)
    assert [d["id"] for d in versions["春日部つむぎ"]] == ["tsumugi3", "tsumugi"]


def test_つむぎ_3_0_の定義が使うレイヤーは_すべて_3_0_の_PSD_にあり_反転してもある(monkeypatch):
    [definition] = [d for d in bundled_versions(monkeypatch)["春日部つむぎ"] if d["id"] == "tsumugi3"]
    layers = set(TSUMUGI3_LAYERS.read_text(encoding="utf-8").splitlines())
    used = set(definition["base"])
    for name in definition["faces"]:
        face = art._resolve_face(definition, name)
        used |= {*face["layers"], *face["mouth"]} | ({face["blink"]} if face["blink"] else set())

    assert not used - layers
    assert not [p for p in used if p.endswith(art.FLIPX)]  # 定義は元の名前で書き、反転の部品は build が選ぶ
    flipped = {p: art._flipped(p, layers) for p in used}
    assert {p: q for p, q in flipped.items() if p != q} == {"!サイドテール": "!サイドテール:flipx", "!ほくろ": "!ほくろ:flipx"}
    assert not {*flipped.values()} - layers
