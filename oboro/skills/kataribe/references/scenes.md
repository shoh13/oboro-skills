# 画面の書き方（scenes.html）

SKILL.md の「プロジェクトの形」から読む。図解の書き方と、配置の検査（layout）。

画面（`scenes.html`）は、字幕を繰り返す文字の置き場ではなく、図解として書く。そのシーンで説明する構造を、カード・フロー（矢印でつないだ段階）・比較（並べた列）・数値の強調・図版で見せ、`data-at` で説明の順に出す。

- `<img src="…">`（`<source>`、SVG の `<image href>` も）の相対パスは、プロジェクトのディレクトリからのパスで、`build` が data URI にして埋め込む（出力先の場所によらず表示される）。`http(s)`・`data:`・`/` や `//` で始まる参照は、そのまま残す。ファイルがなければ、`lint` と `build` が `scenes.html` の行番号とパスを示して失敗する。
- 立ち絵は、ステージの上端から高さの54%より下に、左右の端寄り（中心は端から幅の約12%）に重なる。図の本体は、左右に幅の19%ほどの余白をとった列に置くことから始める（立ち絵の幅は話者の素材で変わる）。見出しなど上の45%に収まるものは、幅いっぱいに置ける。ステージは `overflow: hidden` なので、はみ出した図は切れても lint と verify では見つからない。`layout` で検査し（「配置の検査（layout）」）、問題の行を `shoot --at full` の画像で確かめる。
- 図は、同梱の部品の CSS（クラス名は `kt-` で始まる。「図の部品（kit）」）で、`<style>` を書かずに作れる。

## 行単位の出現（scenes.html の属性）

`<section data-scene="…">` の中の要素に、次の属性を付けると、行に合わせて変化する。行は、そのシーンの中の0始まりの番号（先頭の行が0）で指す。JavaScript は書かない。

- `data-at="n"`: n 行目から表示する（それまでは見えない）。
- `data-out="n"`: n 行目で消える。`data-at` がなければ、0行目から表示して、n 行目で消える。
- `data-focus="n,m"`: 指定した行で強調する（カンマ区切りで複数）。強調する要素に輪郭の目印が付き、同じ親の中の、他の `data-focus` を持つ要素は薄くなる。どの兄弟も強調していない行では、何も変わらない。
- 祖先の要素（`section` の中で `data-at`・`data-out` を持つもの）が消えている間は、子も消える（子の `data-at` の行が来ていても見えない）。親で消せば、子に同じ `data-out` を書く必要はない。
- 消えている要素も、場所は残る（周りの要素は動かない）。どの時刻へシークしても、見た目は、その時刻の行だけで決まる。
- 同じ場所で図を入れ替えるときは、パネルを1つのグリッドのセルに重ね（部品の `kt-stack`）、`data-out` と `data-at` で切り替える。重ねた領域の高さは、いちばん高いパネルに合う。

```html
<div class="kt-stack">
  <div class="kt-panel" data-out="5"><p data-at="2">0〜4行目の図（この段落は2行目から）</p></div>
  <div class="kt-panel" data-at="5">5行目からの図</div>
</div>
```

## 図の部品（kit）

`build` は、図の部品の CSS（`player/kit.css`。クラス名は `kt-` で始まる）を、`video.html` とスライドの図に埋め込む。`scenes.html` に `<style>` を書かずに、クラスだけで図を作れる。部品の規則は `#kataribe-stage` の中だけに効く。`scenes.html` の `<style>` で上書きするときは、同じく `#kataribe-stage .kt-card` のように `#kataribe-stage` を前に付ける（付けないと、部品の規則のほうが強い）。色は CSS 変数（`--kt-accent`・`--kt-good`・`--kt-bad`・`--kt-info`、背景用の `--kt-*-bg`、`--kt-card`）で、ダークモードでは明るい色に切り替わる。

`section` に `kt-scene` を付けると、文字の大きさがステージの幅に比例する（余白と枠を除いたステージの内側の幅の1.5%）。プレーヤーの幅、shoot、mp4、スライドの図で、折り返しの位置がそろう。

| クラス | 用途 |
| --- | --- |
| `kt-scene` | section に付ける。縦に並べる配置と、ステージの幅に比例する文字の大きさ |
| `kt-tag` | 見出しの上の小さい行（章・節の名前） |
| `kt-title` | シーンの見出し（中に `kt-stamp` を置ける） |
| `kt-body` | 本文の列。左右に19%の余白を取り、立ち絵を避ける |
| `kt-stack` | 子を1つのセルに重ねる（`data-out`・`data-at` での入れ替え）。`kt-body` と同時に付けられる |
| `kt-panel` | `kt-stack` の中の1枚（縦に並べる） |
| `kt-row` ／ `kt-col` | 横に並べる（折り返し・中央揃え） ／ 縦に並べる（中央揃え） |
| `kt-card`（`kt-good`・`kt-bad`・`kt-info`） | 説明の札。中の `<b>` は強調色 |
| `kt-node`（`kt-hot`・`kt-new`） | 構成要素の箱。`<small>` で補足を下に書く |
| `kt-key` | 等幅の囲み（キー・値・ID） |
| `kt-chip`（`kt-strong`・`kt-bad`） | 丸い札 |
| `kt-arrow` | 矢印の文字 |
| `kt-big` | 大きい強調の文。`<small>` で補足 |
| `kt-note` | 小さい注記 |
| `kt-stamp`（`kt-ok`・`kt-ng`） | 傾いた印（採用・失敗など） |
| `kt-bars` | 棒グラフ。子の `<i style="height:…%">` が1本、`<i class="kt-hot">` は警告色 |
| `kt-table` | 表 |

```html
<section data-scene="s1" class="kt-scene">
  <div class="kt-tag">第1章 ／ 分割</div>
  <h2 class="kt-title">キーの範囲で分割する <span class="kt-stamp kt-ng" data-at="4">失敗</span></h2>
  <div class="kt-body kt-stack">
    <div class="kt-panel" data-out="3">
      <div class="kt-row"><span class="kt-key">user_id</span><span class="kt-arrow">→</span><span class="kt-node">ノード1<small>A–M</small></span></div>
      <div class="kt-card kt-bad" data-at="1"><b>偏り</b>: 1台に集中</div>
    </div>
    <div class="kt-panel" data-at="3">
      <div class="kt-bars"><i style="height:20%"></i><i class="kt-hot" style="height:100%"></i><i style="height:20%"></i></div>
      <div class="kt-note">3行目からの図</div>
    </div>
  </div>
</section>
```

## 配置の検査（layout）

```bash
uv run --project <プラグインのルート> kataribe layout <project> [--out <出力先>]
```

先に `build` して `<出力先>/video.html` を作っておく。`shoot --at full` と同じ行（次の行で消える要素がある行と、最後の行）を、同じ時刻（行の開始から0.3秒後。`transition` と `animation` は完了状態）で表示し、次の2つを測る。問題は1件1行で標準出力に出す。問題がなければ `layout: OK` を出して終了コード0、1件でもあれば `layout: NG（n 件）` を出して終了コード1。

- はみ出し: 図が、ステージの表示領域（枠線の内側。越えた部分は `overflow: hidden` で切れる）から1pxを超えて出ている。出た辺（左・右・上・下）と、その px を示す。
- 立ち絵との重なり: 図が、立ち絵の canvas の不透明な部分に重なっている。canvas を4px四方の区画に分け、アルファが128以上の画素を含む区画を不透明として、図が覆う区画の数を示す。図の縁から1px内側で数え、ステージの外の区画は数えない。canvas の矩形に入っても、透明な部分だけに掛かる図は問題にしない。

```text
s4 の 4行目: <div.k-shelf> が、ステージの右に 18px はみ出しています
s17 の 9行目: <div.k-card「Cassandra／Riak: ゴシ…」> が、立ち絵（ずんだもん）と重なっています（12 区画）
```

- 測るのは、その行のシーンの `section` の中で、`visibility` が `visible`、祖先を含めた `opacity` が0より大きく、大きさが0でないもの。背景か枠のある要素、`img`・`svg`・`canvas`・`video`、文字（折り返した行ごとの矩形）を測る。祖先の `overflow` で切れて見えない部分は除く。`section` 自身の背景、疑似要素、`outline`、`box-shadow` は測らない。`svg` は全体を1つの矩形で、`transform` した要素は外接する矩形で測る。
- 行番号は、シーンの中の0始まりの番号（`data-at` と同じ）。`<出力先>/frames/full/<シーンID>-line<行番号>.png` と対応する。
- 要素は `<タグ#id.クラス「中の文字の先頭20文字…」>` で示す。文字は、背景か枠のある最も内側の祖先として示す（なければ親）。同じ要素の同じ問題は、シーンごとに1回、最も大きい行（同じなら先の行）で示す。入れ子の要素が同じ問題を持つときは、最も内側だけを示す。
- 幅か高さが2px以下の図（細い線など）は、重なりとして出ない。ブラウザの選択と、起動できないときの失敗は `shoot` と同じ。`<出力先>/video.html` がなければ、ブラウザを開く前に失敗する。
- `build` と `lint` は、次を失敗にする（`scenes.html` の行番号、シーンID、要素、属性を示す）: 行番号が、そのシーンの行数以上（存在しない行）、`data-out` が、同じ要素の `data-at`（なければ0）以下、値が0以上の整数でない（`data-focus` は、整数のカンマ区切り）。検査するのは、台本にあるシーンの `section` の中の要素だけで、`section` 自身の属性や、`section` の外の要素は検査しない。

## 進行変数（CSS 変数）

各シーンの `<section data-scene="…">` に、次の CSS 変数が、0から1の値で設定される（再生位置に応じて更新される）。

- `--p`: そのシーン全体の進行。
- `--lp`: 現在の行の進行（現在のシーンだけ。前のシーンは1、後のシーンは0）。
- `--gp`: 行後の間の進行。行の間に無音を入れないので、いつも0。
