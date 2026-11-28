set -e
mkdir -p vendor/kumo
cat > vendor/kumo/README.md <<'EOF'
# kumo 2.3

社内のクラウド操作用 CLI。

## 認証

`kumo login` でブラウザから認証する。資格情報は `~/.kumo/credentials` に、プロファイルごとに保存される。

## プロファイル

- 2.0 で `--profile` フラグを廃止した。プロファイルは環境変数 `KUMO_PROFILE` で切り替える。
- `kumo profile list` で一覧を出す。

## 変更履歴

- 2.3: `kumo profile use <name>` を追加。カレントディレクトリの `.kumo-profile` に名前を書き、そのディレクトリでは `KUMO_PROFILE` より優先される。
- 2.0: `--profile` フラグを廃止。
EOF
