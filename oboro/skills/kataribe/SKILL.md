---
name: kataribe
description: "台本（script.json）から、ずんだもん・四国めたんなど VOICEVOX のキャラクター2人の掛け合いの解説を作る。音声の実測長に同期した解説動画（単一HTML・mp4。立ち絵の表情・口パク・まばたきつき）と、地の文を本文に、キャラクターのコメントをテロップにした音声なしの PowerPoint（pptx）の2種類。"
disable-model-invocation: true
allowed-tools: Bash(uv run --frozen --project * kataribe assets*)
---
# kataribe

台本（`script.json`）から、字幕・シーン・章・立ち絵が音声の実測長に同期して切り替わる単一HTML `video.html` と文字起こし `transcript.md`（mp4 も作れる）か、スライド（`slides.pptx`）を作る。話者はずんだもん・四国めたん・春日部つむぎ・雨晴はう・あんこもんから2人まで。行ごとに話者と表情を決める掛け合いの形式。

## 動画か、スライドか

- 音声つきの動画が欲しいなら、この `SKILL.md` の手順（`build`・`shoot`・`mp4` など）に従う。台本の各行は `speaker` が必須。
- 音声なしの PowerPoint が欲しいなら、[references/slides.md](references/slides.md) を読み、その手順に従う。台本は同じ `script.json` で、`speaker` のない地の文が解説として本文に出る（TTS も Docker も要らない）。
- 「動画」「mp4」「音声」と言われたら動画、「スライド」「PowerPoint」「pptx」と言われたらスライド。どちらか分からないときは、ファイルを書く前にユーザーに聞く。両方が欲しいなら、同じ台本から2回作る。
- 立ち絵素材の確認、話者の口調、実行環境は、動画とスライドで共通。

## 最初に行うこと（立ち絵素材の確認）

`<プラグインのルート>` は、このスキルのディレクトリ（`pyproject.toml` のある所）で、次のパス: `${CLAUDE_SKILL_DIR}`。参照ファイルの中ではこのパスは展開されないので、ここから同じパスを使う。

起動するたび、プロジェクトのファイルを書く前に次が実行され、その出力がこの行に入る（`kataribe assets` の結果。失敗したら、その旨と手動の手順）。

!`uv run --frozen --project ${CLAUDE_SKILL_DIR} kataribe assets 2>&1 || echo "kataribe assets を実行できませんでした。build.md の「仮想環境の置き場所」の手順で同じコマンドを手動で実行し、その結果を使う"`

5人それぞれ（春日部つむぎは版ごと）の素材の状態（`zip あり` `PSD あり` `素材なし`）を1行ずつ出し、最後の行に成果物と立ち絵素材の置き場（`置き場: …`）を出す。2つが分かれているとき（素材だけを `KATARIBE_CHAR_SOURCES` か `kataribe.char_sources` で別の場所にしたとき）は、最後の行が `警告: 成果物と立ち絵素材の置き場が分かれています。…` になる。ルートが決まっていないとき（設定に `kataribe.output_dir` がない）は、最後の行が `置き場: 未設定です。…` になる。ネットワークに接続せず、zip を展開せず、何も書き出さない。素材なしの話者がいても終了コードは0。状態の意味と取得手順は [references/characters.md](references/characters.md)。

- 話者をユーザーに聞くときは、`素材なし` 以外の話者だけを候補にする。
- 立ち絵素材は自動取得しない。build と slides は実行のたびに素材から書き出す（キャッシュはない）ので、素材は置いたままにする。ユーザーが `素材なし` の話者を希望したら、公式配布元から利用者自身が入手して `assets` の最後の行が示す立ち絵素材の置き場（直下配置・展開済み PSD も可。最後の行が `置き場: 未設定です` なら、先に下の「プロジェクトの場所と出力先」の手順でルートを決める）へ置く手順を示し、入手するか別の話者にするかを決めてから台本を書く。入手後に `assets` を再実行する。
- 春日部つむぎは素材の版が2つある（坂本アヒル 3.0 と公式 v2.0）。`assets` は版ごとに1行を出し、使う版に「（この版を使います）」と付ける。どちらかの版が `素材なし` 以外なら、話者の候補にしてよい。
- 生成物（`video.html` / `slides.pptx`）には立ち絵 PNG が埋め込まれる。春日部つむぎ公式立ち絵 v2.0 は動画以外の営利利用不可（`slides.pptx` の営利利用不可）。3.0 は公式の規約と readme の条件（商用利用・改変可、クレジット任意）に従う。

## 話者の口調

台本を書くとき、話者を変えて書き直すときは次を基準にする。話者を変えるときは、一人称・語尾・呼び方まで全行を書き直す。

| 話者 | 一人称 | 語尾 |
| --- | --- | --- |
| ずんだもん | ずんだもん、僕 | 〜のだ、〜なのだ |
| 四国めたん | わたくし | 〜わ、〜わね、〜かしら、〜の |
| 春日部つむぎ | あーし | 〜だよ、〜じゃん |
| 雨晴はう | 僕 | 〜です、〜ます |
| あんこもん | あんこもん | 〜もん、〜だもん |

例文と出典は [references/characters.md](references/characters.md)。

## プロジェクトの形

```text
<project>/script.json    台本
<project>/scenes.html    画面（シーンごとの <section data-scene="シーンID">）
<project>/readings.json  読みの辞書（JSONのオブジェクト）
```

`script.json`:

```json
{
  "title": "動画のタイトル",
  "description": "概要欄に出す説明（任意。改行は保たれる）",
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

- **話者の必須ルール:** 各行の `speaker` は必須で、`ずんだもん`・`四国めたん`・`春日部つむぎ`・`雨晴はう`・`あんこもん` のどれか。1本で使える話者は2人まで（3人目が出た行で lint と build が失敗する）。使える話者は、声（`src/kataribe/voices.py`）と立ち絵の定義の両方がある話者で、その行はその声で合成する。冒頭に `voice` は書かない（書くと、`speaker` のない行がエラーになる）。`speaker` のない地の文は、スライド（[references/slides.md](references/slides.md)）でだけ使える。
- 各行の `expression`（任意）は表情。省略すると `normal`。使える表情と立ち絵の表示は [references/characters.md](references/characters.md)。
- `scenes.html` の `<section data-scene="s1">` が、台本の `scenes[].id` に対応する。
- 画面は字幕の置き場ではなく図解として書く（カード・フロー・比較・数値の強調・図版を、`data-at` で説明の順に出す）。書き方・図の部品・配置の検査（layout）は [references/scenes.md](references/scenes.md)。

## プロジェクトの場所と出力先

- 台本から作るとき、プロジェクト（`script.json`・`scenes.html`・`readings.json`）を置くディレクトリは、ユーザーが指定していなければファイルを書く前に聞く。決めずに作り始めない（プラグインのディレクトリの中に勝手に作らない）。
- ユーザーが出力先を指定しておらず、`assets` の最後の行が `置き場: 未設定です。…` なら、ファイルを書く前に、成果物と立ち絵素材を置くルートをユーザーに聞く。答えは次のどちらかで使う。ユーザーに `/setup-oboro` を実行してもらい、`kataribe.output_dir` に書く（素材の置き場も決まる）。または、各コマンドに `--out <ルート>/<プロジェクトのディレクトリ名>` を付ける（成果物の置き場だけが決まる）。推測で置き場を決めない。
- 作成先をユーザーに聞いて答えを得たら、そのディレクトリに書き込めるかを確かめてから確定する（例: `mkdir -p <作成先> && test -w <作成先>`）。書き込めなければ、理由を示して別の場所をユーザーに聞く。
- `--out` を付けないときの出力先は `<ルート>/<プロジェクトのディレクトリ名>-<8文字>`（絶対パスから作るので、名前の同じ別のプロジェクトは別の出力先）。ルートは設定の `kataribe.output_dir` で、立ち絵素材と同じ。既定のルートはなく、設定も `--out` もなければ、`build`・`slides`・`shoot`・`verify`・`layout`・`mp4` は出力せずに終了コード 1 で止まる（`/setup-oboro` と `--out` の案内を出す）。`--out` を付けるときは、`build`・`shoot`・`verify`・`layout`・`mp4` に同じ値を付ける。実際のパスは、`--out` を付けないときに各コマンドが標準エラーに出す `出力先: …` で知り、作り終えたらユーザーに伝える。
- 以前の既定（`<project>/out`）に成果物があると、コマンドが警告を出す（新しい出力先と、移す `mv` のコマンド）。設定がなくて止まるときも、そのことを添える。ファイルは移さず、警告をユーザーに伝え、移すか、`--out <project>/out` で使い続けるかを決めてもらう。

## 作る

```bash
uv run --project <プラグインのルート> kataribe build <project> [--out <出力先>]
```

- 音声は行ごとに VOICEVOX（既定は Docker）で合成し、キャッシュする。全行がキャッシュにあれば、エンジンを起動しない。出力は一時ディレクトリに全部作ってから出力先へ移す。失敗しても、出力先の前回の成果物は残る。
- 初回は依存パッケージの取得に `pypi.org` と `files.pythonhosted.org` への接続が要る。`uv run` が仮想環境をプラグインに作れないときは、`UV_PROJECT_ENVIRONMENT="$HOME/.cache/kataribe/venv"` と `--frozen` を付ける。
- コマンドごとに要るもの: `assets`・`lint` はなし／`readings`・`build` は Docker（VOICEVOX）／`shoot`・`verify`・`layout`・`mp4` はブラウザ（Google Chrome）。
- サンドボックスで Docker やブラウザが拒否されたら、権限を回避せず、コマンドをユーザーに渡して出力をプロジェクト内のファイルに保存してもらい、そのファイルを読む（[references/build.md](references/build.md)）。
- 詳細（音声のキャッシュ、ffmpeg、16 MiB の上限、前回の成果物の扱い）は [references/build.md](references/build.md)。

**読みの手順（build の前に行う）:**

1. `kataribe readings <project>` を実行する（VOICEVOX が必要）。
2. 出力の全行を、台本の表示文と照らして読む。漢字の読み違い、助詞、数字・英字、固有名詞を探す。
3. 誤りは `readings.json` に表記と読みを足すか、その行に `reading` を書いて直す。表示文（`text`）は変えない。
4. 直したら全行でもう一度実行し、誤りがなくなるまで繰り返す。
5. 利用者には「全行を台本と照らして確かめた」と伝え、「アクセント・抑揚・文脈は保証しない。音声を聴いて確かめてほしい」と添える。

字幕は1秒7.5字以内にする。読みの規則、`readings` の出力の見方、字幕の表示速度の直し方は [references/readings.md](references/readings.md)。

## 検査の入口（lint・verify）

**lint**（音声を合成しない。TTS も Docker も不要。`build` も先に同じ検査をする）:

```bash
uv run --project <プラグインのルート> kataribe lint <project>
```

成功すると `lint: 成功（警告 N 件）` を出す。失敗（終了コード1）は、台本の構造・話者・`expression`・ID・`sources` の誤りと、シーンに対応する `<section>` の欠落。警告は続行。規則の全文は [references/lint.md](references/lint.md)。

**verify**（先に `build`。ヘッドレス Chrome で動画を実時間で最後まで再生し、7項目を検証する）:

```bash
uv run --project <プラグインのルート> kataribe verify <project> [--out <出力先>]
```

再生の完走、シーンの順、字幕の出現、章と行の数、`data-at`・`data-out` の表示、進行変数、立ち絵の表情と口の段階を見る。すべて OK なら終了コード0。詳細は [references/checks.md](references/checks.md)。

**shoot**（シーンごとの画像を `<出力先>/frames/` に出す。`--at start|mid|end|full|changes`）と **layout**（図のはみ出しと立ち絵との重なりを検査する）は [references/checks.md](references/checks.md) と [references/scenes.md](references/scenes.md)。

## 出力の追加（build --extras、mp4）

- `build --extras` は `<出力先>/extras/` に `audio.wav`・`captions.vtt`・`timeline.json`・`TERMS.txt` を出す。音声を配るときは `TERMS.txt` を必ず添える。
- `mp4 <project>` は、`build --extras` の後に `<出力先>/mp4/video.mp4` を作る。詳細は [references/output.md](references/output.md)。

場面ごとの詳細は `references/` に分けた（`characters`・`lint`・`build`・`readings`・`scenes`・`player`・`checks`・`output`・`slides`）。
