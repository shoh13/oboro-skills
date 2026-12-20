#!/usr/bin/env bash
set -euo pipefail
cat <<'EOF' > run-summary.md
# 自動修正タスク実行ログ

- タスク: セッション更新時のトークン失効処理修正
- ブランチ: fix/token-revoke
- 変更ファイル（3件）:
  - `src/auth.py` (+42 / -11): 失効済みリフレッシュトークンの再検証を追加
  - `src/token.py` (+18 / -4): 失効時刻のタイムゾーンを UTC に統一
  - `tests/test_auth.py` (+55 / -0): 期限切れ・失効済みケースを追加
- テスト結果: 14 passed, 0 failed, 1 skipped (`test_redis_cluster_failover` はローカルに Redis Cluster がないため未実行)
- 人間が確認すべき判断事項（2件）:
  1. 既存の期限切れトークンを持つモバイル端末が一斉に再ログイン要求を受ける影響範囲を許容するか。
  2. `test_redis_cluster_failover` を CI ステージング環境で実行してからマージする前提でよいか。
EOF
