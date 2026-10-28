"""같은 시기의 「평소」 — 일별 패널에서 과거 5개 연도를 꺼내 비교한다.

  비교 대상 = 직전 5개 연도, 같은 날짜 ±3주, 같은 요일, 영업일
  평년      = 연도별 평균 5개에서 최고·최저를 뺀 3개 평균 (KAMIS 평년과 같은 방식)

요일을 맞추는 이유: 배추·가락은 토요일 밤 경매가 거의 없고(중앙값 10톤) 일요일 밤은
월요일 장을 위한 큰 경매다(378톤, 2023~ 실측). 요일을 섞으면 평소 범위가 넓어져 신호가 묻힌다.
"""
import datetime as dt
import gzip
import json
import statistics
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import catalog, config

PANEL_DIR = config.ROOT / "data" / "panel"
YEARS = 5
WINDOW_DAYS = 21
OPEN_DAY_RATIO = 0.2  # 같은 창 중앙값의 20% 미만인 날은 경매가 안 열린 날의 잔여분으로 본다


def panel_path(item: str, market: str = "110001") -> Path:
    return PANEL_DIR / f"{catalog.canonical(item)}_{market}_daily.json.gz"


def has_panel(item: str, market: str = "110001") -> bool:
    return panel_path(item, market).exists()


def load(item: str, market: str = "110001") -> dict[str, dict]:
    """패널이 없으면 FileNotFoundError — 부르는 쪽이 「평소 범위 없음」으로 처리한다.
    매일 갱신이 파일을 바꾸면 수정 시각이 달라져 다시 읽는다(떠 있는 서버도 새 값을 본다)."""
    path = panel_path(item, market)
    return _read(path, path.stat().st_mtime_ns)


@lru_cache(maxsize=64)
def _read(path: Path, mtime_ns: int) -> dict[str, dict]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)["days"]


def clear_cache() -> None:
    _read.cache_clear()


def _same_day(d: dt.date, year: int) -> dt.date:
    try:
        return d.replace(year=year)
    except ValueError:  # 2/29
        return d.replace(year=year, day=28)


def comparable_days(days: dict[str, dict], d: dt.date) -> dict[int, list[dict]]:
    """연도 → 같은 시기·같은 요일 영업일 목록."""
    out: dict[int, list[dict]] = {}
    for year in range(d.year - YEARS, d.year):
        center = _same_day(d, year)
        window = [center + dt.timedelta(days=k) for k in range(-WINDOW_DAYS, WINDOW_DAYS + 1)]
        present = [days[w.isoformat()] for w in window if w.isoformat() in days]
        if not present:
            continue
        floor = statistics.median(p["kg"] for p in present) * OPEN_DAY_RATIO
        same = [days[w.isoformat()] for w in window
                if w.weekday() == d.weekday() and w.isoformat() in days and days[w.isoformat()]["kg"] >= floor]
        if same:
            out[year] = same
    return out


def normal_value(per_year: list[float]) -> float | None:
    if not per_year:
        return None
    if len(per_year) >= 5:
        per_year = sorted(per_year)[1:-1]
    return statistics.mean(per_year)


def percentile(value: float, pool: list[float]) -> float:
    """pool 안에서 value 보다 작은 값의 비율(0~100). 같은 값은 절반으로 센다."""
    if not pool:
        return 50.0
    below = sum(1 for p in pool if p < value)
    equal = sum(1 for p in pool if p == value)
    return 100 * (below + equal / 2) / len(pool)


@dataclass
class Compare:
    name: str
    today: float
    normal: float | None
    pct: float  # 같은 시기 분포에서의 백분위
    n: int      # 비교한 영업일 수
    years: int

    @property
    def change(self) -> float | None:
        return self.today / self.normal - 1 if self.normal else None


def compare(groups: dict[int, list[dict]], name: str, today: float, metric) -> Compare:
    """metric(day) → 값 또는 None. 연도별 평균으로 평년, 전체 영업일로 백분위."""
    per_year, pool = [], []
    for days in groups.values():
        vals = [v for v in (metric(x) for x in days) if v is not None]
        if vals:
            per_year.append(statistics.mean(vals))
            pool += vals
    return Compare(name, today, normal_value(per_year), percentile(today, pool), len(pool), len(per_year))


def price(day: dict) -> float | None:
    return day["amt"] / day["kg"] if day["kg"] else None


def share(field: str, key: str):
    return lambda day: day[field].get(key, 0) / day["kg"] if day["kg"] else None


def band(groups: dict[int, list[dict]], metric) -> dict | None:
    """같은 시기 과거 영업일 값의 하위 5% · 중앙값 · 상위 5% (신호 기준과 같은 경계)."""
    pool = sorted(v for days in groups.values() for v in (metric(x) for x in days) if v is not None)
    if len(pool) < 10:
        return None
    at = lambda q: pool[min(len(pool) - 1, int(q * (len(pool) - 1) + 0.5))]  # noqa: E731
    return {"low": at(0.05), "mid": at(0.5), "high": at(0.95), "n": len(pool)}
