---
name: shitate
description: "オフライン・レスポンシブ・A4 PDF 印刷対応の単一HTML資料を仕立てる。AI作業結果の確認ダッシュボード、仕組み・設計の1ページ図解、比較・意思決定シート、発表用HTMLスライドの作成、および参考資料からのテーマ抽出や修正フィードバックの反映に使う。React等のWebアプリ開発、複数ファイル構成のサイト構築、音声付き解説動画（kataribe）には使わない。"
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/qa_check.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/reflexion.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/workbench.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/compile_deck.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/deck_patch.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/import_deck_v1.py" *) Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/export_pptx.py" *) Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/oboro_config.py" get shitate.data_dir)
---

# shitate

オフライン完結・スマホ幅対応のレスポンシブ表示・A4 PDF 印刷（文書系は A4 縦、スライド系は A4 横）を両立する単一 HTML ファイルで、用途に合った資料を仕立てる。内容の確定と見た目の適用を分け、独立批評とブラウザ実測（Fail-Closed）を通して崩れのない成果物を出力する。

`<スキルディレクトリ>` は `${CLAUDE_SKILL_DIR}` とする。参照ファイル内では変数が展開されないため、コマンド実行時はこのパスを使う。

## モード分岐（Routing）

依頼の主目的に応じて 1 つのルートを選び、対応する参照ファイルだけを読む。

| 用途・依頼 | 読むファイル | 既定テーマ |
| --- | --- | --- |
| AI 作業結果の確認ダッシュボード・レビュー画面 | [references/playbooks/agent-dashboard.md](references/playbooks/agent-dashboard.md) | `swiss-technical` |
| 仕組み・設計の 1 ページ図解解説、長文 Markdown の資料化 | [references/playbooks/visual-explainer.md](references/playbooks/visual-explainer.md) | `editorial-quiet` |
| 比較・意思決定シート・設計案の比較整理 | [references/playbooks/decision-sheet.md](references/playbooks/decision-sheet.md) | `editorial-quiet` |
| プレゼン・発表用 HTML スライド（16:9・キーボード操作・Deck IR v2.0） | [references/playbooks/html-deck.md](references/playbooks/html-deck.md) | `editorial-quiet` |
| 参考 HTML・画像からのテーマ抽出、または前回出力への修正フィードバック蓄積 | [references/reflexion-protocol.md](references/reflexion-protocol.md) | — |

複数の要素が混ざる依頼では主目的のプレイブックを 1 つ選び、補助要素（例：`visual-explainer` 内に比較表を含める）を Stage 1 のドラフトへ明記する。参考資料の取り込みやフィードバック記録だけの依頼は [references/reflexion-protocol.md](references/reflexion-protocol.md) の手順だけを実行して完了する。

## 5 ステージ生成パイプライン

資料を生成するときは Stage 0 から Stage 4 を順に実行し、各ステージの完了条件を満たしてから次へ進む。

### Stage 0: Route & Context

1. モード分岐表から用途プレイブックを 1 つ選び、そのファイルを読む。
2. テーマを決める。ユーザー指定があればそれを使い、未指定ならプレイブックの既定テーマ（`editorial-quiet` または `swiss-technical`）を使う。
3. 次のコマンドで利用可能なテーマと、同用途の過去教訓（最大 5 件）を取得する。
   ```sh
   python3 "${CLAUDE_SKILL_DIR}/scripts/reflexion.py" themes
   python3 "${CLAUDE_SKILL_DIR}/scripts/reflexion.py" lessons --playbook <playbook> --limit 5
   ```
4. 選んだテーマ定義を読み込む（ユーザー側 `~/.config/oboro/shitate/themes/<theme>.md` があればそちらが同梱の [references/themes/](references/themes/) を上書きする）。
5. 出力先を決める（下の「保存先」に従う）。

**完了条件：** プレイブック、テーマ定義、過去教訓（0 件含む）、保存先がすべて確定している。

### Stage 1: Content Draft（内容と表現の分離）

HTML や CSS を書き始める前に、作業メモとして次の 4 点を確定する。厳格な YAML スキーマは強制しない。

1. **読者と結論**：誰が読み、何を理解・判断できれば完了かを 1〜2 文で書く。
2. **セクション骨格**：各節の ID（`sec-01` 連番）、見出し、役割（結論・指標・図解・比較・手順・留保など）を並べる。
3. **変換境界（Fidelity Contract）**：元資料の数値・条件・制約・出典・留保事項を箇条書きで固定し、省略・丸め・推測追加をしない境界を引く。元資料にない数値や事実を作らない。
4. **図解・表への割り当て**：テキストの壁を避け、SVG 図解・比較表・コード契約・KPI 格子へ落とす箇所を決める。

**完了条件：** 4 点が揃い、元資料にある必須の数値・前提・制約が漏れなく割り当てられている。

### Stage 2: Design Binding（二層 Semantic Design Tokens）

1. [references/base-identity.md](references/base-identity.md)（Layer 1：不変ベース、JLREQ 日本語組版、スマホ幅を含むレスポンシブ設計、A4 `@page`・`@media print`、インライン SVG 規則、Sidecar DOM・マニフェスト契約）を読む。
2. Stage 0 で選んだテーマ定義（Layer 2：セマンティックトークン上書きとテーマ固有の組版規則）を `:root` に適用する。
3. コンポーネント CSS およびインライン SVG の色はすべて `var(--*)` を参照し、ハードコード hex 色を残さない。外部 CDN・外部 Web フォント・外部 JS/CSS URL への依存をゼロにする。
4. `<meta name="viewport" content="width=device-width, initial-scale=1.0">`、`@media screen` に限定したタブレット・スマホ用ブレークポイント、および用途に合った `@page`（文書系は `A4 portrait`、`html-deck` は `A4 landscape`）と `@media print` を組み込み、決めた保存先へ単一 HTML ファイルを書き出す。

`html-deck` だけは手順 3〜4 の HTML・CSS を書かない。Deck IR v2.0 の JSON を書き、`compile_deck.py` で単一 HTML を作る（[references/playbooks/html-deck.md](references/playbooks/html-deck.md)）。既存の v2.0 `html-deck` を直すときは HTML 全文を書き直さず、IR パッチを `deck_patch.py` で適用する。人間が Sidecar で調整した座標や配色は、AI のパッチから保護される。

**完了条件：** 外部リソース依存ゼロ、Layer 1 + Layer 2 トークン契約・レスポンシブ／A4 印刷契約・`article[data-doc-type][data-theme]`・`data-section-id`・`#doc-manifest` をすべて満たした単一 HTML が保存されている。`html-deck` では、加えて `#deck-ir` と `irSha256` が一致している。

### Stage 3: Evaluator-Optimizer Critique（独立批評ループ）

1. [references/critique-rubric.md](references/critique-rubric.md) を読み、生成直後の自己バイアスを避けるため独立した批評ロール（可能なら別サブエージェント、単独実行時は明示的な批評パス）で 5 軸を採点する。
2. 致命・重大指摘が出た箇所だけを修正する。修正は最大 2 周で打ち切る。

**完了条件：** 5 軸すべてに致命・重大指摘が残っていない（または 2 周終了時点で残課題を明記できる）。

### Stage 4: Fail-Closed Visual QA（実ブラウザ実測）

1. 次のコマンドで実ブラウザ計測を実行する。
   ```sh
   python3 "${CLAUDE_SKILL_DIR}/scripts/qa_check.py" <html-path> --driver auto
   ```
   `--driver` は環境に応じて `playwright` / `orca` / `static` へ明示切替できる。Playwright ドライバはデスクトップ（`1280px`）、タブレット（`768px`）、スマホ（`390px`・`375px`）の各画面幅に加え、`@media print` エミュレーション（A4 縦または A4 横の印刷領域幅）と実 A4 PDF レンダリング（用紙サイズ・向き・スライド枚数一致）まで自動検証する。生成 PDF を保存したいときは `--pdf <dir>`、画面ごとのスクリーンショットを保存したいときは `--screenshot <dir>` を付ける。Playwright 未導入の環境で Chromium 実測する場合は、`uv run --with playwright python3 "${CLAUDE_SKILL_DIR}/scripts/qa_check.py" <html-path> --driver playwright` を実行する（初回のみ `uv run --with playwright playwright install chromium-headless-shell` が必要）。
2. 計測結果（終了コード・JSON 出力）を確認する。
   - `html-deck` v2.0 では、上記に加えて `#deck-ir` のスキーマ検証、`irSha256` の一致、編集用属性（`data-wb-*`・`contenteditable`・`#__wb_*`）の残留ゼロ、テキスト・表・KPI カード単位の Overset ゼロ、印刷時の全 Fragments 表示、PDF ページ数と `hidden: false` のスライド数の一致が検査される。
   - 終了コード `0`（`verdict: "PASS"`）：Playwright によりすべての不変条件（デスクトップ・タブレット・スマホ幅および A4 印刷幅での横はみ出し・要素見切れ・テキスト重なりゼロ、極小文字ゼロ、コントラスト比 4.5:1 以上、外部 URL ゼロ、SVG テキスト重複・枠外・親 `<rect>` 接触ゼロ、`viewport` メタタグ、`@page` A4 向き整合、実 PDF 寸法・枚数整合、Sidecar 契約、CSS/SVG ハードコード色ゼロ）を通過した。
   - 終了コード `1`（`verdict: "FAIL"`）：違反項目を修正するため Stage 2 へ戻り、再計測する（最大 2 周）。修正できない違反が残る場合は完了扱いにせず、未解決項目を報告して止める。
   - 終了コード `2`（`verdict: "PARTIAL_BROWSER_ONLY"` または `"UNVERIFIED_STATIC_ONLY"`）：`orca` による現在ビューポートのみの実測（スマホ幅・A4 印刷・実 PDF 未計測）、または静的検査だけを通過した状態である。**未計測の検証範囲を出力報告へ明記し、完全 PASS 扱いにはしない。**

**完了条件：** `qa_check.py` が実行され、PASS 結果（または一部未検証時の `PARTIAL_BROWSER_ONLY` / `UNVERIFIED_STATIC_ONLY` と未検証項目）を報告できる状態になっている。

## Sidecar（任意・GUI 調整）

生成済みの HTML は、ローカルループバック専用の Sidecar でブラウザから調整できる。閲覧・端末幅の切替・PDF 保存・レビュー注釈は Orca 内蔵ブラウザ（`orca viewport`・`orca pdf`・`orca tab annotations`）で行い、Sidecar はそれと重なる機能を持たない。

```sh
python3 "${CLAUDE_SKILL_DIR}/scripts/workbench.py" <html-path> --qa-driver auto
```

対象 HTML の種類に応じて、次の 2 つのモードが自動で選ばれる。

- **フルオーサリング（v2.0 の `html-deck`）**：スライドソーター（並べ替え・追加・複製・削除・非表示）、レイアウト切替（スロットへ自動再配置）、ステージ上の選択・移動・リサイズ・回転・整列・均等配置・重なり順・グループ化・ロック、スマートガイド、テキスト編集、Bound Connectors、チャートのミニ表計算（TSV・CSV の貼り付け）、Fragments と発表者ノート、Undo / Redo、`.pptx` 書き出しを扱う。編集はすべて Deck IR への Transaction として記録され、保存時に `compile_deck.py` で単一 HTML が作り直される。
- **軽量モード（文書系 3 プレイブックと v1.0 の `html-deck`）**：`:root` トークンとテーマ切替、Orca 注釈ピン、QA、教訓登録を扱う。本文の直接編集はしない。

編集 UI（選択枠・ハンドル・ガイド・注釈ピン）は成果物と別のレイヤーに描かれるため、成果物へ編集用の属性やスタイルは書かれない。保存は SHA-256 の楽観ロックで守られ、AI などが同じファイルを外部で更新していたときは 3-Way マージされる。重ならない変更は自動で統合され、同じ要素の同じプロパティが衝突したときだけ、利用者が採用する側を選ぶ。「教訓候補」は保存済みの編集傾向から判断規則の下書きを作り、利用者が「登録」を押したものだけが `lessons.jsonl` に記録される。`--host` はループバック（`127.0.0.1` / `localhost` / `::1`）のみ受け付け、`POST` は同一オリジンの JSON だけ許可する。

## 保存先

次の順に見て、一意に決まった時点で止める。既存の別ファイルを無断で上書きしない。

1. ユーザーが今回指定したパス。
2. 作業中のリポジトリ・ディレクトリの指示ファイル（`AGENTS.md` 等）が決めた置き場。
3. 指定がなければ、現在の作業ディレクトリ直下（または元資料と同じディレクトリ）に `<slug>.html` として書き出す。書き込めない場所（読み取り専用など）なら推測で別場所へ書かず、保存先を尋ねる。

自己改善データ（追加テーマ・参考資料メモ・教訓）の置き場は、環境変数 `SHITATE_DATA_DIR`、`oboro_config.py get shitate.data_dir`、既定の `~/.config/oboro/shitate` の順で解決される。

## 完了時の報告

出力完了時は、次の 5 点を簡潔に報告する。

- 保存先パス（クリック可能なリンク）
- 使用したプレイブックとテーマ名
- 適用した過去教訓の件数（該当があれば要約）
- Stage 3 批評での主な修正点（あれば）
- Stage 4 `qa_check.py` の使用ドライバ、判定（`PASS` / `PARTIAL_BROWSER_ONLY` / `UNVERIFIED_STATIC_ONLY`）、主要実測値（デスクトップ・スマホ幅・A4 印刷幅のはみ出し、コントラスト比、SVG 問題件数、A4 PDF ページ数と向き。`html-deck` ではテキスト・表・KPI カードの Overset 件数と `irSha256` の一致）
