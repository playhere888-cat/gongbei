from dt import swing


def _snaps(code="1234", closes=(100, 120, 80), value=2e8):
    return [{"date": f"2026-12-{10 + i:02d}", "quotes": {code: {"name": "測試", "close": c, "value": value}}} for i, c in enumerate(closes)]


def _ext(**kw):
    e = {"eps": 6.0, "pe": 10.0, "revYoY": 30.0, "revCumYoY": 30.0}
    e.update(kw)
    return {"1234": e}


def test_pass_and_fields():
    r = swing.build(_snaps(), _ext(), {"1234": "半導體"})
    assert r["n"] == 1
    x = r["groups"][0]["items"][0]
    assert r["groups"][0]["sec"] == "半導體"
    assert x["e26"] == 8.0 and x["e27"] == 10.4 and x["fpe"] == 7.7
    assert x["dd"] == -33.3 and x["mom"] == 0.0


def test_filters():
    assert swing.build(_snaps(), _ext(pe=2.0), {})["n"] == 0          # 景氣高峰（本益比太低）
    assert swing.build(_snaps(), _ext(revYoY=-5.0), {})["n"] == 0     # 單月營收衰退
    assert swing.build(_snaps(closes=(100, 100, 100)), _ext(), {})["n"] == 0  # 沒有回檔
    assert swing.build(_snaps(value=1e7), _ext(), {})["n"] == 0       # 成交太小
    assert swing.build(_snaps(), _ext(eps=-1.0), {})["n"] == 0        # 虧損
    assert swing.build(_snaps(code="1234"), _ext(), {}, {"x": ["1234"]})["n"] == 0  # 排除名單


def test_top_two_per_sector():
    snaps = [{"date": d, "quotes": {}} for d in ("a", "b", "c")]
    ext = {}
    for i, c in enumerate(("1111", "2222", "3333")):
        for s, px in zip(snaps, (100, 120, 80 + i)):
            s["quotes"][c] = {"name": c, "close": px, "value": 2e8}
        ext[c] = {"eps": 6.0, "pe": 10.0, "revYoY": 30.0 + i, "revCumYoY": 30.0}
    r = swing.build(snaps, ext, {c: "電子" for c in ext})
    assert r["n"] == 3 and len(r["groups"][0]["items"]) == 2


def test_ai_section():
    r = swing.build(_snaps(code="3231"), _ext() | {"3231": _ext()["1234"]}, {"3231": "電腦及週邊"})
    assert r["ai"]["n"] == 1 and r["ai"]["items"][0]["code"] == "3231"
    r2 = swing.build(_snaps(), _ext(), {"1234": "半導體"})
    assert r2["ai"]["n"] == 0 and r2["ai"]["items"] == []

def test_implied_g_display_only():
    assert swing.implied_g(10.0) == -2.1
    assert swing.implied_g(20.0) == 0.1
    assert swing.implied_g(None) is None
    x = swing.build(_snaps(), _ext(), {"1234": "半導體"})["groups"][0]["items"][0]
    assert x["ig"] == -2.1
