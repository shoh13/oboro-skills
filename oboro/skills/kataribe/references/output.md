# 副産物と MP4

SKILL.md の「出力の追加」の詳細。

## 副産物（build --extras）

```bash
uv run --project <プラグインのルート> kataribe build <project> --extras [--out <出力先>]
```

MP4 化向けに、`<出力先>/extras/` へ次を出す（付けなければ出さない。毎回指定する）。

- `audio.wav`: 全行をつないだ音声。
- `captions.vtt`: 行ごとの字幕（WebVTT）。
- `timeline.json`: タイムライン（`duration`、`chapters`、`scenes`、`lines`）に、`title`、`credit`（使った声と立ち絵のクレジットの配列）、`terms`（VOICEVOX・使った声・立ち絵の利用規約の配列）、`sources`（出典）を足したもの。
- `TERMS.txt`: 利用条件ファイル。声と立ち絵のクレジットと、VOICEVOX・使った声・立ち絵の規約へのリンク。**音声や動画を配るときは必ず添える。**

## MP4（mp4）

```bash
uv run --project <プラグインのルート> kataribe mp4 <project> [--size 1280x720|1920x1080] [--fps 24|30|60] [--out <出力先>]
```

先に `build --extras` しておく（`<出力先>/extras/` と `<出力先>/video.html` が要る）。既定は 1280x720・30fps。`<出力先>/mp4/video.mp4` と、同梱の `<出力先>/mp4/TERMS.txt` を出す。

- 映像は、`<出力先>/video.html` を headless で開き、フレームごとの時刻へシークして撮影し、ffmpeg で `<出力先>/extras/audio.wav` と結合して作る。行単位の出現・消去・強調・進行変数が、そのまま映像に出る。実時間はかからないが、動画の長さ×fps の枚数を撮るので、長い動画ほど時間がかかる（進捗を標準エラーに出す）。
- 撮影のときだけ、画面の CSS の `transition` と `animation` を、`shoot` と同じ規則で無効にして、完了状態（最終の見た目）にする（実時間で進む動きの途中が、映像に入らないようにするため）。単一HTMLの再生では、そのまま動く。
- 画面の下に、その時刻の字幕を焼き込む。コントロール・章バー・文字起こし・概要欄は映らない。
- 末尾に、5秒のクレジット画面（題名、声と立ち絵のクレジット、利用条件、出典）を付ける。映像の長さは、音声の長さ＋5秒。
- ffmpeg は、`imageio-ffmpeg`（uv が入れる）のものを使う。`KATARIBE_FFMPEG` にパスを指定すると差し替えられる。取得できないときは失敗する。
- 副産物がない、`<出力先>/video.html` がない、副産物と `<出力先>/video.html` の内容が食い違う（`build --extras` をし直す）、ブラウザが起動できない、ffmpeg が失敗した、ときは、失敗として終了する。
