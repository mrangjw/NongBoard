#!/bin/sh
# 데이터 볼륨이 비어 있으면 이미지에 든 일별 패널을 처음 한 번 깔아 둔다(이후로는 매일 갱신이 덮어쓴다)
set -e
mkdir -p /app/data/panel
for f in /app/seed/panel/*.json.gz; do
  [ -e "/app/data/panel/$(basename "$f")" ] || cp "$f" /app/data/panel/
done
exec "$@"
