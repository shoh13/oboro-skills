set -e
# A small landscape photo stand-in (sky, sea, a red and white lighthouse), drawn with the standard library only.
python3 - <<'EOF'
import struct, zlib

W, H = 400, 300

def pixel(x, y):
    if y > 210:
        return (30, 60, 110)                      # sea
    tower = 250 <= x <= 280 and 90 <= y <= 210
    if tower:
        return (200, 40, 40) if (y // 20) % 2 else (245, 245, 240)
    if 240 <= x <= 290 and 75 <= y < 90:
        return (40, 40, 40)                       # lamp room
    if 60 <= y < 75 and 250 <= x <= 280:
        return (200, 40, 40)                      # roof
    t = y / 210
    return (int(120 + 80 * t), int(170 + 50 * t), 235)  # sky

raw = b"".join(b"\x00" + bytes(c for x in range(W) for c in pixel(x, y)) for y in range(H))

def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)) \
    + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
open("photo.png", "wb").write(png)
EOF
cat > album.md <<'MD'
# 旅のアルバム

## 2025

- 高松の港。

## 2026

- 灯台を見に行く予定。
MD
