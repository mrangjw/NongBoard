import json
from pathlib import Path

import pytest

from nongboard import kamis

FIX = Path(__file__).parent / "fixtures"


def rows(name: str) -> list[dict]:
    data = json.loads((FIX / name).read_text(encoding="utf-8"))["data"]
    return data["item"] if isinstance(data, dict) else data


@pytest.mark.parametrize("unit,expected", [
    ("10kg(그물망 3포기)", 10.0),
    ("8kg", 8.0),
    ("500g", 0.5),
    ("1포기", None),
    ("", None),
])
def test_unit_kg(unit, expected):
    assert kamis.unit_kg(unit) == expected


def test_to_int():
    assert kamis.to_int("20,800") == 20800
    assert kamis.to_int("-") is None
    assert kamis.to_int(None) is None


def test_wholesale_baechu_entries():
    entries = kamis.parse(rows("kamis_category_200_wholesale_2026-10-23_convN.json"), "배추")
    top = next(e for e in entries if e.rank == "상품")
    assert top.kind == "여름(고랭지)"
    assert top.unit_kg == 10.0
    assert top.prices["당일"] == 20800
    assert top.prices["평년"] == 10685
    assert top.prices["2주일전"] is None
    assert top.per_kg("당일") == 2080
    assert top.today_equals_prev


def test_kg_option_mixes_units_so_we_compute_kg_ourselves():
    # 환산 옵션을 켠 응답에서 평년 칸만 10kg 단위로 남는다 (2026-10-23 실측)
    converted = kamis.parse(rows("kamis_category_200_wholesale_2026-10-23_convY.json"), "배추")
    top = next(e for e in converted if e.rank == "상품")
    assert top.prices["당일"] == 2080
    assert top.prices["평년"] == 10685
    # 원 단위 응답에서 직접 나누면 모든 칸이 같은 단위가 된다
    raw = next(e for e in kamis.parse(rows("kamis_category_200_wholesale_2026-10-23_convN.json"), "배추")
               if e.rank == "상품")
    assert raw.per_kg("당일") == 2080
    assert raw.per_kg("평년") == pytest.approx(1068.5)


def test_retail_is_per_head_not_kg():
    entries = kamis.parse(rows("kamis_category_200_retail_2026-10-23_convN.json"), "배추")
    e = entries[0]
    assert e.unit == "1포기"
    assert e.unit_kg is None
    assert e.per_kg("당일") is None
    assert e.prices["당일"] == 4533


def test_skips_rows_without_today_price():
    assert kamis.parse([{"item_name": "배추", "dpr1": "-", "unit": "10kg"}], "배추") == []


def test_cached_baseline_uses_newest_saved_day(tmp_path, monkeypatch):
    import json as _json
    from pathlib import Path as _P
    fix = _P(__file__).parent / "fixtures"

    def rows(name):
        d = _json.loads((fix / name).read_text(encoding="utf-8"))["data"]
        return d["item"] if isinstance(d, dict) else d

    whole, ret = rows("kamis_category_200_wholesale_2026-10-23_convN.json"), rows("kamis_category_200_retail_2026-10-23_convN.json")
    (tmp_path / "200_02_2026-10-20.json").write_text(_json.dumps(whole), encoding="utf-8")
    (tmp_path / "200_02_2026-10-23.json").write_text(_json.dumps(whole), encoding="utf-8")
    (tmp_path / "200_01_2026-10-23.json").write_text(_json.dumps(ret), encoding="utf-8")
    monkeypatch.setattr(kamis, "CACHE", tmp_path)
    for k in ("KAMIS_CERT_KEY", "KAMIS_CERT_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(kamis.config, "load_env", lambda *a, **k: None)
    b = kamis.baseline("배추", today=__import__("datetime").date(2026, 12, 1))
    assert str(b.regday) == "2026-10-23"
    assert b.wholesale and b.retail
