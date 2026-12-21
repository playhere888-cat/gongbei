"""族群輪動觀察標籤（2026-12-21）：只顯示不計分。"""
from dt.rotation import defense_5d, sector_rotation


def _snap(rows):
    return {"date": "2026-12-21", "quotes": {c: {"name": c, "market": "TWSE", "close": cl,
            "prev_close": pc, "value": v, "volume": 1000, "high": cl, "low": cl, "open": cl}
            for c, cl, pc, v in rows}}


def _series(today_rows, base_val=1e8, days=20):
    base = _snap([(c, 100, 100, base_val) for c, *_ in today_rows])
    return [base] * days + [_snap(today_rows)]


SEC = {str(1000 + i): "網通" for i in range(6)}


def test_rotation_hit():
    rows = [("1000", 110, 100, 5e8)] + [(str(1000 + i), 103, 100, 2e8) for i in range(1, 6)]
    out = sector_rotation(_series(rows), SEC)
    assert "網通" in out and out["網通"]["lu"] == 1 and out["網通"]["vr"] >= 1.5


def test_rotation_no_volume():
    rows = [("1000", 110, 100, 1e8)] + [(str(1000 + i), 103, 100, 1e8) for i in range(1, 6)]
    assert sector_rotation(_series(rows), SEC) == {}


def test_rotation_no_leader():
    rows = [(str(1000 + i), 103, 100, 3e8) for i in range(6)]
    assert sector_rotation(_series(rows), SEC) == {}


def test_rotation_small_sector():
    rows = [("1000", 110, 100, 5e8), ("1001", 103, 100, 2e8)]
    assert sector_rotation(_series(rows), {"1000": "網通", "1001": "網通"}) == {}


def test_defense_hit():
    highs = [120] + [110] * 12
    closes = [110] * 12 + [100]
    assert defense_5d(highs, closes) is True


def test_defense_new_high():
    highs = [110] * 12 + [130]
    closes = [110] * 12 + [100]
    assert defense_5d(highs, closes) is False


def test_defense_above_ma5():
    highs = [120] + [110] * 12
    closes = [100] * 12 + [109]
    assert defense_5d(highs, closes) is False


def test_defense_short_data():
    assert defense_5d([110] * 5, [100] * 5) is False
