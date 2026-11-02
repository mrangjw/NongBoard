import datetime as dt
import json
from pathlib import Path

import pytest

from nongboard import auction, kamis, newscheck

FIX = Path(__file__).parent / "fixtures"


class FakeLLM:
    def __init__(self, claims):
        self.claims = claims
        self.calls = []

    def extract(self, system, text, schema):
        self.calls.append((system, text, schema))
        return {"claims": self.claims}


def claim(**kw):
    base = {"quote": "q", "item": "배추", "price": None, "unit": None, "stage_words": None,
            "stage": "불명", "change_pct": None, "change_basis": "불명"}
    return newscheck.Claim(**(base | kw))


def rows(name):
    data = json.loads((FIX / name).read_text(encoding="utf-8"))["data"]
    return data["item"] if isinstance(data, dict) else data


@pytest.fixture(scope="module")
def base():
    return kamis.Baseline(
        dt.date(2026, 10, 23),
        kamis.parse(rows("kamis_category_200_wholesale_2026-10-23_convN.json"), "배추"),
        kamis.parse(rows("kamis_category_200_retail_2026-10-23_convN.json"), "배추"),
    )


@pytest.fixture(scope="module")
def night():
    return auction.summarize(json.loads((FIX / "auction_baechu_110001_2026-10-26.json").read_text()), "배추")


def test_extract_passes_schema_and_builds_claims():
    llm = FakeLLM([{"quote": "배추 한 포기 7,000원", "item": "배추", "price": 7000, "unit": "1포기",
                    "stage_words": "소매가격", "stage": "소매", "change_pct": None, "change_basis": "불명"}])
    claims = newscheck.extract(llm, "기사")
    assert claims[0].price == 7000
    assert llm.calls[0][2] is newscheck.SCHEMA
    assert llm.calls[0][2]["additionalProperties"] is False


@pytest.mark.parametrize("unit,stage", [("1포기", "소매"), ("10kg", "도매"), ("1망", "도매"), ("1kg", "불명"), (None, "불명")])
def test_unit_guess_only_when_stage_unknown(unit, stage):
    c = newscheck.resolve_stage(claim(unit=unit))
    assert c.stage == stage
    assert c.stage_guessed == (stage != "불명")


def test_explicit_stage_is_kept():
    c = newscheck.resolve_stage(claim(stage="경락", unit="1포기"))
    assert (c.stage, c.stage_guessed) == ("경락", False)


def test_retail_price_mismatch(base, night, monkeypatch):
    monkeypatch.setattr(newscheck, "night_normal", lambda n: None)
    r = newscheck.check(claim(price=7000, unit="1포기", stage="소매"), base, night)
    assert r.verdict == "다름"  # KAMIS 소매 4,533원
    assert any("+54%" in line for line in r.lines)


def test_wholesale_per_kg_match(base, night, monkeypatch):
    monkeypatch.setattr(newscheck, "night_normal", lambda n: None)
    r = newscheck.check(claim(price=21000, unit="10kg", stage="도매"), base, night)
    assert r.verdict == "맞음"  # 2,100 vs 2,080원/kg


def test_guessed_stage_shows_both_readings(base, night, monkeypatch):
    monkeypatch.setattr(newscheck, "night_normal", lambda n: None)
    c = newscheck.resolve_stage(claim(price=20000, unit="10kg"))
    r = newscheck.check(c, base, night)
    assert r.verdict.startswith("단계 불명")
    assert any("경락가로 읽으면" in line for line in r.lines)


def test_change_vs_normal_uses_kamis_moving_average_column(base, night, monkeypatch):
    monkeypatch.setattr(newscheck, "night_normal", lambda n: None)
    r = newscheck.check(claim(stage="도매", change_pct=95, change_basis="평년"), base, night)
    assert r.verdict == "맞음"  # 20,800 / 10,685 = +95%
    assert any("5일 이동평균" in line for line in r.lines)


def test_out_of_scope_stage(base, night, monkeypatch):
    monkeypatch.setattr(newscheck, "night_normal", lambda n: None)
    r = newscheck.check(claim(price=110, unit=None, stage="물가지수"), base, night)
    assert r.verdict == "비교 불가"


@pytest.mark.parametrize("quote,price,width", [
    ("배추 한 포기 4천원대", 4000, 1000), ("양파 300원대", 300, 100), ("1만5천원대", 15000, 1000),
    ("1만원대", 10000, 10000), ("한 포기 4,000원", 4000, 0), ("전년 대비 4천원", 4000, 0),
])
def test_span_of_range_price(quote, price, width):
    assert newscheck.span(claim(quote=quote, price=price)) == width


def test_range_price_matches_when_actual_inside(base, night, monkeypatch):
    monkeypatch.setattr(newscheck, "night_normal", lambda n: None)
    r = newscheck.check(claim(quote="배추 한 포기 4천원대", price=4000, unit="1포기", stage="소매"), base, night)
    assert r.verdict == "맞음"  # KAMIS 소매 4,533원 — 하한 4,000 만 보면 -12% 「다름」
    assert any("4,000~4,999원" in line for line in r.lines)


def test_range_price_still_differs_when_actual_outside(base, night, monkeypatch):
    monkeypatch.setattr(newscheck, "night_normal", lambda n: None)
    r = newscheck.check(claim(quote="배추 한 포기 6천원대", price=6000, unit="1포기", stage="소매"), base, night)
    assert r.verdict == "다름"
