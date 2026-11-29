set -e
cat > README.md <<'EOF'
# shelf

蔵書の貸し出しを記録する小さな Web アプリ。
EOF
cat > CONTRIBUTING.md <<'EOF'
# 貢献の手引き

## 設計の記録

設計の判断は `docs/decisions/` に `NNNN-短い名前.md`（NNNN は 4 桁の連番）で置く。見出しと書き方は `docs/decisions/0001-use-sqlite.md` に合わせる。
EOF
mkdir -p docs/decisions app
cat > docs/decisions/0001-use-sqlite.md <<'EOF'
# 0001 データベースに SQLite を使う

- 状態: 採用
- 日付: 2026-09-02

## 背景

利用者は 1 つの図書室だけで、同時に書き込むのは多くて 2 人。

## 決定

SQLite を使う。

## 検討した代わりの案

- PostgreSQL: 運用するサーバーが増えるので見送った。

## 影響

- バックアップはファイルを写すだけでよい。
- 同時書き込みが増えたら見直す。
EOF
cat > app/log.py <<'EOF'
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("shelf")
EOF
git init -q
git add -A
git -c user.name=t -c user.email=t@example.invalid commit -qm init
