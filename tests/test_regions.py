import pytest

from nongboard import regions


@pytest.mark.parametrize("name,expected", [
    ("강원특별자치도 평창군", "강원"),
    ("충청남도 당진시", "충남"),
    ("충남 아산시", "충남"),
    ("경기 이천시", "경기"),
    ("전남광주통합특별시 해남군    ", "전남"),
    ("전라남도 해남군", "전남"),
    ("중국", "중국"),
    ("", "(미상)"),
    (None, "(미상)"),
])
def test_province(name, expected):
    assert regions.province(name) == expected


def test_county_joins_short_province():
    assert regions.county("충청북도 괴산군") == "충북 괴산군"
    assert regions.county("전남광주통합특별시 해남군 해남읍 고도리") == "전남 해남군"
