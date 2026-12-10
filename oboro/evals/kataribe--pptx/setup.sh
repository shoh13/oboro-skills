set -e
# 立ち絵素材は再配布できないので、リポジトリには入れない。build と slides は実行のたびに素材から書き出す
# （キャッシュはない）ので、この端末に置いてある素材の ZIP と PSD を、作業ディレクトリのルートの assets に写す。
# 素材がなければ、WITH の実行は素材なしで止まり、このケースは何も測れない。
real_home=$(python3 -c 'import os, pwd; print(pwd.getpwuid(os.getuid()).pw_dir)')
python3 - "$real_home" "$PWD/kataribe/assets" <<'PY'
import os, shutil, sys, tomllib
from pathlib import Path

home, dest = Path(sys.argv[1]), Path(sys.argv[2])


def at_home(value: str) -> Path:
    return home / value[2:] if value.startswith("~/") else Path(value)


try:
    section = tomllib.loads((home / ".config" / "oboro" / "config.toml").read_text(encoding="utf-8")).get("kataribe", {})
except (OSError, tomllib.TOMLDecodeError):
    section = {}
candidates = []
if os.environ.get("KATARIBE_CHAR_SOURCES"):
    candidates.append(at_home(os.environ["KATARIBE_CHAR_SOURCES"]))
if isinstance(section.get("char_sources"), str):
    candidates.append(at_home(section["char_sources"]))
if isinstance(section.get("output_dir"), str):
    candidates += [at_home(section["output_dir"]) / "assets", at_home(section["output_dir"])]
candidates += [home / "Movies" / "kataribe" / "assets", home / "Movies" / "kataribe"]  # 0.15.0 より前の既定
for directory in candidates:
    found = [p for p in sorted(directory.glob("*")) if p.suffix.lower() in (".zip", ".psd") and p.is_file()]
    if found:
        dest.mkdir(parents=True, exist_ok=True)
        for path in found:
            shutil.copy2(path, dest / path.name)
        break
PY
# kataribe.output_dir がないと、--out を付けないコマンドは止まる。--out を付けなかったときも採点できるように、
# ルートを作業ディレクトリの下にする（成果物は kataribe/sky-<8文字>/ に出る）。
# 隔離された HOME のときだけ書く（この端末の設定ファイルは上書きしない）。
if [ "$HOME" != "$real_home" ]; then
  mkdir -p "$HOME/.config/oboro"
  printf '[kataribe]\noutput_dir = "%s/kataribe"\n' "$PWD" > "$HOME/.config/oboro/config.toml"
fi
mkdir -p sky
cat > sky/script.json <<'EOF'
{
  "title": "空はなぜ青いのか",
  "chapters": [
    {"id": "c1", "title": "光の散乱", "scenes": [
      {"id": "s1", "title": "太陽の光", "lines": [
        {"text": "太陽の光には、いろいろな色の光が混ざっている。"},
        {"speaker": "ずんだもん", "text": "白い光に色が入っているのだ？"},
        {"speaker": "四国めたん", "text": "そうよ。虹の色が全部入っているの。"}
      ]},
      {"id": "s2", "title": "青い光が散らばる", "lines": [
        {"text": "空気の分子は、波長の短い青い光を強く散乱させる。これをレイリー散乱という。"},
        {"speaker": "ずんだもん", "text": "だから空が青く見えるのだ！"},
        {"speaker": "四国めたん", "text": "夕焼けが赤いのも、同じ理由で説明できるわ。"}
      ]}
    ]}
  ]
}
EOF
