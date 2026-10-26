import json
from pathlib import Path

import pytest

from nongboard import auction

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def summary() -> auction.Summary:
    rows = json.loads((FIX / "auction_baechu_110001_2026-10-26.json").read_text(encoding="utf-8"))
    return auction.summarize(rows, "배추")


def test_weighted_price_is_far_below_simple_mean(summary):
    assert summary.count == 271
    assert summary.kg / 1000 == pytest.approx(515.7, abs=0.1)
    assert round(summary.weighted_price) == 478
    assert round(summary.simple_mean_price) == 1164


def test_small_lots_are_priced_many_times_higher(summary):
    sizes = {g.name: g for g in summary.by_size}
    assert sizes["~100kg"].price > 10 * sizes["2t 이상"].price
    assert [g.name for g in summary.by_size] == ["~100kg", "100~500kg", "500kg~2t", "2t 이상"]


def test_main_variety_and_exclusions(summary):
    assert summary.main_variety.name == "가을(김장)배추"
    assert summary.excluded == 30  # 수입 20 + 정가수의 10
    assert summary.raw_count == 301


def test_bid_window_uses_bid_time_not_settlement_date(summary):
    assert summary.first_bid.startswith("2026-10-25")
    assert summary.last_bid.startswith("2026-10-25")


def test_kg_and_amount():
    r = {"qty": "2", "unit_qty": "10", "scsbd_prc": "5000"}
    assert auction.kg(r) == 20
    assert auction.amount(r) == 10000


def test_import_detection():
    assert not auction.is_domestic({"plor_nm": "중국", "gds_sclsf_nm": "배추"})
    assert not auction.is_domestic({"plor_nm": "", "gds_sclsf_nm": "배추(수입)"})
    assert auction.is_domestic({"plor_nm": "강원특별자치도 평창군", "gds_sclsf_nm": "가을(김장)배추"})


def test_empty_returns_none():
    assert auction.summarize([], "배추") is None
