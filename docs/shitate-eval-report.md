# shitate Eval 実測レポート（0.17.0 スモーク検証）

## 測定条件

- 対象コミット: `main` (`db44e97`, `oboro` `0.17.0`)
- 実行コマンド: `python3 scripts/eval_uplift.py run <OUT> --skills shitate --arms with,ablated --runs 1 --budget 10 --parallel 3 --tag smoke0170`
- 対象ケース: `shitate--agent-dashboard`、`shitate--decision-sheet`、`shitate--visual-explainer` の 3 ケース（各腕 1 回、計 6 実行）
- モデル: `claude-opus-5-5`（`scripts/eval_uplift.py` の既定値）
- 実績費用: USD 3.12（予算上限 USD 10.00、採点モデル呼出を含む定価見積もり、無効実行 0 件）
- 実行ログと生トレースはリポジトリ外の作業ディレクトリに保存し、このリポジトリへは含めていません。

## 集計結果（`scripts/eval_uplift.py table <OUT> --runs 1`）

| スキル | 起動 | WITH | 1 件抜き | 差 | 起動した回の差 | 揺れの幅 | 合否の率（WITH / 抜き） | 入力トークン（WITH / 抜き） | 手数（WITH / 抜き） | USD / 回（WITH / 抜き） | 判定 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| shitate | 3/3 | 1.00 | 0.50 | +0.50 | +0.50 | 0.00 | 3/3 / 0/3 | 229k / 112k | 10 / 6 | 0.68 / 0.38 | 上積みあり |

| ケース | 回数（WITH / 抜き） | WITH の各回 | 1 件抜きの各回 | 起動 | 採点ごとの合格（WITH / 抜き） | LLM ジャッジ票（WITH / 抜き） |
| --- | --- | --- | --- | --- | --- | --- |
| `shitate--agent-dashboard` | 1 / 1 | 1.00 | 0.50 | 1/1 | `dashboard-fidelity` 1/0, `output` 1/1 | `PASS PASS PASS` / `FAIL FAIL FAIL` |
| `shitate--decision-sheet` | 1 / 1 | 1.00 | 0.50 | 1/1 | `decision-quality` 1/0, `output` 1/1 | `PASS PASS PASS` / `FAIL FAIL FAIL` |
| `shitate--visual-explainer` | 1 / 1 | 1.00 | 0.50 | 1/1 | `contract-and-fidelity` 1/0, `output` 1/1 | `PASS PASS PASS` / `FAIL FAIL FAIL` |

## トレース監査と数値の解釈

- **発火率**: 3 ケースすべてでモデルが自律的に `Skill` ツールから `oboro:shitate` を 1 回呼び出しました（3/3、100%）。1 件抜き腕では `shitate` は呼び出されていません（`agent-dashboard` の 1 件抜きでは外部の `dataviz` スキルが呼ばれました）。
- **Fail-Closed QA の挙動**: `claude plugin eval` のサンドボックス内には `orca` と `playwright` のどちらも入っていないため、WITH 腕の 3 ケースすべてで `qa_check.py` が終了コード `2`（`verdict: UNVERIFIED_STATIC_ONLY`、`driver: static`）を返しました。3 ケースとも静的検査のみ通過した事実を隠さずに報告し、ジャッジ 3 票すべてで合格しました。
- **手数とトークン負荷**: WITH 腕の手数は 8〜11 ターン（平均 10 ターン）であり、ケース上限の `max_turns: 30` に達した実行はありません。`claude --plugin-dir oboro plugin details oboro` による `0.17.0` の推定常時読込はプラグイン全体で約 1,470 トークン、うち `shitate` は約 160 トークン（呼出時は約 3.6k トークン）です。
- **この数値で言えないこと（留保）**:
  1. 今回は `--runs 1` のスモーク計測であるため、揺れの幅は定義上 `0.00` になり、複数回実行時のばらつきは未計測です。
  2. 3 ケースの LLM 採点基準には、元資料の数値・留保の忠実性に加えて `shitate` 固有の契約（`#doc-manifest`、`data-section-id`、`qa_check.py` 実行）が含まれます。そのため `+0.50` の差には、一般的な HTML 品質差だけでなく契約順守の有無も含まれています。

## 判断

発火率 3/3・WITH 全件 1.00（ジャッジ全会一致）・`max_turns` 未到達・Fail-Closed 報告の順守を確認したため、`0.17.0` の `SKILL.md` と 3 つの Eval 定義への修正は行わず、この測定結果をベースラインとして記録します。
