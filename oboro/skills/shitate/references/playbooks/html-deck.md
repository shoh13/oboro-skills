# Playbook: `html-deck`（Deck IR v2.0 の発表用 HTML スライド）

外部依存ゼロの単一 HTML スライドを、Deck IR v2.0（構造化 JSON）から決定的コンパイラで仕立てる。AI は HTML や CSS を直接書かず、Deck IR を書いて `compile_deck.py` へ渡す。デスクトップ発表・A4 横 PDF・スマホ閲覧の 3 つの表示は、同じ Deck IR からコンパイラが作る。

- **既定テーマ**：`editorial-quiet`（技術発表・データ分析中心なら `swiss-technical`）
- **`data-doc-type`**：`html-deck`、`#doc-manifest` の `schemaVersion` は `"2.0"`
- **論理座標**：`1280 × 720`（16:9）。すべての座標・寸法はこの空間の px で書く
- **印刷用紙**：A4 横。16:9 のステージを幅 `281mm` へ等比で収め、上下に約 `26mm` の均等余白を取る

## 読者と目的

読者は「画面共有・プロジェクター・配布 PDF で説明を受ける聞き手」である。長文ドキュメントをスライドへ押し込まず、**1 スライド 1 メッセージ**に絞る。タイトルは 1〜2 行（28 文字以内目安）、箇条書きは 4 項目・各 35 文字以内を上限にし、超えるときはスライドを分割する。箇条書きだけのスライドを 3 枚以上続けない。

## 手順

1. Stage 1 の内容ドラフトから、スライドごとにレイアウトを 1 つ選ぶ（下の「標準レイアウト」）。
2. Deck IR v2.0 の JSON を書く。`scripts/fixtures/deck-ir-sample.json` が完全な見本で、7 枚（表紙・KPI・図解＋要点・チャート・比較表・2 カラム・非表示の付録）を含む。マスターと 9 レイアウトは見本からそのまま写す。
3. コンパイルする。
   ```sh
   python3 "${CLAUDE_SKILL_DIR}/scripts/compile_deck.py" <deck-ir.json> -o <out.html>
   ```
   スキーマ違反（色の raw hex、外部 URL、重複 ID、存在しないノードを指す Fragments など）があると、終了コード `1` と違反の一覧が出力され、HTML は書かれない。`warning:` には枠溢れの予測が出る。
4. Stage 3 の批評と Stage 4 の `qa_check.py` を実行する。修正は Deck IR を直して再コンパイルする。

## Deck IR v2.0 の要点

ルートは `irVersion: "2.0"`・`deckId`・`meta`・`assets`・`masters`・`layouts`・`slides` で構成される。継承は Slide Master → Slide Layout → Slide の 3 層で、スライドの各要素は `nodes` の Scene Graph で表す。

- **色は `token:--*` だけ**：`fill`・`stroke`・`ink`・`background`・`emphasisToken`・チャートの `palette` は `"token:--accent"` のように Layer 2 トークンを指す。色相を変えたいときは `meta.tokenOverrides`（例 `{"--accent": "#C41E16"}`）で `:root` のトークン値を変える。生の hex を書けるのは `meta.tokenOverrides` だけである。
- **安定 ID**：スライドは `slideId`（`sl_...`）と `sectionId`（`sec-01`）、ノードは `id`（`nd_...`）、コネクタは `cn_...`、箇条書きの項目は `itemId`（`li_...`）を持つ。ID はデッキ全体で一意にし、作成後は変えない。
- **ノード種別**：
  - `text`：`role`（`kicker`・`title`・`coverTitle`・`lead`・`body`・`statement`・`caption` など）と `blocks`（`p`・`h`・`bulletList`・`numberList`。`runs` に `bold`・`italic`・`code`）。
  - `shape`：`geometry`（`rect`・`roundRect`・`ellipse`・`diamond`・`pill`）、`style`、ラベル用の `blocks`。
  - `diagram-frame`：`viewBox` を座標系に持つ図解枠。中に `shape`・`text` と `connectors` を置き、スマホで読み上げる文を `ledgerFallback` に書く。
  - `chart`：宣言的な `spec`（`chartType`・`data.columns`/`data.rows`・`encoding.category`/`values`・`annotations` の `threshold`・`options`）。座標は書かない。`chartType` は `bar`・`bar-horizontal`・`stacked-bar`・`line`・`area`・`scatter`・`waterfall`。日本語ラベルが 5 文字以上か 5 項目以上なら `bar-horizontal` を選ぶ。
  - `table`：`columns`（`widthRatio`・`numeric`）、`rows`、スマホ表示 `mobile`（`stack-cards` または `scroll`）。
  - `kpi-card`：`label`・`value`・`delta`・`description`・`emphasisToken`。
  - `group`：`layoutMode`（`free`・`stack-v`・`stack-h`・`grid`）と `gap`・`padding`。子の `constraints`（`sizingX`/`sizingY` が `fixed`・`hug`・`fill`）で寸法を決める。
  - `image`：`assets` の `mediaId` を指す。画像本体は `data:` URI で `assets` に 1 回だけ置く。
- **Bound Connectors**：`from`/`to` は同じ図解枠の中（またはスライド直下）のノード ID と辺（`top`・`right`・`bottom`・`left`・`auto`）を指す。経路はコンパイラが障害物を避ける直交配線で求めるため、座標は書かない。ラベルは図形と重ならない位置へ自動で置かれる。
- **autoFit**：既定の `warn` は文字サイズを変えず、溢れを QA で FAIL にする。`shrink-text` は 92%・85%（下限 13px）の順に縮め、`grow-box` は縦並びの中で枠を伸ばす。
- **Fragments**：`fragments` に `step`（1 から）ごとの `targets`（`nodeId`、箇条書きの項目は `subTarget: "item:<itemId>"`、`effect` は `appear` か `emphasize`）を書く。
- **発表者ノート**：`speakerNotes.markdown` と `estimatedSeconds`。
- **非表示**：`hidden: true` のスライドは発表・印刷・PDF から除かれ、Deck IR と `.pptx`（非表示スライド）には残る。

## 標準レイアウト

| `layoutId` | 用途 | プレースホルダー（`reflowOrder` 順） |
| --- | --- | --- |
| `ly_cover` | 表紙 | `kicker` → `title`（`coverTitle`）→ `lead` → `meta` |
| `ly_divider` | 章扉 | `kicker` → `title` → `lead` |
| `ly_statement` | 1 文主張＋根拠 | `kicker` → `title` → `statement` → `evidence`（横並び） |
| `ly_two_column` | 2 カラム比較 | `kicker` → `title` → `primary` → `secondary` |
| `ly_visual_split` | 図解＋要点 | `kicker` → `title` → `visual`（680px）→ `body`（456px・縦並び） |
| `ly_kpi_strip` | 大型数値 KPI | `kicker` → `title` → `kpis`（横並び 2〜4 枚）→ `note` |
| `ly_data_chart` | チャート主役 | `kicker` → `title` → `chart`（816px）→ `takeaway` |
| `ly_table_matrix` | 比較表主役 | `kicker` → `title` → `table` → `note` |
| `ly_blank_canvas` | 自由図解 | `kicker` → `title` → `canvas`（`diagram-frame`） |

ノードの `slotId` にプレースホルダー名を書き、`transform` にはその枠（`frame`）を写す。構成要素の因果関係やデータ経路を説明するスライドには、2 カラム本文ではなく `ly_visual_split` の図解を割り当てる。

## 3 つの表示（コンパイラが作る）

- **デスクトップ発表・一覧**：`1280 × 720` のステージを幅に合わせて等比で拡大縮小する。ウィンドウ幅が変わっても改行位置と図形の比率は変わらない。
- **A4 横 PDF**：1 スライド 1 ページで、画面発表と改行・比率が一致する。全 Fragments は表示された状態で印刷される。
- **スマホ（`768px` 以下）**：プレースホルダー・表・チャートは `reflowOrder` 順に縦へ並べ直され、本文は 15px 前後（注釈 12px 以上）で組み直される。`diagram-frame` と `layoutMode: "free"` のグループだけは図のまま等比で縮小され、`ledgerFallback` が図の下に本文として表示される。チャートはスマホ用の幅で別にコンパイルされる。

## 発表操作（出力 HTML に同梱される 150 行以内の Vanilla JS）

- `ArrowRight`・`Space`・`PageDown`：次のステップ、全ステップ表示後は次のスライド
- `ArrowLeft`・`PageUp`：前のステップまたは前のスライド
- `Home`・`End`：先頭・末尾
- `G`：一覧と 1 枚発表の切替（Fragments は 1 枚発表のときだけ順に表示される）
- `S`：発表者ビュー（現在・次のスライド、ノート、経過時間、ステップ番号）。`file://` では `window.opener.postMessage`、HTTP 配信では `BroadcastChannel` も使って同期される

JS が無効なときと印刷時は、全スライドと全ステップがそのまま縦に並んで表示される。

## 既存 HTML の更新（IR パッチ）

v2.0 の `html-deck` を直すとき、AI は HTML 全文を書き直さず、IR パッチを作って `deck_patch.py` で適用する。

```sh
python3 "${CLAUDE_SKILL_DIR}/scripts/deck_patch.py" <deck.html> <patch.json>
```

パッチは Sidecar の Step と同じ形の配列で、パスは ID で指す。

```json
[
  {"op": "set", "path": ["slides", "sl_03", "nodes", "nd_bullets03", "blocks", 0, "items", "li_02", "runs", 1, "text"], "value": ": 5 分間共有する。"},
  {"op": "insert", "path": ["slides"], "index": 4, "value": {"slideId": "sl_08", "sectionId": "sec-08", "layoutId": "ly_statement", "nodes": []}},
  {"op": "remove", "path": ["slides", "sl_06", "nodes", "nd_sec06"]},
  {"op": "move", "path": ["slides", "sl_05"], "index": 1}
]
```

- 人間が Sidecar で調整したプロパティ（`provenance.humanOverrides`）と、利用者がピン留めしたプロパティ（`provenance.pinnedProps`）は、AI のパッチから保護される。保護対象を変えようとすると、終了コード `3` と `OverrideProtectedError`（対象 ID・プロパティ・人間の値・AI の値）が返され、ファイルは変わらない。
- 本文・チャートの数値・新しいスライドやノードの追加はそのまま適用される。保護対象を避けた別案を作るか、利用者の明示承認を得てから `--allow-override <ID>` を付ける。
- パッチを作った時点の `irSha256` を `--base-ir-sha` に渡すと、その後に誰かが更新していた場合は適用されない（終了コード `4`）。

## v1.0 の html-deck と .pptx

- 手書きの v1.0 `html-deck` は、`import_deck_v1.py <v1.html> -o <v2.html>` で v2.0 へ取り込める。図解の SVG は、`<g>` の中に `<rect>` と `<text>` を置く規約に沿っていれば、編集できる図形とコネクタへ変換される。写せなかった要素（5 枚目以降の KPI、3 列目以降のカラムなど）は警告に出るため、警告を読んで手で補う。
- PowerPoint 形式が必要なときは `export_pptx.py <deck.html> -o <out.pptx>` で片方向に書き出す。図解はグループ図形、チャートは図形群、表は PowerPoint の表、ノートはノートページになる。`.pptx` の再取り込みはできず、日本語組版（`palt`・ぶら下げ）は PowerPoint で完全には一致しないため、厳密な配布版には A4 PDF を使う。

## 完了条件

- `compile_deck.py` が警告なしで完了し、`qa_check.py --driver playwright` が `PASS` になる（デスクトップ・タブレット・スマホ幅のはみ出しと重なりゼロ、テキスト・表・KPI カードの Overset ゼロ、`#deck-ir` のスキーマ違反ゼロ、`irSha256` 一致、印刷時に全 Fragments が表示、PDF ページ数が `hidden: false` のスライド数と一致、A4 横）。
- 1 スライド 1 メッセージが守られ、箇条書きだけのスライドが 3 枚以上続いていない。
- 各スライドに発表者ノートがある。
