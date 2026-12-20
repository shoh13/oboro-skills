# Theme: `swiss-technical`（精密スイスグリッド）

国際タイポグラフィ様式（スイスグリッド）を日本語実務資料へ適応させた技術系テーマである。直角（`--radius: 0px`）、貫通する垂直基準軸（Datum Axis）、`1px` 格子、`2px` 基準線、単一の決定アクセント（Swiss Signal Red `#C41E16`）で高い走査性と情報密度を実現する。

## 適用が向く場面

- AI 作業結果の確認ダッシュボード・レビュー画面（`agent-dashboard` の既定テーマ）
- 仕様比較・数値マトリクス中心の意思決定シート（`decision-sheet`）
- システム構成・パイプライン・データフローの設計図解（`visual-explainer`）
- 事実・分析・技術レビュー向けのプレゼン（`html-deck`）

## Layer 2 セマンティックトークン定義

`:root` に次の 20 トークンを定義する。純正スイスレッド `#E10600` は `#F7F7F5` 上でコントラスト比約 `4.1:1`（AA 未達）となるため、通常文字でも `5.52:1` を確保する `#C41E16` を採用している。

```css
:root {
  --surface-page: #F7F7F5;
  --surface-elevated: #FFFFFF;
  --surface-subtle: #EFEFEB;
  --surface-code: #F2F2EE;

  --ink-primary: #111214;        /* on #F7F7F5: 17.47:1 */
  --ink-secondary: #2E3138;
  --ink-muted: #52565E;          /* on #EFEFEB: 6.39:1 */
  --ink-inverse: #FFFFFF;

  --accent: #C41E16;             /* Swiss Signal Red / on #F7F7F5: 5.52:1 */
  --accent-soft: #FDF3F2;

  --status-positive: #1F573C;    /* PASS・採用状態の機能強調 */
  --status-positive-soft: #ECF5F0;
  --status-caution: #8A3A12;     /* 警告・要確認状態 */
  --status-caution-soft: #FBF1EB;

  --border-subtle: #D2D4D8;
  --border-strong: #111214;
  --border-ink: #111214;
  --radius: 0px;

  --font-display: "Helvetica Neue", Arial, "Hiragino Kaku Gothic ProN", "Hiragino Sans", "BIZ UDPGothic", "Yu Gothic Medium", "Yu Gothic", sans-serif;
  --font-body: "Hiragino Sans", "Hiragino Kaku Gothic ProN", "BIZ UDPGothic", "Yu Gothic Medium", "Yu Gothic", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  --font-mono: "SF Mono", "Menlo", "Monaco", "Consolas", "BIZ UDGothic", ui-monospace, monospace;
}
```

## テーマ固有のビジュアル文法

- **貫通する垂直基準軸（Datum Axis）**：ページ最上部の `4px solid var(--border-ink)` バーからメタストリップ・マストヘッド・全セクションまで左列幅（`--rail-width: 15.5rem`）を揃え、視線が左の等幅番号（`01`〜`06`）を垂直に滑る構造にする。
- **線の強弱による階層**：影や角丸を一切使わず、`1px solid var(--border-subtle)` の構造格子と `2px solid var(--border-strong)` の基準線、および左 `2px`〜`3px` の `--accent` ラインだけで重要度を伝える。
- **ゴシック一貫のタイポグラフィ**：見出しも本文もサンセリフ／ゴシック系で揃え、見出しは `font-feature-settings: "palt" 1`・`letter-spacing: -0.015em`・`line-height: 1.32` でタイトに引き締める。本文行高は `1.78`〜`1.82`、行長は `40rem` に収める。
- **高密度モジュラー格子**：KPI は 2×2 または 3 列の `1px` 仕切り格子（`gap: 1px; background: var(--border-subtle)`）に収め、`tabular-nums` で数値を縦に揃える。
- **SVG 図解の配色統制**：SVG 内の通常ノードは `--surface-elevated` + `--border-strong`、差戻し・異常系・焦点経路だけに `--accent`（`#C41E16`）を割り当て、信号色として機能させる。

## 避ける表現（このテーマで禁止）

- 角丸（`--radius > 0`）やドロップシャドウ。
- コントラスト比 `4.5:1` 未満の明るい赤（`#E10600`、`#FF0000`）のテキスト使用。
- 複数アクセントカラーの混在（赤・青・紫・橙を同時に強調色へ使わない）。
