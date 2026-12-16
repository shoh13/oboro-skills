import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from conftest import SCRIPT, make_project, out_of, run_build, run_lint
from fake_art import UNUSED, fake_art_env

STALE = "出力先の前回の video.html は古いままです"
REPO = Path(__file__).resolve().parents[1]
FACES = ["normal", "smile", "surprised", "troubled", "jito", "panic", "think", "angry", "cry"]


def smile_script():
    script = json.loads(json.dumps(SCRIPT, ensure_ascii=False))
    script["chapters"][0]["scenes"][0]["lines"][1]["expression"] = "smile"
    return script


def art_leftovers() -> set[str]:
    """書き出しに使う一時ディレクトリのうち、残っているもの。"""
    return {path.name for path in Path(tempfile.gettempdir()).glob("kataribe-art-*")}


def old_cache() -> Path:
    """以前の版がキャッシュを置いていた場所。"""
    return Path.home() / ".cache" / "kataribe" / "characters"


def cast_of(project):
    html = (out_of(project) / "video.html").read_text(encoding="utf-8")
    found = re.search(r'<script type="application/json" id="kataribe-cast">(.*?)</script>', html, re.S)
    assert found, "video.html に立ち絵のデータがない"
    return json.loads(found.group(1))


def test_buildは素材から使う表情のレイヤーだけを埋め込み_素材を消すと次のbuildは失敗する(tmp_path):
    env = fake_art_env(tmp_path / "art")
    project = make_project(tmp_path / "p", script=smile_script())

    first = run_build(project, extra_env=env)

    assert first.returncode == 0, first.stderr
    [zundamon] = cast_of(project)
    assert zundamon["speaker"] == "ずんだもん"
    assert zundamon["side"] == "right"
    assert sorted(zundamon["faces"]) == ["normal", "smile"]
    assert zundamon["faces"]["smile"]["layers"] == ["!brow/*up", "!eye/*smile"]
    assert zundamon["faces"]["smile"]["mouth"] == ["!mouth/*grin", "!mouth/*half", "!mouth/*open"]
    used = set(zundamon["layers"])
    assert {"!body", "!brow/*basic", "!eye/*basic", "!brow/*up", "!eye/*smile", "!mouth/*grin"} <= used
    assert "!brow/*down" not in used  # angry は台本で使っていない
    assert "!eye/*closed" in used  # normal の閉じ目（まばたき）
    assert zundamon["faces"]["normal"]["blink"] == "!eye/*closed"
    assert zundamon["faces"]["smile"]["blink"] is None  # smile は閉じ目がないので、まばたきしない
    assert not used & set(UNUSED)
    body = zundamon["layers"]["!body"]
    assert (body["w"], body["h"]) == (20, 30)  # 40x60 を scale 0.5 で縮小
    assert body["src"].startswith("data:image/png;base64,")

    (tmp_path / "art" / "assets" / "fake-art.zip").unlink()  # キャッシュを持たないので、素材は置いたままにする
    second = run_build(project, extra_env=env)

    assert second.returncode == 1
    assert "立ち絵素材が見つかりません" in second.stderr


def test_キャッシュがなくても_build_と_slides_は毎回素材から書き出し_キャッシュも書き出した画像も残さない(tmp_path):
    env = fake_art_env(tmp_path / "art")
    project = make_project(tmp_path / "p", script=smile_script())
    before = art_leftovers()

    assert run_build(project, extra_env=env).returncode == 0
    first = cast_of(project)
    assert run_build(project, extra_env=env).returncode == 0  # 2回目も素材から書き出し、同じ結果になる
    assert cast_of(project) == first
    slides = make_project(tmp_path / "s", script=smile_script(), scenes="")
    result = subprocess.run(
        [sys.executable, "-m", "kataribe", "slides", str(slides)], capture_output=True, text=True, env={**os.environ, **env}
    )
    assert result.returncode == 0, result.stderr
    assert (out_of(slides) / "slides.pptx").is_file()

    assert not old_cache().exists()
    assert art_leftovers() == before


def test_表情の一部だけを持つ表情は_残りをnormalから引き継ぐ(tmp_path):
    env = fake_art_env(tmp_path / "art")
    script = json.loads(json.dumps(SCRIPT, ensure_ascii=False))
    script["chapters"][0]["scenes"][0]["lines"][0]["expression"] = "angry"
    project = make_project(tmp_path / "p", script=script)

    assert run_build(project, extra_env=env).returncode == 0

    [zundamon] = cast_of(project)
    assert zundamon["faces"]["angry"]["layers"] == ["!brow/*down", "!eye/*basic"]
    assert zundamon["faces"]["angry"]["mouth"] == ["!mouth/*closed", "!mouth/*half", "!mouth/*open"]


def test_掛け合いでは_使った話者ごとに_台本に出た順で立ち絵のデータを持つ(tmp_path):
    env = fake_art_env(tmp_path / "art")
    script = json.loads(json.dumps(SCRIPT, ensure_ascii=False))
    script["chapters"][0]["scenes"][0]["lines"][0]["speaker"] = "四国めたん"
    project = make_project(tmp_path / "p", script=script)

    assert run_build(project, extra_env=env).returncode == 0

    assert [c["speaker"] for c in cast_of(project)] == ["四国めたん", "ずんだもん"]


@pytest.mark.parametrize(
    "name, overrides, keyword",
    [
        ("MD5 が違う", {"psd_md5": "0" * 32}, "MD5"),
        ("zip に PSD がない", {"psd": "missing.psd"}, "missing.psd"),
        ("素材がない", {"file": "missing.zip", "psd": "missing.psd"}, "見つかりません"),
    ],
    ids=["md5", "psd", "source"],
)
def test_素材の取得_検証_合成に失敗したら_buildは失敗し_前回のoutを残す(tmp_path, name, overrides, keyword):
    project = make_project(tmp_path / "p")
    assert run_build(project, extra_env=fake_art_env(tmp_path / "good")).returncode == 0
    before = (out_of(project) / "video.html").read_bytes()
    broken = fake_art_env(tmp_path / "broken", **overrides)

    result = run_build(project, extra_env=broken)

    assert result.returncode == 1
    assert keyword in result.stderr
    assert STALE in result.stderr
    assert "Traceback" not in result.stderr
    assert (out_of(project) / "video.html").read_bytes() == before
    assert not old_cache().exists()


def test_初回のbuildで素材の取得に失敗したら_outを作らない(tmp_path):
    project = make_project(tmp_path / "p")

    result = run_build(project, extra_env=fake_art_env(tmp_path / "art", psd_md5="0" * 32))

    assert result.returncode == 1
    assert not out_of(project).exists()


def test_定義にない表情の名前は_buildが場所を示して失敗する(tmp_path):
    script = json.loads(json.dumps(SCRIPT, ensure_ascii=False))
    script["chapters"][0]["scenes"][0]["lines"][1]["expression"] = "sleepy"
    project = make_project(tmp_path / "p", script=script)

    result = run_build(project, extra_env=fake_art_env(tmp_path / "art"))

    assert result.returncode == 1
    assert "sleepy" in result.stderr
    assert "chapters[0].scenes[0].lines[1].expression" in result.stderr


def test_lintは素材を取得しない(tmp_path, monkeypatch):
    env = fake_art_env(tmp_path / "art", file="missing.zip", psd="missing.psd")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    project = make_project(tmp_path / "p")

    result = run_lint(project)

    assert result.returncode == 0, result.stderr
    assert not old_cache().exists()


def test_グループの不透明度は_書き出すレイヤーの透明度に掛けられる(tmp_path):
    from PIL import Image
    from psd_tools import PSDImage
    from psd_tools.api.layers import Group, PixelLayer

    from kataribe.art import _export_layers

    psd = PSDImage.new("RGBA", (8, 8))
    group = Group.new(psd, "!mark", open_folder=True)
    group.append(PixelLayer.frompil(Image.new("RGBA", (8, 8), (255, 0, 0, 255)), psd, "sweat"))
    group.opacity = 128
    psd.append(group)
    psd.save(tmp_path / "a.psd")

    [layer] = _export_layers(tmp_path / "a.psd", 1.0, tmp_path / "out")

    assert layer["path"] == "!mark/sweat"
    alpha = Image.open(tmp_path / "out" / layer["file"]).getchannel("A").getextrema()
    assert alpha == (128, 128)


def test_書き出しは_wanted_のレイヤーだけ(tmp_path):
    from PIL import Image
    from psd_tools import PSDImage
    from psd_tools.api.layers import PixelLayer

    from kataribe.art import _export_layers

    psd = PSDImage.new("RGBA", (8, 8))
    for name in ("a", "b"):
        psd.append(PixelLayer.frompil(Image.new("RGBA", (8, 8), (255, 0, 0, 255)), psd, name))
    psd.save(tmp_path / "a.psd")

    assert [layer["path"] for layer in _export_layers(tmp_path / "a.psd", 1.0, tmp_path / "out", {"b"})] == ["b"]
    assert len(list((tmp_path / "out" / "layers").iterdir())) == 1


def test_素材と画像はgitで追跡されず_定義はJSONだけ():
    tracked = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split()

    assert not [f for f in tracked if f.endswith((".psd", ".zip"))]
    assert sorted(f for f in tracked if f.startswith("src/kataribe/characters/")) == [
        "src/kataribe/characters/ankomon.json",
        "src/kataribe/characters/hau.json",
        "src/kataribe/characters/metan.json",
        "src/kataribe/characters/tsumugi.json",
        "src/kataribe/characters/tsumugi3.json",
        "src/kataribe/characters/zundamon.json",
    ]


def test_同梱の定義は_5人の話者に9つの表情と3段階の口を持つ(monkeypatch):
    from kataribe.art import load_definitions
    from kataribe.definitions import load_versions

    monkeypatch.delenv("KATARIBE_CHAR_DEFS", raising=False)

    definitions = load_definitions()

    assert sorted(definitions) == sorted(["ずんだもん", "四国めたん", "春日部つむぎ", "雨晴はう", "あんこもん"])
    assert definitions["四国めたん"]["side"] == "left"
    assert definitions["ずんだもん"]["side"] == "right"
    for definition in (d for versions in load_versions().values() for d in versions):  # 使わない版も確かめる
        assert list(definition["faces"]) == FACES
        assert len(definition["faces"]["normal"]["mouth"]) == 3
        source = definition["source"]
        # 全話者とも自動取得用の url・password を持たず、公式の配布案内ページ・zip 名・PSD 名・クレジット・規約を持つ
        assert "url" not in source
        assert "password" not in source
        assert source["page"].startswith("https://")
        assert "getuploader.com" not in source["page"]
        assert "wixsite.com" not in source["page"]
        assert source["file"].endswith(".zip")
        assert source["psd"].endswith(".psd")
        assert "md5" not in source
        assert len(source["psd_md5"]) == 32
        assert source["credit"]
        assert source["terms"]
        for term in source["terms"]:
            assert term["url"].startswith("https://")
            assert "getuploader.com" not in term["url"]
            assert "wixsite.com" not in term["url"]
    assert definitions["四国めたん"]["source"]["file"] == "四国めたん立ち絵素材.zip"
    assert definitions["春日部つむぎ"]["source"]["terms"][0]["url"] == "https://tsumugi-official.studio.site/rule"
    assert definitions["雨晴はう"]["source"]["terms"][0]["url"] == "https://amehau.com/rules/amehare-hau-rule"


def manual_definition(tmp_path, file="fake-art.zip", *, create_zip: bool = True):
    """url を持たず、手元に落とした zip を使う定義と、その zip を置く場所を作る。"""
    from fake_art import FACES as FAKE_FACES
    from fake_art import PSD_NAME, make_zip, psd_md5_of

    archive = make_zip(tmp_path / "downloads")
    psd_md5 = psd_md5_of(archive)
    if not create_zip:
        archive.unlink()
    definitions = tmp_path / "definitions"
    definitions.mkdir()
    definition = {
        "id": "fake-manual",
        "speaker": "ずんだもん",
        "side": "right",
        "facing": "left",
        "source": {"page": "https://example.com/art", "file": file, "psd": PSD_NAME, "psd_md5": psd_md5},
        "scale": 0.5,
        "base": ["!body"],
        "faces": FAKE_FACES,
    }
    (definitions / "fake-manual.json").write_text(json.dumps(definition, ensure_ascii=False), encoding="utf-8")
    return {
        "KATARIBE_CHAR_DEFS": str(definitions),
        "KATARIBE_CHAR_SOURCES": str(tmp_path / "downloads"),
    }


def test_url_のない素材は_手元に落とした_zip_を_MD5_で確かめて使う(tmp_path):
    project = make_project(tmp_path / "p")

    result = run_build(project, extra_env=manual_definition(tmp_path))

    assert result.returncode == 0, result.stderr
    [zundamon] = cast_of(project)
    assert "!body" in zundamon["layers"]


def test_手元に_zip_がなければ_配布元と置き場所を示して失敗する(tmp_path):
    project = make_project(tmp_path / "p")

    result = run_build(project, extra_env=manual_definition(tmp_path, file="missing.zip", create_zip=False))

    assert result.returncode == 1
    assert "https://example.com/art" in result.stderr
    assert "missing.zip" in result.stderr
    assert str(tmp_path / "downloads") in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("placed_name", ["四国めたん立ち絵素材.zip", "四国めたん立ち絵素材2.1.zip", "renamed.zip"])
def test_別ファイル名や再梱包の_zip_でも_中身_PSD_の_MD5_が一致すれば_build_できる(tmp_path, placed_name):
    import zipfile
    from fake_art import PSD_NAME, make_psd, md5_of

    env = manual_definition(tmp_path, file="四国めたん立ち絵素材.zip", create_zip=False)
    downloads = Path(env["KATARIBE_CHAR_SOURCES"])
    psd = tmp_path / PSD_NAME
    make_psd(psd)
    # 別の圧縮方式・追加ファイルを入れて外側 ZIP の MD5 を変える
    original = tmp_path / "original.zip"
    with zipfile.ZipFile(original, "w", compression=zipfile.ZIP_STORED) as z:
        z.write(psd, f"素材/{PSD_NAME}")
    repacked = downloads / placed_name
    with zipfile.ZipFile(repacked, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("readme.txt", "repacked")
        z.write(psd, f"別フォルダ/{PSD_NAME}")
    assert md5_of(repacked) != md5_of(original)

    project = make_project(tmp_path / "p")
    result = run_build(project, extra_env=env)

    assert result.returncode == 0, result.stderr
    [zundamon] = cast_of(project)
    assert "!body" in zundamon["layers"]


def test_CP932_名の_PSD_を含む別名_zip_でも認識して_build_できる(tmp_path):
    import zipfile
    from fake_art import FACES as FAKE_FACES
    from fake_art import make_psd, md5_of

    jp_psd_name = "四国めたん立ち絵素材2.1.psd"
    psd = tmp_path / jp_psd_name
    make_psd(psd)
    psd_md5 = md5_of(psd)

    downloads = tmp_path / "downloads"
    downloads.mkdir()
    archive = downloads / "repacked-cp932.zip"
    # CP932 名を UTF-8 フラグなし（0x800 なし）で格納した ZIP を作る
    cp932_bytes = f"立ち絵/{jp_psd_name}".encode("cp932")

    class _Cp932ZipInfo(zipfile.ZipInfo):
        def _encodeFilenameFlags(self):
            return cp932_bytes, self.flag_bits & ~0x800

    info = _Cp932ZipInfo("placeholder")
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(info, psd.read_bytes())
    with zipfile.ZipFile(archive) as z:
        [entry] = z.infolist()
        assert not (entry.flag_bits & 0x800)

    definitions = tmp_path / "definitions"
    definitions.mkdir()
    definition = {
        "id": "fake-cp932",
        "speaker": "ずんだもん",
        "side": "right",
        "facing": "left",
        "source": {"page": "https://example.com/art", "file": "四国めたん立ち絵素材.zip", "psd": jp_psd_name, "psd_md5": psd_md5},
        "scale": 0.5,
        "base": ["!body"],
        "faces": FAKE_FACES,
    }
    (definitions / "fake-cp932.json").write_text(json.dumps(definition, ensure_ascii=False), encoding="utf-8")
    env = {
        "KATARIBE_CHAR_DEFS": str(definitions),
        "KATARIBE_CHAR_SOURCES": str(downloads),
    }

    project = make_project(tmp_path / "p")
    result = run_build(project, extra_env=env)

    assert result.returncode == 0, result.stderr
    [zundamon] = cast_of(project)
    assert "!body" in zundamon["layers"]


def test_素材の置き場所に既定はなく_設定も上書きもなければ未設定(tmp_path, monkeypatch):
    from kataribe.art import sources_root

    monkeypatch.delenv("KATARIBE_CHAR_SOURCES", raising=False)
    monkeypatch.setenv("OBORO_CONFIG", str(tmp_path / "missing-config.toml"))

    assert sources_root() is None


def test_choices_のグループは_星印がなくても_表情のレイヤーがnormalの同じグループのレイヤーを隠す():
    from kataribe.art import _resolve_face

    definition = {
        "choices": ["face/eye"],
        "faces": {
            "normal": {"layers": ["face/eye/open", "face/brow/flat"], "mouth": ["m0", "m1", "m2"]},
            "smile": {"layers": ["face/eye/happy", "face/cheek"]},
        },
    }

    assert _resolve_face(definition, "smile")["layers"] == ["face/eye/happy", "face/cheek", "face/brow/flat"]
    # choices でないグループは隠さない（face/cheek は face/brow を隠さない）
    del definition["choices"]
    assert _resolve_face(definition, "smile")["layers"] == ["face/eye/happy", "face/cheek", "face/eye/open", "face/brow/flat"]
