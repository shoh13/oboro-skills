# oboro-skills

shoh13 の自作エージェントスキルを 1 つのプラグイン `oboro` にまとめたリポジトリです。Claude Code と Codex の両方のマーケットプレイス形式を持っています。

## 中身

`oboro/skills/` に 11 件あります。

- 16 件は、2026-11-19 に Notion の `[DB]スキル v2` の `original` パックから移しました。本文と補助ファイルはパックのままで、frontmatter だけを書き直しています（2026-11-28 に、Notion の描画の残りと v2 の DB にしかない記述を本文から外しました。`docs/sources.md`）。`notion_page_id` を外し、v2 の `user-invocable` と `disable-model-invocation` の値を frontmatter に移しました。このうち discussion-synthesis は、2026-11-28 に summarize-slack-conversation の `references/構造化の規則.md` に移し、同じ日に summarize-slack-conversation ごと Notion のスキルに移しました。workflow-router と notion-slide-layout は 2026-11-28 に、solution-review と doc-state-machine は 2026-11-29 に、持ち主の判断で外しました。artifact-destination は 2026-11-29 に、規則を呼ぶ側のスキルに移して外しました。
- 5 件（apply-research-to-project、evidence-research、format-project-page、gas-typescript、summarize-technical-discussion）は、2026-11-25 に同じやり方で戻しました。同じ日に戻した ja-lint-register は 2026-11-26 に、format-project-page と summarize-technical-discussion は 2026-11-28 に、gas-typescript は 2026-11-29 に、持ち主の判断で外しました。
- evidence-research は 2026-12-05 に、必要最小限を guided-setup に折り込んで、持ち主の判断で外しました。
- resolving-merge-conflicts（mattpocock/skills から消えたスキルを書き直したもの）は、2026-11-25 に足し、2026-11-29 に持ち主の判断で外しました。
- setup-oboro は 2026-11-28 に足した自作のスキルで、端末ごとの設定ファイルを書きます（下の「端末ごとの設定」）。
- shitate は 2026-12-21 に足した自作のスキルで、オフライン・印刷対応の単一 HTML 資料を 4 用途プレイブックと 2 モジュラーテーマ（`editorial-quiet`・`swiss-technical`）で仕立てます。発表スライド（`html-deck`）は Deck IR v2.0 の JSON から決定的コンパイラで作り、`scripts/workbench.py` の Sidecar（ローカル HTTP・ビルド不要の画面）でスライドの構造・図形・コネクタ・チャート・Fragments を直接編集できます。文書系の資料は `:root` トークンとテーマを調整でき、どちらも編集 UI を成果物に残しません。

外部のスキルの出どころと、このリポジトリから外したもの（k16shikano さんの 2 件、ja-lint-register、2026-11-28 の 6 件、2026-11-29 の 5 件）は `docs/sources.md` にあります。

## 入れ方

持ち主の Claude Code（2026-11-26）と Codex に入っています。入れ方は次のとおりです。

ユーザーが名前で呼ぶスキル（frontmatter に `disable-model-invocation: true` があるもの）は、Codex では `agents/openai.yaml` の `allow_implicit_invocation: false` で一覧から外してあります。Codex では `$kataribe` のように名前で呼びます。

```sh
claude plugin marketplace add shoh13/oboro-skills
claude plugin install oboro@oboro-skills

codex plugin marketplace add shoh13/oboro-skills
codex plugin add oboro@oboro-skills
```

## 端末ごとの設定

端末によって違うパス（org-roam のノートの置き場など）は、スキルに書かず、リポジトリの外の設定ファイルに置きます。

- 場所は `~/.config/oboro/config.toml`（環境変数 `OBORO_CONFIG` があればそのパス）。
- `/setup-oboro`（Codex では `$setup-oboro`）が端末を調べ、確かめてから書きます。パスと名前だけを書き、秘密の値は書きません。各キーの上には、意味と使うスキルをコメントで書きます。
- これを読むのは、org-file-conventions（`[org]`）、adr-recorder（`[destination]`）、kataribe（`[kataribe]`）、shitate（`[shitate]`）です。
- 値がないときの動きはスキルごとに違います。org-file-conventions は、決まったパスを読みに行かずに、設定するか尋ねます。adr-recorder は、指示ファイルやルールのページが示す保存先を先に使い、設定はそれがない端末の既定にだけ使います。どちらもなければ、これまでどおり尋ねます。kataribe は、成果物と立ち絵素材を 1 つのルート（`kataribe.output_dir`）の下に置きます。既定のルートはなく、設定もコマンドの `--out` もなければ、出力するコマンドは止まって設定の方法を示します。成果物は `<ルート>/<プロジェクトのディレクトリ名>-<パスから作る8文字>`（名前の同じ別のプロジェクトが互いの成果物を上書きしないように、絶対パスから作る識別子を足す）、立ち絵素材は `<ルート>/assets/`（と直下）です。コマンドの `--out` は成果物だけを、`KATARIBE_CHAR_SOURCES` と `kataribe.char_sources`（互換用の任意上書き）は素材だけを変えます。素材だけを変えて置き場が分かれると、`kataribe assets` が警告します。

## 変えるとき

`oboro/` を変えたら、`oboro/.claude-plugin/plugin.json` と `oboro/.codex-plugin/plugin.json` の `version` を同じ値に上げます。上げないと、入れてある写しが更新されません（CI の plugin-version が確かめます）。

## 評価

`oboro/evals/` に、`claude plugin eval` のケースが 23 件あります。名前は `<スキル>--<場面>` です。

- 各スキルの「検証」節と、これまでの実験の場面（S1、S3、S5、C1 など）から作りました。採点は、使う人に見える結果（書く前に確かめたか、両方の意図を残したか、太字の前後に空白があるか、など）にしています。
- 採点の `fired` はスキルが起動したか、`fmt-` で始まるものはスキル自身のファイル形式を見ます。どちらも点数には入れません。
- ユーザーが名前で呼ぶスキルの 12 件のケースには、同じ依頼を名前なしで書いた `prompt.plain.md` があります。

スキル 1 件ずつの上積みは、`scripts/eval_uplift.py` で、全部入りのプラグインと、その 1 件だけを外したプラグインを比べて測ります。`claude plugin eval` の標準の比較はプラグインごと外すので、10 件の差がまとめて出てしまうためです。

```sh
python3 scripts/eval_uplift.py run <出力先> --skills adr-recorder   # 全部入りと 1 件抜きを 3 回ずつ
python3 scripts/eval_uplift.py table <出力先>                       # 点の表
python3 scripts/eval_uplift.py listing <出力先>                     # スキルの一覧が毎回の文脈に足すトークン
python3 scripts/eval_uplift.py owner <出力先>                       # 持ち主の環境の回帰（P1）
```

- 1 回ごとにモデルが走るので、費用がかかります。`--budget`（既定は USD 200）に達すると、次の実行を始めません。
- 評価の実行は、ほかのセッションと同じアカウントの利用枠（5 時間と 7 日）を使います。1 回ごとに別の `claude plugin eval` を走らせ、終わるたびに保存します。5 時間の枠が `--stop-at`（既定は 80%）に、7 日の枠が `--stop-at-weekly`（既定は `--stop-at` と同じ）に達すると、新しい回を始めずに止まります（終了コード 3）。枠が戻ったら、同じ出力先に `--fill` を付けて走らせると、ケースごとに足りない回だけを走らせます。表は、各ケース・各腕の先に始まった `--runs` 回だけを使います。同じ `--tag` でもう一度 `--fill` しても、回の番号は既存の続きから振るので、前の結果を上書きしません。
- 走らせるケースは `--cases`（名前かグロブをカンマで区切る）で絞れます。指定しないと、`--skills` のスキルのケースをすべて走らせます。
- 測り方の不具合で無効にする回は、出力先の `excluded.jsonl` に `{"case", "src", "reason"}`（`src` は結果の JSON）で書きます。`{"case", "arm", "tag", "reason"}` と書いた行は、次の `run` と `owner` が、そのときまでに記録された回の `src` の行に書き換えます。同じタグで `--fill` した新しい回は無効になりません。
- `python3 scripts/check_fill.py` が、モデルを使わずに、`--fill`、無効にした回の取り直し、費用の台帳、7 日の枠での停止を確かめます。
- 出力先には実行の記録が残るので、リポジトリの外に置きます。報告は `--no-publish` で手元にだけ残します。
- `owner` は `claude plugin eval` の外で走ります。持ち主の `~/.claude/CLAUDE.md` の「Notion の共有コンテキスト」の節を実行時に読み、Notion は読み取りの 3 つのツールだけを許して、ほかの MCP のツールはすべて外します。

## License

このリポジトリに含まれるオリジナルのコード・スキル定義・ドキュメントは [MIT License](./LICENSE) で提供します。

立ち絵・音声（VOICEVOX 等）・同梱アイコン（[Lucide](oboro/skills/kataribe/src/kataribe/player/icons/LICENSE)）・外部ツールや依存パッケージなどの第三者素材は本ライセンスの対象外であり、それぞれの権利者が定める利用規約・ライセンスに従います。適用範囲と第三者由来コンポーネントの帰属表記は [NOTICE](./NOTICE)、`kataribe` で扱うキャラクター素材・音声の利用条件は [oboro/skills/kataribe/README.md](oboro/skills/kataribe/README.md#利用条件) を参照してください。
