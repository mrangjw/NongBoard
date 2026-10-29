import datetime as dt

from nongboard import catalog, kamis


def test_names_resolve_from_any_side():
    assert catalog.canonical("참다래(키위)") == "키위"      # 경매 품목명
    assert catalog.canonical("붉은고추") == "홍고추"        # KAMIS 품목명
    assert catalog.canonical("애호박") == "호박"            # 다른 이름
    assert catalog.canonical("배추 10kg") == "배추"
    assert catalog.find("딸기") is None


def test_variety_hint_only_for_variety_names():
    assert catalog.variety_hint("애호박") == "애호박"
    assert catalog.variety_hint("호박") is None
    assert catalog.variety_hint("참다래(키위)") is None
    assert catalog.variety_hint("귤") is None           # 다른 이름일 뿐 품종이 아니다


def test_catalog_names_are_unique():
    names = [a for i in catalog.ITEMS for a in (i.name,) + i.aliases + i.varieties]
    assert len(names) == len(set(names))


def test_unit_pieces():
    assert kamis.unit_pieces("10개") == (10, "개")
    assert kamis.unit_pieces("1포기") == (1, "포기")
    assert kamis.unit_pieces("10kg(그물망 3포기)") is None
    assert kamis.unit_pieces("100g") is None


def test_select_prefers_domestic_kind():
    e = lambda kind: kamis.Entry("당근", kind, "상품", "20kg", 20.0, "10/27", {"당일": 1})  # noqa: E731
    entries = [e("세척(수입)"), e("무세척(국산)")]
    assert kamis.select(entries, None)[0].kind == "무세척(국산)"


def test_parse_uses_kamis_name():
    rows = [{"item_name": "붉은고추", "kind_name": "붉은고추(10kg)", "rank": "상품", "unit": "10kg",
             "day1": "당일 (10/27)", "dpr1": "50,000"}]
    out = kamis.parse(rows, "홍고추")
    assert out and out[0].item == "홍고추" and out[0].per_kg("당일") == 5000
