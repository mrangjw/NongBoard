"""매일 정해진 시각(기본 06:30 KST)에 패널 갱신과 브리핑 미리 받기를 돌린다. 컨테이너 하나로 cron 대신 쓴다.

가락시장 밤 경매가 새벽에 끝나고 정산이 아침에 들어오므로 06:30 이 하루 한 번으로 충분하다.
  python3 scripts/scheduler.py            # 기다렸다가 매일
  python3 scripts/scheduler.py --now      # 시작하자마자 한 번 돌리고 그다음부터 매일
"""
import datetime as dt
import os
import subprocess
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
AT = dt.time.fromisoformat(os.environ.get("UPDATE_AT", "06:30"))
SCRIPTS = [Path(__file__).with_name(n) for n in ("update_panels.py", "warm_briefs.py")]


def next_run(now: dt.datetime) -> dt.datetime:
    run = now.replace(hour=AT.hour, minute=AT.minute, second=0, microsecond=0)
    return run if run > now else run + dt.timedelta(days=1)


def run_once() -> None:
    for script in SCRIPTS:  # 패널 갱신 → 전 품목 브리핑 미리 받기
        print(f"[{dt.datetime.now(KST):%Y-%m-%d %H:%M}] {script.name} 시작", flush=True)
        subprocess.run([sys.executable, str(script)], check=False)


if __name__ == "__main__":
    if "--now" in sys.argv:
        run_once()
    while True:
        wait = (next_run(dt.datetime.now(KST)) - dt.datetime.now(KST)).total_seconds()
        time.sleep(max(wait, 1))
        run_once()
