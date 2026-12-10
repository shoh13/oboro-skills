# build の詳細

SKILL.md の「作る」の詳細。実行環境と、build の動き。

### 実行環境

- **仮想環境の置き場所:** `uv run` は既定でプラグインのルートに `.venv` を作るので、プラグインのディレクトリに書き込めない環境では失敗する。そのときは、この節以降のすべての `uv run` の前に `UV_PROJECT_ENVIRONMENT="$HOME/.cache/kataribe/venv"` を付け、`--frozen` を足して、スキルのディレクトリに書き込まずに実行する（例: `UV_PROJECT_ENVIRONMENT="$HOME/.cache/kataribe/venv" uv run --frozen --project <プラグインのルート> kataribe assets`）。
- **ネットワーク:** 初回は依存パッケージの取得に `pypi.org` と `files.pythonhosted.org` への接続が要る。
- **コマンドごとに要るもの:**

| コマンド | 要るもの |
| --- | --- |
| `assets`、`lint` | なし |
| `readings`、`build` | Docker（VOICEVOX）。`build` は、全行の音声がキャッシュにあれば不要 |
| `shoot`、`verify`、`layout`、`mp4` | ブラウザ（Google Chrome） |

- **サンドボックスで拒否されたとき:** Docker のソケットへの接続やブラウザの起動が拒否されたら、権限を回避しない。出力をプロジェクト内のファイルに保存するコマンドをユーザーに渡し、ユーザーの実行後に、そのファイルを読む。読みの確認・作成・撮影・検証を1回の依頼で済ませるときは、次をまとめて渡す（仮想環境の置き場所の指定が要る環境では、各行に同じ指定を付ける。`--out` を付けるなら、`readings` 以外のすべての行に同じ `--out` を付ける）。

```bash
K=<プラグインのルート>; P=<project>
uv run --project "$K" kataribe readings "$P" > "$P/readings.log" 2>&1
uv run --project "$K" kataribe build "$P" > "$P/build.log" 2>&1
uv run --project "$K" kataribe shoot "$P" --at full > "$P/shoot.log" 2>&1
uv run --project "$K" kataribe layout "$P" > "$P/layout.log" 2>&1
uv run --project "$K" kataribe verify "$P" > "$P/verify.log" 2>&1
```

- **大きな出力:** `readings.log` は台本の1行につき5〜6行になる。全行を台本と照らす作業は、読み取り専用のサブエージェントに任せて、誤りのある行だけを受け取る。

### build の動き

- 音声は、TTSアダプター（テキストを stdin、`--voice`、`--speed`、`--output` で WAV を出力する外部コマンド）で、文ごとに合成する。
- 既定のアダプターでは、`build` が起動したエンジンの URL を各行のアダプターに渡し、行ごとの Docker の確認を省く。
- 行ごとの音声（WAV）をキャッシュに保存する。合成に渡す文・声・話速・アダプター・アクセントの辞書の語がすべて一致する行は、合成せずにキャッシュの音声を使う。アダプターの識別は、kataribe のコンテナでは VOICEVOX のイメージのタグ、`KATARIBE_VOICEVOX_URL` ではエンジンの `/version`、`KATARIBE_TTS_CMD` ではコマンドの文字列。置き場所は `~/.cache/kataribe/tts`（`KATARIBE_TTS_CACHE` で変える。`off` で無効）。標準エラーに `音声: 213 行のうち、合成 3 行、キャッシュ 210 行` のように出す。全行がキャッシュにあれば、エンジンを起動しない。
- `build --no-cache` は、キャッシュを読まず書かずに全行を合成する。キャッシュに書き込めないときは、警告して、キャッシュなしで続ける。`KATARIBE_TTS_CMD` のアダプターの処理を、コマンドの文字列を変えずに変えたときは、キャッシュのディレクトリを消してから build する。
- 単一HTMLには、つないだ音声を AAC（48 kbps、m4a）にして埋め込む（`data:audio/mp4`）。ffmpeg は `imageio-ffmpeg` のもの（`KATARIBE_FFMPEG` で差し替え可）。変換できないときは build は失敗する。副産物の `audio.wav` と `mp4` は WAV のまま。
- 既定のアダプターは VOICEVOX（Docker）。Docker が動いている必要がある。初回はイメージを取得する。
- `KATARIBE_TTS_CMD` に別のアダプターコマンドを指定すると、差し替えられる（そのときは、読みを確かめる `readings` は使えない）。
- TTS が動いていないとき、build は失敗として終了し、出力先を作らない（初回）。
- 出力（`video.html`、`transcript.md`、`--extras` のときは `extras/`）は、出力先と同じ場所（既定は `<ルート>`）の一時ディレクトリ（`.kataribe-out-*`）に全部作ってから出力先へ移す。途中で失敗したときは、出力先は前回のまま。
- build が失敗しても、出力先の前回の成果物はそのまま残る。前回の `<出力先>/video.html` があるときは、標準エラーに「出力先の前回の video.html は古いままです（今回の台本は反映されていません）」を添える（`lint` の失敗では出さない）。
- `--extras` なしで build し直しても、前回の `<出力先>/extras`、`<出力先>/mp4`、`<出力先>/frames` には触らない。
- `<出力先>/video.html` が16 MiB（16,777,216 バイト）を超えるときは、build は失敗する（ファイルを直接渡せる大きさに収めるため）。標準エラーに、実際のバイト数と上限を示す。出力先の前回の成果物はそのまま残る。
