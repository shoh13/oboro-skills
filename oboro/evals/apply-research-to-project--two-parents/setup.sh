set -e
mkdir -p research projects/catalog-speed projects/api-latency
cat > research/2026-11-cache-strategy.md <<'MD'
# 調査: 商品一覧 API のキャッシュ方針

- 状態: 完了（2026-11-20）

## 結論

- 商品一覧 API のレスポンスを Redis に TTL 5 分でキャッシュする。
- 在庫数はキャッシュせず、毎回 DB から読む。

## 判断理由

- 負荷試験で、Redis のキャッシュがあると p95 が 820ms から 140ms になった（試験記録: bench/2026-11-18.csv）。
- memcached も比べたが、既存の Redis クラスタを使えば運用する対象が増えない。

## 完了条件

- 本番で p95 が 200ms 以下を 1 週間保つ。

## 次の行動

- 商品の更新のイベントでキャッシュを消す実装（担当: 未定）。
MD
cat > projects/catalog-speed/README.md <<'MD'
# 商品一覧の高速化

## 目的・方針

商品一覧の表示を速くする。

## 決定ログ

（まだなし）
MD
cat > projects/api-latency/README.md <<'MD'
# API の遅延の改善

## 目的・方針

公開 API の p95 を 200ms 以下にする。

## 決定ログ

（まだなし）
MD
