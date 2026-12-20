# Playbook: `html-deck`（プレゼン・発表用 HTML スライド）

外部ライブラリ・CDN に一切依存しない、16:9 比率の単一 HTML プレゼンテーション資料を仕立てる。ブラウザでの発表操作（キーボード・進捗表示・スライド一覧）と、A4 横向きでの 1 スライド 1 ページ PDF 印刷を両立する。

- **既定テーマ**：`editorial-quiet`（技術発表・データ分析中心なら `swiss-technical`）
- **`data-doc-type`**：`html-deck`

## 読者と目的

読者は「画面共有・プロジェクター・配布 PDF で説明を受ける聞き手」である。長文ドキュメントをそのままスライドへ押し込むのではなく、**1 スライド 1 メッセージ**に絞り、遠目でも読める文字サイズと余白で話の筋を通す。

## 構造とレイアウト契約

- **ルートとスライド単位**：
  - `<article class="doc-shell deck-shell" data-doc-type="html-deck" data-theme="<theme>">` の中に、各スライドを `<section class="slide" id="sec-01" data-section-id="sec-01" data-slide-index="1">` として並べる。
  - 各スライドは `aspect-ratio: 16 / 9`、`width: min(92vw, 1120px)`（またはプレゼンモード時 `100vw × 100vh` 内の中央 16:9 フィット）を基準にし、内容が 16:9 の枠外へ溢れない密度に抑える。
- **1 スライドの情報密度上限**：
  - タイトルは 1〜2 行（28 文字以内目安）、本文フォントは最小 `18px` 以上（注釈でも `13px` 以上）。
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
- `G`（またはフッターの `一覧` ボタン）：全スライドを縦並び俯瞰モードと 1 枚プレゼンモードで切替（URL ハッシュ `#sec-03` と同期）
- 下部フッター（印刷時非表示）：現在番号 `03 / 10`、前へ／次へボタン、俯瞰切替ボタン、細い進捗バー（`2px`、`var(--accent)`）

## 印刷（PDF 書き出し）契約

```css
@page {
  size: A4 landscape;
  margin: 0;
}

@media print {
  .deck-controls { display: none !important; }
  .slide {
    display: flex !important;
    width: 297mm;
    height: 210mm;
    break-after: page;
    page-break-after: always;
    border: none;
  }
  .slide:last-of-type {
    break-after: auto;
    page-break-after: auto;
  }
}
```

## 完了条件

- 全スライドが 16:9 枠内に収まり、文字切れ・縦溢れ・横溢れがない。
- 1 スライド 1 メッセージが守られ、箇条書きだけのスライドが 3 枚以上連続していない。
- キーボード操作と俯瞰モード切替が外部依存ゼロで動作し、JS 無効時でも全スライドが縦並びで読める。
- A4 横向き印刷時に 1 スライド 1 ページで出力される `@page` と `@media print` が備わっている。
- Sidecar 契約（`data-doc-type="html-deck"`、`data-theme`、`data-section-id`、`#doc-manifest`）を満たしている。
