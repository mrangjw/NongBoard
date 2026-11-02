"""가격 뉴스 확인 — 기사 속 가격이 어느 유통 단계의 값인지 가리고 실제 데이터와 대조한다.

LLM 은 기사에 적힌 것만 뽑는다. 단계 보정·단위 환산·대조·판정은 전부 이 모듈의 코드가 한다.
"""
import re
from dataclasses import dataclass, field

import datetime as dt

from . import auction, catalog, kamis, ladder, normal
from .llm import LLM

STAGES = ["소매", "도매", "경락", "산지", "물가지수", "불명"]
BASES = ["전일", "전주", "전월", "전년", "평년", "불명"]
KAMIS_LABEL = {"전일": "1일전", "전주": "1주일전", "전월": "1개월전", "전년": "1년전", "평년": "평년"}
TOLERANCE = 0.10  # 기사 수치와 데이터가 이 비율 안이면 「맞음」 (반올림·조사일 차이 흡수)

SCHEMA = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "quote": {"type": "string", "description": "가격이 나온 기사 원문 구절"},
                    "item": {"type": "string", "description": "품목 기본명. 예: 배추, 무, 양파"},
                    "price": {"type": ["number", "null"], "description": "원 단위 가격. 적혀 있지 않으면 null"},
                    "unit": {"type": ["string", "null"], "description": "가격의 단위. 예: 1포기, 10kg, 1kg"},
                    "stage_words": {"type": ["string", "null"],
                                    "description": "유통 단계를 가리키는 기사 속 말 그대로. 예: 소매가격, 가락시장 경락가"},
                    "stage": {"type": "string", "enum": STAGES},
                    "change_pct": {"type": ["number", "null"], "description": "등락률(%). 하락은 음수"},
                    "change_basis": {"type": "string", "enum": BASES},
                },
                "required": ["quote", "item", "price", "unit", "stage_words", "stage", "change_pct", "change_basis"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["claims"],
    "additionalProperties": False,
}

SYSTEM = """농산물 가격 기사에서 가격 주장을 뽑는다.

규칙
- 기사에 적힌 것만 옮긴다. 숫자를 계산하거나 추측해서 채우지 않는다. 없으면 null 또는 「불명」.
- 「4천원대」「1만원대」처럼 범위로 적힌 가격은 그 하한(4000, 10000)을 price 에 넣는다. quote 에는 원문 그대로.
- 「5천원에 육박」「3만원 돌파」「2만원을 넘어섰다」「1만원 선」처럼 기준이 되는 값을 말하면 그 값(5000, 30000, 20000, 10000)을 price 에 넣는다.
- stage 는 기사에 단계를 가리키는 말이 있을 때만 정한다.
  소매 = 소매가격, 마트·전통시장 판매가 / 도매 = 도매가격, 중도매인 판매가 /
  경락 = 경락가, 경매가, 낙찰가 / 산지 = 산지가격, 포전 거래가 / 물가지수 = 소비자·생산자물가지수
  단계를 가리키는 말이 없으면 「불명」. 단위만 보고 단계를 정하지 않는다.
- change_basis 는 「전년 대비」「평년보다」처럼 기준이 적혀 있을 때만 정한다.
- 가격이나 등락률이 들어 있는 구절마다 claim 하나."""


@dataclass
class Claim:
    quote: str
    item: str
    price: float | None
    unit: str | None
    stage_words: str | None
    stage: str
    change_pct: float | None
    change_basis: str
    stage_guessed: bool = False


def extract(llm: LLM, text: str) -> list[Claim]:
    return [Claim(**c) for c in llm.extract(SYSTEM, text, SCHEMA)["claims"]]


def resolve_stage(c: Claim) -> Claim:
    """기사가 단계를 밝히지 않았을 때만 단위로 추정하고, 추정임을 남긴다."""
    if c.stage != "불명":
        return c
    unit = c.unit or ""
    if re.search(r"포기|개|통|단", unit):
        c.stage, c.stage_guessed = "소매", True
    elif re.search(r"\d+\s*kg|망|상자|박스", unit) and not re.fullmatch(r"\s*1\s*kg\s*", unit):
        c.stage, c.stage_guessed = "도매", True
    return c


def base_item(item: str) -> str:
    return catalog.canonical(item) if item else item


@dataclass
class Check:
    claim: Claim
    lines: list[str] = field(default_factory=list)
    verdict: str = "비교 불가"
    ladder: dict | None = None  # 같은 단위 축의 단계별 기준값과 기사 값 (화면 그림용)


def span(c: Claim) -> float:
    """「300원대」「4천원대」처럼 범위로 적힌 가격의 폭(100, 1000). 범위가 아니면 0.
    폭 = 하한의 마지막 0 아닌 자리(300 → 100, 15000 → 1000)."""
    if c.price is None or not re.search(r"원\s*대(?!비)", c.quote or ""):
        return 0.0
    n = int(c.price)
    step = 1
    while n and n % (step * 10) == 0:
        step *= 10
    return float(step) if n else 0.0


def _verdict(claimed: float, actual: float | None, width: float = 0.0) -> tuple[str, str]:
    """width > 0 이면 기사 값은 claimed ~ claimed+width 미만 범위. 실제 값이 그 안이면 차이 0."""
    if actual is None:
        return "비교 불가", "같은 단계 데이터 없음"
    if width and claimed <= actual < claimed + width:
        return "맞음", "데이터가 기사 범위 안"
    if width and actual >= claimed + width:
        claimed = claimed + width
    gap = claimed / actual - 1
    return ("맞음" if abs(gap) <= TOLERANCE else "다름"), f"데이터 대비 {gap * 100:+.0f}%"


def _unit_scale(unit: str | None) -> float | None:
    """기사 단위의 kg. '10kg' → 10, '1포기' → None"""
    return kamis.unit_kg(unit or "")


def _vs(today: float | None, ref: float | None) -> str:
    return f"평년 대비 {(today / ref - 1) * 100:+.0f}%" if today and ref else "평년 대비 -"


def night_normal(night: auction.Summary) -> float | None:
    """경락 평년 = 일별 패널의 같은 시기·같은 요일 물량가중 단가 (패널이 없으면 None)."""
    try:
        days = normal.load(night.item)
    except FileNotFoundError:
        return None
    d = dt.date.fromisoformat(night.last_bid[:10])
    return normal.compare(normal.comparable_days(days, d), "단가", night.weighted_price, normal.price).normal


def check(c: Claim, base: kamis.Baseline | None, night: auction.Summary | None) -> Check:
    out = Check(c)
    stage = f"{c.stage}{' (단위로 추정)' if c.stage_guessed else ''}"
    out.lines.append(f"기사: 「{c.quote}」")
    shown = f"{c.price:,.0f}~{c.price + w - 1:,.0f}" if c.price is not None and (w := span(c)) else \
        f"{c.price:,.0f}" if c.price is not None else ""
    out.lines.append(f"  → 단계 {stage} · 가격 {shown}원/{c.unit or '?'}" if c.price is not None
                     else f"  → 단계 {stage} · 가격 없음")

    hint = catalog.variety_hint(c.item) or (night.main_variety.name if night and night.main_variety else None)
    retail = kamis.top(kamis.select(base.retail, hint)) if base else None
    wholesale = kamis.top(kamis.select(base.wholesale, hint)) if base else None
    kg = _unit_scale(c.unit)
    width = span(c)

    if c.price is not None:
        if c.stage == "소매" and retail:
            claim_piece = kamis.unit_pieces(c.unit or "")
            claim_word = catalog.whole_piece(c.item) if claim_piece and claim_piece[1] == "통" else \
                claim_piece[1] if claim_piece else None
            if retail.piece and claim_word == retail.piece:
                v, note = _verdict(c.price / claim_piece[0], retail.per_piece("당일"), width / claim_piece[0])
                out.lines.append(f"  KAMIS 소매 {retail.kind} {retail.per_piece('당일'):,.0f}원/{retail.piece} · {note}")
                out.verdict = v
            elif retail.unit_kg and kg:
                v, note = _verdict(c.price / kg, retail.per_kg("당일"), width / kg)
                out.lines.append(f"  KAMIS 소매 {retail.kind} {retail.per_kg('당일'):,.0f}원/kg · 기사 {c.price / kg:,.0f}원/kg · {note}")
                out.verdict = v
            else:
                out.lines.append(f"  KAMIS 소매 단위({retail.unit})와 기사 단위({c.unit})가 달라 직접 비교 불가")
        elif c.stage == "도매" and wholesale and wholesale.unit_kg and kg:
            v, note = _verdict(c.price / kg, wholesale.per_kg("당일"), width / kg)
            out.lines.append(f"  KAMIS 도매(중도매인 판매가) {wholesale.kind} {wholesale.per_kg('당일'):,.0f}원/kg"
                             f" · 기사 {c.price / kg:,.0f}원/kg · {note}")
            out.verdict = v
        elif c.stage == "경락" and night and kg:
            v, note = _verdict(c.price / kg, night.weighted_price, width / kg)
            out.lines.append(f"  어젯밤 경락가(물량가중) {night.weighted_price:,.0f}원/kg · 기사 {c.price / kg:,.0f}원/kg · {note}")
            out.verdict = v
        if c.stage_guessed and c.stage == "도매" and night and kg:
            # 「시장에서 거래됐다」는 경락가로도 읽힌다. 추정이면 두 해석을 다 보여주고 판정을 보류한다
            alt, alt_note = _verdict(c.price / kg, night.weighted_price, width / kg)
            out.lines.append(f"  경락가로 읽으면: 어젯밤 경락가 {night.weighted_price:,.0f}원/kg · {alt_note}")
            if alt != out.verdict:
                out.verdict = f"단계 불명 — 도매로 읽으면 {out.verdict}, 경락으로 읽으면 {alt}"
        if c.stage in ("산지", "물가지수"):
            out.lines.append(f"  {c.stage} 값은 이 도구의 데이터 범위 밖 — 아래 다른 단계와만 나란히 본다")

    if c.change_pct is not None and c.change_basis in KAMIS_LABEL:
        series = retail if c.stage == "소매" else wholesale if c.stage in ("도매", "불명") else None
        if series and series.prices.get(KAMIS_LABEL[c.change_basis]):
            ref = series.prices[KAMIS_LABEL[c.change_basis]]
            actual = (series.prices["당일"] / ref - 1) * 100
            ok = abs(actual - c.change_pct) <= TOLERANCE * 100
            ma = " (비교값은 5일 이동평균)" if KAMIS_LABEL[c.change_basis] in kamis.MOVING_AVG else ""
            out.lines.append(f"  등락률: 기사 {c.change_basis} 대비 {c.change_pct:+.0f}% / KAMIS {actual:+.0f}%{ma}"
                             f" → {'맞음' if ok else '다름'}")
            if out.verdict == "비교 불가":
                out.verdict = "맞음" if ok else "다름"

    out.lines.append("  같은 날 단계별 (평년 대비):")
    if retail:
        out.lines.append(f"    소매  {retail.prices['당일']:,}원/{retail.unit} {_vs(retail.prices['당일'], retail.prices['평년'])}"
                         f" ({retail.kind})")
    if wholesale and wholesale.unit_kg:
        out.lines.append(f"    도매  {wholesale.per_kg('당일'):,.0f}원/kg {_vs(wholesale.prices['당일'], wholesale.prices['평년'])}"
                         f" ({wholesale.kind}, 중도매인 판매가)")
    if night:
        main = night.main_variety
        out.lines.append(f"    경락  {night.weighted_price:,.0f}원/kg {_vs(night.weighted_price, night_normal(night))}"
                         f" (물량가중, 주력 {main.name if main else '-'})")
    if base:
        out.lines.append(f"  ※ KAMIS 조사일 {base.regday}" + (f" · 경락 {night.last_bid[:10]}" if night else ""))
    if c.stage_guessed:
        out.lines.append("  ⚠️ 기사가 단계를 밝히지 않아 단위로 추정했다")
    if c.price is not None and kg and c.stage in ("도매", "경락"):
        out.ladder = ladder.mark(ladder.kg(base, night, hint), c.price / kg, "기사")
    elif c.price is not None and kg is None and c.stage == "소매" and (cp := kamis.unit_pieces(c.unit or "")):
        word = catalog.whole_piece(c.item) if cp[1] == "통" else cp[1]
        out.ladder = ladder.mark(ladder.head(base, hint, word), c.price / cp[0], "기사")
    return out


def run(llm: LLM, text: str) -> list[Check]:
    claims = [resolve_stage(c) for c in extract(llm, text)]
    cache: dict[str, tuple] = {}
    checks = []
    for c in claims:
        item = base_item(c.item)
        if item not in cache:
            night = auction.summarize(auction.fetch(item), item)
            cache[item] = (kamis.baseline(item), night)
        checks.append(check(c, *cache[item]))
    return checks
