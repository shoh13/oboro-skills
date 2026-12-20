# Theme: `editorial-quiet`（静謐エディトリアル）

`shitate` の既定テーマである。余白・1px ヘアライン罫線・低彩度ミネラル面・鉄紺の単色アクセント・明朝見出し＋ゴシック本文の混植により、建築図録や技術白書のような静かな秩序を作る。

## 適用が向く場面

- 仕組み・設計の解説（`visual-explainer`）
- 比較・意思決定シート（`decision-sheet`）
- 展示図録・落ち着いた登壇スライド（`html-deck`）
- 情報過多を避けたいレビュー画面（`agent-dashboard` の静かな変種）

## Layer 2 セマンティックトークン定義

`:root` に次の 20 トークンを定義する。すべての文字と背景の組み合わせで WCAG 2.2 AA（`4.5:1` 以上）を確保している。

```css
:root {
  --surface-page: #F8F8F6;
  --surface-elevated: #FFFFFF;
  --surface-subtle: #F0F0EB;
  --surface-code: #F4F4F0;

  --ink-primary: #18191B;        /* on #F8F8F6: 16.54:1 */
  --ink-secondary: #383B40;
  --ink-muted: #565A60;          /* on #F0F0EB: 6.07:1 */
  --ink-inverse: #FFFFFF;

  --accent: #2B485C;             /* 鉄紺 / on #F8F8F6: 9.04:1 */
  --accent-soft: #EBF0F3;

  --status-positive: #24533E;    /* 機能的ポジティブ強調 */
  --status-positive-soft: #ECF3EF;
  --status-caution: #783F28;     /* 留保・警告の左ライン */
  --status-caution-soft: #F6EFEA;

  --border-subtle: #DFDFD8;
  --border-strong: #B4B6B0;
  --border-ink: #18191B;
  --radius: 2px;

  --font-display: "Hiragino Mincho ProN", "Yu Mincho", "YuMincho", "BIZ UDPMincho", "Noto Serif JP", Georgia, "Times New Roman", serif;
  --font-body: "Hiragino Sans", "Hiragino Kaku Gothic ProN", "BIZ UDPGothic", "Yu Gothic Medium", "Yu Gothic", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  --font-mono: "SF Mono", "Menlo", "Monaco", "Consolas", "BIZ UDGothic", ui-monospace, monospace;
}
```

## テーマ固有のビジュアル文法

- **引き算の仕切り**：ドロップシャドウを置かず、ページ最上部の `2px solid var(--border-ink)` とセクション間の `1px solid var(--border-subtle)`、および面の微差（`#F8F8F6` / `#FFFFFF` / `#F0F0EB`）だけで階層を作る。
- **非対称モノグラフ・グリッド**：テキスト中心の節は「左フォリオレール（`--rail-width: 15.25rem` に節番号 `01`・日本語見出し・英語副題）＋右コンテンツ欄（最大 `--measure-prose: 42rem`）」で組む。図解や比較表のように横幅が必要な節だけは `.section-layout--wide` で全幅へ開く。
- **強調の抑制**：結論サマリ先頭行や推奨列は `border-left: 3px solid var(--accent)`、留保・注意点（`CHECK 01` など）は `border-left: 3px solid var(--status-caution)` を使う。多色バッジを乱立させない。
- **書体の役割分担**：明朝（`--font-display`）は文書タイトル・節見出し・大型 KPI 数値に限定し、本文・表・UI 要素はゴシック（`--font-body`）で視認性を保つ。
- **コンパクト TOC**：マストヘッド直下に `border-top: 1px solid var(--border-subtle)` の水平目次を置き、`@media print` で非表示にする。

## 避ける表現（このテーマで禁止）

- `box-shadow` による浮き出しカード、`border-radius` `8px` 以上の丸み。
- 蛍光マーカー風の下線グラデーションや背景グラデーション。
- 本文全体への明朝体適用（低 DPI 表組みで横画が痩せて読みにくくなる）。
