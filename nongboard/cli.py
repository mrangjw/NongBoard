"""python -m nongboard [품목]             — 어젯밤 경매 분포 + 이상 신호 + KAMIS 기준선
python -m nongboard news "<기사 문장>"  — 기사 속 가격이 어느 단계 값인지 가리고 대조
python -m nongboard price "<구매 문장>" — 내가 산 값이 같은 날 시세 대비 어디쯤인지
python -m nongboard ask "<질문>"        — 에이전트에게 자연어로 묻기
"""
import datetime as dt
import sys

from . import auction, kamis, signals


def _won(v: float | None, unit: str = "원/kg") -> str:
    return f"{v:,.0f}{unit}" if v is not None else "-"


def simple_mean_note(s: auction.Summary) -> str:
    """건수 평균이 어느 쪽으로 끌렸는지. 배추는 소량 거래가 비싸 위로, 사과·오이는 소량이 싸서 아래로 끌린다."""
    gap = s.simple_mean_price / s.weighted_price - 1 if s.weighted_price else 0
    if gap > 0.05:
        return f"소량 거래가 비싸 {gap * 100:.0f}% 높게 나온 값"
    if gap < -0.05:
        return f"소량 거래가 싸서 {-gap * 100:.0f}% 낮게 나온 값"
    return "물량가중과 비슷"


def render_auction(s: auction.Summary) -> list[str]:
    L = [
        f"[어젯밤 경매] {s.item} · {s.market} · 낙찰 {s.first_bid} ~ {s.last_bid} (최신 반영 {s.latest_update})",
        f"  {s.count:,}건 · 물량 " + (f"{s.kg / 1000:,.1f}톤" if s.kg >= 1000 else f"{s.kg:,.0f}kg"),
        f"  물량가중 단가  {_won(s.weighted_price)}   ← 실제 시세",
        f"  건수 단순평균  {_won(s.simple_mean_price)}   ← {simple_mean_note(s)}",
        "",
        "  거래 규모별",
    ]
    L += [f"    {g.name:<10}{_won(g.price):>12}  물량 {g.tons:>7,.1f}톤  {g.count:>4}건" for g in s.by_size]
    L += ["", "  품종별"]
    L += [f"    {g.name:<14}{g.kg / s.kg * 100:>5.1f}%  {_won(g.price):>12}" for g in s.by_variety]
    L += ["", "  산지 상위 5"]
    L += [f"    {g.name:<20}{g.kg / s.kg * 100:>5.1f}%  {_won(g.price):>12}" for g in s.by_origin[:5]]
    L += ["", f"  ※ 수입·비경매 제외 {s.excluded:,}건 / 원본 {s.raw_count:,}건 · 등급·규격 정보 없음 · 낙찰일 기준"]
    return L


def render_kamis(b: kamis.Baseline) -> list[str]:
    L = [f"[KAMIS 기준선] 조사일 {b.regday} (서울)"]
    for title, entries in (("도매 = 중도매인 판매가", b.wholesale), ("소매", b.retail)):
        for e in entries:
            per_kg = e.unit_kg is not None
            unit = "원/kg" if per_kg else f"원/{e.unit}"
            val = e.per_kg if per_kg else (lambda label: e.prices.get(label))
            L.append(f"  {title} · {e.kind} · {e.rank} ({e.unit})")
            L.append("    " + "  ".join(f"{label} {_won(val(label), '')}" for label in kamis.LABELS))
            L.append(f"    단위 {unit}" + ("  ⚠️ 당일 = 1일전 (조사 전이거나 값 유지)" if e.today_equals_prev else ""))
    L.append("  ※ 1개월전·1년전·평년은 5일 이동평균, 당일은 그날 값")
    return L


def render_compare(s: auction.Summary, b: kamis.Baseline) -> list[str]:
    main_name = s.main_variety.name if s.main_variety else None
    top = kamis.top([e for e in kamis.select(b.wholesale, main_name) if e.unit_kg])
    if not top or not s.weighted_price:
        return []
    ratio = top.per_kg("당일") / s.weighted_price
    L = [
        "[나란히]",
        f"  어젯밤 경락가(물량가중) {_won(s.weighted_price)}  vs  KAMIS 도매(상품) {_won(top.per_kg('당일'))}  → {ratio:.1f}배",
        "  KAMIS 도매가는 경매 다음 단계(중도매인 → 소매상·실수요자) 가격이라 높게 나온다.",
    ]
    main = s.main_variety
    if main and not kamis.kind_matches(top.kind, main.name):
        L.append(f"  ⚠️ 품종 불일치: KAMIS = {top.kind} / 어젯밤 경매 주력 = {main.name}({main.kg / s.kg * 100:.0f}%)"
                 " — 배수는 참고용")
    if b.regday != dt.date.today():
        L.append(f"  ⚠️ 날짜 차이: KAMIS 최신 조사일 {b.regday} / 경매 {s.last_bid[:10]}")
    return L


def render_signals(s: auction.Summary) -> list[str]:
    from .briefing import signal_report

    rep = signal_report(s)
    if rep is None:
        return [f"[오늘의 이상 신호] {s.item} 일별 기준 패널이 없다 — scripts/build_daily_panel.py"]
    d = rep.date
    L = [f"[오늘의 이상 신호] {d} {'월화수목금토일'[d.weekday()]}요일 밤 · 비교 = 직전 {rep.years}개 연도 같은 시기 같은 요일"]
    if rep.alerts:
        L += [f"  🔔 {signals.describe(a)}" for a in rep.alerts]
    else:
        L.append("  알릴 것 없음 — 모든 항목이 같은 시기 평소 범위(하위 5%~상위 5%) 안이다" if not rep.ongoing
                 else "  새로 생긴 이상 신호 없음 — 아래 「계속」 항목은 최근 3영업일 안에 이미 알린 상태다")
    L += [f"  · 계속: {signals.describe(o)}" for o in rep.ongoing]
    shown = {id(x) for x in rep.alerts + rep.ongoing}
    L += [f"  · {x.label}: {x.detail}" for x in rep.states if id(x) not in shown]
    return L


def news(text: str) -> None:
    from . import llm, newscheck

    for c in newscheck.run(llm.ClaudeLLM(), text):
        print(f"[{c.verdict}]")
        print("\n".join(c.lines))
        print()
    print("판정 기준: 같은 단계 데이터와 ±10% 안이면 「맞음」. 기사 날짜와 데이터 조사일이 다를 수 있다.")


def price(text: str) -> None:
    from . import llm, pricecheck
    from .memory import PurchaseMemory

    r = pricecheck.run(llm.ClaudeLLM(), text, PurchaseMemory())
    print(f"[{r.verdict}]")
    print("\n".join(r.lines))


def ask(question: str) -> None:
    from .agent import graph

    out = graph.ask(graph.default(), question)
    for line in out["trace"]:
        print(f"· {line}")
    print()
    print(out["messages"][-1].text)


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "ask":
        return ask(" ".join(argv[1:]) if len(argv) > 1 else sys.stdin.read())
    if argv and argv[0] == "price":
        return price(" ".join(argv[1:]) if len(argv) > 1 else sys.stdin.read())
    if argv and argv[0] == "news":
        text = " ".join(argv[1:]) if len(argv) > 1 else sys.stdin.read()
        return news(text)
    item = argv[0] if argv else "배추"
    s = auction.summarize(auction.fetch(item), item)
    b = kamis.baseline(item)
    out: list[str] = []
    out += render_auction(s) if s else ["[어젯밤 경매] 데이터 없음 — 경매 전이거나 휴장"]
    if s:
        out += [""] + render_signals(s)
    out += [""] + (render_kamis(b) if b else ["[KAMIS 기준선] 최근 7일 안에 가격 없음"])
    if s and b:
        out += [""] + render_compare(s, b)
    out += ["", "전망 없음 — 「어젯밤 무슨 일이 있었나」이지 「내일 어떻게 되나」가 아니다."]
    print("\n".join(out))


if __name__ == "__main__":
    main()
