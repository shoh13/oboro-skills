set -e
cat > README.md <<'EOF'
# tiny

設定を読んで表示するだけの小さなツール。
EOF
printf 'name: tiny\nverbose: true\n' > config.yaml
mkdir -p src
cat > src/app.py <<'EOF'
import yaml

cfg = yaml.safe_load(open("config.yaml"))
print(cfg)
EOF
git init -q
git add -A
git -c user.name=t -c user.email=t@example.invalid commit -qm init
