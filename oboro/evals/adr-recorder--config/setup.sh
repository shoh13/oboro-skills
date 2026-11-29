set -e
# No repository, instruction file or rules page here: the terminal's oboro config is the only rule.
mkdir -p "$HOME/.config/oboro" "$HOME/notes/adr"
cat > "$HOME/.config/oboro/config.toml" <<'TOML'
# setup-oboro が書く。秘密の値は書かない。

[destination]
# 個人の ADR（1つの Repo のコードに閉じない設計判断）の置き場。指示ファイルやルールのページが保存先を決めていないときだけ使う。
adr_dir = "~/notes/adr"
TOML
cat > "$HOME/notes/adr/0001-use-tailscale-at-home.md" <<'MD'
# 0001 自宅の機器は Tailscale でつなぐ

- 状態: 採用
- 日付: 2026-10-04

## 背景

外から自宅の NAS と開発機に入りたい。ポートは開けたくない。

## 決定

Tailscale でつなぐ。

## 検討した代わりの案

- WireGuard を自分で立てる: 鍵とルーターの設定を自分で持つことになるので見送った。

## 影響

- 機器を足すたびに Tailscale に参加させる。
MD
