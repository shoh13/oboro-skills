# Self-Improvement & Reflexion Protocol（自己改善ループ手順）

`shitate` のデザイン品質を継続的に高めるための 2 つのサブフロー（外部参考資料の取り込み／修正フィードバックの蓄積）と、指示肥大化（Instruction Bloat）を防ぐ剪定ルールを定める。

データ保存先の優先順位は次のとおり（既定は `~/.config/oboro/shitate/`）。
1. 環境変数 `SHITATE_DATA_DIR`
2. `oboro_config.py get shitate.data_dir`
3. `~/.config/oboro/shitate/`

ディレクトリ構成：
```text
<data_dir>/
├── themes/          # 同名なら同梱テーマを上書き、新名なら追加テーマとして利用
├── references/      # 外部資料から抽出したデザイン原則メモ（*.md）
└── lessons.jsonl    # 用途別の修正フィードバック（Episodic Reflexion）
```

---

## フロー A: 外部参考資料の取り込み（`/ingest` 相当）

ユーザーから良い HTML ファイル、URL の保存済み HTML、またはスクリーンショット画像が渡され、「この雰囲気をテーマとして取り込みたい」「レイアウトの学びを残したい」と依頼されたときに実行する。

1. **自動抽出（HTML ファイルが渡された場合）**：
   まず次のコマンドで `:root` の Layer 2 トークン（ない場合は `body`/`html` の基本スタイル）を抽出し、プレビューする。`--write` を付けない限りファイルは作成されない。
   ```sh
   python3 "${CLAUDE_SKILL_DIR}/scripts/reflexion.py" ingest <html-path> --name <theme-name>
   ```
   JSON 形式で結果と不足トークン・除外 URL を受け取るときは `--json` を付け、問題なければ `--write` で `<data_dir>/themes/<theme-name>.md` へ保存する。
   ```sh
   python3 "${CLAUDE_SKILL_DIR}/scripts/reflexion.py" ingest <html-path> --name <theme-name> --write
   ```
   抽出時に外部 URL（`http://`・`https://`・`//` の `url(...)`・`@import`・外部 `<link>`/`<script>`/`<img>`）は `:root` 定義から除外され、`excluded_external_urls` と警告に表示される。コントラスト比が WCAG 2.2 AA（`4.5:1`）未満の組み合わせと不足トークンも警告される。
2. **補完と観察**（画像入力や不足トークンがある場合、曖昧な形容詞ではなく測定値と構造で補う）：
   - 配色：ページ面・カード面・本文・補助文・アクセント・警告・罫線の hex 値とコントラスト比（WCAG 2.2 AA `4.5:1` 未満なら AA 準拠へ補正する）。
   - タイポグラフィ：見出し／本文／等幅の書体傾向、サイズ比、行間、字間。
   - 骨格と余白：カラム構成、余白スケール、角丸、線の太さ（1px 罫線・左ライン・面分離など）。
   - 採らない要素：外部 Web フォント依存・過剰な影・印刷崩れ要因など、Layer 1 契約に反する要素を明示的に除外する。
3. **保存形態を決める**：
   - 差し替え可能なテーマとして使う → `<data_dir>/themes/<theme-name>.md` に、Layer 2 トークン表（21 トークン）・テーマ固有 CSS ルール・適用指針の形式で保存する。
   - 特定パーツや組版の原則メモとして残す → `<data_dir>/references/<slug>.md` に保存する。
4. **反映確認**：
   ```sh
   python3 "${CLAUDE_SKILL_DIR}/scripts/reflexion.py" themes
   ```
   新しいテーマ（または上書きテーマ）が一覧に表示されることを確認し、抽出したトークン、不足トークン、コントラスト警告、除外した外部要素をユーザーへ報告する。

---

## フロー B: 修正フィードバックの蓄積（Episodic Reflexion）

生成済み HTML に対してユーザーから修正指示（「表の余白を広げて」「結論を先頭カードにせず罫線リストにして」など）が入ったあと、今後も同じ好みを活かしたい場合に実行する。**毎回無断で記録せず、再利用価値があるルールか確認してから記録する。**

1. 修正内容を次の構造へ抽象化する（個別案件の固有名詞を残さず、次回判断できるルールにする）：
   - `playbook`：`agent-dashboard` / `visual-explainer` / `decision-sheet` / `html-deck` / `all`
   - `theme`：特定テーマ向けならテーマ名、共通なら `all`
   - `trigger`：どんな場面で起きる問題か
   - `before`：避ける表現・構造
   - `after`：採用する表現・構造
   - `rule`：次回 Stage 1〜2 で守る 1 文の判断規則
2. コマンドで 1 レコード追記する：
   ```sh
   python3 "${CLAUDE_SKILL_DIR}/scripts/reflexion.py" add-lesson \
     --playbook visual-explainer \
     --theme all \
     --trigger "比較表の軸列で日本語見出しが1文字折り返されるとき" \
     --before "軸列幅を自動配分にする" \
     --after "軸列に width: 21% と min-width: 9rem を指定する" \
     --rule "比較表の先頭軸列は 20〜24% 幅を明示し、日本語ラベルの1文字折り返しを防ぐ"
   ```
3. 記録した ID とルールを短く報告する。

Sidecar（`scripts/workbench.py`）の「教訓候補」からも追記できる。保存済みの Transaction 列から、次の編集傾向が候補として集計される。

- 2 枚以上のチャートを `bar` から `bar-horizontal` へ変えた
- 2 枚以上のスライドで箇条書きを減らした、または `autoFit: shrink-text` にした
- `ly_statement` / `ly_two_column` から `ly_visual_split` へ切り替えた
- `:root` の色トークンを変えた（コントラスト比を併記する）

候補は下書きで、自動登録はされない。利用者が `trigger`・`before`・`after`・`rule` を確認して「登録」を押したものだけが記録される。同じ趣旨の既存教訓があるときは、置き換え（既存 ID の削除と新規登録）が提案される。

---

## 肥大化対策と剪定ルール（Anti-Bloat）

教訓を無制限に読み込むと文脈を圧迫し、過去の用途の品質を壊す。次の 3 規則で件数と鮮度を保つ。

1. **読み込み上限**：Stage 0 で `reflexion.py lessons --playbook <playbook> --limit 5` を使い、同用途（および `all`）の新しい教訓を最大 5 件だけ読み込む。
2. **重複防止**：`add-lesson` 前に `reflexion.py lessons --playbook <playbook> --limit 20` で既存教訓を確認し、同じ趣旨の古い教訓があれば `reflexion.py prune --id <old-id>` で置き換える。
3. **定期剪定と昇格**：
   - `reflexion.py stats` で総件数が 30 件を超えたとき、または矛盾する教訓を見つけたときはユーザーへ棚卸しを提案する。
   - どの用途でも常に守るべき普遍ルールになった教訓は、`base-identity.md` やテーマ定義へ昇格させ、`lessons.jsonl` からは削除する。
   - 昇格・大規模改定のあとは `oboro/evals/shitate--*` の代表ケースで品質低下がないか検証する。
