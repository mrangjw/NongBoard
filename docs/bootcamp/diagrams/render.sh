#!/bin/sh
# Mermaid 원본(*.mmd)을 PNG 로 — 헤드리스 Chrome 으로 그리고 여백을 잘라낸다
#   sh docs/bootcamp/diagrams/render.sh
cd "$(dirname "$0")"
python3 -m http.server 8622 >/dev/null 2>&1 & SERVER=$!
sleep 1
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
for f in *.mmd; do
  out="../images/${f%.mmd}.png"
  "$CHROME" --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=2 \
    --virtual-time-budget=8000 --window-size=3200,3200 --screenshot="$out" \
    "http://localhost:8622/render.html?f=$f" 2>/dev/null
  ../../../.venv/bin/python -c "
import sys
from PIL import Image, ImageChops
im = Image.open(sys.argv[1]).convert('RGB')
box = ImageChops.difference(im, Image.new('RGB', im.size, 'white')).getbbox()
im.crop((max(0, box[0]-40), max(0, box[1]-40), min(im.width, box[2]+40), min(im.height, box[3]+40))).save(sys.argv[1])
" "$out"
  echo "$out"
done
kill $SERVER
