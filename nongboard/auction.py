"""어젯밤 경매 분포 — aT 도매시장 실시간 경매정보(katRealTime2).

실측으로 알아낸 것:
  - 등급·규격·물량·금액 집계값이 없다. 재료는 있으므로 직접 계산한다.
      물량kg = qty × unit_qty      금액 = qty × scsbd_prc
  - trd_clcln_ymd 는 정산일이라 「오늘」로 조회하면 어젯밤 낙찰분이 온다.
    리포트 기준은 낙찰 시각 scsbd_dt 다.
  - 31일만 보존된다.
  - 건수 단순평균은 소량 거래에 끌린다(배추는 소량이 비싸 위로, 사과·오이는 소량이 싸서 아래로). 시세는 물량가중이다.
"""
import datetime as dt
import json
import statistics
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
from dataclasses import dataclass, field

from . import catalog, config, http, regions

BASE = "https://apis.data.go.kr/B552845/katRealTime2/trades2"
ORIGIN = "https://apis.data.go.kr/B552845/katOrigin/trades"  # 경매 원천. 2020-01-06 부터 소급된다
PAGE = 1000
IMPORT_MARKS = ("중국", "수입")
SIZE_BINS = (("~100kg", 100), ("100~500kg", 500), ("500kg~2t", 2000), ("2t 이상", float("inf")))


def kg(r: dict) -> float:
    return float(r.get("qty") or 0) * float(r.get("unit_qty") or 0)


def amount(r: dict) -> float:
    return float(r.get("qty") or 0) * float(r.get("scsbd_prc") or 0)


def is_domestic(r: dict) -> bool:
    return not any(m in (r.get("plor_nm") or "") for m in IMPORT_MARKS) \
        and "수입" not in (r.get("gds_sclsf_nm") or "")


def _call(conds: dict, page: int, rows: int, base: str = BASE) -> dict:
    # 키는 이미 인코딩된 값이라 그대로 붙인다. cond[...] 는 대괄호까지 인코딩해야 먹는다.
    q = f"serviceKey={config.require('DATA_GO_KR_KEY')}&pageNo={page}&numOfRows={rows}&returnType=json"
    for k, v in conds.items():
        q += "&" + urllib.parse.quote(f"cond[{k}]", safe="") + "=" + urllib.parse.quote(str(v), safe="")
    return http.get_json(f"{base}?{q}", timeout=90).get("response", {})


CACHE = config.ROOT / "data" / "cache" / "auction"
SETTLED_AFTER = 2  # 정산일이 이 일수보다 지나면 결과가 바뀌지 않는 것으로 보고 저장해 둔다


def fetch_settled(item: str, settled: dt.date, market: str = "110001") -> list[dict]:
    """정산일 하루치 전건. 지난 정산일은 로컬에 저장해 다시 받지 않는다."""
    item = catalog.canonical(item)
    path = CACHE / f"{item}_{market}_{settled}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    rows = _fetch_settled(item, settled, market)
    if (dt.date.today() - settled).days > SETTLED_AFTER:
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return rows


def _fetch_settled(item: str, settled: dt.date, market: str) -> list[dict]:
    conds = {"trd_clcln_ymd::EQ": settled.isoformat(), "whsl_mrkt_cd::EQ": market,
             "gds_mclsf_nm::EQ": catalog.get(item).auction_name}
    return fetch_all(conds)


def fetch_all(conds: dict, base: str = BASE) -> list[dict]:
    total = int(_call(conds, 1, 1, base).get("body", {}).get("totalCount") or 0)
    rows: list[dict] = []
    for pg in range(1, (total - 1) // PAGE + 2 if total else 1):
        body = _call(conds, pg, PAGE, base).get("body", {})
        rows += (body.get("items") or {}).get("item") or []
    return rows


def fetch_origin(item: str, start: dt.date, end: dt.date, market: str = "110001") -> list[dict]:
    """경매 원천 정산일 범위 전건. 1년 범위는 서버가 타임아웃하므로 호출자가 주 단위로 끊는다."""
    return fetch_all({"whsl_mrkt_cd::EQ": market, "gds_mclsf_nm::EQ": catalog.get(item).auction_name,
                      "trd_clcln_ymd::GTE": start.isoformat(), "trd_clcln_ymd::LTE": end.isoformat()}, ORIGIN)


def fetch(item: str, market: str = "110001", today: dt.date | None = None) -> list[dict]:
    """정산일 오늘·내일 두 날을 받는다. 어젯밤 낙찰분과 오늘 낮 낙찰분이 갈라져 들어오기 때문."""
    today = today or dt.date.today()
    return _fetch_many(item, [today, today + dt.timedelta(days=1)], market)


def _fetch_many(item: str, settled: list[dt.date], market: str) -> list[dict]:
    """정산일 여러 날을 동시에 받는다(하루씩 차례로 받으면 브리핑 한 번에 30초 가까이 걸렸다)."""
    with ThreadPoolExecutor(max_workers=len(settled)) as pool:
        return [r for rows in pool.map(lambda d: fetch_settled(item, d, market), settled) for r in rows]


def by_bid_date(rows: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r.get("scsbd_dt"):
            out[r["scsbd_dt"][:10]].append(r)
    return dict(out)


def previous_sessions(item: str, before: dt.date, n: int = 3, market: str = "110001",
                      lookback: int = 7) -> list[tuple[dt.date, "Summary"]]:
    """before 이전 낙찰일 n개의 요약(오래된 날이 앞). 정산일을 거슬러 받아 낙찰일로 다시 묶는다."""
    rows = _fetch_many(item, [before - dt.timedelta(days=k) for k in range(lookback)], market)
    sessions = []
    for d, group in sorted(by_bid_date(rows).items()):
        if d < before.isoformat() and (s := summarize(group, item)):
            sessions.append((dt.date.fromisoformat(d), s))
    return sessions[-n:]


@dataclass
class Group:
    name: str
    price: float | None  # 원/kg, 물량가중
    kg: float
    count: int

    @property
    def tons(self) -> float:
        return self.kg / 1000


@dataclass
class Summary:
    item: str
    market: str
    first_bid: str
    last_bid: str
    latest_update: str
    count: int
    kg: float
    weighted_price: float
    simple_mean_price: float
    by_size: list[Group] = field(default_factory=list)
    by_variety: list[Group] = field(default_factory=list)
    by_origin: list[Group] = field(default_factory=list)
    by_province: list[Group] = field(default_factory=list)
    by_corp: list[Group] = field(default_factory=list)
    excluded: int = 0
    raw_count: int = 0

    @property
    def main_variety(self) -> Group | None:
        return self.by_variety[0] if self.by_variety else None


def _group(name: str, rows: list[dict]) -> Group:
    q = sum(kg(r) for r in rows)
    a = sum(amount(r) for r in rows)
    return Group(name, a / q if q else None, q, len(rows))


def _grouped(rows: list[dict], key) -> list[Group]:
    buckets: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        buckets[key(r)].append(r)
    return sorted((_group(k, g) for k, g in buckets.items()), key=lambda g: -g.kg)


def _size_bin(k: float) -> str:
    return next(name for name, upper in SIZE_BINS if k < upper)


def summarize(rows: list[dict], item: str, market_name: str = "서울가락") -> Summary | None:
    sold = [r for r in rows if r.get("trd_se") == "경매" and r.get("scsbd_dt") and kg(r) > 0]
    dom = [r for r in sold if is_domestic(r)]
    if not dom:
        return None
    item = catalog.canonical(item)
    bids = sorted(r["scsbd_dt"] for r in dom)
    total = _group(item, dom)
    by_size = {g.name: g for g in _grouped(dom, lambda r: _size_bin(kg(r)))}
    return Summary(
        item=item,
        market=market_name,
        first_bid=bids[0][:16],
        last_bid=bids[-1][:16],
        latest_update=max(r.get("mdfcn_dt") or "" for r in dom)[:16],
        count=len(dom),
        kg=total.kg,
        weighted_price=total.price,
        simple_mean_price=statistics.mean(amount(r) / kg(r) for r in dom),
        by_size=[by_size[n] for n, _ in SIZE_BINS if n in by_size],
        by_variety=_grouped(dom, lambda r: r.get("gds_sclsf_nm") or "(미상)"),
        by_origin=_grouped(dom, lambda r: r.get("plor_nm") or "(미상)"),
        by_province=_grouped(dom, lambda r: regions.province(r.get("plor_nm"))),
        by_corp=_grouped(dom, lambda r: r.get("corp_nm") or "(미상)"),
        excluded=len(rows) - len(dom),
        raw_count=len(rows),
    )
