"""일별 패널 — 경매 원천(katOrigin) 행을 낙찰일별 물량·금액·품종·산지로 접는다.

처음 만들기: 받아 둔 원천 파일이 있으면 scripts/build_daily_panel.py, 없으면 backfill() 이 2021년부터 주 단위로 받는다.
  backfill 은 공공데이터포털 하루 호출 한도에 걸리면 받은 데까지 「작성 중」 파일에 남기고 멈춘다.
  다음 날 이어 받다가 오늘까지 차면 정식 패널이 된다(그 전엔 평소 범위·알림을 켜지 않는다 — 몇 년치로는 「평소」가 아니다).
그 뒤로는 update() 가 최근 몇 주만 다시 받아 그 날짜들을 덮어쓴다(원천 파일을 서버에 둘 필요가 없다).

교정 규칙 (전부 실측 근거가 있다)
  - 날짜는 낙찰일 scsbd_dt. 비어 있으면 정산일-1 (실측상 95% 가 D-1).
  - 수입·비경매 제외.
  - 물량은 unit_tot_qty, 없으면 qty × unit_qty. 금액은 totprc.
  - 휴장일은 행이 없을 뿐 0 을 넣지 않는다(평년이 눌리지 않게).
"""
import datetime as dt
import gzip
import json
import urllib.error
from collections import defaultdict
from collections.abc import Iterable

from . import auction, catalog, normal, regions

TOP_COUNTIES = 10
REFRESH_WEEKS = 2  # 정산이 늦게 들어오는 날이 있어 최근 2주는 매번 다시 접는다
START = dt.date(2021, 1, 4)  # 2026년 비교에 쓰는 직전 5년의 첫 월요일. 해가 바뀌면 앞 해는 쓰지 않을 뿐 남아 있어도 된다
SAVE_EVERY = 8  # 이어 받기 중 이 주 수마다 「작성 중」 파일에 저장


class QuotaExceeded(Exception):
    """공공데이터포털 하루 호출 한도 초과(HTTP 429, 코드 22). 다음 날 이어 받는다."""


def bid_date(r: dict) -> str | None:
    if r.get("scsbd_dt"):
        return r["scsbd_dt"][:10]
    if r.get("trd_clcln_ymd"):
        return (dt.date.fromisoformat(r["trd_clcln_ymd"][:10]) - dt.timedelta(days=1)).isoformat()
    return None


def row_kg(r: dict) -> float:
    return float(r.get("unit_tot_qty") or 0) or auction.kg(r)


def fold(rows: Iterable[dict]) -> tuple[dict[str, dict], dict]:
    """행 → 낙찰일별 집계. 두 번째 값은 몇 행을 받아 몇 행을 썼는지."""
    days: dict[str, dict] = defaultdict(lambda: {
        "kg": 0.0, "amt": 0.0, "lots": 0,
        "variety": defaultdict(float), "province": defaultdict(float), "county": defaultdict(float)})
    raw = kept = estimated = 0
    for r in rows:
        raw += 1
        if r.get("trd_se") != "경매" or not auction.is_domestic(r):
            continue
        d, q = bid_date(r), row_kg(r)
        if not d or q <= 0:
            continue
        kept += 1
        estimated += not r.get("scsbd_dt")
        c = days[d]
        c["kg"] += q
        c["amt"] += float(r.get("totprc") or 0) or auction.amount(r)
        c["lots"] += 1
        c["variety"][r.get("gds_sclsf_nm") or "(미상)"] += q
        c["province"][regions.province(r.get("plor_nm"))] += q
        c["county"][regions.county(r.get("plor_nm"))] += q

    out = {}
    for d, c in sorted(days.items()):
        counties = sorted(c["county"].items(), key=lambda x: -x[1])[:TOP_COUNTIES]
        out[d] = {
            "kg": round(c["kg"]), "amt": round(c["amt"]), "lots": c["lots"],
            "variety": {k: round(v) for k, v in sorted(c["variety"].items(), key=lambda x: -x[1])},
            "province": {k: round(v) for k, v in sorted(c["province"].items(), key=lambda x: -x[1])},
            "county": {k: round(v) for k, v in counties},
        }
    return out, {"rows_raw": raw, "rows_kept": kept, "bid_date_estimated": estimated}


def meta(item: str, market: str, days: dict, **extra) -> dict:
    return {"item": item, "market": market, "days": len(days),
            "first": min(days) if days else None, "last": max(days) if days else None,
            "built_at": dt.datetime.now().isoformat(timespec="seconds")} | extra


def write(item: str, days: dict, market: str = "110001", **extra) -> dict:
    path = normal.panel_path(item, market)
    path.parent.mkdir(parents=True, exist_ok=True)
    m = meta(catalog.canonical(item), market, days, **extra)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump({"meta": m, "days": dict(sorted(days.items()))}, f, ensure_ascii=False, separators=(",", ":"))
    normal.clear_cache()
    return m


def update(item: str, today: dt.date | None = None, weeks: int = REFRESH_WEEKS, market: str = "110001",
           fetch=auction.fetch_origin) -> dict:
    """최근 weeks 주를 다시 받아 패널에 덮어쓴다. 패널이 없으면 FileNotFoundError(처음 생성은 빌드 스크립트)."""
    days = dict(normal.load(item, market))
    today = today or dt.date.today()
    start = today - dt.timedelta(weeks=weeks)
    if days:  # 며칠 갱신을 못 했으면 마지막 날 다음부터 이어받는다
        start = min(start, dt.date.fromisoformat(max(days)) + dt.timedelta(days=1))
    rows: list[dict] = []
    a = start
    while a <= today:  # 1주씩 끊어 받는다(긴 범위는 서버가 타임아웃)
        rows += fetch(item, a, min(a + dt.timedelta(days=6), today), market)
        a += dt.timedelta(days=7)
    fresh, stats = fold(rows)
    # 정산일 start 로 받은 행의 낙찰일은 대부분 start-1 이라, start 이전 날짜는 일부만 받은 셈이다 → 기존 값을 둔다
    cut = start.isoformat()
    days = {d: v for d, v in days.items() if d < cut} | {d: v for d, v in fresh.items() if d >= cut}
    return write(item, days, market, refreshed_from=start.isoformat(), **stats)


def partial_path(item: str, market: str = "110001"):
    return normal.panel_path(item, market).with_name(f"{catalog.canonical(item)}_{market}_daily.partial.json.gz")


def _read(path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def _add_day(a: dict, b: dict) -> dict:
    """같은 낙찰일이 두 번 나뉘어 받아진 경우(정산일이 다음 주로 넘어간 행) 합친다."""
    out = {"kg": a["kg"] + b["kg"], "amt": a["amt"] + b["amt"], "lots": a["lots"] + b["lots"]}
    for k in ("variety", "province", "county"):
        merged = dict(a[k])
        for name, v in b[k].items():
            merged[name] = merged.get(name, 0) + v
        out[k] = dict(sorted(merged.items(), key=lambda x: -x[1]))
    out["county"] = dict(list(out["county"].items())[:TOP_COUNTIES])
    return out


def save_partial(item: str, days: dict, fetched_to: dt.date, market: str = "110001") -> None:
    path = partial_path(item, market)
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump({"meta": meta(catalog.canonical(item), market, days, fetched_to=fetched_to.isoformat()),
                   "days": dict(sorted(days.items()))}, f, ensure_ascii=False, separators=(",", ":"))


def backfill(item: str, today: dt.date | None = None, market: str = "110001", fetch=auction.fetch_origin) -> dict:
    """정식 패널이 없는 품목을 이어 받는다. 한도에 걸리면 QuotaExceeded(받은 데까지는 저장된다)."""
    today = today or dt.date.today()
    part = partial_path(item, market)
    if part.exists():
        saved = _read(part)
        days, a = saved["days"], dt.date.fromisoformat(saved["meta"]["fetched_to"]) + dt.timedelta(days=1)
    else:
        days, a = {}, START
    weeks = 0
    while a <= today:
        b = min(a + dt.timedelta(days=6), today)
        try:
            fresh, _ = fold(fetch(item, a, b, market))
        except urllib.error.HTTPError as e:
            if e.code == 429:
                save_partial(item, days, a - dt.timedelta(days=1), market)
                raise QuotaExceeded(item) from e
            raise
        for d, v in fresh.items():
            days[d] = _add_day(days[d], v) if d in days else v
        weeks += 1
        if weeks % SAVE_EVERY == 0:
            save_partial(item, days, b, market)
        a = b + dt.timedelta(days=1)
    m = write(item, days, market, backfilled_from=START.isoformat())
    part.unlink(missing_ok=True)
    return m
