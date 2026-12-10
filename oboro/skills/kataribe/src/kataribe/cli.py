import argparse
import shlex
import sys
import tempfile
from pathlib import Path

from kataribe import ttscache
from kataribe.adapters import voicevox
from kataribe.art import ArtError, asset_report, asset_warnings, build_cast, used_faces
from kataribe.audio import AudioError, concat_wavs, encode_aac
from kataribe.browser import BrowserError
from kataribe.check import lint_warnings, speed_warnings
from kataribe.config import ConfigError
from kataribe.extras import write_extras
from kataribe.layout import check_layout
from kataribe.mouth import mouth_levels
from kataribe.mp4 import DEFAULT_FPS, DEFAULT_SIZE, FPS_CHOICES, SIZES, make_mp4
from kataribe.output import LABELS, BuildError, out_dir, places, write_output
from kataribe.project import ProjectError, accent_words, load_project
from kataribe.readcheck import ReadingCheckError, check_readings, format_rows, row_speed_warnings, row_split_warnings
from kataribe.reading import spoken_text
from kataribe.render import render_html, render_transcript
from kataribe.shoot import shoot
from kataribe.slides import build_slides, lint_slides
from kataribe.timeline import build_timeline, measure_seconds
from kataribe.tts import TtsError, adapter_identity, synthesize, uses_custom_adapter
from kataribe.verify import MARKS, verify


def _warn(messages: list[str]) -> None:
    for message in messages:
        print(message, file=sys.stderr)


STALE_NOTICE = "出力先の前回の video.html は古いままです（今回の台本は反映されていません）"
MAX_HTML_BYTES = 16 * 1024 * 1024


def _prepare_engine(words: tuple[tuple[str, int], ...]) -> str:
    """最初に合成する行の前に1回だけ、エンジンを用意してユーザー辞書を合わせる（全行がキャッシュにあれば、エンジンを起動しない）。"""
    try:
        return voicevox.prepare_engine(words)
    except voicevox.AdapterError as e:
        raise TtsError(str(e)) from None


def _synthesize(project, work: Path, cache: bool = True) -> tuple[dict, bytes]:
    custom = uses_custom_adapter()  # 独自のアダプターには、ユーザー辞書を渡さない
    words = () if custom else accent_words(project)
    directory = ttscache.cache_dir() if cache else None
    adapter = adapter_identity() if directory is not None else ""
    engine = None
    wavs = []
    synthesized = 0
    for index, line in enumerate(project.lines):
        assert line.speaker is not None  # 地の文は slides だけで、動画の台本にはない
        wav = work / f"{index}.wav"
        text = spoken_text(line, project.readings)
        key = ttscache.cache_key(text=text, voice=line.speaker, speed=1.0, adapter=adapter, words=words)
        if directory is None or not ttscache.fetch(directory, key, wav):
            if not custom and engine is None:
                engine = _prepare_engine(words)
            synthesize(text, line.speaker, wav, engine=engine)
            synthesized += 1
            if directory is not None:
                try:
                    ttscache.store(directory, key, wav)
                except OSError as e:
                    _warn([f"警告: 音声のキャッシュに書き込めません（{e}）。この build では、キャッシュを使いません"])
                    directory = None
        wavs.append(wav)
    total = len(project.lines)
    _warn([f"音声: {total} 行のうち、合成 {synthesized} 行、キャッシュ {total - synthesized} 行"])
    timeline = build_timeline(project, [measure_seconds(wav) for wav in wavs], [mouth_levels(wav) for wav in wavs])
    return timeline, concat_wavs(wavs)


def build(root: Path, extras: bool = False, out: Path | None = None, cache: bool = True) -> None:
    out = out_dir(root, out)  # 出力先が決まらなければ、台本を読む前に止まる
    try:
        project = load_project(root)
        _warn(lint_warnings(project))
        cast = build_cast(project)  # 素材の取得・検証は、時間のかかる音声合成の前に行う
        with tempfile.TemporaryDirectory() as work:
            timeline, audio = _synthesize(project, Path(work), cache)
        _warn(speed_warnings(timeline))
        embedded_audio = encode_aac(audio)  # 単一HTMLは AAC。副産物と mp4 は WAV のまま

        def write(stage: Path) -> None:
            html = render_html(project, timeline, embedded_audio, cast).encode("utf-8")
            if len(html) > MAX_HTML_BYTES:
                raise BuildError(f"単一HTMLが {len(html):,} バイトで、上限 {MAX_HTML_BYTES:,} バイト（16 MiB）を超えています")
            (stage / "video.html").write_bytes(html)
            (stage / "transcript.md").write_text(render_transcript(project), encoding="utf-8")
            if extras:
                write_extras(stage, project, timeline, audio)

        write_output(root, write, out)
    except (ProjectError, ArtError, TtsError, AudioError, BuildError) as e:
        if (out / "video.html").is_file():
            e.add_note(STALE_NOTICE)
        raise


def lint(root: Path, slides: bool = False) -> None:
    if slides:
        warnings = lint_slides(root)
    else:
        project = load_project(root)
        used_faces(project)  # 表情が立ち絵の定義にあるか（素材は取得しない）
        warnings = lint_warnings(project) + asset_warnings(project)
    _warn(warnings)
    print(f"lint: 成功（警告 {len(warnings)} 件）")


def readings(root: Path) -> None:
    """合成に渡す文の読みと音声の長さを、台本の行と並べて表示する（VOICEVOX の音声クエリ。音声は作らない）。"""
    project = load_project(root, require_scenes=False)
    rows = check_readings(project)
    print(format_rows(rows))
    _warn(row_speed_warnings(rows))
    _warn(row_split_warnings(rows))


def run_verify(root: Path, out: Path | None = None) -> int:
    result = verify(root, out=out)
    _warn(result.warnings)
    for check in result.checks:
        mark = MARKS[check.number - 1]
        if check.ok:
            print(f"{mark} {check.name}: OK")
        else:
            print(f"{mark} {check.name}: NG")
            for problem in check.problems:
                print(f"    {problem}")
    return 0 if result.ok else 1


def run_layout(root: Path, out: Path | None = None) -> int:
    problems = check_layout(root, out=out)
    for problem in problems:
        print(problem)
    print("layout: OK" if not problems else f"layout: NG（{len(problems)} 件）")
    return 1 if problems else 0


def assets() -> None:
    print("\n".join([*asset_report(), places().note()]))


LEGACY_MARKERS = ("video.html", "slides.pptx")


def _resolve_out(project: Path) -> Path:
    """--out を付けないときの出力先を決めて示す。以前の既定（<project>/out）に成果物があれば、移し方を添えて警告する（移さない）。

    kataribe.output_dir がなければ BuildError で止まる。以前の既定に成果物があれば、そのことも添える。
    """
    legacy = project / "out"
    has_legacy = any((legacy / name).is_file() for name in LEGACY_MARKERS)
    try:
        out = places().out(project)
    except BuildError as e:
        if has_legacy:
            e.add_note(
                f"以前の既定の出力先 {legacy} に成果物があります（このコマンドは読みも更新もしません）。"
                f"そのまま使うときは --out {legacy} を付けてください。kataribe.output_dir を書いたあとは、警告に出る mv のコマンドで移せます"
            )
        raise
    messages = [f"出力先: {out}（{LABELS['output_dir']}）"]
    if has_legacy:
        move = f"mkdir -p {shlex.quote(str(out.parent))} && mv {shlex.quote(str(legacy))} {shlex.quote(str(out))}"
        messages.append(
            f"警告: 以前の既定の出力先 {legacy} に成果物があります。この版からは {out} を使い、{legacy} は読みも更新もしません。"
            f"移すときは、{out} がない状態で `{move}`（そのまま使い続けるときは --out {legacy}）"
        )
    _warn(messages)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kataribe")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("assets", help="話者ごとの立ち絵素材の状態を表示する（取得も展開もしない）")
    build_parser = commands.add_parser("build", help="台本と画面から単一HTMLを作る")
    build_parser.add_argument("project", type=Path)
    build_parser.add_argument("--extras", action="store_true", help="MP4化向けの副産物（音声・字幕VTT・タイムライン・利用条件）も出す")
    build_parser.add_argument(
        "--no-cache", action="store_true", help="音声のキャッシュを使わずに全行を合成する（キャッシュにも書かない）"
    )
    lint_parser = commands.add_parser("lint", help="台本を検査する（音声は合成しない）")
    lint_parser.add_argument("project", type=Path)
    lint_parser.add_argument("--slides", action="store_true", help="スライドの台本として検査する（地の文を許す）")
    readings_parser = commands.add_parser(
        "readings", help="合成に渡す文の読みと音声の長さを、台本の行と並べて表示する（VOICEVOX の音声クエリ。音声は作らない）"
    )
    readings_parser.add_argument("project", type=Path)
    slides_parser = commands.add_parser("slides", help="地の文と立ち絵のテロップで進む PowerPoint のスライド（slides.pptx）を作る（音声なし）")
    slides_parser.add_argument("project", type=Path)
    shoot_parser = commands.add_parser("shoot", help="シーンごとのスクリーンショットを撮る")
    shoot_parser.add_argument("project", type=Path)
    shoot_parser.add_argument(
        "--at",
        choices=["start", "mid", "end", "full", "changes"],
        default="end",
        help="full: 要素が消える直前の行と最後の行を撮る。changes: 見た目が変わる行をすべて撮る",
    )
    verify_parser = commands.add_parser("verify", help="build 済みの動画を実時間で再生して検証する")
    verify_parser.add_argument("project", type=Path)
    layout_parser = commands.add_parser("layout", help="build 済みの動画の図の、ステージからのはみ出しと立ち絵との重なりを測る")
    layout_parser.add_argument("project", type=Path)
    mp4_parser = commands.add_parser("mp4", help="副産物（build --extras）から MP4 を作る")
    mp4_parser.add_argument("project", type=Path)
    mp4_parser.add_argument("--size", choices=list(SIZES), default=DEFAULT_SIZE)
    mp4_parser.add_argument("--fps", type=int, choices=FPS_CHOICES, default=DEFAULT_FPS)
    for command_parser in (build_parser, slides_parser, shoot_parser, verify_parser, layout_parser, mp4_parser):
        command_parser.add_argument(
            "--out",
            type=Path,
            help="出力先のディレクトリ（既定は oboro の設定ファイルの kataribe.output_dir/<project の名前>-<パスから作る8文字>。どちらもなければ止まる）",
        )
    args = parser.parse_args(argv)
    try:
        if hasattr(args, "out") and args.out is None:
            args.out = _resolve_out(args.project)
        if args.command == "assets":
            assets()
        elif args.command == "lint":
            lint(args.project, slides=args.slides)
        elif args.command == "readings":
            readings(args.project)
        elif args.command == "slides":
            build_slides(args.project, _warn, out=args.out)
        elif args.command == "mp4":
            make_mp4(args.project, args.size, args.fps, out=args.out)
        elif args.command == "verify":
            return run_verify(args.project, out=args.out)
        elif args.command == "layout":
            return run_layout(args.project, out=args.out)
        elif args.command == "shoot":
            shoot(args.project, args.at, out=args.out)
        else:
            build(args.project, extras=args.extras, out=args.out, cache=not args.no_cache)
    except (ProjectError, ArtError, ConfigError, TtsError, AudioError, BuildError, BrowserError, ReadingCheckError) as e:
        print(f"エラー: {e}", file=sys.stderr)
        for note in getattr(e, "__notes__", []):
            print(note, file=sys.stderr)
        return 1
    return 0
