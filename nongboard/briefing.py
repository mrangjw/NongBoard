"""브리핑을 JSON 으로 — API·화면이 쓴다. 숫자는 전부 기존 모듈이 계산한 값이다."""
import datetime as dt
import json
from concurrent.futures import ThreadPoolExecutor

from . import auction, catalog, config, kamis, ladder, normal, signals


def signal_report(s: auction.Summary, previous=auction.previous_sessions) -> signals.Report | None:
    try:
        days = normal.load(s.item)
    except FileNotFoundError:
        return None
    d = dt.date.fromisoformat(s.last_bid[:10])
    recent = [signals.states(signals.today_from_summary(p), pd, days)[0] for pd, p in previous(s.item, d)]
    return signals.evaluate(signals.today_from_summary(s), d, days, recent)


def _group(g: auction.Group, total_kg: float) -> dict:
    return {"name": g.name, "price": round(g.price) if g.price else None, "tons": round(g.tons, 1),
            "share": round(g.kg / total_kg * 100, 1), "count": g.count}


def _state(x: signals.State) -> dict:
    return {"kind": x.kind, "label": x.label, "state": x.state, "detail": x.detail}


def _entry(e: kamis.Entry) -> dict:
    return {"kind": e.kind, "rank": e.rank, "unit": e.unit, "per_kg": e.per_kg("당일"),
            "today": e.prices.get("당일"), "normal": e.prices.get("평년"), "same_as_prev": e.today_equals_prev}


def _vs(today: float | None, ref: float | None) -> float | None:
    return round((today / ref - 1) * 100, 1) if today and ref else None


def history(s: auction.Summary, sessions: list[tuple[dt.date, auction.Summary]]) -> list[dict]:
    """최근 경매일의 물량가중 단가와, 그 날짜의 같은 시기·같은 요일 평소 범위(하위 5%~상위 5%)."""
    try:
        days = normal.load(s.item)
    except FileNotFoundError:
        days = None
    series = sessions + [(dt.date.fromisoformat(s.last_bid[:10]), s)]
    typical = sorted(x.kg for _, x in series)[len(series) // 2]
    out = []
    for d, x in series:
        if x.kg < typical * normal.OPEN_DAY_RATIO:  # 토요일 밤처럼 경매가 거의 없던 날
            continue
        b = normal.band(normal.comparable_days(days, d), normal.price) if days else None
        out.append({"date": d.isoformat(), "weekday": "월화수목금토일"[d.weekday()],
                    "price": round(x.weighted_price), "tons": round(x.kg / 1000, 1),
                    "band": {k: round(v) for k, v in b.items()} if b else None})
    return out


def build(s: auction.Summary | None, rows: list[dict], b: kamis.Baseline | None,
          rep: signals.Report | None, sessions: list | None = None) -> dict:
    out: dict = {"item": s.item if s else None, "night": None, "lots": [], "signals": None,
                 "kamis": None, "stages": [], "history": [], "ladder": None, "panel": rep is not None}
    hint = s.main_variety.name if s and s.main_variety else None
    if s:
        out["night"] = {
            "market": s.market, "first_bid": s.first_bid, "last_bid": s.last_bid, "count": s.count,
            "tons": round(s.kg / 1000, 1), "weighted": round(s.weighted_price), "simple": round(s.simple_mean_price),
            "by_size": [_group(g, s.kg) for g in s.by_size],
            "by_variety": [_group(g, s.kg) for g in s.by_variety],
            "by_origin": [_group(g, s.kg) for g in s.by_origin[:5]],
        }
        lots = [r for r in rows if r.get("trd_se") == "경매" and auction.is_domestic(r) and auction.kg(r) > 0]
        out["lots"] = [{"price": round(auction.amount(r) / auction.kg(r)), "kg": round(auction.kg(r)),
                        "variety": r.get("gds_sclsf_nm")} for r in lots]
    if rep:
        out["signals"] = {"date": rep.date.isoformat(), "years": rep.years,
                          "alerts": [_state(x) for x in rep.alerts], "ongoing": [_state(x) for x in rep.ongoing],
                          "states": [_state(x) for x in rep.states]}
    if b:
        out["kamis"] = {"regday": b.regday.isoformat(), "wholesale": [_entry(e) for e in b.wholesale],
                        "retail": [_entry(e) for e in b.retail]}
        retail = kamis.top(kamis.select(b.retail, hint))
        wholesale = kamis.top(kamis.select(b.wholesale, hint))
        if wholesale and not wholesale.unit_kg:  # 수박 1개·오이 50개처럼 무게 없는 도매 규격
            out["stages"].append({"stage": "도매", "value": wholesale.prices["당일"], "unit": f"원/{wholesale.unit}",
                                  "vs_normal": _vs(wholesale.prices["당일"], wholesale.prices["평년"]),
                                  "kind": wholesale.kind})
        if retail:
            out["stages"].append({"stage": "소매", "value": retail.prices["당일"], "unit": f"원/{retail.unit}",
                                  "vs_normal": _vs(retail.prices["당일"], retail.prices["평년"]), "kind": retail.kind})
        if wholesale and wholesale.unit_kg:
            out["stages"].append({"stage": "도매", "value": round(wholesale.per_kg("당일")), "unit": "원/kg",
                                  "vs_normal": _vs(wholesale.prices["당일"], wholesale.prices["평년"]),
                                  "kind": wholesale.kind})
    out["ladder"] = ladder.kg(b, s, hint)
    if s and sessions is not None:
        out["history"] = history(s, sessions)
    if s:
        price = next((x for x in (rep.states if rep else []) if x.kind == "price"), None)
        normal_price = None
        if price is not None:
            groups = normal.comparable_days(normal.load(s.item), dt.date.fromisoformat(s.last_bid[:10]))
            normal_price = normal.compare(groups, "단가", s.weighted_price, normal.price).normal
        out["stages"].append({"stage": "경락", "value": round(s.weighted_price), "unit": "원/kg",
                              "vs_normal": _vs(s.weighted_price, normal_price),
                              "kind": s.main_variety.name if s.main_variety else None})
    return out


LAST = config.ROOT / "data" / "cache" / "brief"


def fetch(item: str) -> dict:
    """브리핑. 경매·KAMIS 조회가 실패하면 마지막으로 성공한 브리핑을 돌려주고 stale 에 그 시각과 이유를 적는다."""
    path = LAST / f"{catalog.canonical(item)}.json"
    try:
        out = _fetch(item)
    except (OSError, ValueError) as e:  # 연결 실패·타임아웃·JSON 아닌 응답
        if not path.exists():
            raise
        out = json.loads(path.read_text(encoding="utf-8"))
        out["stale"] = {"at": out.get("fetched_at"), "reason": type(e).__name__}
        return out
    out["fetched_at"] = dt.datetime.now().isoformat(timespec="minutes")
    if out["night"]:  # 경매 전 빈 결과로 마지막 브리핑을 덮지 않는다
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def _fetch(item: str) -> dict:
    # 경매 조회와 KAMIS 조회는 서로 기다릴 이유가 없어 동시에 돈다(대부분 네트워크 대기다)
    with ThreadPoolExecutor(max_workers=2) as pool:
        base = pool.submit(kamis.baseline, item)
        rows = auction.fetch(item)
        s = auction.summarize(rows, item)
        if not s:
            return build(None, rows, base.result(), None)
        # 신호용 직전 3개와 평소 범위 띠용 최근 경매일을 한 번에 받는다
        sessions = auction.previous_sessions(item, dt.date.fromisoformat(s.last_bid[:10]), n=12, lookback=16)
        rep = signal_report(s, previous=lambda *_: sessions[-3:])
        return build(s, rows, base.result(), rep, sessions)
