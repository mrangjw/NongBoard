"""내가 산 값 판정 — 같은 날 시세 대비 어디쯤인지.

단계를 건너 단위를 환산하지 않는다. KAMIS 도매 규격(10kg 3포기)으로 1포기를 환산하면
6,933원인데 KAMIS 소매 1포기는 4,533원이었다(2026-10-23) — 소매 조사 포기가 더 작다.
그래서 망·kg 으로 샀으면 도매·경락과, 낱개(포기·개 등)로 샀으면 같은 낱개 단위의 소매와만 비교한다.
KAMIS 소매 단위는 품목마다 다르다(배추·양배추 1포기, 무 1개, 양파·대파·당근 1kg, 2026-10-26).
kg 소매가 있는 품목을 마트·시장에서 kg 으로 샀으면 소매를 판정 기준으로 쓴다.
판정 기준은 KAMIS 가 주는 중품~상품 가격 범위다(감귤 M과·S과처럼 등급 이름이 다르면 공시된 등급 전부).
"""
import datetime as dt
import re
from dataclasses import dataclass, field

from . import auction, catalog, kamis, ladder
from .llm import LLM
from .memory import PurchaseMemory

PIECES = ("포기", "개", "통", "단", "송이")
RETAIL_CHANNELS = ("마트", "시장", "슈퍼", "동네", "가게", "온라인", "편의점")

SCHEMA = {
    "type": "object",
    "properties": {
        "item": {"type": "string", "description": "품목 이름. 적힌 그대로. 예: 배추, 사과, 애호박, 샤인머스켓"},
        "variety": {"type": ["string", "null"], "description": "적혀 있으면 품종. 예: 고랭지, 가을배추"},
        "total_price": {"type": "number", "description": "지불한 총액(원)"},
        "quantity": {"type": "number", "description": "산 단위의 개수. 예: 한 망 → 1, 두 박스 → 2. 없으면 1"},
        "unit": {"type": "string", "description": "산 단위. 예: 망, 박스, 포기, 개, kg"},
        "unit_kg": {"type": ["number", "null"], "description": "단위 하나의 무게(kg)가 적혀 있으면. 예: 10kg 한 망 → 10"},
        "heads_per_unit": {"type": ["number", "null"],
                           "description": "단위 하나에 든 낱개 수가 적혀 있으면. 예: 3포기 한 망 → 3, 20개 한 박스 → 20"},
        "piece_word": {"type": ["string", "null"],
                       "description": "heads_per_unit 의 낱개 단위. 예: 3포기 한 망 → 포기, 20개 한 박스 → 개"},
        "channel": {"type": ["string", "null"], "description": "산 곳. 예: 거래처, 마트, 시장"},
    },
    "required": ["item", "variety", "total_price", "quantity", "unit", "unit_kg", "heads_per_unit", "piece_word",
                 "channel"],
    "additionalProperties": False,
}

SYSTEM = """농산물 구매 문장에서 구매 정보를 뽑는다.
규칙
- 문장에 적힌 것만 옮긴다. 무게·포기 수·단가를 계산하거나 추측해서 채우지 않는다. 없으면 null.
- total_price 는 지불한 총액이다. 「한 망에 9,000원씩 두 망」이면 18000, quantity 2.
- 「무 한 개」처럼 낱개로 샀으면 unit 은 그 낱개 단위(개·포기·통·단)이고 quantity 는 개수다."""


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
    piece_word: str | None = None

    def __post_init__(self):
        # 「애호박」「샤인머스켓」처럼 품종 이름으로 말하면 품목은 품목표 이름으로, 품종은 힌트로 남긴다
        self.variety = self.variety or catalog.variety_hint(self.item)
        self.item = catalog.canonical(self.item)

    @property
    def amount(self) -> str:
        """산 양. 「20kg 4만원」→ 20kg, 「10kg 한 망」→ 1망(10kg), 「두 망」→ 2망"""
        if re.fullmatch(r"\s*kg\s*", self.unit, re.I) and self.unit_kg:
            return f"{self.quantity * self.unit_kg:g}kg"
        return f"{self.quantity:g}{self.unit}" + (f"({self.unit_kg:g}kg)" if self.unit_kg else "")

    @property
    def per_unit(self) -> float:
        return self.total_price / (self.quantity or 1)

    @property
    def per_kg(self) -> float | None:
        kg = self.unit_kg if self.unit_kg else (1.0 if re.fullmatch(r"\s*kg\s*", self.unit, re.I) else None)
        return self.per_unit / kg if kg else None

    @property
    def piece(self) -> str | None:
        """낱개 단위 이름. 「3포기 한 망」처럼 망 안의 포기 수만 있으면 포기."""
        word = next((w for w in PIECES if w in self.unit), None)
        if word:
            return unit_word(word, self.item)
        return unit_word(self.piece_word or "포기", self.item) if self.heads_per_unit else None

    @property
    def per_piece(self) -> float | None:
        if any(w in self.unit for w in PIECES):
            return self.per_unit
        return self.per_unit / self.heads_per_unit if self.heads_per_unit else None


def unit_word(unit: str, item: str | None = None) -> str:
    """'1포기' → '포기', '1kg' → 'kg', '통' → 배추·양배추는 '포기', 수박·멜론·호박은 '개'"""
    word = re.sub(r"^[\d.]+\s*", "", unit or "")
    return catalog.whole_piece(item) if word == "통" else word


@dataclass
class Result:
    purchase: Purchase
    lines: list[str] = field(default_factory=list)
    verdict: str = "비교 불가"
    ladder: dict | None = None  # 같은 단위 축의 기준값과 산 값 (화면 그림용)


def _piece_price(e: kamis.Entry, basis: str) -> str:
    bundle = f" ({e.prices['당일']:,}원/{e.unit})" if e.unit_pieces_n > 1 else ""
    return f"{e.rank} {e.per_piece('당일'):,.0f}원/{basis}{bundle}"


def extract(llm: LLM, text: str) -> Purchase:
    return Purchase(**llm.extract(SYSTEM, text, SCHEMA))


def _range(entries: list[kamis.Entry], value) -> tuple[float | None, float | None]:
    """중품·상품 값의 (작은 값, 큰 값). KAMIS 가 상품을 중품보다 낮게 공시하는 날도 있다(무 소매 2026-10-26).
    감귤처럼 등급을 M과·S과로 공시하는 품목은 상품·중품이 없으니 공시된 등급 전부로 범위를 잡는다."""
    graded = [e for e in entries if e.rank in ("중품", "상품")] or entries
    vals = [v for e in graded if (v := value(e)) is not None]
    return (min(vals), max(vals)) if vals else (None, None)


def position(mine: float, low: float | None, high: float | None, name: str) -> str:
    if high is None and low is None:
        return "비교 불가"
    low = low if low is not None else high
    high = high if high is not None else low
    if mine < low:
        return f"{name} 범위보다 {(1 - mine / low) * 100:.0f}% 쌈"
    if mine > high:
        return f"{name} 범위보다 {(mine / high - 1) * 100:.0f}% 비쌈"
    return f"{name} 범위 안"


def judge(p: Purchase, base: kamis.Baseline | None, night: auction.Summary | None,
          memory: PurchaseMemory | None = None, today: dt.date | None = None) -> Result:
    r = Result(p)
    r.lines.append(f"산 값: {p.item} {p.amount} {p.total_price:,.0f}원"
                   + (f" ({p.channel})" if p.channel else ""))
    basis = None
    hint = p.variety or (night.main_variety.name if night and night.main_variety else None)
    wholesale = kamis.select(base.wholesale, hint) if base else []
    retail = kamis.select(base.retail, hint) if base else []

    # 수박 1개·애호박 20개처럼 무게 없이 낱개로 공시되는 도매 규격은 kg 비교에서 빼고 낱개 비교에 쓴다
    whole_piece = [e for e in wholesale if e.piece]
    wholesale = [e for e in wholesale if e.unit_kg]
    to_retail = bool(p.channel and any(c in p.channel for c in RETAIL_CHANNELS))
    if p.per_kg is not None:
        basis, mine = "kg", p.per_kg
        r.lines.append(f"  → kg당 {mine:,.0f}원")
        if wholesale:
            low, high = _range(wholesale, lambda e: e.per_kg("당일"))
            r.verdict = position(mine, low, high, "KAMIS 도매")
            kind = wholesale[0].kind
            r.lines.append(f"  KAMIS 도매(중도매인 판매가, {kind}) {low or 0:,.0f} ~ {high or 0:,.0f}원/kg ({kamis.rank_span(wholesale)})")
        if night:
            r.lines.append(f"  어젯밤 경락가(물량가중) {night.weighted_price:,.0f}원/kg — 산 값은 {mine / night.weighted_price:.1f}배"
                           " (경매는 중도매인이 사는 값이라 거래처 가격의 바닥선)")
        retail_kg = [e for e in retail if e.unit_kg]
        if retail_kg:
            low, high = _range(retail_kg, lambda e: e.per_kg("당일"))
            r.lines.append(f"  KAMIS 소매({retail_kg[0].kind}) {high or low:,.0f}원/kg")
            if to_retail:
                r.verdict = position(mine, low, high, "KAMIS 소매")
    elif p.per_piece is not None:
        basis, mine = p.piece, p.per_piece
        r.lines.append(f"  → {basis}당 {mine:,.0f}원")
        same = [e for e in retail if e.piece == basis]
        same_whole = [e for e in whole_piece if e.piece == basis]
        by_retail = to_retail or not same_whole
        for stage, label, group in (("도매", "KAMIS 도매(중도매인 판매가, {kind})", same_whole),
                                    ("소매", "KAMIS 소매({kind})", same)):
            if not group:
                continue
            if (stage == "소매") == by_retail:
                low, high = _range(group, lambda e: e.per_piece("당일"))
                r.verdict = position(mine, low, high, f"KAMIS {stage}")
            r.lines.append(f"  {label.format(kind=group[0].kind)} " + " / ".join(_piece_price(e, basis) for e in group))
        if not same and not same_whole and retail:
            r.lines.append(f"  KAMIS 소매는 {retail[0].unit} 단위라 {basis} 단위와 직접 비교하지 않는다")
        if not same_whole:
            r.lines.append(f"  ※ {basis} 크기는 조사마다 달라 무게 단위 도매 값과는 환산해 비교하지 않는다")
    else:
        r.lines.append("  무게나 개수가 없어 단가를 낼 수 없다 — 「10kg 한 망」「한 개」처럼 알려주면 비교한다")
        return r

    if basis == "kg":
        used = wholesale
    else:
        same_whole = [e for e in whole_piece if e.piece == basis]
        used = same_whole if same_whole and not to_retail else [e for e in retail if e.piece == basis]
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

    if basis == "kg":
        r.ladder = ladder.mark(ladder.kg(base, night, hint), mine, "산 값")
    elif used:
        r.ladder = ladder.mark(ladder.head(base, hint, basis), mine, "산 값")
    if memory is not None and basis:
        prev = memory.last(p.item, basis)
        if prev and r.ladder:
            r.ladder["points"].append({"label": f"지난번 {prev['date'][5:]}", "value": prev["price"]})
            r.lines.append(f"  지난번({prev['date']}) {prev['price']:,.0f}원/{basis} → 이번 {(mine / prev['price'] - 1) * 100:+.0f}%")
        memory.add(p.item, {"date": (today or dt.date.today()).isoformat(), "basis": basis,
                            "price": round(mine), "verdict": r.verdict})
    return r


def run(llm: LLM, text: str, memory: PurchaseMemory | None = None) -> Result:
    p = extract(llm, text)
    night = auction.summarize(auction.fetch(p.item), p.item)
    return judge(p, kamis.baseline(p.item), night, memory)
