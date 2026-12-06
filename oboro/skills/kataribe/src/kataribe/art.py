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
import zipfile
from pathlib import Path
from typing import Any

from kataribe.config import kataribe_path
from kataribe.definitions import load_definitions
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


def _md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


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


def _zip_candidates(source: dict) -> list[Path]:
    if "file" not in source:
        return []
    return [directory / source["file"] for directory in _zip_dirs()]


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


def _local_zip(source: dict) -> Path | None:
    """素材の置き場所にある、定義の file の名前で MD5 が一致する zip。"""
    for path in _zip_candidates(source):
        try:
            if path.is_file() and _md5(path) == source["md5"]:
                return path
        except OSError:
            continue
    return None


def _mismatched_zip(source: dict) -> tuple[Path, str] | None:
    """定義の file の名前で存在するが MD5 が一致しない最初の zip。"""
    for path in _zip_candidates(source):
        try:
            if path.is_file():
                got = _md5(path)
                if got != source["md5"]:
                    return path, got
        except OSError:
            continue
    return None


def _local_psd(source: dict) -> Path | None:
    """展開済み PSD（source["psd"] のファイル名一致）を探索する。

    <案内先> 直下・その1階層下、および <ルート> 直下・その1階層下（成果物フォルダと案内先は除外）を見る。
    """
    psd_name = source.get("psd")
    if not psd_name:
        return None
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
    for path in candidates:
        try:
            if path.is_file():
                return path
        except OSError:
            continue
    return None


def _obtain_source(definition: dict) -> tuple[Path | None, Path | None]:
    """利用可能な素材を返す。(zip_path, None) または (None, psd_path)。なければ ArtError。

    ZIP が見つかる場合は MD5 検証付きで優先読み込みする。
    """
    source = definition["source"]
    local_zip = _local_zip(source)
    if local_zip is not None:
        return local_zip, None
    local_psd = _local_psd(source)
    if local_psd is not None:
        return None, local_psd
    mismatched = _mismatched_zip(source)
    if mismatched is not None:
        _, got = mismatched
        raise ArtError(f"立ち絵素材の MD5 が一致しません（{definition['id']}）: {got}、期待は {source['md5']}")
    _, _, origin = _source_roots_with_origin()
    raise ArtError(f"立ち絵素材が見つかりません。{_how_to_get(source)}（{_source_change_hint(origin)}）")


def _member_name(info: zipfile.ZipInfo) -> str:
    # 配布元の zip は CP932 の名前を UTF-8 の印なしで持ち、zipfile は CP437 として読む
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("cp932")
    except UnicodeError:
        return info.filename


def _extract_psd(archive: Path, psd_name: str, dest: Path) -> None:
    try:
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                if Path(_member_name(info)).name == psd_name:
                    with z.open(info) as src, dest.open("wb") as out:
                        shutil.copyfileobj(src, out)
                    return
    except zipfile.BadZipFile as e:
        raise ArtError(f"立ち絵素材の zip を開けません: {e}") from None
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
    return {"md5": source["md5"], "psd": source["psd"], "scale": definition["scale"]}


def _cached_manifest(definition: dict) -> dict | None:
    """キャッシュの manifest が定義と一致すれば返す。読めない・壊れている・定義と違うなら None。"""
    try:
        manifest = json.loads((cache_root() / definition["id"] / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict):
        return None
    key = _manifest_key(definition)
    return manifest if {k: manifest.get(k) for k in key} == key else None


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
        if cached_zip.exists() and _md5(cached_zip) == source["md5"]:
            archive = cached_zip
            psd = work / "source.psd"
            _extract_psd(archive, source["psd"], psd)
        else:
            archive, local_psd = _obtain_source(definition)
            if archive is not None:
                psd = work / "source.psd"
                _extract_psd(archive, source["psd"], psd)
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


def asset_state(definition: dict) -> str:
    """素材の状態を、優先順に判定する。読むだけで、ネットワーク接続・zip の展開・キャッシュへの書き込みをしない。"""
    source = definition["source"]
    if _cached_manifest(definition) is not None:
        return ASSET_CACHED
    if _local_zip(source) is not None:
        return ASSET_ZIP
    if _local_psd(source) is not None:
        return ASSET_PSD
    return ASSET_MISSING


def _missing_guide(source: dict) -> str:
    guide = _how_to_get(source)
    if _mismatched_zip(source) is not None:
        guide += "（いま置いてある zip は MD5 が定義と一致しません）"
    return guide


def asset_report(definitions: dict[str, dict] | None = None) -> list[str]:
    """話者ごとに1行で、素材の状態を返す。素材なしの行には、取得手順の警告を含める。"""
    definitions = load_definitions() if definitions is None else definitions
    lines = []
    for speaker, definition in definitions.items():
        state = asset_state(definition)
        if state == ASSET_MISSING:
            lines.append(f"{speaker}: {state}（警告: {_missing_guide(definition['source'])}）")
        else:
            lines.append(f"{speaker}: {state}")
    return lines


def asset_warnings(project: Project, definitions: dict[str, dict] | None = None) -> list[str]:
    """台本で使う話者のうち、素材なしの話者についての警告（lint が出す）。"""
    definitions = load_definitions() if definitions is None else definitions
    return [
        f"警告: 話者「{voice}」の立ち絵素材がありません（build は失敗します）。{_missing_guide(definitions[voice]['source'])}"
        for voice in project.voices
        if voice in definitions and asset_state(definitions[voice]) == ASSET_MISSING
    ]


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
                "base": definition["base"],
                "faces": resolved,
                "layers": layers,
            }
        )
    return cast
