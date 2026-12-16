from dt import orders


def test_summarize_yoy_mom():
    rows = {"11410": 100.0, "11509": 180.0, "11510": 200.0}
    r = orders._summarize(rows)
    assert r == {"ym": "2026-10", "usd_m": 200.0, "yoy": 100.0, "mom": 11.1}


def test_summarize_january_prev():
    r = orders._summarize({"11412": 50.0, "11501": 60.0})
    assert r["ym"] == "2026-01" and r["mom"] == 20.0 and r["yoy"] is None
