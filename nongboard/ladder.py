"""가격 사다리 — 같은 단위 축 하나에 단계별 기준값과 내 값(기사 값)을 놓는 그림의 데이터.

kg 축: 경락(물량가중) · KAMIS 도매 중품~상품 범위 · (소매가 kg 단위인 품목이면) KAMIS 소매
낱개 축: KAMIS 소매 (포기·개 — 단계를 건너 단위를 환산하지 않는다)
"""
from . import auction, kamis


def _range(entries: list[kamis.Entry], value) -> dict | None:
    by = {e.rank: value(e) for e in entries if value(e)}
    if not by:
        return None
    vals = [v for k, v in by.items() if k in ("중품", "상품")] or list(by.values())
    return {"low": round(min(vals)), "high": round(max(vals))}


def kg(base: kamis.Baseline | None, night: auction.Summary | None, hint: str | None) -> dict:
    points, rng = [], None
    if night:
        points.append({"label": "경락 물량가중", "value": round(night.weighted_price)})
    if base:
        wholesale = kamis.select(base.wholesale, hint)
        if r := _range(wholesale, lambda e: e.per_kg("당일")):
            rng = r | {"label": f"KAMIS 도매 중품~상품 · {wholesale[0].kind}"}
        retail_kg = [e for e in kamis.select(base.retail, hint) if e.unit_kg]
        if top := kamis.top(retail_kg):
            points.append({"label": "KAMIS 소매", "value": round(top.per_kg("당일"))})
    return {"unit": "원/kg", "range": rng, "points": points, "mine": None}


def head(base: kamis.Baseline | None, hint: str | None) -> dict:
    points, rng = [], None
    if base:
        retail = kamis.select(base.retail, hint)
        r = _range(retail, lambda e: e.prices.get("당일"))
        if r and r["low"] != r["high"]:
            rng = r | {"label": f"KAMIS 소매 중품~상품 · {retail[0].kind}"}
        elif r:
            points.append({"label": f"KAMIS 소매 · {retail[0].kind}", "value": r["low"]})
    unit = kamis.select(base.retail, hint)[0].unit if base and base.retail else "포기"
    return {"unit": f"원/{unit}", "range": rng, "points": points, "mine": None}


def mark(ladder: dict, value: float, label: str) -> dict:
    return ladder | {"mine": {"label": label, "value": round(value)}}
