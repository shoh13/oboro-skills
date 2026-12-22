# Stage 3: Critique Rubric（独立批評ルーブリック）

Stage 2 で生成した単一 HTML を、設計者ではなく批評家ロールとして点検するための基準である。主観的な感想（「きれいにする」「洗練させる」）は禁止し、下の 5 軸について具体的な要素・セレクタ・行を名指しして判定する。

## 実行ルール

1. 可能な環境では別サブエージェント（読取専用ロール）に生成済み HTML と元資料（Stage 1 ドラフト）を渡して批評させる。単独実行時は明示的に「批評パス」へ切り替え、修正を書き始める前に 5 軸すべての判定表を出す。
2. 指摘には重大度（`CRITICAL` / `MAJOR` / `MINOR`）を付ける。
3. **`CRITICAL` または `MAJOR` が 1 件でもあれば Stage 2 へ戻して該当箇所だけを修正する。** 修正ループは最大 2 周で打ち切る。`MINOR` のみなら修正せず Stage 4 へ進む。

---

## 5 つの評価軸と減点条件

### 軸 1: 情報忠実性（Information Fidelity）

- **見るもの**：Stage 1 の変換境界と元資料に対する一致度。
- **CRITICAL**：元資料の数値・条件・制約・出典を改変した、元資料にない推測数値や事実を追加した、留保事項を落とした。
- **MAJOR**：結論と根拠の対応が切れている、表や図の要約で重要な前提条件が落ちている。

### 軸 2: 視覚階層とスキャン性（Hierarchy & Scannability）

- **見るもの**：開いて 3 秒で「結論」「文書構造」「今見るべき要点」が追えるか。
- **CRITICAL**：タイトル・見出し・本文の階層差が曖昧で、最初から最後まで均一なテキストの壁になっている。
- **MAJOR**：結論サマリや要点が下位に埋もれている、比較表の軸列が狭すぎて 1 文字ずつ折り返されている（目安として軸列幅 `20%`〜`24%` を確保する）、KPI の単位やラベルと数値の距離が遠い。

### 軸 3: AI Slop 排除と品格（Anti-Slop Craft）

次の典型的な AI 生成ノイズが含まれていないかを検査する。

- **CRITICAL**：
  - テーマ定義にない紫グラデーション・ネオン発光・蛍光マーカー風 `linear-gradient`・ドロップシャドウの多用。
  - コンポーネント CSS やインライン SVG に生の hex 色（`#xxxxxx`）が漏れている（`var(--*)` のみを使う）。
  - 外部 CDN・外部 Web フォント URL への依存がある。
- **MAJOR**：
  - 意味のない浮き出しカードの乱立（余白と 1px 罫線で仕切れる要素まで箱で囲っている）。
  - 内容の重みが異なるのに機械的に均等 3 カラム・均等 4 カラムへ詰め込んでいる。
  - 装飾だけの巨大な番号バッジや過剰な絵文字アイコンを並べている。
  - 誇張語や空虚な決め文句（「革新的」「圧倒的」「劇的に」「次世代の」「完全網羅」）が本文や見出しに混ざっている。

### 軸 4: 日本語組版と読みやすさ（JLREQ Readability）

- **見るもの**：日本語として長文・表・図解を無理なく読めるか。
- **MAJOR**：
  - 1 段落が長すぎる（5 行以上の塊が連続している）。
  - 見出しが不自然な位置で折り返されている（`text-wrap: balance` 欠落や冗長な見出し）。
  - 本文に `font-feature-settings: "palt" 1` が掛かって文字送りが詰まっている、または `line-height` が `1.65` 未満で窮屈になっている。
  - 数値・日付・節番号に `tabular-nums` が指定されていない。

### 軸 5: 用途適合性・レスポンシブ・A4 印刷契約（Playbook, Responsive & Print Fit）

- **見るもの**：選んだプレイブックの完了条件、レスポンシブ設計、A4 PDF 出力契約、Sidecar 契約を満たしているか。
- **CRITICAL**：
  - `<article data-doc-type="..." data-theme="...">`、`data-section-id`、`#doc-manifest` のいずれかが欠落、または JSON が壊れている。
  - `<meta name="viewport" content="width=device-width, initial-scale=1.0">` が欠落している。
  - `@page` が欠落している、または用紙向きが用途と一致していない（文書系は `A4 portrait`、`html-deck` は `A4 landscape`）。
  - モバイル用ブレークポイントに `screen` 指定がなく（`@media (max-width: ...)` や `@media (width <= ...)`）、A4 印刷時にモバイルレイアウトが誤発火する。
- **MAJOR**：
  - 選んだプレイブック固有の必須要素が欠けている（例：`decision-sheet` なのに棄却条件や比較軸がない、`agent-dashboard` なのに状態サマリと確認アクションがない、`html-deck` なのにキーボード操作がない）。
  - 印刷時の改ページ・幅収まり規則が欠けている（見出しの `break-after: avoid`、カード・図表・表行の `break-inside: avoid`、`print-color-adjust: exact`、`<pre>` がある場合の `white-space: pre-wrap`、表がある場合の `thead { display: table-header-group; }`）。
  - `html-deck` でスマホ幅（`768px` 以下）でも固定の `16:9` 高さを維持しており、文字切れや縦あふれが起きる。
  - 図解 `<svg>` に `viewBox` がない、または固定幅でスマホ幅（`375px`〜`390px`）や A4 幅からはみ出している。

---

## 批評出力フォーマット

```markdown
### Critique Pass <1|2>

| 軸 | 判定 | 指摘（要素・セレクタ・修正内容） |
| --- | --- | --- |
| 1. 情報忠実性 | PASS / MAJOR / CRITICAL | ... |
| 2. 視覚階層とスキャン性 | PASS / MAJOR / CRITICAL | ... |
| 3. AI Slop 排除と品格 | PASS / MAJOR / CRITICAL | ... |
| 4. 日本語組版と読みやすさ | PASS / MAJOR / CRITICAL | ... |
| 5. 用途適合性と契約充足 | PASS / MAJOR / CRITICAL | ... |

判定: <PROCEED_TO_QA | FIX_REQUIRED>
```
