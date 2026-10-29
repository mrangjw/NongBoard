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
            rng = r | {"label": f"KAMIS 도매 {kamis.rank_span(wholesale)} · {wholesale[0].kind}"}
        retail_kg = [e for e in kamis.select(base.retail, hint) if e.unit_kg]
        if top := kamis.top(retail_kg):
            points.append({"label": "KAMIS 소매", "value": round(top.per_kg("당일"))})
    return {"unit": "원/kg", "range": rng, "points": points, "mine": None}


def head(base: kamis.Baseline | None, hint: str | None, piece: str | None = None) -> dict:
    """낱개 축. KAMIS 소매 '10개' 단위는 개당으로 나눠 놓는다."""
    points, rng = [], None
    retail = [e for e in kamis.select(base.retail, hint) if e.piece and (piece is None or e.piece == piece)] \
        if base else []
    if retail:
        r = _range(retail, lambda e: e.per_piece("당일"))
        if r and r["low"] != r["high"]:
            rng = r | {"label": f"KAMIS 소매 {kamis.rank_span(retail)} · {retail[0].kind}"}
        elif r:
            points.append({"label": f"KAMIS 소매 · {retail[0].kind}", "value": r["low"]})
    unit = piece or (retail[0].piece if retail else "포기")
    whole = [e for e in kamis.select(base.wholesale, hint) if e.piece == unit] if base else []
    if top := kamis.top(whole):  # 애호박 20개처럼 도매도 낱개로 공시되면 같은 축에 놓는다
        points.append({"label": f"KAMIS 도매 · {top.kind}", "value": round(top.per_piece("당일"))})
    return {"unit": f"원/{unit}", "range": rng, "points": points, "mine": None}


def mark(ladder: dict, value: float, label: str) -> dict:
    return ladder | {"mine": {"label": label, "value": round(value)}}
