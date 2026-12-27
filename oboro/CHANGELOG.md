# 変更履歴

oboro プラグインの版ごとの変更です。版は `.claude-plugin/plugin.json` と `.codex-plugin/plugin.json` の `version` で、0.15.0 から記録します。

## 0.21.0

### 追加・変更

- `shitate` の `html-deck` を Deck IR v2.0 へ移行しました。AI は HTML を直接書かず、構造化 JSON（Master → Layout → Slide の 3 層継承と Scene Graph）を書き、決定的コンパイラが単一 HTML を作ります（`references/playbooks/html-deck.md`・`SKILL.md`・`references/base-identity.md`）。
  - `scripts/deck_schema.py`：スキーマ検証（`token:--*` 以外の色・外部 URL・重複 ID・存在しない参照を拒否）、正規化 JSON と `irSha256`、`#doc-manifest`・`#deck-ir` の埋め込み、組み込みの標準マスターと 9 レイアウト。
  - `scripts/compile_deck.py`：同じ入力からバイト単位で同じ HTML を作るコンパイラ。デスクトップは 16:9 ステージの等比拡大縮小、A4 横 PDF は幅 `281mm` への等比フィットと上下均等余白、スマホは `reflowOrder` 順の縦積み（図解枠だけ SVG `viewBox` で等比縮小、チャートはスマホ幅で別にコンパイル）を出力します。
  - `scripts/deck_geometry.py`・`scripts/deck_chart.py`：Auto Layout（`stack-v`・`stack-h`・`grid` と `fixed`/`hug`/`fill`）、`autoFit`（`warn`・`shrink-text`・`grow-box`）、Bound Connectors の直交ルーター（曲がり回数ペナルティ付き A*）とラベルの自動配置、Declarative Chart（7 種・閾値線・重なり回避した値ラベル・モノクロ用の塗りパターン）。
  - `scripts/deck_runtime.js`：成果物に同梱する 150 行以内の再生ランタイム（Fragments、`G` で一覧と発表の切替、`S` で発表者ビュー。`postMessage` と HTTP 配信時の `BroadcastChannel` で同期）。
  - `scripts/deck_patch.py`：Sidecar の Step と同じ形の IR パッチを適用し再コンパイルします。`provenance.humanOverrides` と `pinnedProps` に登録されたプロパティを AI が変えようとすると `OverrideProtectedError`（終了コード 3）で拒否し、`--allow-override` で利用者の承認時だけ上書きします。
  - `scripts/deck_merge.py`：`slideId`・`nodeId`・プロパティパス単位の 3-Way セマンティックマージ。衝突は「Sidecar を採用」「外部更新を採用」「両方残す（複製）」で解決します。
- `shitate/scripts/qa_check.py` と `probe_layout.js` を v2.0 に対応させました。`#deck-ir` のスキーマ違反、`irSha256` の不一致、編集用属性（`data-wb-*`・`contenteditable`・`#__wb_*`）の残留、テキスト・表・KPI カード単位の Overset、印刷時に隠れた Fragments、コネクタラベルと図形の重なり、描画スライド数と `hidden: false` のスライド数の不一致を検出します。A4 PDF のページ数は `hidden: false` のスライド数と比べます。
- `shitate` の Sidecar（`scripts/workbench.py`・`scripts/workbench_web/`）を作り直しました。`tsuzuri` の閲覧アプリと同じく、標準ライブラリの `ThreadingHTTPServer` がビルド不要の素の JS を配り、`Content-Security-Policy`（`script-src 'self'`）・`Host` 検査・同一オリジンの JSON だけを受け付ける POST で守ります。
  - Orca 内蔵ブラウザと重なる機能（`1280px` / `390px` 表示幅切替、自由コメント入力、修正プロンプトのコピー、対象 DOM への `contenteditable` と一時 CSS の注入）を削除しました。`workbench_ui.html` と、`workbench_io.py` の節本文の書き戻し経路も削除しました。
  - v2.0 の `html-deck` はフルオーサリングモードで開きます。非破壊の Adorner Layer、スライドソーター（並べ替え・追加・複製・削除・非表示）、レイアウト切替（スロット自動対応）、選択・移動・リサイズ・回転・整列・均等配置・重なり順・グループ化・ロック、スマートガイドと間隔バッジ、テキスト編集ポータル、Bound Connectors の作成と編集、チャートのミニ表計算（TSV・CSV 貼り付け）、Fragments タイムラインとステップ再生、発表者ノート、マスターの文字サイズ編集、診断表示（セーフマージン・リフロー順・Overset）を備えます。
  - 編集は可逆な Step の Transaction として記録され、Undo / Redo（300ms 以内の連続入力は 1 つに結合）できます。人間が変えた座標や配色は `humanOverrides` に自動で記録されます。
  - 保存は SHA-256 の楽観ロックで守り、外部更新は SSE（`GET /api/events`）で通知します。未保存の変更がなければ自動で読み込み直し、あれば保存時に `409 Conflict` と 3-Way マージ結果を返します。
  - `GET /api/orca-annotations` が `orca tab annotations` の未送信注釈を取り込み、番号付きピンとして表示します。Orca CLI がない環境ではバッジを出さず、ほかの機能に影響させません。
  - 文書系 3 プレイブックと v1.0 の `html-deck` は軽量モード（`:root` トークン・テーマ切替・Orca 注釈ピン・QA・教訓登録）で開きます。
- `shitate/scripts/deck_lessons.py`（Semantic Lesson Extractor）を追加しました。保存済みの Transaction 列から、チャートの水平化・箇条書きの削減・`ly_visual_split` への切替・色トークンの調整を教訓候補として集計し、利用者が登録を押したものだけを `lessons.jsonl` に記録します。似た既存教訓は置き換えを提案します（`POST /api/lesson` の `replaceId`）。
- `shitate/scripts/import_deck_v1.py`（v1.0 の `html-deck` から v2.0 への取り込み）と `shitate/scripts/export_pptx.py`（標準ライブラリだけで PresentationML を書く `.pptx` 片方向エクスポート。図解はグループ図形、チャートは図形群、表は PowerPoint の表、ノートはノートページ）を追加しました。
- v2.0 のサンプル（`scripts/fixtures/deck-ir-sample.json`・`scripts/fixtures/html-deck-v2-sample.html`）と、単体試験・Node による画面の計算部分の試験・Playwright による Sidecar の実操作試験（`scripts/test_deck_ir.py`・`scripts/test_workbench_server.py`・`scripts/workbench_web/web_checks.cjs`）を追加しました。

## 0.20.0

### 追加・変更

- `shitate` のレスポンシブ設計（デスクトップ `1280px`・タブレット `768px`・スマホ `375px`〜`390px`）と A4 PDF 印刷設計（文書系は A4 縦、スライド系 `html-deck` は A4 横）の規範および CSS テンプレートを整備しました（`SKILL.md`・`references/base-identity.md`・`references/critique-rubric.md`・4 プレイブック）。
  - `<meta name="viewport">`、`@media screen` 限定ブレークポイント、`.table-wrap` 横スクロール／`data-label` 縦積み、`<pre>` の画面横スクロールと印刷折り返し、`thead` 各ページ再掲、`print-color-adjust: exact`、見出し孤立とカード途中分断を防ぐ改ページ規則、`html-deck` のスマホ縦流れカード切替と A4 横 1 スライド 1 ページ印刷を標準化しました。
- `shitate/scripts/probe_layout.js` と `shitate/scripts/qa_check.py` の自動 QA を拡充しました。
  - 静的検査で `viewport` メタ、`@page` の A4 サイズ・向き整合、カンマ区切りや CSS Level 4 記法を含む `screen` 未指定の上限幅メディアクエリを検知します。
  - Playwright 実行時に `desktop-1280`・`tablet-768`・`mobile-390`・`mobile-375`・`print-a4-*` の 5 ビューポートを計測し、要素のはみ出し（`html, body { overflow-x: hidden; }` 下のテキスト見切れ含む）・印刷時見切れ・非 SVG テキスト重なり・印刷時画面 UI 残存・実 A4 PDF の寸法とスライド枚数一致を検証します（`.table-wrap` 等の非 `html`/`body` 横スクロール枠内は画面表示で偽陽性にしません）。`--pdf <dir>` で生成 PDF を保存できます。
  - `orca` ドライバへフォールバックしたときは現在ビューポートのみ実測した状態として `PARTIAL_BROWSER_ONLY`（終了コード 2・未計測項目の警告付き）を返し、スマホ幅や A4 PDF 未検証のまま PASS 扱いにしない設計にしました。
- フィクスチャ `scripts/fixtures/visual-explainer-sample.html` を更新し、A4 横・スマホ対応の `scripts/fixtures/html-deck-sample.html` と単体・Playwright 結合試験（`scripts/test_shitate_scripts.py`）を追加しました。

## 0.19.0

### 追加

- `shitate` の Sidecar Workbench に、編集差分やコメントを `lessons.jsonl` へ手動登録する `POST /api/lesson` エンドポイントと UI フォームを追加しました（`scripts/workbench.py`・`scripts/workbench_ui.html`・`scripts/test_workbench_server.py`）。
  - `Origin` 検査、JSON 入力検証、`lesson_lock` による直列化、`reflexion.py` と同一のスキーマで保存し、対象の HTML ファイルは書き換えません。
  - `修正プロンプト` タブの折りたたみカードに `差分から下書き入力` ボタンを置き、`rule` 欄は空のままにして自動登録を防ぎます。登録後は `les-...` の ID をバッジ表示し、30 件を超えた場合は肥大化警告を表示します。
- `shitate/references/reflexion-protocol.md` のフロー B に Sidecar Workbench からの教訓登録手順を追記しました。

## 0.18.0

### 追加

- `shitate` に Phase 2 Sidecar Workbench（`scripts/workbench.py`・`scripts/workbench_ui.html`・`scripts/test_workbench_server.py`）を追加しました。
  - ループバック専用（`127.0.0.1` / `localhost` / `::1`）の標準ライブラリ HTTP サーバーで、`POST` 要求の `Origin` 検査と入力検証を行い、`workbench_io.write_back` で書き戻します。
  - 外部リソースを使わない単一ファイル UI に、折りたたみ可能な右インスペクタ（360px）、`1280px` / `390px` 表示幅切替、1 行 WCAG AA コントラスト表示、差分のみの `:root` トークン編集とテーマプリセット（同梱・ユーザー追加・上書き）、`data-section-id` の直接編集と節コメント、修正プロンプト出力とコピー、QA 検査結果バッジを備えました。
- `shitate/SKILL.md` と `README.md` に Sidecar Workbench の起動方法と概要を追記しました。

## 0.17.3

### 追加

- `shitate` の `scripts/reflexion.py` にサブコマンド `ingest <html-path> --name <theme> [--write] [--json]` を追加し、`references/reflexion-protocol.md` のフロー A に手順を追記しました。
  - `workbench_io.py` の `parse_root_tokens`・`contrast_ratio`・`THEME_NAME_RE` を再利用して Layer 2 の 21 トークンを抽出し、既定ではディスクに書き込まず標準出力にテーマ Markdown（または JSON）を出します。`--write` 指定時だけ `<data_dir>/themes/<name>.md` へ一時ファイル経由で保存します。
  - `:root` に Layer 2 トークンがない HTML では、最上位の `body`・`html` ルールから `--surface-page`・`--ink-primary`・`--font-body` を抽出し、不足トークンを明示します。
  - 外部 URL（`url(...)`・`@import`・外部 `<link>`/`<script>`/`<img>`）を `:root` から除外して警告し、WCAG 2.2 AA（`4.5:1`）未満のコントラスト比を警告します。

## 0.17.2

### 追加

- `shitate` に標準ライブラリのみの Sidecar HTML 解析・書き戻しモジュール `scripts/workbench_io.py` と単体・往復 QA 試験 `scripts/test_workbench_io.py` を追加しました。
  - `@media print` 内にネストした `:root` や CSS コメントを除外し、最上位の `:root` ブロックだけを書き換えます。
  - `contenteditable`・`spellcheck`・`data-wb-*` 属性および `__wb_ephemeral` / `__wb_*` の一時 `<style>`・`<script>` 要素を除去し、`HTMLParser` で void 要素・自己閉じ SVG・入れ子 `<section>` を保って `data-section-id` の内部を置き換えます。
  - `reflexion.py` 経由で同梱テーマとユーザー定義・上書きテーマを読み込み、`article[data-theme]` と `#doc-manifest` の `theme` を更新します。
  - 境界検証（トークン名・値・外部 URL・テーマ名・未知の `section_id`）と同一ディレクトリの一時ファイル経由のアトミック書き込みを備えます。

## 0.17.1

### 追加

- `shitate` に Playwright 実測用の `visual-explainer` フィクスチャ（`scripts/fixtures/visual-explainer-sample.html`）を追加し、`scripts/test_shitate_scripts.py` にデスクトップ（1280px）・モバイル（390px）の Playwright 結合試験（PASS・横溢れ検知・SVG テキスト重複検知）とフィクスチャの静的検査試験を追加しました。Playwright 未導入の環境では結合試験をスキップします。
- `shitate/SKILL.md` の Stage 4 に、`uv run --with playwright` で `qa_check.py --driver playwright` を実行する方法を追記しました。

## 0.17.0

### 追加

- **単一 HTML 資料生成スキル `shitate` を追加しました。** オフライン・印刷（`@media print`）対応の単一 HTML ファイルを、5 ステージの生成・批評・実測パイプラインで仕立てます。
  - 4 つの用途別プレイブック（`agent-dashboard`・`visual-explainer`・`decision-sheet`・`html-deck`）と、2 つのモジュラーテーマ（`editorial-quiet`・`swiss-technical`）を同梱しています。
  - 二層セマンティックトークン、`article[data-doc-type][data-theme]`、`data-section-id`、`#doc-manifest` を標準出力に含め、将来の別立て Sidecar Workbench から安全に読み書きできる契約を整えました。
  - `scripts/probe_layout.js` と `scripts/qa_check.py` により、Orca 内蔵ブラウザ・Playwright・静的検査の差し替え可能な Fail-Closed 視覚 QA を提供します。
  - `scripts/reflexion.py` により、`~/.config/oboro/shitate/`（または `SHITATE_DATA_DIR` / `oboro_config.py` の `shitate.data_dir`）配下の追加テーマ重ね合わせと教訓（`lessons.jsonl`）の蓄積・剪定を扱います。
- `setup-oboro` と `oboro/scripts/oboro_config.py` に任意キー `shitate.data_dir` を追加しました。

## 0.16.0

### 追加

- **kataribe で、坂本アヒル氏の「春日部つむぎ立ち絵素材 3.0」を使えるようにしました。** 定義は `characters/tsumugi3.json` です。公式立ち絵 v2.0 の定義も残し、両方を置いたときは 3.0 を使います。
  - 1人の話者が、素材の版ごとに定義を持てるようにしました（同じ `speaker`、別の `id`、`edition`、`priority`）。素材（ZIP か PSD）が置いてある版のうち、`priority` の最も大きい版を使います。どの版もなければ、`priority` の最も大きい版の入手方法を示します。
  - `kataribe assets` は、版が複数ある話者を版ごとに1行で出し、使う版に「（この版を使います）」と付けます。
  - 左右反転して描く立ち絵では、PSDTool の「名前:flipx」のレイヤーを「名前」の代わりに使います。春日部つむぎ 3.0 のサイドテールとほくろが、反転しても同じ側に出ます。

## 0.15.0

### 互換性のない変更

- **kataribe の既定の置き場をなくしました。** 成果物と立ち絵素材は、oboro の設定ファイルの `kataribe.output_dir`（ルート）の下だけに置きます。成果物は `<ルート>/<プロジェクトのディレクトリ名>-<パスから作る8文字>`、素材は `<ルート>/assets/`（と直下）です。
  - これまでは、設定がない端末の成果物は `<project>/out`、素材は `~/Movies/kataribe/assets` と `~/Movies/kataribe` の直下で、置き場が分かれていました。どちらの既定もなくしました。
  - 設定もコマンドの `--out` もなければ、`build`・`slides`・`shoot`・`verify`・`layout`・`mp4` は推測で出力せず、終了コード 1 で止まります。止まるときは、`/setup-oboro` で `kataribe.output_dir` を書く方法と、`--out` を付ける方法を示します。
  - `kataribe assets` は止まりません。最後の行が `置き場: 未設定です。…` になり、設定の方法を示します。
  - 素材だけを変える上書き（`KATARIBE_CHAR_SOURCES`、`kataribe.char_sources`）は、これまでどおり使えます。成果物と素材が分かれると、`kataribe assets` の最後の行が警告します。
- **以前の既定 `<project>/out` は使いません。** 読みも変えもしません。`<project>/out` に `video.html` か `slides.pptx` があると、次の案内を出します。
  - 設定があるとき：新しい出力先に出し、新しい出力先と、移す `mv` のコマンドを警告します。
  - 設定がなく止まるとき：止まる理由に続けて、`<project>/out` に成果物があることと、`--out <project>/out` で使い続けられることを示します。
- **kataribe の立ち絵のキャッシュをなくしました。** `build` と `slides` は、実行のたびに素材の ZIP か PSD から台本で使うレイヤーだけを一時ディレクトリに書き出し、埋め込んだら消します。
  - 素材は置いたままにしてください。これまでの「一度キャッシュに入れば素材は消してよい」はなくなりました。素材がないと、`build` と `slides` は失敗します。
  - `~/.cache/kataribe/characters` は使いません。環境変数 `KATARIBE_CHAR_CACHE` もなくしました。`kataribe assets` の状態から `キャッシュ済み` をなくしました（`zip あり`・`PSD あり`・`素材なし`）。
  - 既存の `~/.cache/kataribe/characters` は、ツールが消しません。不要なら、移行の手順の 6 で利用者が消します。
  - `build` と `slides` は、話者 1 人あたり、実行のたびに 0.14〜0.39 秒長くなります（実物の 5 話者の素材での計測。これまでは 1 回目に 0.40〜0.88 秒かかり、2 回目からはキャッシュで 0.001 秒でした）。
  - 音声のキャッシュ（`~/.cache/kataribe/tts`）は変わりません。
- **`kataribe assets` の最後の行。** `出力先の既定: …` をやめました。成果物と素材の置き場を両方示す `置き場: …` か、分かれているときの `警告: 成果物と立ち絵素材の置き場が分かれています。…` か、未設定のときの `置き場: 未設定です。…` のどれかになります。
- **`出力先: …` の行。** `--out` を付けないときは、標準エラーに毎回出します。

### 移行の手順

ツールは、既存の成果物と立ち絵素材を移しません。

1. `/setup-oboro` を実行して、ルートを決めて `kataribe.output_dir` に書きます。setup-oboro は、今ある素材（`~/Movies/kataribe` など）と成果物（`<project>/out` など）を探して根拠に示します。根拠がなければ既定を書かず、候補を示して尋ねます。
2. 立ち絵素材を、ZIP か PSD のまま `<ルート>/assets/` に置き、置いたままにします。これまでの既定の `~/Movies/kataribe/assets` に置いていて、ルートを `~/Movies/kataribe` にしたなら、そのままで読めます。以前の版でキャッシュに入れたあと素材を消していたら、`kataribe assets` が `素材なし` の話者に示す配布元から入手し直して置きます。
3. 成果物は、設定を書いたあとに `--out` を付けずに `build` などを実行すると、警告に新しい出力先と `mv` のコマンドが出ます。新しい出力先がまだないうちに、そのコマンドで移します。
4. 移さずに使い続けるときは、各コマンドに `--out <project>/out` を付けます。設定を書かなくても、この方法で作れます。
5. 素材を `KATARIBE_CHAR_SOURCES` や `kataribe.char_sources` でルートの外に置いているときは、`kataribe assets` の最後の行の警告で場所を確かめます。そろえるなら、素材を `<ルート>/assets/` に移して上書きを外します。
6. 不要になった立ち絵のキャッシュを消します。`kataribe assets` で使う話者が `zip あり` か `PSD あり` になっていることを確かめてから、`rm -rf ~/.cache/kataribe/characters` を実行します。`KATARIBE_CHAR_CACHE` で別の場所にしていたときは、その場所を消し、シェルの設定からこの変数を外します。音声のキャッシュ `~/.cache/kataribe/tts` は消しません。

### そのほか

- kataribe：成果物と立ち絵素材の置き場を、1 つの関数（`kataribe.output.places`）で決めるようにしました。`build`・`slides`・`shoot`・`verify`・`layout`・`mp4`・`assets` が同じ結果を使います。
- setup-oboro：`kataribe.output_dir` を常に候補にします。成果物と素材が分かれている端末では、分かれていることとそれぞれの場所を根拠として示します。根拠のない端末では既定を書かず、尋ねます。
- eval `kataribe--pptx`：setup.sh は、立ち絵のキャッシュの代わりに、この端末に置いてある素材の ZIP と PSD を作業ディレクトリの `kataribe/assets/` に写し、隔離した HOME の設定ファイルに作業ディレクトリの下の `kataribe.output_dir` を書きます。採点は `sky/out/` と `kataribe/sky-<8文字>/` の両方の `*.pptx` を受け付けます。
