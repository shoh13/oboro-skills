"""立ち絵素材の状態（kataribe assets）と置き場所。ネットワークを使わない（素材は tests/fake_art.py）。"""

import json
import os
import shutil
import socket
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from conftest import SCRIPT, make_project, run_build, run_lint
from fake_art import PSD_NAME, make_psd, make_zip, md5_of, psd_md5_of

from kataribe import art
from kataribe.cli import main

ZIP_NAME = "素材.zip"
PAGE = "https://example.com/art"


def definition(archive: Path, *, psd_md5: str | None = None, speaker: str = "ずんだもん") -> dict:
    return {
        "id": "fake",
        "speaker": speaker,
        "side": "right",
        "facing": "left",
        "source": {
            "page": PAGE,
            "file": ZIP_NAME,
            "psd": PSD_NAME,
            "psd_md5": psd_md5 or psd_md5_of(archive),
            "credit": f"立ち絵: テスト（{speaker}）",
            "terms": [{"title": "テスト立ち絵規約", "url": "https://example.com/art-terms"}],
        },
        "scale": 0.5,
        "base": ["!body"],
        "faces": {"normal": {"layers": ["!brow/*basic", "!eye/*basic"], "mouth": ["!mouth/*closed", "!mouth/*half", "!mouth/*open"], "blink": "!eye/*closed"}},
    }


@pytest.fixture(scope="module")
def archive(tmp_path_factory) -> Path:
    return make_zip(tmp_path_factory.mktemp("zip"))


@pytest.fixture
def places(tmp_path, monkeypatch) -> tuple[Path, Path]:
    cache, assets = tmp_path / "cache", tmp_path / "assets"
    monkeypatch.setenv("KATARIBE_CHAR_CACHE", str(cache))
    monkeypatch.setenv("KATARIBE_CHAR_SOURCES", str(assets))
    return cache, assets


def write_definitions(tmp_path: Path, monkeypatch, *definitions: dict) -> None:
    directory = tmp_path / "definitions"
    directory.mkdir()
    for index, item in enumerate(definitions):
        (directory / f"{index}.json").write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("KATARIBE_CHAR_DEFS", str(directory))


def write_manifest(cache: Path, item: dict, **changes) -> None:
    source = item["source"]
    (cache / item["id"]).mkdir(parents=True)
    manifest = {"psd_md5": source["psd_md5"], "psd": source["psd"], "scale": item["scale"], "layers": [], **changes}
    (cache / item["id"] / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


# ---------- 4つの状態 ----------


def test_manifest_が定義と一致すれば_キャッシュ済み(archive, places):
    item = definition(archive)
    write_manifest(places[0], item)

    assert art.asset_state(item) == art.ASSET_CACHED


def test_manifest_が定義と違えば_キャッシュ済みにしない(archive, places):
    item = definition(archive)
    write_manifest(places[0], item, scale=0.25)

    assert art.asset_state(item) == art.ASSET_MISSING


def test_壊れた_manifest_はキャッシュ済みにしない(archive, places):
    item = definition(archive)
    (places[0] / item["id"]).mkdir(parents=True)
    (places[0] / item["id"] / "manifest.json").write_text("{", encoding="utf-8")

    assert art.asset_state(item) == art.ASSET_MISSING


def test_置き場所に_MD5_の一致する_zip_があれば_zip_あり(archive, places):
    places[1].mkdir()
    shutil.copyfile(archive, places[1] / ZIP_NAME)

    assert art.asset_state(definition(archive)) == art.ASSET_ZIP


def test_置き場所に展開済み_PSD_があれば_PSD_あり(archive, places):
    places[1].mkdir()
    make_psd(places[1] / PSD_NAME)

    assert art.asset_state(definition(archive)) == art.ASSET_PSD


def test_zip_も_PSD_もなければ_素材なし(archive, places):
    assert art.asset_state(definition(archive)) == art.ASSET_MISSING


def test_MD5_の違う_zip_は_zip_ありにしない(archive, places):
    places[1].mkdir()
    (places[1] / ZIP_NAME).write_bytes(b"other")

    assert art.asset_state(definition(archive)) == art.ASSET_MISSING


def test_状態は_キャッシュ_zip_PSD_の優先順で決まる(archive, places):
    item = definition(archive)
    assert art.asset_state(item) == art.ASSET_MISSING
    places[1].mkdir()
    make_psd(places[1] / PSD_NAME)
    assert art.asset_state(item) == art.ASSET_PSD
    shutil.copyfile(archive, places[1] / ZIP_NAME)
    assert art.asset_state(item) == art.ASSET_ZIP
    write_manifest(places[0], item)
    assert art.asset_state(item) == art.ASSET_CACHED


# ---------- assets コマンド ----------


def speaker_lines(capsys) -> list[str]:
    """assets の出力のうち、話者ごとの行（最後の行は成果物と素材の置き場）。"""
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1].startswith(("置き場: ", "警告: 成果物と立ち絵素材の置き場が分かれています。"))
    return lines[:-1]


def test_assets_は話者ごとに1行を出し_素材なしは手順を示して終了コード0(archive, places, tmp_path, monkeypatch, capsys):
    write_definitions(
        tmp_path,
        monkeypatch,
        definition(archive, speaker="ずんだもん"),
        definition(archive, speaker="四国めたん"),
    )
    places[1].mkdir()
    make_psd(places[1] / PSD_NAME)

    # ずんだもんは別ファイル名にして素材なしにする
    z = json.loads((tmp_path / "definitions" / "0.json").read_text(encoding="utf-8"))
    z["source"]["file"] = "missing.zip"
    z["source"]["psd"] = "missing.psd"
    (tmp_path / "definitions" / "0.json").write_text(json.dumps(z, ensure_ascii=False), encoding="utf-8")

    code = main(["assets"])

    out = speaker_lines(capsys)
    assert code == 0
    assert len(out) == 2
    assert out[1] == "四国めたん: PSD あり"
    assert out[0].startswith("ずんだもん: 素材なし（警告: ")
    assert PAGE in out[0] and "missing.zip" in out[0] and "missing.psd" in out[0] and str(places[1]) in out[0]


def test_assets_はネットワーク接続_zip_の展開_キャッシュへの書き込みをしない(archive, places, tmp_path, monkeypatch, capsys):
    write_definitions(
        tmp_path,
        monkeypatch,
        definition(archive, speaker="ずんだもん"),
        definition(archive, speaker="四国めたん"),
    )
    places[1].mkdir()
    shutil.copyfile(archive, places[1] / ZIP_NAME)

    def forbidden(*args, **kwargs):
        raise AssertionError("assets が禁止された処理を呼びました")

    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(zipfile.ZipFile, "extract", forbidden)
    monkeypatch.setattr(zipfile.ZipFile, "extractall", forbidden)

    assert main(["assets"]) == 0
    assert speaker_lines(capsys) == ["ずんだもん: zip あり", "四国めたん: zip あり"]
    assert not places[0].exists()
    assert [path.name for path in places[1].iterdir()] == [ZIP_NAME]


def test_実際の定義でも5人すべて手動配置として状態を出し_getuploaderやwixを含まない(places, monkeypatch, capsys):
    monkeypatch.delenv("KATARIBE_CHAR_DEFS", raising=False)

    assert main(["assets"]) == 0

    out = speaker_lines(capsys)
    assert [line.split(":")[0] for line in out] == ["あんこもん", "雨晴はう", "四国めたん", "春日部つむぎ", "ずんだもん"]
    assert sum(": 素材なし" in line for line in out) == 5
    joined = "\n".join(out)
    assert "自動取得" not in joined
    assert "getuploader.com" not in joined
    assert "wixsite.com" not in joined


# ---------- 置き場所の決め方（KATARIBE_CHAR_SOURCES > kataribe.char_sources > kataribe.output_dir。既定はない） ----------


def write_oboro_config(tmp_path: Path, monkeypatch, text: str) -> Path:
    config = tmp_path / "oboro" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(text, encoding="utf-8")
    monkeypatch.setenv("OBORO_CONFIG", str(config))
    return config


def test_環境変数がなければ_oboro_の設定ファイルの_kataribe_char_sources_の_zip_を使う(archive, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KATARIBE_CHAR_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("KATARIBE_CHAR_SOURCES", raising=False)
    write_definitions(tmp_path, monkeypatch, definition(archive))
    zips = tmp_path / "zips"
    zips.mkdir()
    shutil.copyfile(archive, zips / ZIP_NAME)
    write_oboro_config(tmp_path, monkeypatch, f'[org]\ndir = "~/org"\n\n[kataribe]\nchar_sources = "{zips}"\n')

    assert main(["assets"]) == 0
    assert speaker_lines(capsys) == ["ずんだもん: zip あり"]


def test_char_sources_がなければ_kataribe_output_dir_の_assets_と直下を探す(archive, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KATARIBE_CHAR_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("KATARIBE_CHAR_SOURCES", raising=False)
    kataribe_dir = tmp_path / "kataribe"
    kataribe_dir.mkdir()
    write_oboro_config(tmp_path, monkeypatch, f'[kataribe]\noutput_dir = "{kataribe_dir}"\n')
    write_definitions(tmp_path, monkeypatch, definition(archive))

    assert art.sources_root() == kataribe_dir / "assets"

    # /kataribe 直下に置いた ZIP も自動認識する
    shutil.copyfile(archive, kataribe_dir / ZIP_NAME)
    assert main(["assets"]) == 0
    assert speaker_lines(capsys) == ["ずんだもん: zip あり"]

    # /kataribe/assets/ に置いた ZIP も認識する
    (kataribe_dir / ZIP_NAME).unlink()
    (kataribe_dir / "assets").mkdir()
    shutil.copyfile(archive, kataribe_dir / "assets" / ZIP_NAME)
    assert main(["assets"]) == 0
    assert speaker_lines(capsys) == ["ずんだもん: zip あり"]


def test_設定ファイルの置き場所の_チルダは_ホームに展開する(tmp_path, monkeypatch):
    monkeypatch.delenv("KATARIBE_CHAR_SOURCES", raising=False)
    write_oboro_config(tmp_path, monkeypatch, '[kataribe]\nchar_sources = "~/kataribe-zips"\n')

    assert art.sources_root() == Path.home() / "kataribe-zips"


def test_output_dir_のチルダも_ホームに展開して_assets_を案内先にする(tmp_path, monkeypatch):
    monkeypatch.delenv("KATARIBE_CHAR_SOURCES", raising=False)
    write_oboro_config(tmp_path, monkeypatch, '[kataribe]\noutput_dir = "~/Videos/kataribe"\n')

    assert art.sources_root() == Path.home() / "Videos" / "kataribe" / "assets"


def test_OBORO_CONFIG_のチルダも_ホームに展開して_その設定ファイルを読む(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("KATARIBE_CHAR_SOURCES", raising=False)
    config = home / "custom" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text('[kataribe]\noutput_dir = "~/my-kataribe"\n', encoding="utf-8")
    monkeypatch.setenv("OBORO_CONFIG", "~/custom/config.toml")

    assert art.sources_root() == home / "my-kataribe" / "assets"


def test_優先順は_環境変数_char_sources_output_dir_既定(places, tmp_path, monkeypatch):
    write_oboro_config(
        tmp_path,
        monkeypatch,
        f'[kataribe]\nchar_sources = "{tmp_path / "from-char"}"\noutput_dir = "{tmp_path / "from-out"}"\n',
    )
    assert art.sources_root() == places[1]

    monkeypatch.delenv("KATARIBE_CHAR_SOURCES")
    assert art.sources_root() == tmp_path / "from-char"

    write_oboro_config(tmp_path, monkeypatch, f'[kataribe]\noutput_dir = "{tmp_path / "from-out"}"\n')
    assert art.sources_root() == tmp_path / "from-out" / "assets"


@pytest.mark.parametrize("text", [None, '[org]\ndir = "~/org"\n'], ids=["設定ファイルなし", "kataribe_の表なし"])
def test_設定ファイルに_kataribe_がなければ_素材の置き場は未設定で_assets_は設定の方法を示す(text, archive, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KATARIBE_CHAR_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("KATARIBE_CHAR_SOURCES", raising=False)
    write_definitions(tmp_path, monkeypatch, definition(archive))
    if text is None:
        monkeypatch.setenv("OBORO_CONFIG", str(tmp_path / "missing-config.toml"))
    else:
        write_oboro_config(tmp_path, monkeypatch, text)

    assert art.sources_root() is None
    assert main(["assets"]) == 0
    [line] = speaker_lines(capsys)
    assert line.startswith("ずんだもん: 素材なし（警告: ")
    assert "置き場が未設定です。/setup-oboro で oboro の設定ファイルに kataribe.output_dir を書き" in line


@pytest.mark.parametrize(
    "text",
    ["[kataribe\n", "[kataribe]\nchar_sources = 1\n", '[kataribe]\nchar_sources = ""\n', 'kataribe = "zips"\n'],
    ids=["TOML_でない", "文字列でない", "空", "表でない"],
)
def test_設定ファイルが読めないか値の形が違えば_設定ファイルを示して失敗する(text, archive, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KATARIBE_CHAR_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("KATARIBE_CHAR_SOURCES", raising=False)
    write_definitions(tmp_path, monkeypatch, definition(archive))
    config = write_oboro_config(tmp_path, monkeypatch, text)

    assert main(["assets"]) == 1
    err = capsys.readouterr().err
    assert str(config) in err
    assert "Traceback" not in err


# ---------- 展開済み PSD と成果物フォルダ除外 ----------


@pytest.mark.parametrize(
    "relpath",
    [
        f"assets/{PSD_NAME}",
        f"assets/展開フォルダ/{PSD_NAME}",
        PSD_NAME,
        f"展開フォルダ/{PSD_NAME}",
    ],
    ids=["assets直下", "assetsの1階層下", "ルート直下", "ルートの1階層下"],
)
def test_output_dir配下の展開済みPSDを認識してbuildできる(archive, tmp_path, monkeypatch, relpath):
    kataribe_dir = tmp_path / "kataribe"
    psd_path = kataribe_dir / relpath
    psd_path.parent.mkdir(parents=True, exist_ok=True)
    make_psd(psd_path)
    config = write_oboro_config(tmp_path, monkeypatch, f'[kataribe]\noutput_dir = "{kataribe_dir}"\n')
    defs = tmp_path / "definitions"
    defs.mkdir()
    (defs / "fake.json").write_text(json.dumps(definition(archive), ensure_ascii=False), encoding="utf-8")
    cache = tmp_path / "cache"
    monkeypatch.setenv("KATARIBE_CHAR_DEFS", str(defs))
    monkeypatch.setenv("KATARIBE_CHAR_CACHE", str(cache))
    monkeypatch.delenv("KATARIBE_CHAR_SOURCES", raising=False)

    assert art.asset_state(definition(archive)) == art.ASSET_PSD

    project = make_project(tmp_path / "p")
    env = {
        "OBORO_CONFIG": str(config),
        "KATARIBE_CHAR_DEFS": str(defs),
        "KATARIBE_CHAR_CACHE": str(cache),
    }
    monkeypatch.delenv("KATARIBE_CHAR_SOURCES", raising=False)
    result = run_build(project, extra_env=env)
    assert result.returncode == 0, result.stderr
    assert (cache / "fake" / "manifest.json").is_file()
    assert art.asset_state(definition(archive)) == art.ASSET_CACHED

    # キャッシュ済みなので元の PSD を消しても 2 回目の build が通る
    psd_path.unlink()
    second = run_build(project, extra_env=env)
    assert second.returncode == 0, second.stderr


def test_成果物フォルダ内のPSDは立ち絵素材として拾わない(archive, tmp_path, monkeypatch):
    kataribe_dir = tmp_path / "kataribe"
    # <project>-<8hex> 形式の成果物フォルダ
    hashed_artifact = kataribe_dir / "demo-1a2b3c4d"
    hashed_artifact.mkdir(parents=True)
    make_psd(hashed_artifact / PSD_NAME)
    # video.html を含む成果物フォルダ
    marker_artifact = kataribe_dir / "custom-out"
    marker_artifact.mkdir(parents=True)
    (marker_artifact / "video.html").write_text("<html></html>", encoding="utf-8")
    make_psd(marker_artifact / PSD_NAME)

    write_oboro_config(tmp_path, monkeypatch, f'[kataribe]\noutput_dir = "{kataribe_dir}"\n')
    monkeypatch.setenv("KATARIBE_CHAR_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("KATARIBE_CHAR_SOURCES", raising=False)

    assert art.asset_state(definition(archive)) == art.ASSET_MISSING


def test_zipと展開済みPSDの両方がある場合はMD5検証付きZIPを優先する(archive, tmp_path, monkeypatch):
    kataribe_dir = tmp_path / "kataribe"
    assets_dir = kataribe_dir / "assets"
    assets_dir.mkdir(parents=True)
    shutil.copyfile(archive, assets_dir / ZIP_NAME)
    make_psd(assets_dir / PSD_NAME)
    config = write_oboro_config(tmp_path, monkeypatch, f'[kataribe]\noutput_dir = "{kataribe_dir}"\n')
    defs = tmp_path / "definitions"
    defs.mkdir()
    (defs / "fake.json").write_text(json.dumps(definition(archive), ensure_ascii=False), encoding="utf-8")
    cache = tmp_path / "cache"
    monkeypatch.setenv("KATARIBE_CHAR_DEFS", str(defs))
    monkeypatch.setenv("KATARIBE_CHAR_CACHE", str(cache))
    monkeypatch.delenv("KATARIBE_CHAR_SOURCES", raising=False)

    assert art.asset_state(definition(archive)) == art.ASSET_ZIP

    project = make_project(tmp_path / "p")
    result = run_build(
        project,
        extra_env={"OBORO_CONFIG": str(config), "KATARIBE_CHAR_DEFS": str(defs), "KATARIBE_CHAR_CACHE": str(cache)},
    )
    assert result.returncode == 0, result.stderr
    assert md5_of(cache / "fake" / "source.zip") == md5_of(archive)


def test_実際の定義は全5話者が手動配置形式で素材を同梱しない():
    directory = Path(art.__file__).parent / "characters"
    sources = [json.loads(path.read_text(encoding="utf-8"))["source"] for path in sorted(directory.glob("*.json"))]

    assert len(sources) == 5
    assert all("url" not in source and "password" not in source for source in sources)
    assert all("md5" not in source for source in sources)
    assert all(len(source.get("psd_md5", "")) == 32 for source in sources)
    assert all(source.get("file", "").endswith(".zip") for source in sources)
    assert all(source.get("psd", "").endswith(".psd") for source in sources)
    assert not [path for path in directory.rglob("*") if path.suffix.lower() in {".zip", ".psd", ".png"}]


# ---------- lint / build 未配置案内 ----------


def zundamon_env(tmp_path: Path, item: dict) -> dict[str, str]:
    directory = tmp_path / "definitions"
    directory.mkdir()
    (directory / "fake.json").write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")
    return {
        "KATARIBE_CHAR_DEFS": str(directory),
        "KATARIBE_CHAR_CACHE": str(tmp_path / "cache"),
        "KATARIBE_CHAR_SOURCES": str(tmp_path / "assets"),
    }


def lint_env(monkeypatch, env: dict[str, str]) -> None:
    for key, value in env.items():
        monkeypatch.setenv(key, value)


def test_lint_は使う話者が素材なしのとき_手順つきで警告し_失敗にしない(archive, tmp_path, monkeypatch):
    project = make_project(tmp_path / "p")
    lint_env(monkeypatch, zundamon_env(tmp_path, definition(archive)))

    result = run_lint(project)

    assert result.returncode == 0, result.stderr
    assert "ずんだもん" in result.stderr and PAGE in result.stderr and ZIP_NAME in result.stderr and PSD_NAME in result.stderr
    assert str(tmp_path / "assets") in result.stderr
    assert "lint: 成功（警告 1 件）" in result.stdout


def test_lint_は台本で使わない話者の素材なしを警告しない(archive, tmp_path, monkeypatch):
    project = make_project(tmp_path / "p")
    directory = tmp_path / "definitions"
    directory.mkdir()
    assets_dir = tmp_path / "s"
    assets_dir.mkdir()
    shutil.copyfile(archive, assets_dir / ZIP_NAME)
    metan = definition(archive, speaker="四国めたん")
    metan["source"]["file"] = "missing.zip"
    metan["source"]["psd"] = "missing.psd"
    for name, item in {"a": definition(archive), "b": metan}.items():
        (directory / f"{name}.json").write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")
    env = {"KATARIBE_CHAR_DEFS": str(directory), "KATARIBE_CHAR_CACHE": str(tmp_path / "c"), "KATARIBE_CHAR_SOURCES": str(assets_dir)}
    lint_env(monkeypatch, env)

    result = run_lint(project)

    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert "lint: 成功（警告 0 件）" in result.stdout


def test_lint_slides_も素材なしを警告する(archive, tmp_path):
    script = {"title": "t", "chapters": [{"id": "c", "title": "章", "scenes": [{"id": "s", "lines": [{"speaker": "ずんだもん", "text": "こんにちは"}]}]}]}
    project = make_project(tmp_path / "p", script=script, scenes='<section data-scene="s"></section>')
    env = {**os.environ, **zundamon_env(tmp_path, definition(archive))}

    result = subprocess.run([sys.executable, "-m", "kataribe", "lint", "--slides", str(project)], capture_output=True, text=True, env=env)

    assert result.returncode == 0, result.stderr
    assert PAGE in result.stderr


def test_素材なしの話者の_build_は_置き場所と入手案内を示して失敗する(archive, tmp_path):
    project = make_project(tmp_path / "p", script=SCRIPT)

    result = run_build(project, extra_env=zundamon_env(tmp_path, definition(archive)))

    assert result.returncode == 1
    assert PAGE in result.stderr
    assert ZIP_NAME in result.stderr
    assert PSD_NAME in result.stderr
    assert str(tmp_path / "assets") in result.stderr


def test_素材未配置エラーの案内文は実際に探索元を決めた設定源を示す(archive, tmp_path, monkeypatch):
    item = definition(archive)

    # 1. KATARIBE_CHAR_SOURCES が設定されているときは output_dir を勧めない
    monkeypatch.setenv("KATARIBE_CHAR_SOURCES", str(tmp_path / "from-env"))
    with pytest.raises(art.ArtError) as exc:
        art._obtain_source(item)
    assert "KATARIBE_CHAR_SOURCES" in str(exc.value)
    assert "kataribe.output_dir" not in str(exc.value)

    # 2. kataribe.char_sources が設定されているときも output_dir を勧めない
    monkeypatch.delenv("KATARIBE_CHAR_SOURCES")
    write_oboro_config(
        tmp_path,
        monkeypatch,
        f'[kataribe]\nchar_sources = "{tmp_path / "from-char"}"\noutput_dir = "{tmp_path / "from-out"}"\n',
    )
    with pytest.raises(art.ArtError) as exc:
        art._obtain_source(item)
    assert "kataribe.char_sources" in str(exc.value)
    assert "kataribe.output_dir" not in str(exc.value)

    # 3. kataribe.output_dir のみのときは kataribe.output_dir を示す
    write_oboro_config(tmp_path, monkeypatch, f'[kataribe]\noutput_dir = "{tmp_path / "from-out"}"\n')
    with pytest.raises(art.ArtError) as exc:
        art._obtain_source(item)
    assert "kataribe.output_dir" in str(exc.value)

    # 4. いずれも未設定のとき（既定の置き場はない）
    monkeypatch.setenv("OBORO_CONFIG", str(tmp_path / "missing-config.toml"))
    with pytest.raises(art.ArtError) as exc:
        art._obtain_source(item)
    assert "kataribe.output_dir" in str(exc.value) and "KATARIBE_CHAR_SOURCES" in str(exc.value)


# ---------- ZIP ファイル名柔軟化・PSD MD5 検証・旧 manifest 互換 ----------


def _repack_zip(dest: Path, psd_bytes: bytes, member_path: str = f"別フォルダ/{PSD_NAME}", extra: str = "repacked") -> Path:
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("readme.txt", extra)
        z.writestr(member_path, psd_bytes)
    return dest


@pytest.mark.parametrize("placed_name", ["四国めたん立ち絵素材.zip", "四国めたん立ち絵素材2.1.zip", "renamed.zip"])
def test_別名や再梱包の_zip_でも_中身_PSD_の_MD5_が一致すれば_assets_が_zip_ありと認識する(
    archive, places, tmp_path, monkeypatch, capsys, placed_name
):
    item = definition(archive, speaker="四国めたん")
    item["source"]["file"] = "四国めたん立ち絵素材.zip"
    write_definitions(tmp_path, monkeypatch, item)
    places[1].mkdir()
    with zipfile.ZipFile(archive) as z:
        psd_bytes = z.read(f"素材/{PSD_NAME}")
    repacked = _repack_zip(places[1] / placed_name, psd_bytes)
    assert md5_of(repacked) != md5_of(archive)

    assert art.asset_state(item) == art.ASSET_ZIP
    assert art._obtain_source(item) == (repacked, None)
    assert main(["assets"]) == 0
    assert speaker_lines(capsys) == ["四国めたん: zip あり"]


def test_壊れた_zip_と無関係な_zip_が混在してもスキップし_無関係な_zip_の中身は読まない(archive, places, monkeypatch):
    item = definition(archive)
    places[1].mkdir()
    # 壊れた ZIP（名前順で先頭に来るようにする）
    (places[1] / "00-broken.zip").write_bytes(b"not a zip file")
    # 対象 PSD を含まない無関係な ZIP
    unrelated = places[1] / "01-unrelated.zip"
    with zipfile.ZipFile(unrelated, "w") as z:
        z.writestr("other.txt", "hello")
        z.writestr("another.psd", b"unrelated-psd-bytes")
    # 別名の正しい ZIP
    valid = places[1] / "02-valid-renamed.zip"
    shutil.copyfile(archive, valid)

    opened_archives: list[Path] = []
    real_open = zipfile.ZipFile.open

    def spy_open(self, name, *args, **kwargs):
        if self.filename is not None:
            opened_archives.append(Path(self.filename))
        return real_open(self, name, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "open", spy_open)

    assert art.asset_state(item) == art.ASSET_ZIP
    assert art._obtain_source(item) == (valid, None)
    assert unrelated not in opened_archives
    assert valid in opened_archives


def test_対象_PSD_はあるが_MD5_が不一致の_zip_は_ArtError_で拒否し_assets_で不一致を案内する(archive, places, tmp_path, monkeypatch, capsys):
    item = definition(archive)
    write_definitions(tmp_path, monkeypatch, item)
    places[1].mkdir()
    bad_bytes = b"tampered-psd-bytes"
    bad_md5 = __import__("hashlib").md5(bad_bytes).hexdigest()
    _repack_zip(places[1] / "wrong-content.zip", bad_bytes)

    assert art.asset_state(item) == art.ASSET_MISSING
    with pytest.raises(art.ArtError) as exc:
        art._obtain_source(item)
    message = str(exc.value)
    assert item["id"] in message
    assert bad_md5 in message
    assert item["source"]["psd_md5"] in message
    assert "wrong-content.zip" in message

    assert main(["assets"]) == 0
    [line] = speaker_lines(capsys)
    assert "素材なし" in line and "wrong-content.zip" in line and "MD5" in line


def test_展開済み_PSD_も_MD5_不一致なら拒否する(archive, places, tmp_path, monkeypatch, capsys):
    item = definition(archive)
    write_definitions(tmp_path, monkeypatch, item)
    places[1].mkdir()
    bad_psd = places[1] / PSD_NAME
    bad_psd.write_bytes(b"corrupted-psd")
    bad_md5 = md5_of(bad_psd)

    assert art.asset_state(item) == art.ASSET_MISSING
    with pytest.raises(art.ArtError) as exc:
        art._obtain_source(item)
    message = str(exc.value)
    assert item["id"] in message
    assert bad_md5 in message
    assert item["source"]["psd_md5"] in message

    assert main(["assets"]) == 0
    [line] = speaker_lines(capsys)
    assert "素材なし" in line and PSD_NAME in line and "MD5" in line


def test_旧形式_manifest_のキャッシュ互換と_新形式への透過的な再生成(archive, places):
    cache, _ = places
    item = definition(archive)
    char_dir = cache / item["id"]
    char_dir.mkdir(parents=True)
    legacy = {"md5": "a" * 32, "psd": item["source"]["psd"], "scale": item["scale"], "layers": []}
    (char_dir / "manifest.json").write_text(json.dumps(legacy), encoding="utf-8")

    # 1. 旧 manifest のみ（展開済み PSD 由来のキャッシュ）はキャッシュ済み扱い
    assert art.asset_state(item) == art.ASSET_CACHED

    # 2. 旧 manifest + 対象 PSD が一致する source.zip もキャッシュ済み扱い
    shutil.copyfile(archive, char_dir / "source.zip")
    assert art.asset_state(item) == art.ASSET_CACHED

    # 3. scale が変わってキャッシュ無効になっても、source.zip の PSD MD5 が一致すれば透過的に再生成して新 manifest を書く
    rescaled = json.loads(json.dumps(item))
    rescaled["scale"] = 0.25
    assert art.asset_state(rescaled) == art.ASSET_MISSING
    _, rebuilt = art._prepare(rescaled)
    assert rebuilt["psd_md5"] == rescaled["source"]["psd_md5"]
    assert "md5" not in rebuilt
    assert art.asset_state(rescaled) == art.ASSET_CACHED

    # 4. 旧 manifest + 対象 PSD が不一致の source.zip はキャッシュ済みにしない
    (char_dir / "manifest.json").write_text(json.dumps(legacy), encoding="utf-8")
    _repack_zip(char_dir / "source.zip", b"wrong-psd")
    assert art.asset_state(item) == art.ASSET_MISSING

    # 5. 新形式 manifest で psd_md5 が違えばキャッシュ済みにしない
    shutil.rmtree(char_dir)
    write_manifest(cache, item, psd_md5="0" * 32)
    assert art.asset_state(item) == art.ASSET_MISSING
