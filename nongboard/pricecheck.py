"""내가 산 값 판정 — 같은 날 시세 대비 어디쯤인지.

단계를 건너 단위를 환산하지 않는다. KAMIS 도매 규격(10kg 3포기)으로 1포기를 환산하면
6,933원인데 KAMIS 소매 1포기는 4,533원이었다(2026-10-23) — 소매 조사 포기가 더 작다.
그래서 망·kg 으로 샀으면 도매·경락과, 포기로 샀으면 소매와만 비교한다.
판정 기준은 KAMIS 가 주는 중품~상품 가격 범위다.
"""
import datetime as dt
import re
from dataclasses import dataclass, field

from . import auction, kamis, ladder
from .llm import LLM
from .memory import PurchaseMemory

SCHEMA = {
    "type": "object",
    "properties": {
        "item": {"type": "string", "description": "품목 기본명. 예: 배추"},
        "variety": {"type": ["string", "null"], "description": "적혀 있으면 품종. 예: 고랭지, 가을배추"},
        "total_price": {"type": "number", "description": "지불한 총액(원)"},
        "quantity": {"type": "number", "description": "산 단위의 개수. 예: 한 망 → 1, 두 박스 → 2. 없으면 1"},
        "unit": {"type": "string", "description": "산 단위. 예: 망, 박스, 포기, kg"},
        "unit_kg": {"type": ["number", "null"], "description": "단위 하나의 무게(kg)가 적혀 있으면. 예: 10kg 한 망 → 10"},
        "heads_per_unit": {"type": ["number", "null"], "description": "단위 하나의 포기 수가 적혀 있으면. 예: 3포기 한 망 → 3"},
        "channel": {"type": ["string", "null"], "description": "산 곳. 예: 거래처, 마트, 시장"},
    },
    "required": ["item", "variety", "total_price", "quantity", "unit", "unit_kg", "heads_per_unit", "channel"],
    "additionalProperties": False,
}

SYSTEM = """농산물 구매 문장에서 구매 정보를 뽑는다.
규칙
- 문장에 적힌 것만 옮긴다. 무게·포기 수·단가를 계산하거나 추측해서 채우지 않는다. 없으면 null.
- total_price 는 지불한 총액이다. 「한 망에 9,000원씩 두 망」이면 18000, quantity 2.
- unit 이 「포기」면 heads_per_unit 은 1 이다."""


@dataclass
class Purchase:
    item: str
    variety: str | None
    total_price: float
    quantity: float
    unit: str
    unit_kg: float | None
    heads_per_unit: float | None
    channel: str | None

    @property
    def per_unit(self) -> float:
        return self.total_price / (self.quantity or 1)

    @property
    def per_kg(self) -> float | None:
        kg = self.unit_kg if self.unit_kg else (1.0 if re.fullmatch(r"\s*kg\s*", self.unit, re.I) else None)
        return self.per_unit / kg if kg else None

    @property
    def per_head(self) -> float | None:
        heads = 1.0 if "포기" in self.unit else self.heads_per_unit
        return self.per_unit / heads if heads else None


@dataclass
class Result:
    purchase: Purchase
    lines: list[str] = field(default_factory=list)
    verdict: str = "비교 불가"
    ladder: dict | None = None  # 같은 단위 축의 기준값과 산 값 (화면 그림용)


def extract(llm: LLM, text: str) -> Purchase:
    return Purchase(**llm.extract(SYSTEM, text, SCHEMA))


def _range(entries: list[kamis.Entry], value) -> tuple[float | None, float | None]:
    """(중품, 상품) 값. value(entry) 로 꺼낸다."""
    by_rank = {e.rank: value(e) for e in entries}
    return by_rank.get("중품"), by_rank.get("상품")


def position(mine: float, low: float | None, high: float | None, name: str) -> str:
    if high is None and low is None:
        return "비교 불가"
    low = low if low is not None else high
    high = high if high is not None else low
    if mine < low:
        return f"{name} 중품보다 {(1 - mine / low) * 100:.0f}% 쌈"
    if mine > high:
        return f"{name} 상품보다 {(mine / high - 1) * 100:.0f}% 비쌈"
    return f"{name} 중품~상품 범위 안"


def judge(p: Purchase, base: kamis.Baseline | None, night: auction.Summary | None,
          memory: PurchaseMemory | None = None, today: dt.date | None = None) -> Result:
    r = Result(p)
    r.lines.append(f"산 값: {p.item} {p.quantity:g}{p.unit} {p.total_price:,.0f}원"
                   + (f" ({p.channel})" if p.channel else ""))
    basis = None
    hint = p.variety or (night.main_variety.name if night and night.main_variety else None)
    wholesale = kamis.select(base.wholesale, hint) if base else []
    retail = kamis.select(base.retail, hint) if base else []

    if p.per_kg is not None:
        basis, mine = "kg", p.per_kg
        r.lines.append(f"  → kg당 {mine:,.0f}원")
        if wholesale:
            low, high = _range(wholesale, lambda e: e.per_kg("당일"))
            r.verdict = position(mine, low, high, "KAMIS 도매")
            kind = wholesale[0].kind
            r.lines.append(f"  KAMIS 도매(중도매인 판매가, {kind}) 중품 {low or 0:,.0f} ~ 상품 {high or 0:,.0f}원/kg")
        if night:
            r.lines.append(f"  어젯밤 경락가(물량가중) {night.weighted_price:,.0f}원/kg — 산 값은 {mine / night.weighted_price:.1f}배"
                           " (경매는 중도매인이 사는 값이라 거래처 가격의 바닥선)")
    elif p.per_head is not None:
        basis, mine = "포기", p.per_head
        r.lines.append(f"  → 포기당 {mine:,.0f}원")
        if retail:
            low, high = _range(retail, lambda e: e.prices.get("당일"))
            r.verdict = position(mine, low, high, "KAMIS 소매")
            r.lines.append(f"  KAMIS 소매({retail[0].kind}) "
                           + " / ".join(f"{e.rank} {e.prices['당일']:,}원/{e.unit}" for e in retail))
        r.lines.append("  ※ 포기 크기는 조사마다 달라 도매(10kg 망) 값과는 환산해 비교하지 않는다")
    else:
        r.lines.append("  무게나 포기 수가 없어 단가를 낼 수 없다 — 「10kg 한 망」처럼 알려주면 비교한다")
        return r

    used = (wholesale if basis == "kg" else retail)
    if base and used:
        kamis_kind = used[0].kind
        source = "산 것" if p.variety else "어젯밤 경매 주력"
        if hint and not kamis.kind_matches(kamis_kind, hint):
            r.lines.append(f"  ⚠️ 품종: {source} {hint} / KAMIS 는 {kamis_kind}만 공시 — 품종이 달라 참고용")
        elif hint:
            r.lines.append(f"  품종: {source} {hint} ↔ KAMIS {kamis_kind}")
        r.lines.append(f"  ※ KAMIS 조사일 {base.regday}")
    if p.channel and "거래처" in p.channel:
        r.lines.append("  ※ 거래처 가격엔 배송·소분 비용이 들어 있을 수 있다")

    r.ladder = ladder.mark(ladder.kg(base, night, hint) if basis == "kg" else ladder.head(base, hint), mine, "산 값")
    if memory is not None and basis:
        prev = memory.last(p.item, basis)
        if prev:
            r.ladder["points"].append({"label": f"지난번 {prev['date'][5:]}", "value": prev["price"]})
            r.lines.append(f"  지난번({prev['date']}) {prev['price']:,.0f}원/{basis} → 이번 {(mine / prev['price'] - 1) * 100:+.0f}%")
        memory.add(p.item, {"date": (today or dt.date.today()).isoformat(), "basis": basis,
                            "price": round(mine), "verdict": r.verdict})
    return r


def run(llm: LLM, text: str, memory: PurchaseMemory | None = None) -> Result:
    p = extract(llm, text)
    night = auction.summarize(auction.fetch(p.item), p.item)
    return judge(p, kamis.baseline(p.item), night, memory)
