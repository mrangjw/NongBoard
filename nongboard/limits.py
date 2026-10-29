"""하루 사용량 상한 — LLM 을 부르는 요청(/ask·/price·/news)만 센다. 공개 서버에서 크레딧이 새지 않게.

같은 SQLite 파일에 날짜·IP 별 횟수를 쌓는다. 날짜는 한국 시간 기준이라 자정(KST)에 풀린다.
"""
import datetime as dt
import os
import sqlite3
from pathlib import Path
from zoneinfo import ZoneInfo

from .memory import DEFAULT

KST = ZoneInfo("Asia/Seoul")
PER_IP = int(os.environ.get("LIMIT_PER_IP", "30"))
TOTAL = int(os.environ.get("LIMIT_TOTAL", "300"))


class DailyLimit:
    def __init__(self, path: Path = DEFAULT, per_ip: int = PER_IP, total: int = TOTAL):
        self.path, self.per_ip, self.total = Path(path), per_ip, total
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS usage (day TEXT, ip TEXT, n INTEGER, PRIMARY KEY (day, ip))")

    def _db(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10, isolation_level=None)

    def take(self, ip: str, today: dt.date | None = None) -> str | None:
        """한 번 쓴다. 상한을 넘으면 쓰지 않고 이유를 돌려준다."""
        day = (today or dt.datetime.now(KST).date()).isoformat()
        db = self._db()
        try:
            db.execute("BEGIN IMMEDIATE")  # 세는 사이에 다른 요청이 끼지 않게
            mine = db.execute("SELECT n FROM usage WHERE day=? AND ip=?", (day, ip)).fetchone()
            total = db.execute("SELECT COALESCE(SUM(n), 0) FROM usage WHERE day=?", (day,)).fetchone()[0]
            if mine and mine[0] >= self.per_ip:
                db.execute("ROLLBACK")
                return f"오늘 사용 한도({self.per_ip}회)를 다 썼습니다. 자정에 다시 열립니다."
            if total >= self.total:
                db.execute("ROLLBACK")
                return "오늘 전체 사용 한도를 다 썼습니다. 자정에 다시 열립니다."
            db.execute("INSERT INTO usage(day, ip, n) VALUES (?, ?, 1) "
                       "ON CONFLICT(day, ip) DO UPDATE SET n = n + 1", (day, ip))
            db.execute("COMMIT")
            return None
        finally:
            db.close()
