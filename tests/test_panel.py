import datetime as dt

import pytest

from nongboard import normal, panel


def row(bid, settled, kg=100, price=1000, **kw):
    return {"trd_se": "경매", "scsbd_dt": f"{bid} 23:00:00" if bid else None, "trd_clcln_ymd": settled,
            "qty": 1, "unit_qty": kg, "unit_tot_qty": kg, "totprc": kg * price,
            "gds_sclsf_nm": "가을배추", "plor_nm": "강원도 평창군"} | kw


@pytest.fixture(autouse=True)
def tmp_panel(tmp_path, monkeypatch):
    monkeypatch.setattr(normal, "PANEL_DIR", tmp_path)
    normal.clear_cache()
    yield
    normal.clear_cache()


def test_fold_rules():
    days, stats = panel.fold([
        row("2026-10-25", "2026-10-26"),
        row(None, "2026-10-26", kg=50),                  # 낙찰일 없으면 정산일-1
        row("2026-10-25", "2026-10-26", trd_se="정가"),  # 비경매 제외
        row("2026-10-25", "2026-10-26", plor_nm="중국"),  # 수입 제외
    ])
    assert list(days) == ["2026-10-25"]
    assert days["2026-10-25"]["kg"] == 150 and days["2026-10-25"]["lots"] == 2
    assert stats == {"rows_raw": 4, "rows_kept": 2, "bid_date_estimated": 1}


def test_update_replaces_recent_days_only():
    old = {"2026-10-01": {"kg": 1, "amt": 1, "lots": 1, "variety": {}, "province": {}, "county": {}},
           "2026-10-13": {"kg": 999, "amt": 1, "lots": 1, "variety": {}, "province": {}, "county": {}},
           "2026-10-20": {"kg": 999, "amt": 1, "lots": 1, "variety": {}, "province": {}, "county": {}}}
    panel.write("배추", old)
    today = dt.date(2026, 10, 28)  # 다시 받는 범위 = 정산일 10/14~10/28

    def fetch(item, a, b, market):
        assert item == "배추" and a >= dt.date(2026, 10, 14) and b <= today
        return [row("2026-10-13", "2026-10-14"), row("2026-10-20", "2026-10-21", kg=300),
                row("2026-10-27", "2026-10-28", kg=200)] if a == dt.date(2026, 10, 14) else []

    m = panel.update("배추", today=today, fetch=fetch)
    days = normal.load("배추")
    assert days["2026-10-01"]["kg"] == 1      # 범위 밖은 그대로
    assert days["2026-10-13"]["kg"] == 999    # 범위 앞 하루는 일부만 받은 셈이라 그대로
    assert days["2026-10-20"]["kg"] == 300    # 다시 받은 날은 새 값
    assert days["2026-10-27"]["kg"] == 200    # 새 날 추가
    assert m["last"] == "2026-10-27"


def test_update_catches_up_from_last_day():
    panel.write("배추", {"2026-09-01": {"kg": 1, "amt": 1, "lots": 1, "variety": {}, "province": {}, "county": {}}})
    asked = []
    panel.update("배추", today=dt.date(2026, 10, 28), fetch=lambda i, a, b, m: asked.append((a, b)) or [])
    assert asked[0][0] == dt.date(2026, 9, 2) and asked[-1][1] == dt.date(2026, 10, 28)


def test_backfill_stops_on_quota_and_resumes(monkeypatch):
    import urllib.error
    monkeypatch.setattr(panel, "START", dt.date(2026, 9, 7))
    monkeypatch.setattr(panel, "SAVE_EVERY", 1)
    today = dt.date(2026, 10, 4)
    calls = []

    def fetch(item, a, b, market):
        calls.append(a)
        if len(calls) == 3:  # 세 번째 주에서 한도
            raise urllib.error.HTTPError("u", 429, "LIMITED", {}, None)
        # 일요일 밤 낙찰분은 다음 주 월요일 정산이라 두 주에 걸쳐 나뉘어 온다
        return [row(b.isoformat(), b.isoformat()), row((a - dt.timedelta(days=1)).isoformat(), a.isoformat(), kg=50)]

    with pytest.raises(panel.QuotaExceeded):
        panel.backfill("배추", today=today, fetch=fetch)
    assert not normal.has_panel("배추") and panel.partial_path("배추").exists()  # 다 차기 전엔 정식 패널이 아니다

    m = panel.backfill("배추", today=today, fetch=fetch)  # 다음 날 — 멈춘 주부터
    assert calls[3] == calls[2] == dt.date(2026, 9, 21)
    assert normal.has_panel("배추") and not panel.partial_path("배추").exists()
    days = normal.load("배추")
    assert days["2026-09-13"]["kg"] == 150  # 9/13 일요일분: 앞 주(100) + 다음 주 월요일 정산(50) 합침
    assert m["last"] == "2026-10-04"
