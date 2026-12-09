"""成果物と立ち絵素材の置き場。どちらも1つのルート（oboro の設定ファイルの kataribe.output_dir、なければ ~/Movies/kataribe）の下に置く。

成果物は <ルート>/<プロジェクトのディレクトリ名>-<8文字>、素材は <ルート>/assets。--out は成果物だけを、
KATARIBE_CHAR_SOURCES と kataribe.char_sources は素材だけを変える。
"""
import os
import shlex
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

import pytest
from conftest import FAKE_TTS, SCRIPT, make_project, run_build, run_shoot
from fake_art import ZIP_NAME

from kataribe.cli import main
from kataribe.output import out_dir

DEFAULT = "既定。oboro の設定ファイルの kataribe.output_dir で変えられます"
CONFIGURED = "oboro の設定ファイルの kataribe.output_dir"
SEPARATED = "警告: 成果物と立ち絵素材の置き場が分かれています。"


def write_oboro_config(tmp_path: Path, monkeypatch, text: str) -> Path:
    config = tmp_path / "oboro" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(text, encoding="utf-8")
    monkeypatch.setenv("OBORO_CONFIG", str(config))
    return config


def outputs(directory: Path) -> list[str]:
    return sorted(path.name for path in directory.iterdir())


def only_output(parent: Path, name: str) -> Path:
    """parent の下にある、ただ1つの出力先（<name>-<パスから作る8文字>）。素材の assets は数えない。"""
    found = [path for path in parent.iterdir() if path.name != "assets"]
    assert len(found) == 1, found
    assert found[0].name.startswith(f"{name}-") and len(found[0].name) == len(name) + 9, found[0].name
    return found[0]


def last_assets_line(capsys) -> str:
    capsys.readouterr()
    assert main(["assets"]) == 0
    return capsys.readouterr().out.splitlines()[-1]


@pytest.fixture
def art_in(tmp_path, monkeypatch, fake_art):
    """素材の zip を root/assets だけに置く（環境変数の上書きを外し、キャッシュも空にして、build に root から読ませる）。"""
    session_zip = Path(fake_art["KATARIBE_CHAR_SOURCES"]) / ZIP_NAME

    def place(root: Path) -> Path:
        monkeypatch.delenv("KATARIBE_CHAR_SOURCES", raising=False)
        monkeypatch.setenv("KATARIBE_CHAR_CACHE", str(tmp_path / "char-cache"))
        (root / "assets").mkdir(parents=True)
        shutil.copy(session_zip, root / "assets" / ZIP_NAME)
        return root

    return place


def test_設定がなければ_成果物も素材も_既定のルート_Movies_kataribe_の下になる(project, art_in, capsys):
    root = art_in(Path.home() / "Movies" / "kataribe")

    result = run_build(project)

    assert result.returncode == 0, result.stderr  # 素材は root/assets から読めた（キャッシュは空）
    out = only_output(root, "project")
    assert outputs(out) == ["transcript.md", "video.html"]
    assert f"出力先: {out}（{DEFAULT}）" in result.stderr
    assert not (project / "out").exists()
    assert last_assets_line(capsys) == (
        f"置き場: 成果物 {root}/<プロジェクトのディレクトリ名>-<パスから作る8文字>、立ち絵素材 {root / 'assets'}（{DEFAULT}）"
    )


def test_設定の_kataribe_output_dir_があれば_成果物も素材もその下になる(project, tmp_path, monkeypatch, art_in, capsys):
    videos = tmp_path / "videos"
    write_oboro_config(tmp_path, monkeypatch, f'[org]\ndir = "~/org"\n\n[kataribe]\noutput_dir = "{videos}"\n')
    art_in(videos)

    result = run_build(project)

    assert result.returncode == 0, result.stderr
    out = only_output(videos, "project")  # 一時ディレクトリも残らない
    assert outputs(out) == ["transcript.md", "video.html"]
    assert f"出力先: {out}（{CONFIGURED}）" in result.stderr
    assert not (Path.home() / "Movies").exists()
    assert last_assets_line(capsys) == (
        f"置き場: 成果物 {videos}/<プロジェクトのディレクトリ名>-<パスから作る8文字>、立ち絵素材 {videos / 'assets'}（{CONFIGURED}）"
    )


def test_引数の_out_は_成果物だけを変え_素材は既定のルートから読む(project, tmp_path, art_in, capsys):
    root = art_in(Path.home() / "Movies" / "kataribe")
    out = tmp_path / "成果物"

    result = run_build(project, args=["--out", str(out)])

    assert result.returncode == 0, result.stderr  # 素材は root/assets から読めた
    assert outputs(out) == ["transcript.md", "video.html"]
    assert outputs(root) == ["assets"]
    assert "出力先:" not in result.stderr
    assert not last_assets_line(capsys).startswith(SEPARATED)


def test_環境変数_KATARIBE_CHAR_SOURCES_は_素材だけを変え_assets_が分かれていると警告する(project, fake_art, capsys):
    root = Path.home() / "Movies" / "kataribe"
    sources = fake_art["KATARIBE_CHAR_SOURCES"]

    assert run_build(project).returncode == 0
    assert only_output(root, "project").is_dir()
    assert last_assets_line(capsys) == (
        f"{SEPARATED}成果物: {root}/<プロジェクトのディレクトリ名>-<パスから作る8文字>（{DEFAULT}）、"
        f"立ち絵素材: {sources}（環境変数 KATARIBE_CHAR_SOURCES）"
    )


def test_設定の_char_sources_が別の場所なら_警告し_ルートの_assets_なら警告しない(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("KATARIBE_CHAR_SOURCES")
    elsewhere = tmp_path / "zips"
    write_oboro_config(tmp_path, monkeypatch, f'[kataribe]\nchar_sources = "{elsewhere}"\n')
    assert last_assets_line(capsys).endswith(f"立ち絵素材: {elsewhere}（oboro の設定ファイルの kataribe.char_sources）")

    # setup-oboro の表の例（output_dir なしで、既定のルートの assets を指す）は、分かれていない
    write_oboro_config(tmp_path, monkeypatch, '[kataribe]\nchar_sources = "~/Movies/kataribe/assets"\n')
    assert last_assets_line(capsys).startswith("置き場: ")


def test_以前の既定の_project_out_に成果物があれば_新しい出力先に出し_移し方を警告して_古いものには触らない(project):
    legacy = project / "out"
    legacy.mkdir()
    (legacy / "video.html").write_text("前の版", encoding="utf-8")

    result = run_build(project)

    assert result.returncode == 0, result.stderr
    out = out_dir(project)
    assert outputs(out) == ["transcript.md", "video.html"]
    assert (legacy / "video.html").read_text(encoding="utf-8") == "前の版"
    assert f"警告: 以前の既定の出力先 {legacy} に成果物があります。この版からは {out} を使い" in result.stderr
    assert f"mv {shlex.quote(str(legacy))} {shlex.quote(str(out))}" in result.stderr


def test_名前の同じ別のプロジェクトは_別の出力先になり_互いの成果物を上書きしない(tmp_path, monkeypatch):
    videos = tmp_path / "videos"
    write_oboro_config(tmp_path, monkeypatch, f'[kataribe]\noutput_dir = "{videos}"\n')
    first = make_project(tmp_path / "a" / "demo")
    second = make_project(tmp_path / "b" / "demo", script={**SCRIPT, "title": "二つ目の動画"})

    assert run_build(first).returncode == 0
    assert run_build(second).returncode == 0

    built = sorted(videos.iterdir())
    assert len(built) == 2 and all(path.name.startswith("demo-") for path in built)
    titles = sorted(next(line for line in (path / "transcript.md").read_text(encoding="utf-8").splitlines() if line) for path in built)
    assert titles == ["# テスト動画", "# 二つ目の動画"]


def test_build_のあとの_shoot_も_設定の出力先を読む(project, tmp_path, monkeypatch):
    videos = tmp_path / "videos"
    write_oboro_config(tmp_path, monkeypatch, f'[kataribe]\noutput_dir = "{videos}"\n')
    assert run_build(project).returncode == 0

    result = run_shoot(project)

    assert result.returncode == 0, result.stderr
    assert outputs(only_output(videos, "project") / "frames") == ["s1-end.png", "s2-end.png", "s3-end.png"]


def test_設定の出力先と_OBORO_CONFIG_のチルダは_ホームに展開する(project, tmp_path, monkeypatch):
    home = tmp_path / "home"
    config = home / "custom" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text('[kataribe]\noutput_dir = "~/videos"\n', encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("OBORO_CONFIG", "~/custom/config.toml")

    result = run_build(project)

    assert result.returncode == 0, result.stderr
    assert outputs(only_output(home / "videos", "project")) == ["transcript.md", "video.html"]


def test_引数の_out_は_設定より優先する(project, tmp_path, monkeypatch):
    write_oboro_config(tmp_path, monkeypatch, f'[kataribe]\noutput_dir = "{tmp_path / "videos"}"\n')
    out = tmp_path / "成果物"

    result = run_build(project, args=["--out", str(out)])

    assert result.returncode == 0, result.stderr
    assert outputs(out) == ["transcript.md", "video.html"]
    assert not (tmp_path / "videos").exists()


def test_プロジェクトを_ドット_で渡しても_絶対パスと同じ出力先になる(project, tmp_path, monkeypatch):
    videos = tmp_path / "videos"
    write_oboro_config(tmp_path, monkeypatch, f'[kataribe]\noutput_dir = "{videos}"\n')
    env = dict(os.environ, KATARIBE_TTS_CMD=f"{sys.executable} {FAKE_TTS}")
    assert run_build(project).returncode == 0
    out = only_output(videos, "project")
    (out / "video.html").unlink()

    result = subprocess.run([sys.executable, "-m", "kataribe", "build", "."], cwd=project, capture_output=True, text=True, env=env)

    assert result.returncode == 0, result.stderr
    assert only_output(videos, "project") == out
    assert (out / "video.html").is_file()


@pytest.mark.parametrize(
    "text",
    ["[kataribe\n", "[kataribe]\noutput_dir = 1\n", '[kataribe]\noutput_dir = ""\n'],
    ids=["TOML_でない", "文字列でない", "空"],
)
def test_設定が読めないか値の形が違えば_設定ファイルを示して_何も出さずに失敗する(text, tmp_path, monkeypatch):
    project = make_project(tmp_path / "project")
    config = write_oboro_config(tmp_path, monkeypatch, text)

    result = run_build(project)

    assert result.returncode == 1
    assert str(config) in result.stderr
    assert "Traceback" not in result.stderr
    assert not (Path.home() / "Movies").exists()
    assert not (project / "out").exists()


def case_insensitive(directory: Path) -> bool:
    return (directory.parent / directory.name.upper()).exists()


def test_綴りの違う2つの表記で同じディレクトリを指すとき_同じ出力先になる(tmp_path, monkeypatch):
    videos = tmp_path / "videos"
    write_oboro_config(tmp_path, monkeypatch, f'[kataribe]\noutput_dir = "{videos}"\n')
    project = make_project(tmp_path / "chromis")
    nfc = make_project(tmp_path / unicodedata.normalize("NFC", "プロジェクト"))
    if not case_insensitive(project):
        pytest.skip("大文字小文字を区別するファイルシステム")

    assert out_dir(tmp_path / "CHROMIS") == out_dir(project)
    assert out_dir(tmp_path / unicodedata.normalize("NFD", nfc.name)) == out_dir(nfc)
    assert out_dir(tmp_path / "CHROMIS").name.startswith("chromis-")


def test_大文字小文字を区別するなら_綴りの違う別のディレクトリは別の出力先になる(tmp_path, monkeypatch):
    videos = tmp_path / "videos"
    write_oboro_config(tmp_path, monkeypatch, f'[kataribe]\noutput_dir = "{videos}"\n')
    lower = make_project(tmp_path / "chromis")
    if case_insensitive(lower):
        pytest.skip("大文字小文字を区別しないファイルシステム")
    upper = make_project(tmp_path / "CHROMIS")

    assert out_dir(lower) != out_dir(upper)


def test_fcntl_を読めない_OS_でも_output_を読み込めて_出力先を決められる(tmp_path, monkeypatch):
    videos = tmp_path / "videos"
    write_oboro_config(tmp_path, monkeypatch, f'[kataribe]\noutput_dir = "{videos}"\n')
    project = make_project(tmp_path / "project")
    code = (
        "import sys; sys.modules['fcntl'] = None  # import fcntl を ImportError にする（Windows と同じ）\n"
        "from pathlib import Path\n"
        "from kataribe.output import out_dir\n"
        f"print(out_dir(Path({str(project)!r})))\n"
    )

    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=dict(os.environ))

    assert result.returncode == 0, result.stderr
    out = Path(result.stdout.strip())
    assert out.parent == videos and out.name.startswith("project-")
