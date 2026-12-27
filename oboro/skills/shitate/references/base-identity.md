# Layer 1: Base Identity（不変ベース契約）

`shitate` が生成するすべての単一 HTML 資料（4 プレイブック・全テーマ共通）で守る骨格・日本語組版・印刷・Sidecar 接続契約を定める。

## 1. 二層トークン構造（Layer 1 と Layer 2 の境界）

`:root` に定義する CSS Custom Properties を 2 層に分ける。

### Layer 1: 不変ベース（全テーマで原則維持する構造・組版トークン）

```css
:root {
  /* Layout & Measure */
  --container-max: 68rem;
  --rail-width: 15.25rem;
  --measure-prose: 42rem;
  --gutter-page: clamp(1rem, 4vw, 3.25rem);
  --gutter-grid: clamp(1.25rem, 4vw, 3.25rem);

  /* Vertical Rhythm */
  --space-2xs: 0.25rem;
  --space-xs: 0.5rem;
  --space-sm: 0.875rem;
  --space-md: 1.5rem;
  --space-lg: 2.5rem;
  --space-xl: 4rem;
  --space-section: clamp(2.6rem, 5vw, 4.25rem);

  /* Type Scale */
  --text-xs: 0.75rem;
  --text-sm: 0.875rem;
  --text-base: 1rem;
  --text-md: 1.0625rem;
  --text-lg: 1.25rem;
  --text-xl: clamp(1.625rem, 3vw, 2.3rem);
  --text-kpi: clamp(1.85rem, 3vw, 2.45rem);

  /* JLREQ Line-Height & Tracking */
  --leading-tight: 1.34;
  --leading-snug: 1.55;
  --leading-body: 1.84;
  --tracking-label: 0.08em;
  --tracking-display: -0.012em;
}
```

### Layer 2: 可変テーマトークン（必須セット）

すべてのテーマファイル（`themes/*.md`）は、次の 20 トークンを `:root` に必ず定義する。コンポーネント CSS およびインライン SVG の `fill` / `stroke` / `color` には生の hex 色（`#xxxxxx`）を書かず、`var(--*)` を参照する。

- 面：`--surface-page`, `--surface-elevated`, `--surface-subtle`, `--surface-code`
- 文字：`--ink-primary`, `--ink-secondary`, `--ink-muted`, `--ink-inverse`
- アクセント：`--accent`, `--accent-soft`
- 状態（色名ではなく機能名で定義する）：`--status-positive`, `--status-positive-soft`, `--status-caution`, `--status-caution-soft`
- 境界・角丸：`--border-subtle`, `--border-strong`, `--border-ink`, `--radius`
- 書体：`--font-display`, `--font-body`, `--font-mono`

## 2. JLREQ 日本語組版ルール

オフライン環境でも macOS・Windows の双方で破綻しない日本語組版を既定とする。

- **フォントスタックの優先順**：Windows で細い `Yu Gothic` が先に当たらないよう、本文ゴシックは `"Hiragino Sans", "Hiragino Kaku Gothic ProN", "BIZ UDPGothic", "Yu Gothic Medium", "Yu Gothic", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif` の順で並べる。
- **本文組版**：
  - `font-size: var(--text-base)`（`16px` 基準）、`line-height: var(--leading-body)`（`1.78`〜`1.84`）。
  - 1 行の文字数は `--measure-prose`（`40rem`〜`42rem`、全角約 38〜42 字）で抑える。
  - `line-break: strict`、`word-break: normal`、`overflow-wrap: anywhere`、`hanging-punctuation: allow-end` を `body` に指定する。
  - 本文は `font-feature-settings: "palt" 0` で文字送りを均等に保ち、見出し（`h1, h2, h3`）だけ `font-feature-settings: "palt" 1` と `text-wrap: balance` を適用する。
- **数値・メタ情報**：日付、版数、KPI、節番号、表の数値列には `font-variant-numeric: tabular-nums` を指定する。
- **可読サイズ下限**：本文・リスト・表セルは `12px` 以上（推奨 `14px` 以上）、注釈・ラベルでも `11px` 以上を保つ。
- **コントラスト比**：文字色と背景色の組み合わせは WCAG 2.2 AA（通常文字 `4.5:1` 以上、大文字 `3.0:1` 以上）を満たす。

## 3. オフライン完結とレスポンシブ設計（デスクトップ・タブレット・スマホ幅）

デスクトップ（`1280px`）、タブレット（`768px`）、スマホ（`375px`〜`390px`）のすべてで横はみ出し・文字重なり・表や図解の崩れを起こさない構造を標準とする。

- **外部リソース禁止**：`<link href="http...">`、`<script src="http...">`、`<img src="http...">`、CSS 内の `@import url(http...)` や `url(http...)` を一切含めない。図解はインライン SVG、必要画像は Data URI で埋め込む。
- **viewport メタタグ必須**：`<head>` に `<meta name="viewport" content="width=device-width, initial-scale=1.0">` を必ず書く。
- **幅ブレークポイントは `@media screen` に限定する**：
  - `@media (max-width: 760px)` や `@media (width <= 760px)` のように `screen` を省くと、A4 縦印刷（印刷可能幅 約 `688px`）でモバイル用レイアウトが誤発火する。
  - 幅条件は必ず `@media screen and (max-width: 900px)`（タブレット以下）と `@media screen and (max-width: 680px)`（スマホ幅）のように `screen` を付ける。
- **グリッド・フレックスの縮小保証**：
  - 2 カラム以上の CSS Grid は列定義に `minmax(0, 1fr)` を指定し、子要素にも `min-width: 0` を許すことで長い単語やコードによる横はみ出しを防ぐ。
  - `.meta-strip`、`.toc`、フィルタボタン列、スライド操作帯は `flex-wrap: wrap` を指定し、`375px` 幅でも折り返す。
- **表・コード・メディアの狭幅対応**：
  - 比較表は `@media screen and (max-width: 680px)` で `data-label` を使った縦積み定義ブロックへ変換するか、`.table-wrap { width: 100%; overflow-x: auto; }` の内側で横スクロールさせてページ全体の横はみ出し（`scrollWidth > clientWidth`）を防ぐ。
  - コードブロック（`pre`）は画面表示で `max-width: 100%; overflow-x: auto;` とし、インライン `code` や長いファイルパスには `overflow-wrap: anywhere` を指定する。
  - `img` と `svg` には `max-width: 100%; height: auto;` を必ず指定する。

### レスポンシブ基盤 CSS テンプレート

```css
*, *::before, *::after { box-sizing: border-box; }
img, svg { max-width: 100%; height: auto; }
code { font-family: var(--font-mono); overflow-wrap: anywhere; }
pre {
  max-width: 100%;
  overflow-x: auto;
  padding: var(--space-sm) var(--space-md);
  background: var(--surface-code);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius);
  font-family: var(--font-mono);
  font-size: var(--text-sm);
  line-height: 1.6;
}
.table-wrap { width: 100%; overflow-x: auto; }

@media screen and (max-width: 900px) {
  .section-layout { grid-template-columns: 1fr; gap: var(--space-sm); }
  .section-body { max-width: none; }
}

@media screen and (max-width: 680px) {
  .kpi-grid { grid-template-columns: 1fr; }
  .diagram-frame { padding: var(--space-sm); }
  .compare-table thead { display: none; }
  .compare-table, .compare-table tbody, .compare-table tr, .compare-table td {
    display: block;
    width: 100%;
  }
  .compare-table tr { border-bottom: 2px solid var(--border-strong); padding: var(--space-xs) 0; }
  .compare-table td { width: 100%; border-bottom: 1px solid var(--border-subtle); }
  .compare-table td:first-child { width: 100%; background: var(--surface-subtle); }
  .compare-table td::before {
    content: attr(data-label);
    display: block;
    font-family: var(--font-mono);
    font-size: var(--text-xs);
    color: var(--ink-muted);
    margin-bottom: var(--space-2xs);
  }
}
```

## 4. A4 PDF 出力・印刷設計（`@page` と `@media print`）

ブラウザの「印刷 → PDF に保存」と Playwright による自動 PDF 出力の双方で、余白・改ページ・幅収まり・コントラストが崩れない印刷設計を標準とする。

- **用紙サイズと向きの基本**：
  - 文書系プレイブック（`visual-explainer`、`decision-sheet`、`agent-dashboard`）：`@page { size: A4 portrait; margin: 14mm 14mm 16mm; }`（印刷可能領域 約 `182mm × 267mm`、96 DPI 換算で約 `688px × 1009px`）。
  - スライド系プレイブック（`html-deck`）：`@page { size: A4 landscape; margin: 0; }`（`297mm × 210mm` で 1 スライド 1 ページ。詳細は `playbooks/html-deck.md` を参照）。
- **改ページ制御**：
  - 見出し直後の孤立を防ぐため、`h1, h2, h3, h4, .section-head-wide` に `break-after: avoid; page-break-after: avoid; break-inside: avoid; page-break-inside: avoid;` を指定する。
  - CSS Grid の左列項目（`.section-rail`）には `break-inside: avoid;` のみを指定し、`break-after: avoid;` は付けない（Grid 列項目へ `break-after: avoid` を付けると Chromium の印刷エンジンが節全体を次ページへ押し出して前ページ末尾に大きな空白が生じるため）。
  - 段落の孤立行を抑えるため、`p, li` に `orphans: 3; widows: 3;` を指定する。
  - カード・図解・KPI セル・表行・コードブロックの途中分断を防ぐため、`break-inside: avoid; page-break-inside: avoid;` を個別の要素単位へ指定する。
  - 長大な `<section>` や `<table>` 全体には `break-inside: avoid` を付けない（前ページ末尾に大きな空白や見切れが発生するため）。
- **表・コード・インライン SVG の幅収まり**：
  - 複数ページへまたがる表は `thead { display: table-header-group; }` で見出し行を各ページへ再掲する。
  - `.table-wrap` は印刷時に `overflow: visible;` へ戻し、`table` は `width: 100%; max-width: 100%;`、`th, td` は `overflow-wrap: anywhere;` で A4 幅内に収める。
  - `pre` は印刷時に `white-space: pre-wrap; overflow-wrap: anywhere; overflow: visible;` へ切り替え、長いコード行が右端で切れないようにする。
  - インライン SVG は `viewBox` と `width: 100%; max-width: 100%; height: auto;` を持ち、A4 幅へ自動縮小する。
- **印刷時の可読性（背景・色・コントラスト）**：
  - `@media print` 内で `:root` の `--surface-page: #FFFFFF; --surface-elevated: #FFFFFF;` を設定し、紙面背景の不要な灰色化を防ぐとともに本文コントラスト比 `4.5:1` 以上を維持する。
  - `body` に `print-color-adjust: exact; -webkit-print-color-adjust: exact;` を指定し、左アクセント線・推奨列の淡色面・状態帯・SVG 塗りが印刷時に白飛びしないようにする。
  - TOC・フィルタ操作帯・スライド操作 UI・`.no-print` は `display: none !important;` で消す。
  - 文書系の印刷時は `--space-section` や `--rail-width` を締めて、A4 1 ページあたりの視認性と余白バランスを整える。

### 文書系 A4 縦印刷 基盤 CSS テンプレート

```css
@page {
  size: A4 portrait;
  margin: 14mm 14mm 16mm;
}

@media print {
  :root {
    --surface-page: #FFFFFF;
    --surface-elevated: #FFFFFF;
    --rail-width: 11.5rem;
    --space-sm: 0.65rem;
    --space-md: 1rem;
    --space-lg: 1.4rem;
    --space-section: 1.35rem;
  }
  html, body {
    background: var(--surface-page);
    print-color-adjust: exact;
    -webkit-print-color-adjust: exact;
  }
  .toc, .filter-bar, .no-print {
    display: none !important;
  }
  .doc-shell {
    padding: 0;
    max-width: none;
  }
  h1, h2, h3, h4, .section-head-wide {
    break-after: avoid;
    page-break-after: avoid;
    break-inside: avoid;
    page-break-inside: avoid;
  }
  .section-rail {
    break-inside: avoid;
    page-break-inside: avoid;
  }
  p, li {
    orphans: 3;
    widows: 3;
  }
  .conclusion-box, .kpi-cell, .diagram-frame, .ledger-list li,
  .caution-item, .compare-table tr, pre, blockquote, figure {
    break-inside: avoid;
    page-break-inside: avoid;
  }
  .table-wrap {
    overflow: visible;
  }
  table {
    width: 100%;
    max-width: 100%;
  }
  thead {
    display: table-header-group;
  }
  th, td {
    overflow-wrap: anywhere;
  }
  pre {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    overflow: visible;
  }
  svg {
    max-width: 100%;
    height: auto;
  }
}
```

## 5. インライン SVG 図解の安全規則

- **全色をトークン化**：SVG 内の `fill` / `stroke` / `color` は `var(--*)` のみを使う（テーマ差し替え時に図解の色も自動で追従させる）。
- **`viewBox` と幅追従の必須化**：すべての図解 `<svg>` に明示的な `viewBox` を付け、固定ピクセル幅で枠外へ出ないよう `width: 100%; max-width: 100%; height: auto;` で表示領域（スマホ `375px`〜`390px` および A4 印刷 `688px`）へ収める。
- **文字と枠の安全余白**：`<g>` 内の `<rect>` に `<text>` を入れるときは、日本語文字幅の OS 差を見込んで右端に最低 `12px` 以上の余白を残す。長いラベルは 2 行（`<tspan>` または複数 `<text>`）へ分割する。
- **横 1 列過密の回避**：5 工程以上のフロー図を横 1 列に並べず、垂直主軸＋右チャンネル差戻し配管（`viewBox="0 0 760 ..."` 以下を目安、文字サイズ `12px`〜`15px`）または 2 段構造にして、スマホ幅と A4 印刷の双方で文字が潰れない構造にする。
- **HTML 台帳の併設**：図解の中に重要な説明語句がある場合は、直下に構造化リスト（`<ol>` / `<dl>`）を併設し、検索・コピー・スマホ閲覧時の可読性を確保する。

## 6. Sidecar 接続契約

成果物 HTML 自体には編集 UI・ツールバー・外部スクリプトを埋め込まず、将来の別立てローカルワークベンチが安全に読み書きできる次の 3 契約だけを標準出力に含める。

1. **ルート属性**：文書本体を `<article class="doc-shell" data-doc-type="<playbook>" data-theme="<theme>">` で包む。
2. **セクションアンカー**：各セクションに一意な `id="sec-01"` と `data-section-id="sec-01"`（連番）を付与する。
3. **軽量マニフェスト**：`</body>` 直前に次の形式の JSON を置く。

```html
<script type="application/json" id="doc-manifest">
{
  "schemaVersion": "1.0",
  "docType": "<playbook>",
  "theme": "<theme>",
  "title": "<document title>",
  "createdAt": "YYYY-MM-DD",
  "revision": "v1",
  "offlineSelfContained": true,
  "sections": [
    { "id": "sec-01", "title": "<section title>" }
  ],
  "tokenContract": {
    "immutableBase": ["--container-max", "--rail-width", "--measure-prose", "--leading-body", "--space-section"],
    "swappableTheme": [
      "--surface-page", "--surface-elevated", "--surface-subtle", "--surface-code",
      "--ink-primary", "--ink-secondary", "--ink-muted", "--ink-inverse",
      "--accent", "--accent-soft", "--status-positive", "--status-positive-soft",
      "--status-caution", "--status-caution-soft", "--border-subtle", "--border-strong",
      "--border-ink", "--radius", "--font-display", "--font-body", "--font-mono"
    ]
  }
}
</script>
```

`html-deck` は `schemaVersion: "2.0"` のマニフェストを使い、`irFormat`・`irElementId: "deck-ir"`・`irSha256`・`logicalSize`・`projection` を加えたうえで、`</body>` 直前に Deck IR 本体（`<script type="application/json" id="deck-ir">`）を置く。`irSha256` は Deck IR をキー昇順・UTF-8・区切り `,` `:` で JSON 化した文字列の SHA-256 で、`qa_check.py` が一致を検査する。両ブロックの JSON では `</` を `<\/` に、U+2028/U+2029 を `\u2028`/`\u2029` にエスケープする。v2.0 の HTML は `compile_deck.py` だけが書き出すため、手で書かない（[playbooks/html-deck.md](playbooks/html-deck.md)）。
