"""사용자 구매 기록 — 품목별 지난 구매 단가를 기억해 「지난번 대비」를 보여준다.

SQLite 파일 하나(표준 라이브러리). 여러 사람이 쓰므로 기록은 사용자별로 나눈다.
경로를 주입할 수 있어 테스트와 다른 저장소로 바꿔 끼울 수 있다.
"""
import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from . import config

DEFAULT = Path(os.environ.get("NONGBOARD_DB", config.ROOT / "data" / "nongboard.db"))
LEGACY_JSON = config.ROOT / "data" / "memory" / "purchases.json"


class PurchaseMemory:
    def __init__(self, path: Path = DEFAULT, keep: int = 20, user: str = "default"):
        self.path = Path(path)
        self.keep = keep
        self.user = user
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS purchases (
                id INTEGER PRIMARY KEY, user TEXT NOT NULL, item TEXT NOT NULL,
                date TEXT NOT NULL, basis TEXT NOT NULL, price INTEGER NOT NULL, verdict TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS purchases_user_item ON purchases(user, item, id)")
        if path == DEFAULT:
            self._import_legacy()

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:  # 끝나면 커밋, 예외면 롤백
                yield db
        finally:
            db.close()

    def _import_legacy(self) -> None:
        """예전 JSON 기록(사용자 구분 없음)을 default 사용자로 한 번 옮긴다."""
        if not LEGACY_JSON.exists():
            return
        for item, records in json.loads(LEGACY_JSON.read_text(encoding="utf-8")).items():
            for r in records:
                self.add(item, r, user="default")
        LEGACY_JSON.rename(LEGACY_JSON.with_suffix(".json.imported"))

    def records(self, item: str, user: str | None = None) -> list[dict]:
        """오래된 것부터, 최근 keep 개."""
        with self._db() as db:
            rows = db.execute("SELECT date, basis, price, verdict FROM purchases WHERE user=? AND item=? "
                              "ORDER BY id DESC LIMIT ?", (user or self.user, item, self.keep)).fetchall()
        return [dict(r) for r in reversed(rows)]

    def last(self, item: str, basis: str, user: str | None = None) -> dict | None:
        """같은 품목·같은 비교 단위(kg / 포기 / 개)의 가장 최근 기록."""
        return next((r for r in reversed(self.records(item, user)) if r["basis"] == basis), None)

    def add(self, item: str, record: dict, user: str | None = None) -> None:
        with self._db() as db:
            db.execute("INSERT INTO purchases(user, item, date, basis, price, verdict) VALUES (?,?,?,?,?,?)",
                       (user or self.user, item, record["date"], record["basis"], record["price"],
                        record.get("verdict")))

    def for_user(self, user: str) -> "PurchaseMemory":
        return PurchaseMemory(self.path, self.keep, user)
