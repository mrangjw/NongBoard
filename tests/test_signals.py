import datetime as dt

import pytest

from nongboard import normal, signals

D = dt.date(2026, 10, 25)  # 일요일


def day(kg, price=500, variety=None, province=None):
    return {"kg": kg, "amt": kg * price, "lots": 1,
            "variety": variety or {"가을(김장)배추": kg},
            "province": province or {"강원": kg}}


@pytest.fixture
def history():
    """2021~2025년, 같은 시기 일요일마다 400톤·500원, 그 외 요일은 100톤."""
    days = {}
    for year in range(2021, 2026):
        center = D.replace(year=year)
        for k in range(-21, 22):
            d = center + dt.timedelta(days=k)
            kg = (400_000 + (year - 2021) * 10_000 + k * 1_000) if d.weekday() == 6 else 100_000
            days[d.isoformat()] = day(kg)
    return days


def test_compares_only_same_weekday(history):
    groups = normal.comparable_days(history, D)
    assert len(groups) == 5
    assert all(len(v) >= 5 for v in groups.values())
    assert all(x["kg"] >= 350_000 for v in groups.values() for x in v)


def test_normal_drops_max_and_min():
    assert normal.normal_value([1, 2, 3, 4, 100]) == 3
    assert normal.normal_value([1, 2]) == 1.5
    assert normal.normal_value([]) is None


def test_percentile():
    assert normal.percentile(5, [1, 2, 3, 4]) == 100
    assert normal.percentile(0, [1, 2, 3, 4]) == 0
    assert normal.percentile(2, [1, 2, 3]) == 50


def test_quiet_day_has_no_alert(history):
    rep = signals.evaluate(day(420_000), D, history)
    assert rep.alerts == []
    assert {s.state for s in rep.states} == {signals.NORMAL}


def test_volume_spike_alerts_once_then_continues(history):
    spike = day(900_000)
    first = signals.evaluate(spike, D, history)
    assert [a.kind for a in first.alerts] == ["volume"]
    assert first.alerts[0].state == "높음"
    second = signals.evaluate(spike, D, history, recent=[first.states])
    assert second.alerts == []
    assert [o.kind for o in second.ongoing] == ["volume"]


def test_origin_switch(history):
    rep = signals.evaluate(day(420_000, province={"충북": 300_000, "강원": 120_000}), D, history)
    assert [a.kind for a in rep.alerts] == ["origin"]
    assert "충북" in rep.alerts[0].detail


def test_too_few_days_is_not_judged():
    sparse = {"2025-10-26": day(400_000)}
    rep = signals.evaluate(day(9_000_000), D, sparse)
    assert rep.alerts == []


def test_band_is_p5_mid_p95(history):
    b = normal.band(normal.comparable_days(history, D), lambda x: x["kg"])
    assert b["low"] <= b["mid"] <= b["high"]
    assert b["n"] >= 25


def test_band_needs_enough_days():
    assert normal.band({2025: [day(1)] * 3}, lambda x: x["kg"]) is None
