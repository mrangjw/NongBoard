"""평소와 다를 때만 알리는 신호.

상태 판정은 임의의 % 가 아니라 같은 시기·같은 요일 과거 영업일 분포의 위치로 한다.
하위 5% 밖이면 「낮음」, 상위 5% 밖이면 「높음」, 그 사이는 「평소」.

알림은 상태가 「새로 바뀐 날」에만 낸다(최근 3영업일 안에 같은 상태가 없었을 때). 2024~2025년에 매일 상태만 보고 알리면 영업일의
76~87% 에서 신호가 떴다 — 가격이 몇 달씩 평년보다 높은 시기엔 같은 말을 매일 반복하고,
비중 0% 인 작은 산지가 1% 가 돼도 백분위로는 극단이 되기 때문이다. 그래서
  - 이어지는 상태는 알림이 아니라 현황 한 줄로 보여주고
  - 산지는 「주산지(가장 많이 들어온 도)가 평소와 다른가」 하나만 본다.
  - 평소↔높음을 하루씩 오가는 깜빡임은 같은 알림으로 친다(직전 하루만 보면 20~29%).
"""
import datetime as dt
from collections import Counter
from dataclasses import dataclass, field

from . import auction, normal

LOW, HIGH = 5, 95
MIN_POOL = 10  # 비교할 과거 영업일이 이보다 적으면 판단하지 않는다
RECENT = 3     # 이 영업일 수 안에 같은 상태가 있었으면 새 알림이 아니다
NORMAL = "평소"


@dataclass
class State:
    kind: str    # volume / price / variety / origin
    label: str   # 화면에 쓸 이름
    state: str   # 낮음 / 평소 / 높음, 주산지는 「평소」 또는 도 이름
    detail: str


@dataclass
class Report:
    date: dt.date
    states: list[State]
    alerts: list[State] = field(default_factory=list)   # 새로 바뀐 상태
    ongoing: list[State] = field(default_factory=list)  # 어제도 같았던 평소 아닌 상태
    years: int = 0


def today_from_summary(s: auction.Summary) -> dict:
    """경매 요약을 패널의 하루 형식으로 맞춘다."""
    return {
        "kg": s.kg,
        "amt": s.weighted_price * s.kg,
        "variety": {g.name: g.kg for g in s.by_variety},
        "province": {g.name: g.kg for g in s.by_province},
    }


def _level(c: normal.Compare) -> str:
    if c.n < MIN_POOL:
        return NORMAL
    return "낮음" if c.pct < LOW else "높음" if c.pct > HIGH else NORMAL


def _rank(c: normal.Compare) -> str:
    if c.pct > 50:
        top = 100 - c.pct
        return f"상위 {top:.0f}%" if top >= 1 else "상위 1% 미만"
    return f"하위 {c.pct:.0f}%" if c.pct >= 1 else "하위 1% 미만"


def _number(c: normal.Compare, unit: str) -> str:
    return (f"{c.today:,.0f}{unit} (평년 {c.normal:,.0f}{unit}, {c.change * 100:+.0f}%)"
            f" · 같은 시기 {c.n}일 중 {_rank(c)}")


def _share(c: normal.Compare) -> str:
    return f"{c.today * 100:.0f}% (평년 {c.normal * 100:.0f}%) · 같은 시기 {c.n}일 중 {_rank(c)}"


def _top(dist: dict[str, float]) -> str | None:
    return max(dist, key=dist.get) if dist else None


def states(today: dict, d: dt.date, days: dict[str, dict]) -> tuple[list[State], int]:
    groups = normal.comparable_days(days, d)
    out = []
    vol = normal.compare(groups, "반입량", today["kg"] / 1000, lambda x: x["kg"] / 1000)
    unit = "톤"
    if max(vol.today, vol.normal or 0) < 10:  # 마늘·건고추처럼 가락 경매 물량이 적은 품목은 톤으로 쓰면 0 이 된다
        vol, unit = normal.compare(groups, "반입량", today["kg"], lambda x: x["kg"]), "kg"
    out.append(State("volume", "반입량", _level(vol), _number(vol, unit)))
    prc = normal.compare(groups, "물량가중 단가", normal.price(today), normal.price)
    out.append(State("price", "물량가중 단가", _level(prc), _number(prc, "원/kg")))
    main = _top(today["variety"])
    if main:
        var = normal.compare(groups, main, normal.share("variety", main)(today), normal.share("variety", main))
        out.append(State("variety", f"{main} 비중", _level(var), _share(var)))
    pooled = [x for v in groups.values() for x in v]
    usual = Counter(_top(x["province"]) for x in pooled if x["province"]).most_common(1)
    here = _top(today["province"])
    if usual and here:
        usual_top, count = usual[0]
        share_today = today["province"][here] / today["kg"]
        same = here == usual_top
        out.append(State("origin", "주산지", NORMAL if same else here,
                         f"{here} {share_today * 100:.0f}% · 평소 주산지 {usual_top}"
                         f"(같은 시기 {len(pooled)}일 중 {count}일)"))
    return out, len(groups)


def evaluate(today: dict, d: dt.date, days: dict[str, dict], recent: list[list[State]] | None = None) -> Report:
    """recent = 직전 영업일들의 상태(가까운 날이 뒤). 없으면 평소 아닌 상태를 전부 새 알림으로 본다."""
    now, years = states(today, d, days)
    seen = {(s.kind, s.state) for day in (recent or [])[-RECENT:] for s in day}
    alerts = [s for s in now if s.state != NORMAL and (s.kind, s.state) not in seen]
    ongoing = [s for s in now if s.state != NORMAL and (s.kind, s.state) in seen]
    return Report(d, now, alerts, ongoing, years)


def describe(s: State) -> str:
    head = f"주산지가 평소와 다름" if s.kind == "origin" else f"{s.label} {s.state}"
    return f"{head} — {s.detail}"
