import hashlib
import os
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from kataribe.config import config_path, kataribe_path


class BuildError(Exception):
    pass


def _install(stage: Path, out: Path) -> None:
    created_out = not out.exists()
    out.mkdir(exist_ok=True)
    backups = stage / ".backups"
    backups.mkdir()
    installed: list[tuple[Path, Path | None]] = []
    try:
        for item in sorted(stage.iterdir()):
            if item.name == ".backups":
                continue
            target = out / item.name
            backup = None
            if target.exists():
                backup = backups / item.name
                os.replace(target, backup)
            installed.append((target, backup))
            os.replace(item, target)
    except OSError:
        for target, backup in reversed(installed):
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
            else:
                target.unlink(missing_ok=True)
            if backup is not None and backup.exists():
                os.replace(backup, target)
        if created_out:
            shutil.rmtree(out, ignore_errors=True)
        raise


LABELS = {
    "env": "環境変数 KATARIBE_CHAR_SOURCES",
    "char_sources": "oboro の設定ファイルの kataribe.char_sources",
    "output_dir": "oboro の設定ファイルの kataribe.output_dir",
}
HOW_TO_SET = (
    "/setup-oboro で、oboro の設定ファイルに kataribe.output_dir（成果物と立ち絵素材のルート）を書いてください。"
    "成果物だけなら、各コマンドに --out <ディレクトリ> を付けても作れます"
)


@dataclass(frozen=True)
class Places:
    """成果物と立ち絵素材の置き場。

    root は kataribe.output_dir。既定はなく、なければ None（--out のないコマンドは出力先を決めずに止まる）。
    素材は、上書き（環境変数 KATARIBE_CHAR_SOURCES、kataribe.char_sources）がなければ root の下の assets を案内先にし、
    root の直下も探す。上書きも root もなければ None。
    """

    root: Path | None
    assets: Path | None  # 素材の案内先
    assets_base: Path | None  # 素材を探すときのベース（上書きがなければ root）
    assets_origin: str | None  # env | char_sources | output_dir（どれもなければ None）

    def out(self, project: Path) -> Path:
        """--out を付けないときの出力先。<root>/<プロジェクトのディレクトリ名>-<絶対パスの SHA-256 の先頭8文字>。

        8文字は、名前の同じ別のプロジェクト（/a/demo と /b/demo）が、同じフォルダに解決されて互いの成果物を
        置き換えないようにする。root がなければ、推測で出力せずに BuildError で止まる。
        """
        if self.root is None:
            raise BuildError(f"出力先が決まっていません（oboro の設定ファイル {config_path()} に kataribe.output_dir がなく、--out もありません）。{HOW_TO_SET}")
        project = _on_disk(project)
        return self.root / f"{project.name}-{hashlib.sha256(str(project).encode()).hexdigest()[:8]}"

    @property
    def separated(self) -> bool:
        """素材の置き場が、成果物のルート（直下か assets）の外にあるか。"""
        if self.root is None or self.assets_base is None:
            return False
        base = self.assets_base.resolve()
        return base not in (self.root.resolve(), (self.root / "assets").resolve())

    def note(self) -> str:
        """両方の置き場を1行で示す（kataribe assets の最後の行）。未設定か、分かれていれば、そう示す。"""
        if self.root is None:
            note = f"置き場: 未設定です。{HOW_TO_SET}"
            if self.assets is not None and self.assets_origin is not None:
                note += f"（立ち絵素材は {self.assets}。{LABELS[self.assets_origin]}）"
            return note
        out = f"{self.root}/<プロジェクトのディレクトリ名>-<パスから作る8文字>"
        if self.separated:
            assert self.assets_origin is not None
            return (
                f"警告: 成果物と立ち絵素材の置き場が分かれています。成果物: {out}（{LABELS['output_dir']}）、"
                f"立ち絵素材: {self.assets}（{LABELS[self.assets_origin]}）"
            )
        return f"置き場: 成果物 {out}、立ち絵素材 {self.assets}（{LABELS['output_dir']}）"


def places() -> Places:
    """成果物と立ち絵素材の置き場を決める（全コマンドがこれを使う）。"""
    root = kataribe_path("output_dir")
    env = os.environ.get("KATARIBE_CHAR_SOURCES")
    if env:
        override, origin = Path(env).expanduser(), "env"
    else:
        override, origin = kataribe_path("char_sources"), "char_sources"
    if override is not None:
        return Places(root, override, override, origin)
    if root is not None:
        return Places(root, root / "assets", root, "output_dir")
    return Places(None, None, None, None)


def out_dir(project: Path, out: Path | None = None) -> Path:
    """出力先。--out がなければ places().out(project)。"""
    return places().out(project) if out is None else out


def _on_disk(root: Path) -> Path:
    """ファイルシステムが記録している綴りの絶対パス。

    resolve は書かれた綴りを保つので、大文字小文字や Unicode の正規化（NFC・NFD）を区別しない macOS では、
    同じディレクトリが綴りごとに別の出力先になる。macOS では開いたディレクトリの実際のパスを F_GETPATH で引く。
    ほかの OS（fcntl のない Windows を含む）と、開けないときは resolve の結果を使う。
    """
    resolved = root.resolve()
    try:
        import fcntl  # Windows にはないので、ここで読む
    except ImportError:
        return resolved
    if not hasattr(fcntl, "F_GETPATH"):
        return resolved
    try:
        fd = os.open(resolved, os.O_RDONLY)
    except OSError:
        return resolved
    try:
        return Path(os.fsdecode(fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024)).rstrip(b"\0")))
    except OSError:
        return resolved
    finally:
        os.close(fd)


def build_hint(root: Path, out: Path | None = None, extras: bool = False) -> str:
    """出力を作り直すコマンド（エラーの案内用）。"""
    return f"kataribe build {root}" + (" --extras" if extras else "") + ("" if out is None else f" --out {out}")


def write_output(root: Path, write: Callable[[Path], None], out: Path | None = None) -> None:
    """一時ディレクトリに全部作ってから出力先へ差し替える。途中で失敗したら出力先は前回のまま。"""
    target = out_dir(root, out)
    stage = None
    try:
        # 差し替えを os.replace で行うので、一時ディレクトリは出力先と同じディレクトリに作る
        target.parent.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=".kataribe-out-", dir=target.parent))
        write(stage)
        _install(stage, target)
    except OSError as e:
        raise BuildError(f"出力を書き込めません: {e}") from None
    finally:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)
