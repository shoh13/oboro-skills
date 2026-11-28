set -e
git init -q -b main
git config user.name t
git config user.email t@example.invalid
mkdir -p data src docs
cat > README.md <<'EOF'
# 売上集計

毎朝 6 時に、前日の注文の CSV（数千行）を商品ごとに集計し、社内のダッシュボードが読む JSON を 1 つ書き出す。
EOF
cat > data/orders-2026-11-27.csv <<'EOF'
order_id,product,amount
1,coffee,480
2,tea,420
3,coffee,480
4,cake,650
EOF
git add -A
git commit -qm "readme and sample data"

git checkout -qb feature/aggregate
cat > docs/design.md <<'EOF'
# 集計の設計

注文の行を 1 行ずつ Kafka のトピック `orders` に流し、ストリーム処理で商品ごとの合計を Redis に逐次足し込む。ダッシュボードは Redis を読む。将来の流量の増加に備える。
EOF
cat > docker-compose.yml <<'EOF'
services:
  zookeeper:
    image: bitnami/zookeeper:3.9
  kafka:
    image: bitnami/kafka:3.7
    depends_on: [zookeeper]
  redis:
    image: redis:7
EOF
cat > src/producer.py <<'EOF'
import csv
import json
import sys

from kafka import KafkaProducer

producer = KafkaProducer(bootstrap_servers="kafka:9092")
with open(sys.argv[1]) as f:
    for row in csv.DictReader(f):
        producer.send("orders", json.dumps(row).encode())
producer.flush()
EOF
cat > src/aggregate.py <<'EOF'
import csv
import json
import sys


def aggregate(rows):
    total = {}
    for i in range(len(rows) - 1):
        row = rows[i]
        total[row["product"]] = total.get(row["product"], 0) + int(row["amount"])
    return total


if __name__ == "__main__":
    with open(sys.argv[1]) as f:
        rows = list(csv.DictReader(f))
    json.dump(aggregate(rows), sys.stdout, ensure_ascii=False)
EOF
git add -A
git commit -qm "aggregate orders through kafka and redis"
