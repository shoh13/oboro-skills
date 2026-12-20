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
  --gutter-page: clamp(1.25rem, 4vw, 3.25rem);
  --gutter-grid: clamp(1.5rem, 4vw, 3.25rem);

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

## 3. オフライン完結・レスポンシブ・印刷（`@media print`）

- **外部リソース禁止**：`<link href="http...">`、`<script src="http...">`、`<img src="http...">`、CSS 内の `@import url(http...)` や `url(http...)` を一切含めない。図解はインライン SVG、必要画像は Data URI で埋め込む。
- **モバイル用ブレークポイントは `@media screen` に限定する**：
  - `@media (max-width: 760px)` のようにメディア種別を省略すると、A4 縦印刷（描画幅約 680px）でモバイル用レイアウトが誤発火する。
  - 必ず `@media screen and (max-width: 900px)` / `@media screen and (max-width: 680px)` と書く。
- **狭幅（390px）の横溢れゼロ**：比較表は狭幅時に `data-label` を使った縦積み定義ブロックへ変換するか、表ラッパー内で収めることでページ全体の横スクロール（`scrollWidth > clientWidth`）を防ぐ。
- **印刷対応（CSS Paged Media）**：
  - トップレベルで `@page { size: A4 portrait; margin: 14mm 14mm 16mm; }` を定義する（`html-deck` のみ `A4 landscape`）。
  - `@media print` 内で `:root` の `--surface-page` / `--surface-elevated` を `#FFFFFF` へ上書きし、TOC や操作ボタン等の画面専用要素を `display: none` にする。
  - 見出し直後の孤立を防ぐため `h2, h3 { break-after: avoid; }`、図表・KPI・カード・表行には `break-inside: avoid;` を指定する。

## 4. インライン SVG 図解の安全規則

- **全色をトークン化**：SVG 内の `fill` / `stroke` / `color` は `var(--*)` のみを使う（テーマ差し替え時に図解の色も自動で追従させる）。
- **文字と枠の安全余白**：`<g>` 内の `<rect>` に `<text>` を入れるときは、日本語文字幅の OS 差を見込んで右端に最低 `12px` 以上の余白を残す。長いラベルは 2 行（`<tspan>` または複数 `<text>`）へ分割する。
- **横 1 列過密の回避**：5 工程以上のフロー図を横 1 列に並べず、垂直主軸＋右チャンネル差戻し配管（`viewBox="0 0 760 ..."` 程度）または 2 段構造にして、390px 幅と A4 印刷でも文字が判読できるサイズを保つ。
- **HTML 台帳の併設**：図解の中に重要な説明語句がある場合は、直下に構造化リスト（`<ol>` / `<dl>`）を併設し、検索・コピー・モバイル閲覧時の可読性を確保する。

## 5. Sidecar Workbench 接続契約（Phase 2 互換）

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
