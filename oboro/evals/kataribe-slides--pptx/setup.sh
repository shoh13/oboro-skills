set -e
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
