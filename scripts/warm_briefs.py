"""전 품목 브리핑을 한 번씩 받아 둔다 — 지난 경매일이 로컬에 쌓여 사용자가 처음 열 때 기다리지 않는다.
마지막 브리핑도 저장돼 API 가 멈췄을 때 보여줄 값이 생긴다.

  python3 scripts/warm_briefs.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nongboard import briefing, catalog  # noqa: E402

if __name__ == "__main__":
    for name in catalog.NAMES:
        t = time.time()
        try:
            b = briefing.fetch(name)
            print(f"{name}: {'경매 있음' if b['night'] else '경매 없음'} {time.time() - t:.0f}초", flush=True)
        except Exception as e:  # 한 품목이 실패해도 나머지는 받는다
            print(f"{name}: 실패 {type(e).__name__} {e}", flush=True)
