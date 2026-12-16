# kataribe

台本（`script.json`）と画面（`scenes.html`）から、VOICEVOX のキャラクター2人（ずんだもんと四国めたんなど）の掛け合いの解説動画を作るプラグインです。字幕・シーン・章・立ち絵が、音声の実際の長さに合わせて切り替わる単一HTML（`video.html`）を出力します。MP4 も作れます。

音声は VOICEVOX（ずんだもん・四国めたん・春日部つむぎ・雨晴はう・あんこもん）で合成します。立ち絵は、話している人の表情と口パク、まばたきがあります。

## できること

- `<出力先>/video.html`: 単一HTMLの動画プレーヤー。再生・再生位置のシークバー（モバイル幅ではボタンがアイコンに替わる）・再生速度の切替（0.5〜2倍）・章バー・文字起こし・概要欄つき。2人の立ち絵が、行ごとに表情を変え、話している人の口が音声に合わせて動き、ときどきまばたきする。音声は AAC で埋め込み、16 MiB まで（立ち絵ありで約30分）。
- `<出力先>/transcript.md`: 文字起こし。
- `<出力先>/slides.pptx`（`slides`）: 音声なしの PowerPoint のスライド。地の文の解説に、2人が表情を変えながら、バラエティ番組のテロップのような大きな文字でコメントしていく。台本の1行が1枚。
- `<出力先>/extras/`（`build --extras`）: MP4化向けの音声、字幕（VTT）、タイムライン、利用条件。
- `<出力先>/frames/`（`shoot`）: シーンごとのスクリーンショット。行ごとに撮る指定（`--at full`・`--at changes`）の画像は `<出力先>/frames/full/`・`<出力先>/frames/changes/`。
- `<出力先>/mp4/video.mp4`（`mp4`）: 画面と字幕を焼き込んだ MP4。
- 台本の検査（`lint`）と、再生の検証（`verify`。字幕・シーン・章・行単位の出現・進行変数・立ち絵の表情と口の7項目）。

## 必要なもの

| 用途 | 必要なもの |
| --- | --- |
| 共通 | [uv](https://docs.astral.sh/uv/)（Python 3.11 以上を使う） |
| 音声の合成（`build`） | Docker。VOICEVOX のエンジンを Docker で起動する（初回はイメージを取得する） |
| 立ち絵の素材（`build`・`slides`） | 全5話者とも、利用者が公式配布元から入手し、成果物と同じルート（`kataribe.output_dir`。setup-oboro が書く）の `assets/`（または直下）に ZIP か展開済み PSD を置く（下の「立ち絵の素材」）。状態は `kataribe assets` で確かめられる |
| スクリーンショット・再生検証・配置の検査・MP4（`shoot`・`verify`・`layout`・`mp4`） | Google Chrome。単一HTMLの音声は AAC なので、AAC を再生できない Playwright の Chromium では止まる |

依存パッケージの初回の取得には `pypi.org` と `files.pythonhosted.org` への接続が要ります。`assets` はネットワークも Docker もブラウザも使いません。

`lint` と `slides` は音声を合成しないので、Docker は要りません。`lint` は Chrome も要りません。`slides` は、立ち絵の素材と、`scenes.html` に図があるときだけ Chrome を使います。MP4 の ffmpeg は `imageio-ffmpeg` が付けてくるため、別途入れる必要はありません。

## セットアップ

```sh
git clone https://github.com/shoh13/oboro-skills.git
cd oboro-skills/oboro/skills/kataribe
uv sync
```

Chrome がない環境では、Chromium も入れます（ただし、Playwright の Chromium は AAC を再生できないことがあり、そのときは `shoot`・`verify`・`mp4` が Chrome を入れるよう示して止まります）。

```sh
uv run playwright install chromium
```

スキルのディレクトリに書き込めない環境では、仮想環境をその外に置きます。

```sh
UV_PROJECT_ENVIRONMENT="$HOME/.cache/kataribe/venv" uv run --frozen --project <プラグインのルート> kataribe assets
```

### スキルを入れる

インストール方法は [リポジトリの README](../../../README.md) を参照してください。動画もスライドも `oboro:kataribe` です。どちらを作るかは SKILL.md の「動画か、スライドか」で決めます。

## プロジェクトの形

動画を作るプロジェクトのディレクトリに、次の3つのファイルを置きます。

```
<project>/script.json    台本
<project>/scenes.html    画面（シーンごとの <section data-scene="シーンID">）
<project>/readings.json  読みの辞書（必須。使わなければ {} と書く）
```

`script.json` の例:

```json
{
  "title": "動画のタイトル",
  "description": "概要欄に出す説明（任意）",
  "sources": [{"title": "出典のタイトル", "url": "https://example.com/"}],
  "chapters": [
    {"id": "c1", "title": "章のタイトル", "scenes": [
      {"id": "s1", "lines": [
        {"speaker": "四国めたん", "text": "1文ずつ書く"},
        {"speaker": "ずんだもん", "expression": "smile", "text": "話者は行ごとに決める"}
      ]}
    ]}
  ]
}
```

各行の `speaker`（必須）は `ずんだもん`、`四国めたん`、`春日部つむぎ`、`雨晴はう`、`あんこもん` のどれかです。1本の動画で使える話者は2人までです。立ち位置は、四国めたん・春日部つむぎ・雨晴はうが左、ずんだもん・あんこもんが右で、2人が同じ側になるときは、台本で後から出た人を反対側に置きます。`expression`（任意）は表情で、省略すると既定の `normal` になります。表情は `normal`、`smile`、`surprised`、`troubled`、`jito`、`panic`、`think`、`angry`、`cry` の9種です。立ち絵は、話している人がその行の表情、話していない人は最後に話した行の表情で表示されます。話している人の口は、音声の大きさに合わせて開閉します。立ち絵は、4秒に1回ほど、まばたきします（閉じ目のない表情ではしません）。

`scenes.html` の `<section data-scene="s1">` が、台本の `scenes[].id` に対応します。

```html
<section data-scene="s1">
  <h1>見出し</h1>
  <p data-at="1">行1のときに出る文</p>
</section>
```

画像ファイルは `<img src="figures/a.png">` のように、プロジェクトからの相対パスで書けます（`build` と `slides` が埋め込みます）。行単位の出現・消去・強調（`data-at`・`data-out`・`data-focus`）と、進行変数（CSS 変数 `--p`・`--lp`）の詳しい書き方は [動画スキルの画面の書き方](references/scenes.md) を見てください。

## 使い方

以下のコマンドは、どのディレクトリからでも実行できます。`<プラグイン>` は `pyproject.toml` があるスキルのディレクトリです。

```sh
uv run --project <プラグイン> kataribe <コマンド> <project>
```

成果物と立ち絵素材は、1つのルートの下に置きます。ルートは oboro の設定ファイル（`~/.config/oboro/config.toml`。setup-oboro が書く）の `kataribe.output_dir` です。既定のルートはありません。設定も `--out` もなければ、`build`・`slides`・`shoot`・`verify`・`layout`・`mp4` は出力せずに終了コード 1 で止まり、`/setup-oboro` で設定を書くか `--out` を付けるよう案内します。`kataribe assets` は止まらず、最後の行で未設定であることを示します。成果物（下の表の `<出力先>`）は `<ルート>/<プロジェクトのディレクトリ名>-<パスから作る8文字>`、立ち絵素材は `<ルート>/assets/` です。8 文字はプロジェクトの絶対パスから作るので、名前の同じ別のプロジェクトは別の出力先になります。各コマンドは、標準エラーに `出力先: …` を出します。

`build`・`slides`・`shoot`・`verify`・`layout`・`mp4` は、`--out <ディレクトリ>` で成果物の出力先だけを変えられます。`build` で `--out` を付けたら、`shoot`・`verify`・`layout`・`mp4` にも同じ `--out` を付けます。立ち絵素材の置き場だけを変えるのは、環境変数 `KATARIBE_CHAR_SOURCES` か設定の `kataribe.char_sources` です。このとき成果物と素材が分かれるので、`kataribe assets` が最後の行で警告します。

| コマンド | 内容 |
| --- | --- |
| `build <project>` | 音声を合成して `<出力先>/video.html` と `<出力先>/transcript.md` を作る。行ごとの音声はキャッシュ（`~/.cache/kataribe/tts`）にあれば合成しない。`--extras` を付けると副産物も作る。`--no-cache` でキャッシュを使わない |
| `lint <project> [--slides]` | 台本と画面を検査する。音声は合成しない。`--slides` はスライドの台本として検査する |
| `assets` | 話者（版が複数ある話者は版）ごとの立ち絵素材の状態（`zip あり`・`PSD あり`・`素材なし`）と、最後の行に成果物と立ち絵素材の置き場（分かれていれば警告、未設定ならその旨）を表示する。ネットワークに接続せず、zip の展開も書き出しもしない |
| `readings <project>` | 合成に渡す文の読みと、置き換えた `readings.json` の項目と、音声クエリから計算した音声の長さを、行ごとに台本の表示文と並べて表示し、字幕の表示速度の超過（7.5 字/秒）を警告する。VOICEVOX の音声クエリを使い、音声は作らない（Docker が要る）。`scenes.html` はなくてよい。読みが正しいことは保証しない（手順は [読みと字幕の速度](references/readings.md) の「読みを確かめる」） |
| `slides <project>` | 地の文とコメントで進む PowerPoint のスライド `<出力先>/slides.pptx` を作る。音声は合成しない |
| `shoot <project> [--at start\|mid\|end\|full\|changes]` | 各シーンのスクリーンショットを `<出力先>/frames/` に撮る（先に `build`）。`full` は要素が消える直前の行と最後の行を、`changes` は見た目が変わる行をすべて撮る |
| `verify <project>` | `<出力先>/video.html` を実時間で再生し、7項目（字幕・シーン・章・行単位の出現・進行変数・立ち絵の表情と口など）を検証する（先に `build`） |
| `layout <project>` | 各シーンの表示が最も多い行で、図のステージからのはみ出しと、立ち絵との重なりを測る。問題があれば終了コード1（先に `build`） |
| `mp4 <project> [--size 1280x720\|1920x1080] [--fps 24\|30\|60]` | `<出力先>/mp4/video.mp4` を作る（先に `build --extras`） |

典型的な流れ:

```sh
uv run --project <プラグイン> kataribe lint <project>
uv run --project <プラグイン> kataribe build <project>
open <出力先>/video.html  # 出力先は build が標準エラーに出す「出力先: …」のパス（--out を付けたときはその値）
```

MP4 まで作るときは、`build --extras` で副産物を作ってから `mp4` を実行します。

```sh
uv run --project <プラグイン> kataribe build <project> --extras
uv run --project <プラグイン> kataribe mp4 <project>
```

`build` が失敗したときは、出力先の前回の成果物をそのまま残します。出力先は、全部作り終えてから置き換えます。`<出力先>/video.html` が16 MiBを超えるときも、`build` は失敗します。

## スライド

`speaker` を書かない行が地の文（解説）になり、`speaker` のある行がキャラクターのコメントになります。台本の1行が1枚のスライドで、同じシーンのスライドは地の文が積み上がっていきます。シーンの `title` が見出しです。`**…**` で強調できます。`readings.json` は要りません。`scenes.html` は任意で、シーンの `section` があれば、動画と同じ図をその行の状態で撮ってスライドに置きます（図があるときは Chrome を使います）。

```json
{"id": "s1", "title": "スライドの見出し", "lines": [
  {"text": "地の文。解説はここに書く。"},
  {"speaker": "ずんだもん", "expression": "surprised", "text": "コメントはテロップで大きく出るのだ"}
]}
```

```sh
uv run --project <プラグイン> kataribe lint <project> --slides
uv run --project <プラグイン> kataribe slides <project>
open <出力先>/slides.pptx  # 出力先は slides が標準エラーに出す「出力先: …」のパス（--out を付けたときはその値）
```

詳しい規則は [スライドの手順](references/slides.md) を見てください。

## 設定（環境変数）

| 変数 | 内容 |
| --- | --- |
| `KATARIBE_TTS_CMD` | TTS アダプターのコマンドを差し替える。テキストを stdin で受け取り、`--voice`、`--speed`、`--output`（WAV）を受け付ける。この場合、`readings` は読みを取れないので失敗する。アクセントの辞書は使わない |
| `KATARIBE_TTS_CACHE` | 行ごとの音声のキャッシュの置き場所（既定は `~/.cache/kataribe/tts`）。`off` で無効 |
| `KATARIBE_VOICEVOX_URL` | Docker を使わず、起動済みの VOICEVOX エンジンの URL（例: `http://127.0.0.1:50021`）を使う |
| `KATARIBE_FFMPEG` | ffmpeg の実行ファイルを差し替える |
| `KATARIBE_CHAR_SOURCES` | 立ち絵素材の置き場所だけを差し替える（成果物と分かれるので、`kataribe assets` が警告する）。優先順は `KATARIBE_CHAR_SOURCES` > oboro の設定ファイル（`~/.config/oboro/config.toml`）の `kataribe.char_sources`（互換用の任意上書き） > ルート（`kataribe.output_dir`）の `assets/` と直下。どれもなければ未設定 |
| `KATARIBE_SLIDES_FONT` | スライドのフォントを差し替える（既定は Google スライドで使える `Noto Sans JP`） |
| `KATARIBE_CHAR_DEFS` | 立ち絵の定義のディレクトリを差し替える（開発・テスト用） |

## 利用条件

音声を配るときは、`<出力先>/extras/TERMS.txt`（`build --extras` で作られる）を必ず添えてください。`video.html`・`TERMS.txt`・`mp4` には使った声と立ち絵のクレジットおよび利用規約リンクを、`slides.pptx` には立ち絵のクレジットおよび利用規約リンクを出力します。キャラクターの規約は、使った話者のぶんだけ載せます。

- VOICEVOX ソフトウェア利用規約（`https://voicevox.hiroshiba.jp/term/`）
- 東北ずん子・ずんだもんプロジェクト 音源利用規約・キャラクターガイドライン（ずんだもん・四国めたん・あんこもん）
- VOICEVOX「春日部つむぎ」利用規約・春日部つむぎ公式立ち絵素材の利用のルール（春日部つむぎ: `https://tsumugi-official.studio.site/rule`）
- 雨晴はう 利用規約（雨晴はう: `https://amehau.com/rules/amehare-hau-rule`）

### 立ち絵の素材

立ち絵素材は自動取得しません。利用者が公式配布案内ページから自分でダウンロードし、配置してください。

| 話者 | 素材 | 公式配布案内・ファイル名 | 規約 |
| --- | --- | --- | --- |
| ずんだもん | 坂本アヒル氏の立ち絵素材 V3.2 | [ニコニコ静画（配布案内）](https://seiga.nicovideo.jp/seiga/im11206626)（`ずんだもん立ち絵素材V3.2.zip` / `ずんだもん立ち絵素材V3.2_基本版.psd`） | [キャラクターガイドライン](https://zunko.jp/guideline.html) |
| 四国めたん | 坂本アヒル氏の立ち絵素材 2.1 | [ニコニコ静画（配布案内）](https://seiga.nicovideo.jp/seiga/im10791276)（`四国めたん立ち絵素材.zip` / `四国めたん立ち絵素材2.1.psd`） | [キャラクターガイドライン](https://zunko.jp/guideline.html) |
| 春日部つむぎ | 坂本アヒル氏の春日部つむぎ立ち絵素材 3.0（非公式） | [ニコニコ静画（配布案内）](https://seiga.nicovideo.jp/seiga/im10849150)（`春日部つむぎ立ち絵素材.zip` / `春日部つむぎ立ち絵素材3.0.psd`） | [利用規約](https://tsumugi-official.studio.site/rule)・[素材の利用条件](https://tachie.net/w/z7PAuEP0Pi) |
| 春日部つむぎ（もう1つの版） | 春日部つむぎ公式立ち絵素材 v2.0（春日部つくし氏） | [公式サイト](https://tsumugi-official.studio.site/)（`春日部つむぎ立ち絵_公式_v2.0.zip` / `春日部つむぎ立ち絵_公式_v2.0.psd`） | [利用規約](https://tsumugi-official.studio.site/rule) |
| 雨晴はう | 雨晴はう公式立ち絵 v2.0 | [公式サイト](https://amehau.com/)（`雨晴はう_公式立ち絵_v2.0.zip` / `雨晴はう_公式立ち絵_v2.0.psd`） | [利用規約](https://amehau.com/rules/amehare-hau-rule) |
| あんこもん | 坂本アヒル氏のあんこもん立ち絵素材 | [ニコニコ静画（配布案内）](https://seiga.nicovideo.jp/seiga/im11729549)（`あんこもん立ち絵素材.zip` / `あんこもん立ち絵素材.psd`） | [キャラクターガイドライン](https://zunko.jp/guideline.html) |

春日部つむぎは、どちらか一方の版を置けば使えます。両方を置いたときは 3.0 を使います（ほかの話者と同じ坂本アヒル氏の絵柄）。`kataribe assets` は版ごとに1行を出し、使う版に「（この版を使います）」と付けます。3.0 の readme では、公式の規約に準じた商用利用と改変・加工ができ、クレジット表記は任意です。

入手した素材は、成果物と同じルート（`kataribe.output_dir`）の `assets/` に ZIP のまま置きます（成果物フォルダ `<プロジェクト名>-<8文字>` と衝突しません）。`<ルート>` 直下に置いた ZIP や、Safari 等で展開済みの PSD（`<ルート>/assets/`・その1階層下・`<ルート>` 直下および成果物フォルダ以外の1階層下）も自動認識します。ZIP のファイル名が配布元で変わっていても、置き場所の ZIP の中から対象の PSD を探し、中身 PSD の MD5（`psd_md5`）で同じ版かを確かめて読み込みます（ZIP が見つかる場合は展開済み PSD より優先します）。ZIP のまま配置するのが確実です（Shift-JIS/CP932 名を含む ZIP は CLI 展開で文字化けしうるため、展開する場合は Finder / アーカイブユーティリティを使用してください）。置き場所は `KATARIBE_CHAR_SOURCES` または `kataribe.char_sources`（互換用の任意上書き）でも差し替えられます。`build` と `slides` は実行のたびに素材から台本で使うレイヤーを書き出すので（キャッシュは持ちません）、素材は置いたままにしてください。消すと `build` と `slides` は失敗します。

話者ごとの状態（`zip あり`・`PSD あり`・`素材なし`）は、次で確かめられます。ネットワークに接続せず、zip の展開も書き出しもしません。

```sh
uv run kataribe assets
```

`build` と `slides` は素材から書き出した PNG 画像を一時ディレクトリに置いて生成物（`video.html` / `slides.pptx`）へ埋め込み、終わったら消します。素材の再配布は許されていないので、素材と書き出した画像は git にもスキルの配布物にも共有用の zip にも入れず、生成物を外部へ共有・公開する際は各素材の規約に反しないか確認してください。特に春日部つむぎ公式立ち絵 v2.0 は動画以外の営利目的利用が禁止されているため、同立ち絵を含む `slides.pptx` の営利利用はできません（3.0 を使うときは、公式の規約と 3.0 の readme の条件に従います）。立ち絵を含む成果物の利用は各素材・キャラクターの利用規約に従ってください（[東北ずん子・ずんだもんプロジェクト キャラクターガイドライン](https://zunko.jp/guideline.html)、[春日部つむぎ利用規約](https://tsumugi-official.studio.site/rule)、[雨晴はう利用規約](https://amehau.com/rules/amehare-hau-rule)）。

## 開発

動画とスライドは、同じ実行コード（`src/kataribe`、`pyproject.toml`、`uv.lock`）を使います。テストは `tests/` にあり、このディレクトリで実行します。実行コードを直したら、このディレクトリで走らせます。

```sh
cd oboro/skills/kataribe
uv run pytest                      # 全部
uv run pytest -m "not integration" # Docker の VOICEVOX を使うテストを飛ばす
```

`tests/test_art.py` は、立ち絵の素材（`.psd`・`.zip`）や余分な定義が git で追跡されていないことを確かめます。GitHub Actions の `.github/workflows/kataribe.yml` は、このディレクトリを変える PR と main への push のたびに `uv run pytest -m "not integration"` を実行します。

`integration` マーカーのテストは、実際の VOICEVOX（Docker）を使います。Docker が使えないときは自動で飛ばされます。立ち絵は、テストではネットワークから取得せず、テスト用の小さな素材（`tests/fake_art.py`）を使います。

- `src/kataribe/`: 本体。`cli.py` がコマンドの入口です。
- `src/kataribe/adapters/voicevox.py`: 既定の TTS アダプター（VOICEVOX）。音声クエリから読みを取る関数もある（`readings` が使う）。
- `src/kataribe/readcheck.py`: `readings`。合成に渡す文と、置き換えた辞書の項目と、エンジンの読みと、アクセントと、計算した音声の長さを、行ごとに並べ、片仮名語の区切りを警告する。
- `src/kataribe/ttscache.py`: 行ごとの音声のキャッシュ。
- `src/kataribe/layout.py`: `layout`。図のはみ出しと立ち絵との重なりの測定（測定はブラウザ、判定は Python の純粋な関数）。
- `src/kataribe/art.py`: 立ち絵の素材の検証と、レイヤーの書き出し（実行のたびに一時ディレクトリへ）。
- `src/kataribe/characters/`: 立ち絵の定義（話者ごとの表情とレイヤーの選び方）。
- `src/kataribe/mouth.py`: 音声の音量から口パクの段階を計算する。
- `src/kataribe/player/`: 単一HTMLのプレーヤー（HTML・CSS・JS）。`cast.js` は立ち絵の表情・口・まばたきを決める純粋な関数。`keys.js` はキー操作の表と判定の純粋な関数。`kit.css` は図の部品（`kt-`）で、プレーヤーとスライドの図に埋め込む。
- `src/kataribe/slides.py`: スライド（`slides`）の PowerPoint の組み立て（python-pptx）。`diagrams.py` は図を撮る、`images.py` は `scenes.html` の画像を埋め込む。
- `SKILL.md` と `references/`: このプラグインを使う Claude Code スキル（動画・スライド）の仕様。振る舞いの正本です。
- `tests/`: 実行コードを検証するテスト。`tests/compare_speed.py <project>` は、音声クエリから計算した長さと build の実測長を比べ、字幕の表示速度の警告の判定が一致するかを示す（Docker が要る）。

## 同梱している第三者の素材

- プレーヤーの操作ボタンのアイコン: [Lucide](https://lucide.dev)（ISC License）。Copyright (c) for portions of Lucide are held by Cole Bemis 2013-2022 as part of Feather (MIT). All other copyright (c) for Lucide are held by Lucide Contributors 2022. SVG と LICENSE は `src/kataribe/player/icons/` にあり、ビルド時に `video.html` へ埋め込む（同じ表記は HTML コメントにも残る）。アイコンを足すときは、そのフォルダに SVG を置き、`page.html` に `{{ICON:名前}}` と書く。
