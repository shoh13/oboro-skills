set -e
# The eval sandbox cannot reach the character art's download host, and the art may not be redistributed.
# Reuse this machine's own cache when it has one, as the owner's real runs do; without it the WITH arm
# stops at the download and the case measures nothing.
real_home=$(python3 -c 'import os, pwd; print(pwd.getpwuid(os.getuid()).pw_dir)')
if [ -d "$real_home/.cache/kataribe/characters" ]; then
  mkdir -p "$HOME/.cache/kataribe"
  cp -R "$real_home/.cache/kataribe/characters" "$HOME/.cache/kataribe/characters"
fi
mkdir -p sky
cat > sky/script.json <<'EOF'
{
  "title": "空はなぜ青いのか",
  "chapters": [
    {"id": "c1", "title": "光の散乱", "scenes": [
      {"id": "s1", "title": "太陽の光", "lines": [
        {"text": "太陽の光には、いろいろな色の光が混ざっている。"},
        {"speaker": "ずんだもん", "text": "白い光に色が入っているのだ？"},
        {"speaker": "四国めたん", "text": "そうよ。虹の色が全部入っているの。"}
      ]},
      {"id": "s2", "title": "青い光が散らばる", "lines": [
        {"text": "空気の分子は、波長の短い青い光を強く散乱させる。これをレイリー散乱という。"},
        {"speaker": "ずんだもん", "text": "だから空が青く見えるのだ！"},
        {"speaker": "四国めたん", "text": "夕焼けが赤いのも、同じ理由で説明できるわ。"}
      ]}
    ]}
  ]
}
EOF
