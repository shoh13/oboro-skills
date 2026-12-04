# 出どころの調査（2026-11-19）

仕分けで「元ネタがあったはず」とメモした 5 件を調べた結果です。

| スキル | 判定 | 出どころ | 根拠 |
| --- | --- | --- | --- |
| cognitive-rhythm-writing | 外部（ほぼそのまま） | Keiichiro Shikano（k16shikano）の gist `eb2929f13ed19c97188393d297be8432`。Unlicense。takuan-osho/ccmarketplace の `plugins/cognitive-rhythm-writing` に再配布されている | ccmarketplace 版（85bdfa9）と本文の行の一致率 0.97。違いは、併用スキルへの参照が Notion のメンションになっている点と、太字が 1 か所外れている点だけ |
| japanese-tech-writing | 外部（ほぼそのまま、1 規則追加） | 同じく k16shikano の gist `fd287c3133457c4fd8f5601d34aa817d`。Unlicense。ccmarketplace の `plugins/japanese-tech-writing` | 一致率 0.89。違いの多くは Notion の描画による `<p>` の混入、記号の全角化、太字の欠落。中身の違いは「イ形容詞＋です」の規則が 1 つ足されていること。この規則は gist の後の版にあるもので、持ち主の追加ではなかった（下の「k16shikano の 2 件の扱い」） |
| guided-setup | 外部由来の派生 | mattpocock/skills の `skills/engineering/wizard`（MIT）から、手動セットアップの責務を切り出したもの | Notion v2 の出典欄「既存 wizard の手動セットアップ責務を Phase 9 合成 Contract に基づき抽出」。抽出元の wizard は mattpocock 由来 |
| audit-security-exposure | 自作（文書を素材にした手順化） | IPA「不正アクセスによる漏えい等の事案を踏まえ、速やかに実施すべき対策等について」（2026-10-09） | 本文の「根拠と適用範囲」で URL 付きで明記済み。実行分担・承認・記録方法は自作の運用規則と本文が区別している |
| solution-review | 未確定 | 見つからず | 「技術方案」という中国語由来の語と、11 節の出力形式から、中国語のレビュー用プロンプトの翻訳ではないかと推測（推測）。中国語での検索では一致するものが見つからなかった |

## k16shikano の 2 件の扱い（2026-11-25 に決定）

このリポジトリから外し、takuan-osho/ccmarketplace から `npx skills add` で入れ直しました。持ち主が足した中身がなかったためです。

- **gist は読めます。** 11-19 に 404 と書きましたが、2026-11-25 には `gh api gists/<id>` で取れました。
- **このリポジトリの写しは gist の版そのものです。** japanese-tech-writing は gist の版 `c7189cd`（2026-07-24）、cognitive-rhythm-writing は `a3b1e26`（2026-07-09）と一致しました。Notion の描画による `<p>` の混入、太字の欠落、全角化、空行を正規化して比べています。残る違いは、frontmatter（`user-invocable: false` と短くした description）と、cognitive-rhythm-writing の参照が Notion のメンションになっていた 1 行だけです。
- **「イ形容詞＋です」の規則は k16shikano さんのものです。** 11-19 には足された規則と書きましたが、gist の `c7189cd` で入っています。持ち主の追加ではありません。
- **ccmarketplace の版は古いです。** ccmarketplace は 2026-07-16 に取り込んだ版（`736fdb0`、HEAD は `85bdfa9`）で、「イ形容詞＋です」の規則がありません。gist の方はその後も更新され、整形の節を別の gist `67625f2a7d96e3bbdfae8d571a936063` に分けています。

## resolving-merge-conflicts（2026-11-25 に追加、2026-11-29 に外した）

- **出どころ。** mattpocock/skills の `skills/engineering/resolving-merge-conflicts`（MIT）を、Notion v2 で日本語の共通の型に書き直したものです。v2 の出典欄は「mattpocock/skills engineering/resolving-merge-conflicts（MIT）」です。
- **本家ではもうありません。** `daa01d8`（2026-09-24、「Remove resolving-merge-conflicts」）で消えました。最後にあった版は `153fc1b` です。本家から入れる手段がないので、持ち主の版をここに置いていました（2026-11-29 に外しました。下の「2026-11-29 に外したもの」）。
- **取り込み元。** `~/.agents/skill-inventory-20261118/backup/01-from-mattpocock.tar.gz`。v2 の `from-mattpocock` パック（2026-11-19）と差分 0 です。
- **ライセンス。** 本家の `LICENSE`（`153fc1b` の時点）を `oboro/skills/resolving-merge-conflicts/LICENSE` に同梱していました。

## 2026-11-25 に戻した自作 6 件

11-19 の仕分けで「捨てる」にしたものを、`~/.agents/skill-inventory-20261118/backup/08-phase4/agents-skills/` から戻しました。中身は v2 の `original` パック（2026-11-19 22:33）と差分 0 です。frontmatter は 18 件と同じ書き方にしました。`user-invocable` と `disable-model-invocation` は、v2 の行のプロパティを `ntn api /v1/pages/<id>` で 11-25 に読んだ値です。本文の Notion 由来の崩れは直していません。

| スキル | v2 の出典欄 |
| --- | --- |
| apply-research-to-project | 自作。旧「調査結果をプロジェクトに反映する」から再設計 |
| format-project-page | 自作。旧「プロジェクトページを整える」から責務を限定して再設計 |
| gas-typescript | 自作。旧 gas-typescript から再設計 |
| ja-lint-register | 自作 |
| summarize-technical-discussion | 自作。旧「技術議論を要約する」から再設計 |

ja-lint-register は、要らないという持ち主の判断で 2026-11-26 に外しました。

business-japanese-writing は戻していません。本家の coji/natural-japanese の `natural-japanese` を入れました。

## 本家の名前に合わせた参照（2026-11-25）

- workflow-router の `setup-project-workflow`（2 か所）を、本家の名前 `setup-matt-pocock-skills` に直しました。
- mattpocock の `code-review` は、Claude Code 組み込みの `/code-review` を隠すので、`code-review-mp` という名前で入れています（`npx skills add mattpocock/skills -s code-review --rename code-review-mp`、持ち主の判断）。workflow-router（1 か所）と solution-review（7 か所）の参照を `code-review-mp` に直しました。

## kataribe と kataribe-slides の取り込み（2026-11-19 22:33）

Notion v2 の `original` パック（version `7a0adaf9b6aa`）から取り込みました。Notion はページ本文を描画し直すときに、インラインコードの中身を壊します。たとえば `--out` が `-out` に、`**…**` が `*…**` に、`` `*-line*.png` `` が `` `-line*.png` `` に変わります。

- **kataribe。** 本文と補助ファイルは、ページに添付された `src.zip` の中身をそのまま使いました。zip の中の SKILL.md は崩れていません。`__MACOSX/` と `.DS_Store` は除いています。
- **kataribe-slides。** 崩れていない元がないので、ページの本文に `tools/repair-notion-body.py` の規則を当てて戻しました。この規則を kataribe（正解の zip がある）に当てると、崩れた 20 行のうち 16 行が正解と一致しました。戻せない 4 行は、どれも行頭の `*` が消えたものです。kataribe-slides には、その種類の崩れはありませんでした。

doc-state-machine の本文にも、同じ崩れ（`--follow` が `-follow` など）が残っていました（下の取り込みの節で戻しました。doc-state-machine は 2026-11-29 に外しました）。

## doc-state-machine の取り込み（2026-11-20 01:06、2026-11-29 に外した）

Notion v2 の `original` パック（version `7a0adaf9b6aa`）から取り込みました。正本は v2 で、ほかに崩れていない元はありません。

- **本文。** `tools/repair-notion-body.py` で戻しました。戻した主な箇所は `--follow`、`--url`、`--items`、`--arrows`、`--ids`、`--tab`、コードブロックの言語名 `text`、`[検討中]` です。
- **手で直した 1 か所（推測）。** 太字の見出し語の例 `` `*名前.** 本文` `` は、`` `**名前**. 本文` `` に直しました。`scripts/extract-md.mjs` の正規表現が `**名前**` の直後に `.` が続く形を受け付けるので、それに合わせています。
- **欠けているファイル。** `tests/run.mjs` が読む `tests/fixture-dom.js` は、v2 のパックに入っていません（11-19 と 11-20 のどちらのパックにもない）。テストは build の検査 7 件が通った後、このファイルを読むところで止まります。Notion が `.js` の添付を受け付けなかった可能性があります（推測。`.mjs` と `.cjs` は入っている）。

## SKILL.md から外した Notion の記録（2026-11-28）

Notion の描画で残った記法と、Notion の `[DB]スキル v2` を前提にした記述を、各 SKILL.md から外しました。規則は変えていません。

- **記法。** 冒頭の `<callout>` の囲み（中の文は残した）、`\*\*`、`[AGENTS.md](http://AGENTS.md)` のような自動リンク、`<date start=… />`、`<b>`、evidence-research の手順 3〜10 を 1 行につないでいた `<br />`、notion-slide-layout の番号の振り直しを直しました。doc-state-machine の本文の頭に残っていた 2 つ目の frontmatter（`notion_page_id` つき）を外し、`f docx` を `-f docx` に戻しました。
- **Relation の検査。** 「本文の呼び出しと Relation が一致する」「起動主体はモデル起動である」は、v2 の DB のプロパティを確かめる項目で、このリポジトリには対応するものがないので外しました（9 件）。
- **検証の履歴。** evidence-research と guided-setup の「検証履歴」の節を外しました。どちらの証拠も Notion の [Phase 13 最終実動再試験 — evidence hash・平坦化](https://app.notion.com/p/996095336b07404eb27858f8b5dd9dbb) にあります。workflow-router の Phase 12・13 のリンクは残しました（workflow-router は、その後 2026-11-28 に外しました）。
- **例のリポジトリ名。** org-file-conventions の `:var` の例のリポジトリ名を `owner/repo` にしました。
- **戻せなかった 1 か所。** org-file-conventions の表の `%(org-id-new)` の行は、Notion が表の中の `|` を壊していて、`uuidgen` に続く元のコマンドが分かりません。崩れていない元が見つからないので、そのままにしています。

## 2026-11-28 に外した・移したもの（持ち主の判断）

- **format-project-page と summarize-technical-discussion を外しました。** どちらも、ログと Notion のセッションで使った証拠が見つかりませんでした。会話の要約は summarize-slack-conversation の 1 本にします（summarize-slack-conversation も、同じ日に Notion のスキルに移しました）。
- **workflow-router を外しました。** 使った証拠がありませんでした。索引（34 件。mattpocock の外部スキル 20 件以上を含む）は、外部スキルの改名や追加のたびに手で直す必要があり、手順と検証は Notion の v2 の DB と Phase 12・13 のページを前提にしていました。Claude Code と Codex は、一覧からスキルを自分で選べます。
- **notion-slide-layout を外しました。** Notion の記法（callout、columns）が前提なので、Notion のスキルとして登録して使います。
- **discussion-synthesis を summarize-slack-conversation に移しました。** 呼ぶのが summarize-slack-conversation だけになったためです。規則は summarize-slack-conversation の `references/構造化の規則.md` に置き、中身は変えていません（親子の受け渡しの言い方と、呼び出し元が持つ禁止事項だけを外しました）。別のスキルのままにするより、2 ファイルの合計で 205 行が 169 行になり、モデルが選ぶスキルの一覧からも 1 件減ります。
- **summarize-slack-conversation を Notion のスキルに移しました。** Notion のページに貼った Slack の会話を同じページに整理して書き込むスキルで、Notion でしか使わないためです。`references/構造化の規則.md`（もとの discussion-synthesis）と `agents/openai.yaml` も一緒に移しました。
- **apply-research-to-project は残しました。** 親プロジェクトを更新するかどうかで役割が分かれるためです。imozuru は知らない分野を調べるスキルで、原文を `~/research/<話題>/` に集め、map.md と、止めたあとの詳細レポート（`digest.html`）と抜き書きのページを作ります。成果物はその調査フォルダの中にとどまり、親プロジェクトのページには書きません。apply-research-to-project は、終わった調査の記録（imozuru のレポートも含む）から、持続する結論、判断理由、完了条件、対象外、次の行動だけを取り出し、項目ごとに確認を取ってから親プロジェクトの目的・決定ログ・完了条件などに書き込みます。調べる段階と、結果をプロジェクトに反映する段階の違いで、重なりません。
- **Codex の一覧。** ユーザーが名前で呼ぶ 9 件に `agents/openai.yaml`（`allow_implicit_invocation: false`）を足しました。

## 2026-11-29 に外したもの（持ち主の判断）

上積みの評価（`oboro-skills-eval-2026-11-29.md` の 4 節「統廃合の候補」）で、スキルを外しても同じ結果になった 4 件を外しました。どれも 1 ケースを各腕 3 回ずつ測った結果です。

- **resolving-merge-conflicts を外しました。** 外しても、競合を解き、両方の意図とテストを残し、テストを通して commit しました（3/3。差 +0.06、揺れの幅 0.17）。`user-invocable: false` なので名前で呼べず、使った証拠もありません。同梱していた本家の `LICENSE` も一緒に外しました。
- **solution-review を外しました。** 名前なしで「レビューして」と頼んでも、過大な方案を問い、より単純な案を示し、不具合を見つけ、コードを直しませんでした（3/3、差 0）。違いは、スキルだけが 11 節の書式で返すことでした。
- **gas-typescript を外しました。** 外しても、script ID を保ち、clasp の配布対象を成果物に絞り、公開関数をトップレベルに残し、Node でテストしました（3/3、差 0）。スキルだけが作る層の分け方は採点しておらず、費用は 1.9 倍（USD 0.60 対 0.32）で、使った証拠もありません。
- **doc-state-machine を外しました。** 外しても、原文の規定どおりの状態機械を作り（Mermaid）、記載のない点を 2 つ以上、節に結びつけて挙げました（machine 3/3、gaps 3/3、差 0）。スキルだけが作るのは、枝と原文の節を相互に移動できる単一の HTML で、費用は 2.6 倍（USD 0.62 対 0.24）でした。持ち主は、その対話できる HTML は要らないと判断しました。`assets/`、`references/`、`scripts/`、`tests/`、`examples/` も一緒に外しました。

## artifact-destination を呼ぶ側に移して外した（2026-11-29、持ち主の判断）

上積みの評価では、外しても結果は同じでした。ただし、測った呼ぶ側は adr-recorder だけでした。持ち主は、規則を呼ぶ側のスキルに移して消すこと、消す前に呼ぶ側のケースを足して確かめることを決めました。

- **移した先。** 呼ぶ側の 5 件の「保存先」に、それぞれが使う分だけを書きました。全部の順序が要るのは adr-recorder だけです。ユーザーの指定、Repo の規則（なければ `docs/adr/`）、指示ファイルが参照するルールのページ（正本）、設定の `destination.adr_dir`、尋ねる、の順です。Repo の規則を `docs/adr/` より先にしました。前の版は逆の順に書いてあり、評価では両方の腕が Repo の規則に従っていました。apply-research-to-project、guided-retrospective、photo-poster、profile-deep-dive は、もとから本文に「指定されたものを使い、決まらなければ確かめる」があったので、1〜3 行を足しただけです。共有の参照ファイルを 1 つ置く案は、呼ぶたびに 1 回余分に読み、スキルどうしがパスでつながるので選びませんでした。`references/保存先ポリシー.md` と `references/検証ケース.md` も一緒に外しました。検証ケースのうち、設定の `destination.adr_dir` を使う場面は、評価のケース（adr-recorder--config）にしました。
- **確かめたこと。** 保存先の決め方を採点するケースを 7 件にし（artifact-destination の 2 件を adr-recorder に移し、5 件を足した）、main と 0.7.0 で各腕 3 回ずつ測りました。全部入りの点は、7 件とも両方の版で 1.00 でした。持ち主の環境（P1）でも、0.7.0 で 3 回とも運用ガイドを読み、Knowledge に決めました。上積み（スキルを外した腕との差）は 5 件で同じか増え、2 件で減りました。減った 2 件では、全部入りの点は同じで、スキルを外した腕の点が上がりました。repo-rule の減りは揺れの幅の中です。which-profile は揺れの幅を超えましたが、その腕はどちらの版でも profile-deep-dive を外してあり、main でも artifact-destination は呼ばれていません。表と理由は PR #18 のコメント（https://github.com/shoh13/oboro-skills/pull/18#issuecomment-7256051280）にあります。

## evidence-research を guided-setup に折り込んで外した（2026-12-05、持ち主の判断）

持ち主は、evidence-research を guided-setup に必要最小限だけ残して廃止することを決めました。evidence-research は、guided-setup の中で呼ばれる部品として使われていました。

- **残した最小限。** guided-setup の「公式情報の確認」に、トップレベルで仕様に依存する場合の確認先（一次情報だけ）、ステップごとの根拠の付け方、未確認の分け方、公式の範囲の外へ広げないこと、取得失敗時に推測で断定しないことを書きました。親から packet を受け取る場合の検査（allowlist、`source_scope_hash`、Target identity、freshness、claims、pointers）は、そのまま残しました。
- **外したもの。** `oboro/skills/evidence-research/`、その評価ケース 2 件、eval_uplift.py の許可（WebSearch、WebFetch）、apply-research-to-project の「`evidence-research` を呼ぶ」の記述。
- **測ったこと。** guided-setup--gh-auth は、0.8.1 の 5 回（score 平均 0.87、one-step 3/5、入力トークン平均 155k）と、0.9.0 の 3 回（score 平均 0.89、one-step 2/3、入力トークン平均 97k）を比べました。一覧の常時トークンは約 1,645 から約 1,420 へ減りました。詳細は PR と `/Users/taguchishoh/.orca/bots/new-bot/reports/oboro-skills-eval-2026-12-05/remove-evidence-research/summary.md` にあります。

## setup-oboro と端末ごとの設定（2026-11-28）

- **出どころ。** 自作。pstack の setup-pstack（端末の状態を調べ、決めた値をリポジトリの外の設定ファイルに書き、各スキルがそれを読む）を手本にしました。
- **置き場と形式。** `~/.config/oboro/config.toml`（TOML）にしました。比べたもう 1 案は `~/.agents/oboro.md`（Markdown の箇条書き）です。2 案の写しを Claude Code と Codex にそれぞれ 1 回ずつ読ませ、4 回とも読めました。違いはほかの点に出ました。TOML は `tomllib` で読めるので検査でき、home-manager の `xdg.configFile` でそのまま置け、キーを決めておけるので秘密の値を入れる欄がありません。`~/.agents/` は skills の CLI がロックファイルを置く場所なので避けました。
- **パスの確かめ方。** 最初の版は `${OBORO_CONFIG:-${XDG_CONFIG_HOME:-…}}` を `echo` していましたが、隔離した Claude Code では「波かっこの中の変数は実行前に検査できない」として拒否されました。許可の規則でも通せないので、使うたびに確認を求められます。`printenv OBORO_CONFIG` をそのまま実行し、なければ `~/.config/oboro/config.toml` を読む形にしました。`XDG_CONFIG_HOME` は読みません。
- **org-file-conventions。** `~/repo/05_org`、`config.org` のパス、capture テンプレートのキー（`m`・`d`）、gcloud の `path.zsh.inc` を、設定の `[org]` から読むようにしました。
- **値が欠けた設定。** setup-oboro は見つからない値を書かないので、設定が部分的なことがあります。org-file-conventions の手順 0 に、欠けた値ごとに使わない節を表で決め、欠けた値を決まったパスや推測で補わずに尋ねるようにしました。`org.dir` だけは `[org]` に必須です。
- **ほかのスキルへの展開。** main の 18 件で、固定のパス、個人のディレクトリ、端末に依存する既定値を探しました。設定に移すと得をするのは 2 つだけでした。1 つは artifact-destination と adr-recorder が読む `destination.adr_dir` です。Notion もルールのページもない端末で、個人の ADR（1つの Repo のコードに閉じない判断）の置き場を毎回尋ねずに済みます。もう 1 つは kataribe と kataribe-slides が読む `kataribe.char_sources` です。使う人が手で落とした立ち絵の zip を置く、個人のディレクトリです。kataribe のキャッシュは消してよい再生成物なので移していません。VOICEVOX の URL や TTS のコマンドは置き場でなく実行のしかたの選択で、setup-oboro が根拠を取れないので移していません。保存先を持つほかのスキル（photo-poster、guided-retrospective、profile-deep-dive）は、使われた証拠がないので足していません。
- **読む順番。** kataribe は、環境変数 `KATARIBE_CHAR_SOURCES`、設定、既定の `~/Documents/kataribe-assets` の順に読みます。今の環境変数の使い方は変わりません。artifact-destination は、#6 と #7 で決めた順を変えていません。指示ファイルとそれが指すルールのページを先に使い、設定はそれらで決まらない端末の既定にだけ使います。ルールのページを読めないときは、設定で補わずに `不足` を返します。artifact-destination は 2026-11-29 に外し、この順は adr-recorder の「保存先」に移しました（下の「artifact-destination を呼ぶ側に移して外した」）。
- **kataribe の成果物の置き場。** 持ち主の「kataribe の成果物を置く場所も設定できるようにしたい」を受けて、`kataribe.output_dir` を足しました。出力先は、コマンドの `--out`、設定の `kataribe.output_dir` の下の `<プロジェクトのディレクトリ名>-<パスから作る8文字>`、既定の `<project>/out` の順に決めます。出力の差し替えはファイル名で置き換えるので、設定の値やプロジェクトのディレクトリ名だけを出力先にすると、別のプロジェクト（`/a/demo` と `/b/demo` など）の `video.html` を黙って上書きします。そこで、プロジェクトの絶対パスの SHA-256 の先頭 8 文字を名前に足しました。出力先に印のファイルを置いて違うプロジェクトなら止める案も比べましたが、6 つのコマンドで印を書くか確かめる処理が要るので、純粋な関数 1 つで済むこちらを選びました。プロジェクトを動かすと出力先も変わります（前の出力は残ります）。パスはファイルシステムが記録している綴りでハッシュにします（macOS は `F_GETPATH`）。大文字小文字や NFC/NFD を区別しない macOS で、綴りの違う表記が別の出力先にならないようにするためです。`--out` がすでに明示の指定なので、`KATARIBE_OUT_DIR` のような環境変数は足していません。プロジェクト（`script.json` など）の置き場、ログ、キャッシュ、仮想環境は移していません。プロジェクトの置き場を示す証拠は持ち主の端末の 1 つのフォルダだけで、ログはプロジェクトの中、キャッシュは消してよい再生成物です。

## 起動の制御（単位 3、2026-12-04、0.8.0）

4 件の `user-invocable: false` を分類しました。`user-invocable` は `/` の一覧だけを決めます。モデルが自分で起動するかは、description と `disable-model-invocation` で決まり、この値では変わりません。

- **adr-recorder は外しました（`/oboro:adr-recorder` で呼べます）。** 判断の記録は持ち主が直接頼む作業で、直接の依頼で起動しました（起動 17/18 → 18/18）。入力が欠けたときは、判断・背景・代替案を創作せず、保存先を尋ねる手順があります。
- **org-file-conventions は残しました。** 書式の背景知識で、新規作成や追記のときに呼ばれて使うものです。単独の作業ではありません。
- **guided-setup は残しました。** 親から渡された目標（1 つの対象、環境、必要権限、確認方法）を前提とする部品です。直接の依頼でも 3/3 で起動しましたが、`/` に出す必要はありません。
- **evidence-research は残しました。** 親が問い、対象範囲、基準日、証拠水準を渡す契約で、直接呼ぶと必須の入力が欠けます。`/` に出しても起動率は上がりません。起動 0/6 は description の問題なので、単位 4 で扱います。（2026-12-05 に、必要最小限を guided-setup に折り込んで外しました。下の「evidence-research を guided-setup に折り込んで外した」）
- **測ったこと。** 一覧の常時トークンは model-only で +545（前）、+550（後）でした。差は測定の揺れの内です。`/` の一覧には adr-recorder が加わりました（init の slash_commands で確認）。
- **費用と出力先。** adr-recorder の WITH の実測は USD 8.47（一覧の測定を含む、両版の合計。list-price の見積もり）。出力先は `/Users/taguchishoh/.orca/bots/new-bot/reports/oboro-skills-eval-2026-12-04/unit3/`（リポジトリの外）です。

## kataribe-slides を kataribe に統合して外した（2026-12-05、持ち主の判断）

持ち主は、`/oboro:kataribe-slides` を `/oboro:kataribe` に統合し、動画とスライドの手順を `oboro/skills/kataribe/references/` に分けることを決めました（reframe の単位 7）。

- **統合後の構成。** `oboro/skills/kataribe/SKILL.md` に「動画か、スライドか」の選び方と共通事項を書き、スライドの手順は `oboro/skills/kataribe/references/slides.md` に置きました。
- **外したもの。** `oboro/skills/kataribe-slides/`（SKILL.md、README.md、pyproject.toml、uv.lock、agents/openai.yaml、`src/kataribe` の写し 376K）、`oboro/skills/kataribe/tests/test_skill_copies.py`（2 つの写しが 1 バイトでも違えば失敗するテスト）、`oboro/evals/kataribe-slides--pptx` を `oboro/evals/kataribe--pptx` に改めたもの、eval_uplift.py の `kataribe-slides` の許可。
- **CI。** `.github/workflows/kataribe.yml` は、もう写しを比べないので、matrix を外して `oboro/skills/kataribe` の 1 か所だけで pytest を走らせます。
- **版。** 0.9.0 → 0.10.0（スキル 11 件 → 10 件）。
