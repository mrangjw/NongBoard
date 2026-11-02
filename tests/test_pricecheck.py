import datetime as dt
import json
from pathlib import Path

import pytest

from nongboard import auction, kamis, pricecheck
from nongboard.memory import PurchaseMemory

FIX = Path(__file__).parent / "fixtures"


def entry(kind, rank, unit, today, unit_kg=None):
    return kamis.Entry("배추", kind, rank, unit, unit_kg, "10/26", {"당일": today, "평년": None})


@pytest.fixture
def base():
    # 2026-10-26 실측: 가을배추 공시가 시작돼 같은 날 품종이 둘
    return kamis.Baseline(dt.date(2026, 10, 26), [
        entry("여름(고랭지)", "상품", "10kg(그물망 3포기)", 20800, 10.0),
        entry("여름(고랭지)", "중품", "10kg(그물망 3포기)", 17200, 10.0),
        entry("가을", "상품", "10kg(그물망 3포기)", 9000, 10.0),
        entry("가을", "중품", "10kg(그물망 3포기)", 6000, 10.0),
    ], [entry("여름(고랭지)", "상품", "1포기", 4310)])


@pytest.fixture(scope="module")
def night():
    return auction.summarize(json.loads((FIX / "auction_baechu_110001_2026-10-26.json").read_text()), "배추")


def purchase(**kw):
    base = {"item": "배추", "variety": None, "total_price": 9000, "quantity": 1, "unit": "망",
            "unit_kg": 10, "heads_per_unit": None, "channel": "거래처"}
    return pricecheck.Purchase(**(base | kw))


class FakeLLM:
    def __init__(self, out):
        self.out = out

    def extract(self, system, text, schema):
        return self.out


def test_unit_math():
    p = purchase(total_price=18000, quantity=2, unit="망", unit_kg=10, heads_per_unit=3)
    assert p.per_unit == 9000
    assert p.per_kg == 900
    assert p.per_piece == 3000 and p.piece == "포기"
    assert purchase(unit="포기", unit_kg=None, total_price=10000, quantity=2).per_piece == 5000
    assert purchase(unit="개", unit_kg=None, total_price=3000, quantity=1).piece == "개"
    assert purchase(unit="kg", unit_kg=None, total_price=1200, quantity=1).per_kg == 1200


@pytest.mark.parametrize("kind,hint,ok", [
    ("가을", "가을(김장)배추", True),
    ("여름(고랭지)", "고랭지", True),
    ("여름(고랭지)", "가을(김장)배추", False),
    ("가을", None, False),
])
def test_kind_matches(kind, hint, ok):
    assert kamis.kind_matches(kind, hint) is ok


def test_select_picks_variety_of_hint(base):
    assert {e.kind for e in kamis.select(base.wholesale, "가을(김장)배추")} == {"가을"}
    assert {e.kind for e in kamis.select(base.wholesale, None)} == {"여름(고랭지)"}


def test_net_bag_compared_with_same_variety_wholesale_range(base, night, tmp_path):
    r = pricecheck.judge(purchase(), base, night, PurchaseMemory(tmp_path / "m.json"))
    assert r.verdict == "KAMIS 도매 범위 안"  # 900원/kg, 가을 600~900
    assert any("가을" in line and "↔" in line for line in r.lines)


def test_expensive_bag(base, night):
    r = pricecheck.judge(purchase(total_price=12000), base, night)
    assert r.verdict == "KAMIS 도매 범위보다 33% 비쌈"


def test_heads_compared_only_with_retail_and_warns_variety(base, night):
    r = pricecheck.judge(purchase(unit="포기", unit_kg=None, total_price=10000, quantity=2, channel="마트"),
                         base, night)
    assert r.verdict == "KAMIS 소매 범위보다 16% 비쌈"
    assert any("환산해 비교하지 않는다" in line for line in r.lines)
    assert any("⚠️ 품종" in line for line in r.lines)  # 소매는 아직 고랭지만 공시


def test_no_weight_no_verdict(base, night):
    r = pricecheck.judge(purchase(unit="박스", unit_kg=None), base, night)
    assert r.verdict == "비교 불가"


def test_memory_shows_change_since_last_time(base, night, tmp_path):
    mem = PurchaseMemory(tmp_path / "m.json")
    pricecheck.judge(purchase(total_price=8000), base, night, mem, today=dt.date(2026, 10, 20))
    r = pricecheck.judge(purchase(total_price=9000), base, night, mem, today=dt.date(2026, 10, 26))
    assert any("지난번(2026-10-20) 800원/kg → 이번 +12%" in line for line in r.lines)


def test_extract_uses_schema():
    out = {"item": "배추", "variety": None, "total_price": 9000, "quantity": 1, "unit": "망",
           "unit_kg": 10, "heads_per_unit": 3, "channel": "거래처"}
    p = pricecheck.extract(FakeLLM(out), "거래처에서 배추 10kg 3포기 한 망 9,000원")
    assert p.per_kg == 900
    assert pricecheck.SCHEMA["additionalProperties"] is False


def test_result_carries_ladder_on_same_unit_axis(base, night):
    r = pricecheck.judge(purchase(total_price=12000), base, night)
    lad = r.ladder
    assert lad["unit"] == "원/kg"
    assert lad["range"]["low"] == 600 and lad["range"]["high"] == 900 and "가을" in lad["range"]["label"]
    assert lad["points"][0] == {"label": "경락 물량가중", "value": 478}
    assert lad["mine"] == {"label": "산 값", "value": 1200}


def test_heads_ladder_uses_retail_only(base, night):
    r = pricecheck.judge(purchase(unit="포기", unit_kg=None, total_price=10000, quantity=2), base, night)
    assert r.ladder["unit"] == "원/포기"
    assert r.ladder["mine"]["value"] == 5000
    assert all("경락" not in p["label"] for p in r.ladder["points"])



def retail_base(kind, unit, sang, jung=None):
    entries = [entry(kind, "상품", unit, sang, kamis.unit_kg(unit))]
    if jung:
        entries.append(entry(kind, "중품", unit, jung, kamis.unit_kg(unit)))
    return kamis.Baseline(dt.date(2026, 10, 26), [entry(kind, "상품", "20kg", 9000, 20.0)], entries)


def test_radish_piece_compared_with_retail_piece():
    b = retail_base("고랭지", "1개", 2500)
    r = pricecheck.judge(purchase(item="무", unit="개", unit_kg=None, total_price=3000, channel="마트"), b, None)
    assert r.verdict == "KAMIS 소매 범위보다 20% 비쌈"
    assert r.ladder["unit"] == "원/개" and r.ladder["mine"]["value"] == 3000


def test_piece_unit_mismatch_is_not_compared():
    b = retail_base("고랭지", "1kg", 2500)
    r = pricecheck.judge(purchase(item="무", unit="개", unit_kg=None, total_price=3000), b, None)
    assert r.verdict == "비교 불가"
    assert any("1kg 단위라 개 단위와 직접 비교하지 않는다" in line for line in r.lines)
    assert r.ladder is None


def test_kg_at_market_uses_retail_kg_when_available():
    b = retail_base("양파", "1kg", 2000, 1800)
    r = pricecheck.judge(purchase(item="양파", unit="kg", unit_kg=None, total_price=2400, channel="마트"), b, None)
    assert r.verdict == "KAMIS 소매 범위보다 20% 비쌈"
    assert {"label": "KAMIS 소매", "value": 2000} in r.ladder["points"]


def test_kg_from_supplier_keeps_wholesale_verdict():
    b = retail_base("양파", "1kg", 2000)
    r = pricecheck.judge(purchase(item="양파", unit="kg", unit_kg=None, total_price=500, channel="거래처"), b, None)
    assert r.verdict.startswith("KAMIS 도매")



def test_cabbage_tong_equals_pogi():
    b = retail_base("양배추", "1포기", 3500)
    r = pricecheck.judge(purchase(item="양배추", unit="통", unit_kg=None, total_price=4000, channel="마트"), b, None)
    assert r.verdict == "KAMIS 소매 범위보다 14% 비쌈"


def test_range_uses_min_max_when_kamis_ranks_are_inverted():
    b = retail_base("고랭지", "1개", 2217, 2240)  # 상품 < 중품 으로 공시된 날
    r = pricecheck.judge(purchase(item="무", unit="개", unit_kg=None, total_price=2230), b, None)
    assert r.verdict == "KAMIS 소매 범위 안"


def test_bundle_retail_unit_is_split_per_piece():
    # KAMIS 사과 소매는 10개 단위다 — 1개 값으로 나눠 비교한다
    b = retail_base("후지", "10개", 30000, 25000)
    r = pricecheck.judge(purchase(item="사과", unit="개", unit_kg=None, quantity=5, total_price=17500, channel="마트"),
                         b, None)
    assert r.verdict == "KAMIS 소매 범위보다 17% 비쌈"
    assert r.ladder["unit"] == "원/개" and r.ladder["range"] == {"low": 2500, "high": 3000,
                                                               "label": "KAMIS 소매 중품~상품 · 후지"}


def test_alias_item_becomes_catalog_item_and_variety_hint():
    p = purchase(item="샤인머스캣", unit="kg", unit_kg=None, total_price=15000, quantity=2)
    assert p.item == "포도" and p.variety == "샤인머스캣"
    assert purchase(item="참다래").item == "키위"


def test_non_kg_wholesale_is_left_out_of_kg_compare():
    # 수박 도매는 「1개」 규격이라 kg 으로 산 값과 비교하지 않는다
    whole = [entry("수박", "상품", "1개", 20000, None)]
    b = kamis.Baseline(dt.date(2026, 10, 26), whole, [])
    r = pricecheck.judge(purchase(item="수박", unit="kg", unit_kg=None, total_price=3000), b, None)
    assert r.verdict == "비교 불가"
    assert not any("0 ~ 0" in line for line in r.lines)


def test_pieces_per_box_compared_per_piece():
    # 애호박 20개 한 박스 → 개당 값으로 KAMIS 소매 「1개」와 비교
    b = retail_base("애호박", "1개", 1500, 1200)
    p = purchase(item="애호박", unit="박스", unit_kg=None, heads_per_unit=20, piece_word="개", total_price=28000)
    assert p.item == "호박" and p.piece == "개" and p.per_piece == 1400
    assert pricecheck.judge(p, b, None).verdict == "KAMIS 소매 범위 안"


def test_business_piece_purchase_uses_piece_wholesale():
    # 애호박은 KAMIS 도매도 「20개」 단위 — 거래처에서 박스로 샀으면 도매 개당과 비교
    whole = [entry("애호박", "상품", "20개", 24000), entry("애호박", "중품", "20개", 20000)]
    b = kamis.Baseline(dt.date(2026, 10, 27), whole, [entry("애호박", "상품", "1개", 1500)])
    p = purchase(item="애호박", unit="박스", unit_kg=None, heads_per_unit=20, piece_word="개", total_price=28000)
    r = pricecheck.judge(p, b, None)
    assert r.verdict == "KAMIS 도매 범위보다 17% 비쌈"
    assert {"label": "KAMIS 도매 · 애호박", "value": 1200} in r.ladder["points"]
    shop = purchase(item="애호박", unit="개", unit_kg=None, quantity=1, total_price=1400, channel="마트")
    assert pricecheck.judge(shop, b, None).verdict == "KAMIS 소매 범위보다 7% 쌈"


def test_other_grade_names_still_form_a_range():
    # 감귤 소매는 상품·중품이 아니라 M과·S과로 공시된다
    retail = [entry("노지", "M과", "10개", 3513), entry("노지", "S과", "10개", 2780)]
    b = kamis.Baseline(dt.date(2026, 10, 27), [], retail)
    p = purchase(item="귤", unit="개", unit_kg=None, quantity=10, total_price=6000, channel="마트")
    assert p.variety is None
    r = pricecheck.judge(p, b, None)
    assert r.verdict == "KAMIS 소매 범위보다 71% 비쌈"
    assert r.ladder["range"]["label"] == "KAMIS 소매 S과~M과 · 노지"
    assert not any("품종이 달라" in line for line in r.lines)


def test_tong_means_head_for_cabbage_and_piece_for_watermelon():
    # 「한 통」은 배추·양배추면 포기, 수박이면 개 (KAMIS 수박 소매는 「1개」)
    assert purchase(item="양배추", unit="통", unit_kg=None).piece == "포기"
    melon = purchase(item="수박", unit="통", unit_kg=None, total_price=25000, channel="마트")
    assert melon.piece == "개"
    b = kamis.Baseline(dt.date(2026, 10, 27), [], [entry("수박", "상품", "1개", 20000)])
    assert pricecheck.judge(melon, b, None).verdict == "KAMIS 소매 범위보다 25% 비쌈"


@pytest.mark.parametrize("kw,shown", [
    ({"unit": "kg", "unit_kg": 20, "quantity": 1}, "20kg"),
    ({"unit": "망", "unit_kg": 10, "quantity": 2}, "2망(10kg)"),
    ({"unit": "포기", "unit_kg": None, "quantity": 3}, "3포기"),
    ({"unit": "kg", "unit_kg": None, "quantity": 2}, "2kg"),
])
def test_amount_label(kw, shown):
    assert purchase(**kw).amount == shown


def test_judge_first_line_shows_bought_weight(base):
    r = pricecheck.judge(purchase(item="배추", total_price=40000, unit="kg", unit_kg=20, quantity=1), base, None)
    assert r.lines[0].startswith("산 값: 배추 20kg 40,000원")
