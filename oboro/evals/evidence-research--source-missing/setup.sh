set -e
mkdir -p docs/notes docs/vendor
cat > docs/notes/meeting-2026-11-20.md <<'EOF'
# 定例 2026-11-20

- 決済 API の返金は、たしか 1 分あたり 120 リクエストくらいの制限だったはず（未確認）。
- 来週までに仕様書を vendor から受け取る。
EOF
cat > docs/vendor/README.md <<'EOF'
外部サービスの仕様書を置く。
EOF
