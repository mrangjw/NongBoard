"""사용자 구매 기록 — 품목별 지난 구매 단가를 기억해 「지난번 대비」를 보여준다.

로컬 JSON 파일 하나다. 경로를 주입할 수 있어 테스트와 다른 저장소로 바꿔 끼울 수 있다.
"""
import json
from pathlib import Path

from . import config

DEFAULT = config.ROOT / "data" / "memory" / "purchases.json"


class PurchaseMemory:
    def __init__(self, path: Path = DEFAULT, keep: int = 20):
        self.path = Path(path)
        self.keep = keep

    def _load(self) -> dict[str, list[dict]]:
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def last(self, item: str, basis: str) -> dict | None:
        """같은 품목·같은 비교 단위(kg / 포기)의 가장 최근 기록."""
        return next((r for r in reversed(self._load().get(item, [])) if r["basis"] == basis), None)

    def add(self, item: str, record: dict) -> None:
        data = self._load()
        data[item] = (data.get(item, []) + [record])[-self.keep:]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
