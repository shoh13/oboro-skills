"""立ち絵（仕様 R16）。

定義を読み、利用者が手動で配置した素材（ZIP または展開済み PSD）を検証してリポジトリの外にキャッシュし、
台本で使う表情のレイヤーを単一HTMLに埋め込むデータ（cast）にする。重ねて表示するのはプレーヤー（T22）。
素材と書き出した画像は、作者が再配布を許していないので、git にも共有用の zip にも入れない。

定義の形と、レイヤーの選び方の規則（PSDTool の「!」「*」）は、yes（yuya-takeyama/agent-plugins、MIT）の
characters/*.json に合わせている。
"""

import base64
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import unicodedata
import zipfile
import zlib
from pathlib import Path, PurePosixPath
from typing import Any

from kataribe.config import kataribe_path
from kataribe.definitions import load_definitions, load_versions
from kataribe.project import Project

DEFAULT_FACE = "normal"
MOUTH_STEPS = 3
_ARTIFACT_DIR_RE = re.compile(r".+-[0-9a-f]{8}$")
_ARTIFACT_MARKERS = ("video.html", "slides.pptx", "transcript.md")


class ArtError(Exception):
    pass


def cache_root() -> Path:
    configured = os.environ.get("KATARIBE_CHAR_CACHE")
    return Path(configured) if configured else Path.home() / ".cache" / "kataribe" / "characters"


def default_output_root() -> Path:
    return Path.home() / "Movies" / "kataribe"


def _source_roots_with_origin() -> tuple[Path, Path, str]:
    """(案内・優先探索ディレクトリ, /kataribe ベースディレクトリ, 設定元) を返す。

    優先順: 環境変数 KATARIBE_CHAR_SOURCES、oboro の設定ファイルの kataribe.char_sources（既存互換の任意上書き）、
    kataribe.output_dir、既定の ~/Movies/kataribe。
    kataribe.output_dir または既定を使うときは、成果物フォルダ（<project>-<8文字>）と衝突しない <ルート>/assets を
    案内先としつつ、<ルート> 直下も自動認識する。
    """
    configured = os.environ.get("KATARIBE_CHAR_SOURCES")
    if configured:
        path = Path(configured).expanduser()
        return path, path, "env"
    override = kataribe_path("char_sources")
    if override is not None:
        return override, override, "char_sources"
    output_root = kataribe_path("output_dir")
    if output_root is not None:
        return output_root / "assets", output_root, "output_dir"
    base = default_output_root()
    return base / "assets", base, "default"


def _source_roots() -> tuple[Path, Path]:
    guide, base, _ = _source_roots_with_origin()
    return guide, base


def _source_change_hint(origin: str) -> str:
    if origin == "env":
        return "現在の置き場所は環境変数 KATARIBE_CHAR_SOURCES で指定されています"
    if origin == "char_sources":
        return "現在の置き場所は oboro の設定ファイルの kataribe.char_sources で指定されています（環境変数 KATARIBE_CHAR_SOURCES でも上書きできます）"
    if origin == "output_dir":
        return "現在の置き場所は oboro の設定ファイルの kataribe.output_dir から決まっています（変更は kataribe.output_dir または環境変数 KATARIBE_CHAR_SOURCES）"
    return "置き場所は oboro の設定ファイルの kataribe.output_dir、または環境変数 KATARIBE_CHAR_SOURCES で変えられます"


def sources_root() -> Path:
    """立ち絵素材の既定の置き場所（案内先）。"""
    return _source_roots()[0]


# ---------- 探索・検証 ----------


_ZIP_READ_ERRORS = (zipfile.BadZipFile, OSError, EOFError, RuntimeError, zlib.error)


def _md5_stream(stream) -> str:
    digest = hashlib.md5()
    for chunk in iter(lambda: stream.read(1 << 20), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _md5(path: Path) -> str:
    with path.open("rb") as f:
        return _md5_stream(f)


def _is_artifact_dir(path: Path) -> bool:
    if _ARTIFACT_DIR_RE.fullmatch(path.name):
        return True
    return any((path / marker).is_file() for marker in _ARTIFACT_MARKERS)


def _zip_dirs() -> list[Path]:
    guide, base = _source_roots()
    if guide == base:
        dirs = [guide]
        nested = guide / "assets"
        if nested.is_dir():
            dirs.append(nested)
        return dirs
    return [guide, base]


def _member_name(info: zipfile.ZipInfo) -> str:
    # 配布元の zip は CP932 の名前を UTF-8 の印なしで持ち、zipfile は CP437 として読む
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("cp932")
    except UnicodeError:
        return info.filename


def _is_target_psd_member(info: zipfile.ZipInfo, psd_name: str) -> bool:
    if info.is_dir():
        return False
    parts = PurePosixPath(_member_name(info).replace("\\", "/")).parts
    if not parts or "__MACOSX" in parts:
        return False
    return unicodedata.normalize("NFC", parts[-1]) == unicodedata.normalize("NFC", psd_name)


def _zip_candidates(source: dict) -> list[Path]:
    """探索ディレクトリ内の ZIP 候補を優先順で返す（案内名 source["file"] を各ディレクトリ先頭にし、残りの *.zip を続ける）。"""
    preferred_name = source.get("file")
    candidates: list[Path] = []
    seen: set[Path] = set()

    def add(path: Path) -> None:
        try:
            if not path.is_file():
                return
            resolved = path.resolve()
        except OSError:
            return
        if resolved in seen:
            return
        seen.add(resolved)
        candidates.append(path)

    for directory in _zip_dirs():
        if preferred_name:
            add(directory / preferred_name)
        try:
            entries = sorted(directory.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith(".") or entry.suffix.lower() != ".zip":
                continue
            add(entry)
    return candidates


def _subdirs(directory: Path, *, skip_names: set[str] = frozenset(), skip_artifacts: bool = False) -> list[Path]:
    try:
        entries = sorted(directory.iterdir(), key=lambda p: p.name)
    except OSError:
        return []
    result = []
    for entry in entries:
        if entry.name.startswith(".") or entry.name in skip_names:
            continue
        try:
            if not entry.is_dir():
                continue
        except OSError:
            continue
        if skip_artifacts and _is_artifact_dir(entry):
            continue
        result.append(entry)
    return result


def _how_to_get(source: dict) -> str:
    return f"{source['page']} から「{source['file']}」を入手して、{sources_root()} に置いてください（展開済みの「{source['psd']}」でも可）"


def _inspect_zip_psd(archive: Path, psd_name: str, expected_md5: str) -> tuple[bool, str | None]:
    """ZIP に対象 PSD があるかを軽量確認し、あれば PSD バイト列の MD5 を照合する。"""
    first_mismatch: str | None = None
    try:
        with zipfile.ZipFile(archive) as z:
            targets = [info for info in z.infolist() if _is_target_psd_member(info, psd_name)]
            for info in targets:
                with z.open(info) as src:
                    got = _md5_stream(src)
                if got == expected_md5:
                    return True, None
                if first_mismatch is None:
                    first_mismatch = got
    except _ZIP_READ_ERRORS:
        return False, first_mismatch
    return False, first_mismatch


def _zip_has_matching_psd(archive: Path, psd_name: str, expected_md5: str) -> bool:
    return _inspect_zip_psd(archive, psd_name, expected_md5)[0]


def _scan_zips(source: dict) -> tuple[Path | None, tuple[Path, str] | None]:
    """探索ディレクトリ内の ZIP を走査し、(PSD MD5 一致の ZIP, 最初の PSD MD5 不一致 (ZIP, 実測MD5)) を返す。"""
    psd_name = source.get("psd")
    expected_md5 = source.get("psd_md5")
    if not psd_name or not expected_md5:
        return None, None
    first_mismatch: tuple[Path, str] | None = None
    for path in _zip_candidates(source):
        matched, got = _inspect_zip_psd(path, psd_name, expected_md5)
        if matched:
            return path, None
        if got is not None and first_mismatch is None:
            first_mismatch = (path, got)
    return None, first_mismatch


def _scan_psds(source: dict) -> tuple[Path | None, tuple[Path, str] | None]:
    """展開済み PSD（source["psd"] のファイル名一致）を探索し、(MD5 一致の PSD, 最初の MD5 不一致 (PSD, 実測MD5)) を返す。

    <案内先> 直下・その1階層下、および <ルート> 直下・その1階層下（成果物フォルダと案内先は除外）を見る。
    """
    psd_name = source.get("psd")
    expected_md5 = source.get("psd_md5")
    if not psd_name or not expected_md5:
        return None, None
    guide, base = _source_roots()
    candidates: list[Path] = [guide / psd_name]
    for sub in _subdirs(guide):
        candidates.append(sub / psd_name)
        if guide == base and sub.name == "assets":
            for nested in _subdirs(sub):
                candidates.append(nested / psd_name)
    if base != guide:
        candidates.append(base / psd_name)
        for sub in _subdirs(base, skip_names={guide.name}, skip_artifacts=True):
            candidates.append(sub / psd_name)
    first_mismatch: tuple[Path, str] | None = None
    for path in candidates:
        try:
            if not path.is_file():
                continue
            got = _md5(path)
        except OSError:
            continue
        if got == expected_md5:
            return path, None
        if first_mismatch is None:
            first_mismatch = (path, got)
    return None, first_mismatch


def _obtain_source(definition: dict) -> tuple[Path | None, Path | None]:
    """利用可能な素材を返す。(zip_path, None) または (None, psd_path)。なければ ArtError。

    ZIP が見つかる場合は PSD の MD5 検証付きで優先読み込みする。
    """
    source = definition["source"]
    local_zip, mismatched_zip = _scan_zips(source)
    if local_zip is not None:
        return local_zip, None
    local_psd, mismatched_psd = _scan_psds(source)
    if local_psd is not None:
        return None, local_psd
    mismatched = mismatched_zip or mismatched_psd
    if mismatched is not None:
        path, got = mismatched
        raise ArtError(
            f"立ち絵素材の PSD の MD5 が一致しません（{definition['id']} / {path.name}）: {got}、期待は {source['psd_md5']}"
        )
    _, _, origin = _source_roots_with_origin()
    raise ArtError(f"立ち絵素材が見つかりません。{_how_to_get(source)}（{_source_change_hint(origin)}）")


def _extract_psd(archive: Path, psd_name: str, dest: Path, expected_md5: str | None = None) -> None:
    matched_any = False
    try:
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                if not _is_target_psd_member(info, psd_name):
                    continue
                matched_any = True
                digest = hashlib.md5()
                with z.open(info) as src, dest.open("wb") as out:
                    for chunk in iter(lambda: src.read(1 << 20), b""):
                        digest.update(chunk)
                        out.write(chunk)
                if expected_md5 is None or digest.hexdigest() == expected_md5:
                    return
    except _ZIP_READ_ERRORS as e:
        raise ArtError(f"立ち絵素材の zip を開けません: {e}") from None
    if matched_any:
        raise ArtError(f"立ち絵素材の zip 内の {psd_name} の MD5 が一致しません")
    raise ArtError(f"立ち絵素材の zip に {psd_name} がありません")


# ---------- 書き出し（縮小） ----------


def _blend(mode) -> str:
    name = str(getattr(mode, "name", mode)).lower()
    return "normal" if name in ("normal", "pass_through") else name.replace("_", "-")


def _export_layers(psd_path: Path, scale: float, out: Path) -> list[dict]:
    """PSD の全レイヤーを、縮小した PNG にして out/layers に書く。

    レイヤーごとに位置を丸めると、目や口が顔に対して最大1画素ずれる。縮小後の画素の格子を元画像の
    座標に戻して、その範囲を切り出して縮小することで、すべてのレイヤーの位置を揃える。
    """
    from PIL import Image
    from psd_tools import PSDImage

    psd = PSDImage.open(psd_path)
    (out / "layers").mkdir(parents=True)
    pad = math.ceil(1 / scale) + 2
    layers, seen = [], set()
    for layer in psd.descendants():  # 下から上の順（重ねる順）
        if layer.is_group():
            continue
        names: list[str] = []
        node: Any = layer  # 親のグループへたどる（psd-tools の型では親がグループの型にならない）
        opacity = 1.0
        while node is not None and node is not psd:
            names.append(node.name)
            opacity *= node.opacity / 255
            node = node.parent
        path = "/".join(reversed(names))
        if path in seen:
            raise ArtError(f"立ち絵素材に同じ名前のレイヤーが2つあります: {path}")
        seen.add(path)
        left, top, right, bottom = layer.bbox
        image = layer.topil()
        if image is None or right <= left or bottom <= top:
            continue
        x0, y0 = math.floor(left * scale), math.floor(top * scale)
        x1, y1 = math.ceil(right * scale), math.ceil(bottom * scale)
        padded = Image.new("RGBA", (image.width + 2 * pad, image.height + 2 * pad))
        padded.paste(image.convert("RGBA"), (pad, pad))
        box = (x0 / scale - left + pad, y0 / scale - top + pad, x1 / scale - left + pad, y1 / scale - top + pad)
        small = padded.resize((x1 - x0, y1 - y0), Image.Resampling.LANCZOS, box=box)
        if opacity < 1:
            small.putalpha(small.getchannel("A").point([round(a * opacity) for a in range(256)]))
        file = f"layers/{len(layers):04d}.png"
        small.save(out / file, optimize=True)
        layers.append({"path": path, "file": file, "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "blend": _blend(layer.blend_mode)})
    return layers


def _manifest_key(definition: dict) -> dict:
    source = definition["source"]
    return {"psd_md5": source["psd_md5"], "psd": source["psd"], "scale": definition["scale"]}


def _cached_manifest(definition: dict) -> dict | None:
    """キャッシュの manifest が定義と一致すれば返す。読めない・壊れている・定義と違うなら None。"""
    directory = cache_root() / definition["id"]
    try:
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict):
        return None
    key = _manifest_key(definition)
    if "psd_md5" in manifest:
        return manifest if {k: manifest.get(k) for k in key} == key else None
    # 旧形式 manifest（外側 ZIP の md5 のみ記録）の互換判定
    if (
        isinstance(manifest.get("md5"), str)
        and len(manifest["md5"]) == 32
        and manifest.get("psd") == key["psd"]
        and manifest.get("scale") == key["scale"]
        and isinstance(manifest.get("layers"), list)
    ):
        cached_zip = directory / "source.zip"
        if cached_zip.is_file():
            return manifest if _zip_has_matching_psd(cached_zip, key["psd"], key["psd_md5"]) else None
        return manifest
    return None


def _prepare(definition: dict) -> tuple[Path, dict]:
    """キャッシュに、この定義の素材の書き出しがあることを保証する。途中で失敗したら、キャッシュを変えない。"""
    source = definition["source"]
    key = _manifest_key(definition)
    directory = cache_root() / definition["id"]
    manifest = _cached_manifest(definition)
    if manifest is not None:
        return directory, manifest
    cache_root().mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f".{definition['id']}-", dir=cache_root()))
    try:
        cached_zip = directory / "source.zip"
        archive: Path | None = None
        psd: Path
        if cached_zip.is_file() and _zip_has_matching_psd(cached_zip, source["psd"], source["psd_md5"]):
            archive = cached_zip
            psd = work / "source.psd"
            _extract_psd(archive, source["psd"], psd, expected_md5=source["psd_md5"])
        else:
            archive, local_psd = _obtain_source(definition)
            if archive is not None:
                psd = work / "source.psd"
                _extract_psd(archive, source["psd"], psd, expected_md5=source["psd_md5"])
            else:
                assert local_psd is not None
                psd = local_psd
        staged = work / "staged"
        try:
            layers = _export_layers(psd, definition["scale"], staged)
        except ArtError:
            raise
        except Exception as e:  # psd-tools と Pillow の読み込み・書き出しの失敗
            raise ArtError(f"立ち絵素材のレイヤーを書き出せません（{definition['id']}）: {e}") from None
        if archive is not None:
            shutil.copyfile(archive, staged / "source.zip")  # 書き出しの規則が変わったとき、元ファイルを探し直さずに済む
        manifest = {**key, "layers": layers}
        (staged / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        if directory.exists():
            shutil.rmtree(directory)
        os.replace(staged, directory)
        return directory, manifest
    except OSError as e:
        raise ArtError(f"立ち絵素材のキャッシュに書き込めません: {e}") from None
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------- 素材の状態（assets） ----------

ASSET_CACHED = "キャッシュ済み"
ASSET_ZIP = "zip あり"
ASSET_PSD = "PSD あり"
ASSET_MISSING = "素材なし"


def _inspect_asset(definition: dict) -> tuple[str, tuple[Path, str] | None]:
    """素材の状態と（素材なし時の）MD5 不一致ファイルを返す。"""
    source = definition["source"]
    if _cached_manifest(definition) is not None:
        return ASSET_CACHED, None
    local_zip, mismatched_zip = _scan_zips(source)
    if local_zip is not None:
        return ASSET_ZIP, None
    local_psd, mismatched_psd = _scan_psds(source)
    if local_psd is not None:
        return ASSET_PSD, None
    return ASSET_MISSING, mismatched_zip or mismatched_psd


def asset_state(definition: dict) -> str:
    """素材の状態を、優先順に判定する。読むだけで、ネットワーク接続・zip の展開・キャッシュへの書き込みをしない。"""
    return _inspect_asset(definition)[0]


def has_asset(definition: dict) -> bool:
    """この版の素材（キャッシュ、zip、PSD）が手元にあるか。版を選ぶ load_definitions が使う。"""
    return asset_state(definition) != ASSET_MISSING


def _missing_guide(source: dict, mismatched: tuple[Path, str] | None = None) -> str:
    guide = _how_to_get(source)
    if mismatched is not None:
        path, _ = mismatched
        if path.suffix.lower() == ".zip":
            guide += f"（いま置いてある {path.name} 内の PSD は MD5 が定義と一致しません）"
        else:
            guide += f"（いま置いてある {path.name} は MD5 が定義と一致しません）"
    return guide


def asset_report() -> list[str]:
    """素材の状態を1行ずつ返す。素材なしの行には、取得手順の警告を含める。

    版が複数ある話者は、版ごとに1行を出し、使う版の行に印を付ける。
    """
    chosen = load_definitions()
    lines = []
    for speaker, versions in load_versions().items():
        for definition in versions:
            state, mismatched = _inspect_asset(definition)
            label = speaker if len(versions) == 1 else f"{speaker}（{definition['edition']}）"
            if state == ASSET_MISSING:
                lines.append(f"{label}: {state}（警告: {_missing_guide(definition['source'], mismatched)}）")
            elif len(versions) > 1 and definition["id"] == chosen[speaker]["id"]:
                lines.append(f"{label}: {state}（この版を使います）")
            else:
                lines.append(f"{label}: {state}")
    return lines


def asset_warnings(project: Project) -> list[str]:
    """台本で使う話者のうち、どの版の素材もない話者についての警告（lint が出す）。"""
    versions = load_versions()
    warnings = []
    for voice in project.voices:
        if voice not in versions:
            continue
        guides = []
        for definition in versions[voice]:
            state, mismatched = _inspect_asset(definition)
            if state != ASSET_MISSING:
                break
            guides.append(_missing_guide(definition["source"], mismatched))
        else:
            warnings.append(f"警告: 話者「{voice}」の立ち絵素材がありません（build は失敗します）。{'。または、'.join(guides)}")
    return warnings


# ---------- 表情 ----------


def _hidden_by(chosen: list[str], path: str, choices: tuple[str, ...] = ()) -> bool:
    """chosen を表示すると path が隠れるか（PSDTool の規則）。

    「*」で始まる名前は、同じグループの中で1つだけ選べる選択肢。選ぶと、同じ階層の他の「*」と
    その下が隠れる。「!」で始まる名前は、選択肢に関係なく表示される。
    choices は、「*」のない素材で、中の1つだけを選ぶグループ（定義の choices）。
    """
    parts = path.split("/")
    for c in chosen:
        if c == path:
            return True
        if "/" in c and c.rsplit("/", 1)[0] in choices and path.rsplit("/", 1)[0] == c.rsplit("/", 1)[0]:
            return True
        cparts = c.split("/")
        for i, name in enumerate(cparts):
            if (
                name.startswith("*")
                and len(parts) > i
                and parts[:i] == cparts[:i]
                and parts[i].startswith("*")
                and parts[i] != name
            ):
                return True
    return False


def _resolve_face(definition: dict, name: str) -> dict:
    """表情を、自分のレイヤー＋ normal のレイヤーのうち隠れないもの、として解決する。

    blink は、まばたきで目のレイヤーに替える閉じ目のレイヤー。省略なら normal のもの、null ならまばたきしない。
    """
    faces, choices = definition["faces"], tuple(definition.get("choices", ()))
    face, normal = faces[name], faces[DEFAULT_FACE]
    own = list(face.get("layers", []))
    return {
        "layers": own + [p for p in normal["layers"] if not _hidden_by(own, p, choices)],
        "mouth": list(face.get("mouth", normal["mouth"])),
        "blink": face["blink"] if "blink" in face else normal.get("blink"),
    }


def used_faces(project: Project, definitions: dict[str, dict] | None = None) -> dict[str, list[str]]:
    """話者ごとに、台本で使う表情（既定の表情を含む）を返す。定義にない話者や表情があれば失敗する（E33）。

    素材は取得しない（lint からも呼ぶ）。
    """
    definitions = load_definitions() if definitions is None else definitions
    used: dict[str, list[str]] = {}
    for voice in project.voices:
        definition = definitions.get(voice)
        if definition is None:
            raise ArtError(f"話者「{voice}」の立ち絵の定義がありません")
        faces = definition["faces"]
        names = [DEFAULT_FACE]
        for line in project.lines:
            if line.speaker == voice and line.expression and line.expression not in names:
                if line.expression not in faces:
                    raise ArtError(
                        f"script.json の {line.path}.expression「{line.expression}」は、{voice}の立ち絵にありません。"
                        f"使える表情: {', '.join(faces)}"
                    )
                names.append(line.expression)
        used[voice] = names
    return used


FLIPX = ":flipx"


def _flipped(path: str, paths: set[str]) -> str:
    """左右反転して描くときに、path の代わりに使うレイヤー（PSDTool の「:flipx」）。

    PSDTool は、同じ階層に「名前」と「名前:flipx」があれば、左右反転の表示で「名前:flipx」を使い、そのうえで
    画像全体を反転する（https://oov.github.io/psdtool/manual.html#original-feature-flip）。グループに付いたものは、
    中の同じ名前のレイヤーに替える。サイドテールやほくろのように、反転しても同じ側に出す部品に使われる。
    """
    names: list[str] = []
    for name in path.split("/"):
        candidate = "/".join([*names, name + FLIPX])
        if any(p == candidate or p.startswith(candidate + "/") for p in paths):
            name += FLIPX
        names.append(name)
    return "/".join(names)


def _sides(definitions: list[dict]) -> list[str]:
    """立ち位置。定義の side を使い、2人が同じ側なら、後から出た人を反対側に置く（話者は2人まで）。"""
    sides = [definition["side"] for definition in definitions]
    if len(sides) == 2 and sides[0] == sides[1]:
        sides[1] = "right" if sides[0] == "left" else "left"
    return sides


def build_cast(project: Project) -> list[dict]:
    """台本で使う話者ごとに、使う表情のレイヤーを埋め込んだデータを返す（台本に出た順）。"""
    definitions = load_definitions()
    used = used_faces(project, definitions)
    cast = []
    for (voice, names), side in zip(used.items(), _sides([definitions[voice] for voice in used]), strict=True):
        definition = definitions[voice]
        resolved = {name: _resolve_face(definition, name) for name in names}
        directory, manifest = _prepare(definition)
        by_path = {layer["path"]: layer for layer in manifest["layers"]}
        wanted = set(definition["base"]) | {
            p for f in resolved.values() for p in [*f["layers"], *f["mouth"], f["blink"]] if p is not None
        }
        missing = sorted(wanted - set(by_path))
        if missing:
            raise ArtError(f"立ち絵の定義のレイヤーが素材にありません（{definition['id']}）: {', '.join(missing)}")
        base = list(definition["base"])
        if side == definition["facing"]:  # プレーヤーとスライドは、この立ち絵を左右反転して描く（cast.js の mirrored）
            paths = set(by_path)

            def flip(path: str) -> str:
                return _flipped(path, paths)

            base = [flip(p) for p in base]
            resolved = {
                name: {"layers": [flip(p) for p in f["layers"]], "mouth": [flip(p) for p in f["mouth"]], "blink": f["blink"] and flip(f["blink"])}
                for name, f in resolved.items()
            }
            wanted = {flip(p) for p in wanted}
        layers = {}
        for layer in manifest["layers"]:  # 重ねる順を保つ
            if layer["path"] in wanted:
                png = (directory / layer["file"]).read_bytes()
                layers[layer["path"]] = {
                    "x": layer["x"],
                    "y": layer["y"],
                    "w": layer["w"],
                    "h": layer["h"],
                    "blend": layer["blend"],
                    "src": "data:image/png;base64," + base64.b64encode(png).decode("ascii"),
                }
        cast.append(
            {
                "speaker": voice,
                "color": definition.get("color", "#888888"),
                "side": side,
                "facing": definition["facing"],
                "base": base,
                "faces": resolved,
                "layers": layers,
            }
        )
    return cast
