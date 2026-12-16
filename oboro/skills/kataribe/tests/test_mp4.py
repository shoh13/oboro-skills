import re
import subprocess
import wave

import imageio_ffmpeg
import pytest
from conftest import make_project, out_of, run_build, run_mp4
from test_appearance import SCRIPT_4

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
# s1 は4行（各 0.10 秒）、2行目から赤い要素が出る。s2 は1行（0.10 秒）。音声の長さは 0.5 秒
SCENES = """\
<section data-scene="s1"><h1>一</h1><p data-at="1" style="font-size:300px;color:#e00;margin:0">■</p></section>
<section data-scene="s2"><h1>二</h1></section>
"""
CREDIT_SECONDS = 5.0


@pytest.fixture
def built(tmp_path):
    script = {**SCRIPT_4, "sources": [{"title": "出典A", "url": "https://example.com/a"}]}
    project = make_project(tmp_path / "p", script=script, scenes=SCENES)
    result = run_build(project, extra_env={"FAKE_TTS_TONE": "1"}, args=["--extras"])
    assert result.returncode == 0, result.stderr
    return project


def mp4_path(project):
    return out_of(project) / "mp4" / "video.mp4"


def probe(path):
    info = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path)], capture_output=True, text=True).stderr
    duration = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info)
    assert duration, info
    h, m, s = duration.groups()
    size = re.search(r"Video: .*?, (\d+)x(\d+)", info)
    fps = re.search(r"([\d.]+) fps", info)
    return {
        "seconds": int(h) * 3600 + int(m) * 60 + float(s),
        "size": (int(size.group(1)), int(size.group(2))) if size else None,
        "fps": float(fps.group(1)) if fps else None,
        "audio": "Audio:" in info,
    }


def mean_volume(path):
    out = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path), "-af", "volumedetect", "-vn", "-f", "null", "-"], capture_output=True, text=True).stderr
    volume = re.search(r"mean_volume: (-?[\d.]+|-inf) dB", out)
    assert volume, out
    return float(volume.group(1).replace("-inf", "-999"))


def gray(path, seconds):
    raw = subprocess.run(
        [FFMPEG, "-hide_banner", "-loglevel", "error", "-ss", str(seconds), "-i", str(path), "-frames:v", "1",
         "-vf", "scale=64:36", "-pix_fmt", "gray", "-f", "rawvideo", "-"],
        capture_output=True,
    ).stdout
    assert len(raw) == 64 * 36
    return raw


def difference(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def audio_seconds(project):
    with wave.open(str(out_of(project) / "extras" / "audio.wav"), "rb") as wav:
        return wav.getnframes() / wav.getframerate()


def test_既定では1280x720の30fpsで_映像長が音声長に5秒を足した長さになる(built):
    result = run_mp4(built)

    assert result.returncode == 0, result.stderr
    info = probe(mp4_path(built))
    assert info["size"] == (1280, 720)
    assert info["fps"] == 30
    assert info["seconds"] == pytest.approx(audio_seconds(built) + CREDIT_SECONDS, abs=0.3)


def test_サイズとfpsを指定すると_そのとおりの映像になる(built):
    result = run_mp4(built, "--size", "1920x1080", "--fps", "24")

    assert result.returncode == 0, result.stderr
    info = probe(mp4_path(built))
    assert info["size"] == (1920, 1080)
    assert info["fps"] == 24


def test_音声トラックがあり_無音でない(built):
    run_mp4(built)

    assert probe(mp4_path(built))["audio"]
    assert mean_volume(mp4_path(built)) > -60


def test_行単位の出現が映像に反映される_2行目から赤い要素が出る(built):
    run_mp4(built)

    before = gray(mp4_path(built), 0.05)
    after = gray(mp4_path(built), 0.15)
    assert difference(before, after) > 2


def test_末尾の5秒はクレジット画面で_本編の最後の画面と違う(built):
    run_mp4(built)

    body_end = gray(mp4_path(built), audio_seconds(built) - 0.05)
    credit_a = gray(mp4_path(built), audio_seconds(built) + 1)
    credit_b = gray(mp4_path(built), audio_seconds(built) + 4)
    assert difference(body_end, credit_a) > 20
    assert difference(credit_a, credit_b) < 3


def test_利用条件ファイルがMP4と同じ場所に同梱される(built):
    from fake_art import ART_TERMS_URL

    run_mp4(built)

    terms = (mp4_path(built).parent / "TERMS.txt").read_text(encoding="utf-8")
    assert "VOICEVOX:ずんだもん" in terms
    assert "立ち絵: テスト（ずんだもん）" in terms
    assert ART_TERMS_URL in terms


def test_クレジット画面のHTMLには声と立ち絵のクレジットと利用条件が入る(built):
    import json

    from fake_art import ART_TERMS_TITLE, ART_TERMS_URL
    from kataribe.mp4 import render_credit_page

    timeline = json.loads((out_of(built) / "extras" / "timeline.json").read_text(encoding="utf-8"))
    page = render_credit_page(timeline)
    assert "VOICEVOX:ずんだもん" in page
    assert "立ち絵: テスト（ずんだもん）" in page
    assert ART_TERMS_TITLE in page
    assert ART_TERMS_URL in page


@pytest.mark.parametrize(
    "voices, source_count",
    [
        (("ずんだもん", "春日部つむぎ"), 3),
        (("ずんだもん", "四国めたん", "春日部つむぎ", "雨晴はう", "あんこもん"), 3),
        (("ずんだもん", "四国めたん"), 0),
    ],
    ids=["2話者最長_出典3件", "5話者_出典3件", "2話者_出典0件"],
)
def test_クレジット画面は1280x720に収まり上下左右が切れない(browser, monkeypatch, voices, source_count):
    from kataribe.mp4 import BASE_HEIGHT, BASE_WIDTH, fit_credit_page, render_credit_page
    from kataribe.voices import video_credits, video_terms_links

    monkeypatch.delenv("KATARIBE_CHAR_DEFS", raising=False)
    timeline = {
        "title": "テストの題名",
        "credit": video_credits(voices),
        "terms": [{"title": title, "url": url} for title, url in video_terms_links(voices)],
        "sources": [{"title": f"出典 {i}", "url": f"https://example.com/source/{i}"} for i in range(source_count)],
    }
    page = browser.new_page(viewport={"width": BASE_WIDTH, "height": BASE_HEIGHT})
    try:
        page.set_content(render_credit_page(timeline))
        fit_credit_page(page)
        rects = page.eval_on_selector_all(
            "main > *, main h1, main h2, main p, main li, main small",
            "els => els.map(el => ({tag: el.tagName, text: el.textContent.slice(0, 30), r: el.getBoundingClientRect()}))",
        )
        assert rects
        for item in rects:
            r = item["r"]
            assert r["top"] >= 0, item
            assert r["bottom"] <= BASE_HEIGHT, item
            assert r["left"] >= 0, item
            assert r["right"] <= BASE_WIDTH, item
    finally:
        page.close()


def test_副産物がないときは_buildの_extras_を示して失敗する(tmp_path):
    project = make_project(tmp_path / "p", script=SCRIPT_4, scenes=SCENES)
    assert run_build(project).returncode == 0

    result = run_mp4(project)

    assert result.returncode == 1
    assert "--extras" in result.stderr
    assert "Traceback" not in result.stderr
    assert not (out_of(project) / "mp4").exists()


def test_単一HTMLがないときは_buildを示して失敗する(built):
    (out_of(built) / "video.html").unlink()

    result = run_mp4(built)

    assert result.returncode == 1
    assert "build" in result.stderr
    assert "Traceback" not in result.stderr


def test_ffmpegが取得できないときは_失敗し_出力を作らない(built):
    result = run_mp4(built, extra_env={"KATARIBE_FFMPEG": "/nonexistent/ffmpeg"})

    assert result.returncode == 1
    assert "ffmpeg" in result.stderr
    assert "Traceback" not in result.stderr
    assert not (out_of(built) / "mp4").exists()


def test_指定できないサイズとfpsは_引数のエラーになる(built):
    assert run_mp4(built, "--size", "640x480").returncode == 2
    assert run_mp4(built, "--fps", "25").returncode == 2


MOTION_SCENES = """\
<style>@keyframes fade { from { opacity: 0 } to { opacity: 1 } } #box { animation: fade 10s forwards } .soft { transition: opacity 10s }</style>
<section data-scene="s1"><div id="box" style="background:#e00;height:200px;margin:40px">箱</div>
<p class="soft" data-focus="0">A</p><p data-focus="1">B</p></section>
<section data-scene="s2"><h1>二</h1></section>
"""
STILL_SCENES = MOTION_SCENES.replace("#box { animation: fade 10s forwards } .soft { transition: opacity 10s }", "")


def mp4_with_scenes(tmp_path, name, scenes):
    project = make_project(tmp_path / name, script=SCRIPT_4, scenes=scenes)
    assert run_build(project, extra_env={"FAKE_TTS_TONE": "1"}, args=["--extras"]).returncode == 0
    result = run_mp4(project)
    assert result.returncode == 0, result.stderr
    return mp4_path(project)


def test_撮影のとき_animationとtransitionは完了状態になる_動きのない画面と同じ映像になる(tmp_path):
    moving = mp4_with_scenes(tmp_path, "moving", MOTION_SCENES)
    still = mp4_with_scenes(tmp_path, "still", STILL_SCENES)

    for seconds in (0.05, 0.15, 0.25):
        assert difference(gray(moving, seconds), gray(still, seconds)) < 3, seconds


def test_動きのある画面でも_単一HTMLの側には無効化が入らない(tmp_path):
    project = make_project(tmp_path / "moving", script=SCRIPT_4, scenes=MOTION_SCENES)
    assert run_build(project, extra_env={"FAKE_TTS_TONE": "1"}, args=["--extras"]).returncode == 0
    before = (out_of(project) / "video.html").read_bytes()

    assert run_mp4(project).returncode == 0

    assert (out_of(project) / "video.html").read_bytes() == before
