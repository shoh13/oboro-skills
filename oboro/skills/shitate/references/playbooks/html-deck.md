# Playbook: `html-deck`（プレゼン・発表用 HTML スライド）

外部ライブラリ・CDN に一切依存しない、16:9 比率の単一 HTML プレゼンテーション資料を仕立てる。ブラウザでの発表操作（キーボード・進捗表示・スライド一覧）と、A4 横向きでの 1 スライド 1 ページ PDF 印刷を両立する。

- **既定テーマ**：`editorial-quiet`（技術発表・データ分析中心なら `swiss-technical`）
- **`data-doc-type`**：`html-deck`
- **印刷用紙**：A4 横（`@page { size: A4 landscape; margin: 0; }`）

## 読者と目的

読者は「画面共有・プロジェクター・配布 PDF で説明を受ける聞き手」である。長文ドキュメントをそのままスライドへ押し込むのではなく、**1 スライド 1 メッセージ**に絞り、遠目でも読める文字サイズと余白で話の筋を通す。

## 構造とレイアウト契約

- **ルートとスライド単位**：
  - `<article class="doc-shell deck-shell" data-doc-type="html-deck" data-theme="<theme>">` の中に、各スライドを `<section class="slide" id="sec-01" data-section-id="sec-01" data-slide-index="1">` として並べる。
  - デスクトップ幅（`> 768px`）では `aspect-ratio: 16 / 9`、`width: min(92vw, 1120px)`（プレゼンモード時は中央 16:9 フィット）を基準にし、内容が 16:9 の枠外へ溢れない密度に抑える。
- **スマホ・狭幅タブレットのレスポンシブ契約（`@media screen and (max-width: 768px)`）**：
  - `375px`〜`390px` 幅で `aspect-ratio: 16 / 9` を固定すると高さが約 `200px` しかなくなり、全スライドが縦溢れを起こす。
  - 必ず `@media screen and (max-width: 768px)` で `.slide` を `aspect-ratio: auto; height: auto; min-height: auto; width: 100%;` の縦流れカードへ切り替え、2 カラム・分割レイアウト（`.slide-cols`、`.slide-split`）を `grid-template-columns: 1fr` へ畳む。
  - 文字サイズは `clamp(...)` で伸縮させ（例：スライド見出し `clamp(1.3rem, 3.2vw, 2.1rem)`、本文 `clamp(0.95rem, 1.5vw, 1.15rem)`、注釈 `0.8125rem` 以上）、スマホ幅でも `12px` 未満の極小文字や文字重なりを出さない。
  - `.deck-controls` はデスクトップでは下端固定（`position: fixed; bottom: 0;`）で操作しやすくし、スマホ幅（`768px` 以下）では `position: static; flex-wrap: wrap;` に切り替えて狭い画面の本文へ被らないようにする。スライド番号（`01 / 04` など）には `white-space: nowrap` を付ける。
- **1 スライドの情報密度上限**：
  - タイトルは 1〜2 行（28 文字以内目安）、デスクトップ本文フォントは `18px` 基準（スマホ時でも `15px` 前後、注釈は `13px` 以上）。
  - 箇条書きは最大 4〜5 項目、1 項目は 1〜2 行に収める。要素を詰め込みそうならスライドを分割する。
- **スライド類型のバリエーション（単調な箇条書きの連続を避ける）**：
  - 表紙（タイトル・副題・発表者／日付）
  - 結論／主張スライド（大きな 1 文メッセージ＋短い根拠 2〜3 点）
  - 2 カラム対比・比較表スライド
  - インライン SVG 図解スライド（左：図解 60%、右：要点 40% など）
  - 大型数値 KPI スライド（2〜3 指標を大きく見せる）
  - まとめ・次のアクションスライド

## 軽量インタラクション（外部依存ゼロのインライン JS）

`<script>` は 80 行以内の純粋 Vanilla JS で実装し、次の操作を提供する。

- `ArrowRight` / `Space` / `PageDown`：次のスライドへ移動
- `ArrowLeft` / `PageUp`：前のスライドへ移動
- `Home` / `End`：先頭／末尾へ移動
- 初期表示は全スライドを縦に並べる俯瞰モードとし、JS 無効時やスマホ閲覧時もそのまま縦スクロールで読める状態を保つ。`G`（またはフッターの `一覧` ボタン）で 1 枚プレゼンモードと俯瞰モードを切り替える（URL ハッシュ `#sec-03` と同期）。
- 下部フッター（印刷時非表示）：現在番号 `03 / 10`、前へ／次へボタン、俯瞰切替ボタン、細い進捗バー（`2px`、`var(--accent)`）

## レスポンシブ・印刷（A4 横 PDF 書き出し）契約

```css
@media screen and (max-width: 768px) {
  .deck-shell {
    padding: var(--space-sm) var(--gutter-page) var(--space-xl);
  }
  .slide {
    aspect-ratio: auto;
    width: 100%;
    height: auto;
    min-height: auto;
    padding: var(--space-md);
  }
  .slide-cols, .slide-split, .slide-kpis {
    grid-template-columns: 1fr;
  }
  .deck-controls {
    position: static;
    flex-wrap: wrap;
    gap: var(--space-xs);
  }
}

@page {
  size: A4 landscape;
  margin: 0;
}

@media print {
  :root {
    --surface-page: #FFFFFF;
    --surface-elevated: #FFFFFF;
  }
  html, body {
    margin: 0;
    padding: 0;
    background: var(--surface-page);
    print-color-adjust: exact;
    -webkit-print-color-adjust: exact;
  }
  .deck-shell {
    max-width: none;
    margin: 0;
    padding: 0;
    gap: 0;
    border-top: none;
  }
  .deck-controls, .no-print {
    display: none !important;
  }
  .slide {
    display: flex !important;
    width: 297mm;
    height: 209.5mm;
    max-width: 297mm;
    max-height: 209.5mm;
    aspect-ratio: auto;
    margin: 0;
    border: none;
    border-radius: 0;
    overflow: hidden;
    break-after: page;
    page-break-after: always;
    break-inside: avoid;
    page-break-inside: avoid;
  }
  .slide:last-of-type {
    break-after: auto;
    page-break-after: auto;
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

## 完了条件

- デスクトップ（`1280px`）と A4 横印刷で全スライドが枠内に収まり、文字切れ・縦溢れ・横溢れがない。
- スマホ幅（`375px`〜`390px`）および狭幅タブレット（`768px`）でスライドが縦流れカードへ切り替わり、横はみ出し・文字重なり・極小文字がない。
- 1 スライド 1 メッセージが守られ、箇条書きだけのスライドが 3 枚以上連続していない。
- キーボード操作と俯瞰モード切替が外部依存ゼロで動作し、JS 無効時でも全スライドが縦並びで読める。
- A4 横向き印刷時に全スライドが表示され、1 スライド 1 ページ（スライド枚数＝PDF ページ数、末尾の空ページなし）で出力される `@page` と `@media print` が備わっている。
- Sidecar 契約（`data-doc-type="html-deck"`、`data-theme`、`data-section-id`、`#doc-manifest`）を満たしている。
