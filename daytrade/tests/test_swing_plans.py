from dt import swing, swingtrack


def test_4958_like_short_mid_invalid_long_watch():
    closes = [400 + i * 4 for i in range(65)] + [659 - i * 9 for i in range(45)]
    closes[-1] = 262.5
    ps = {p["horizon"]: p for p in swing.plans(closes, rsi=35, yoy=42.0, mom=10.0)}
    assert ps["short"]["state"] == "失效"
    assert ps["mid"]["state"] == "失效"
    assert ps["long"]["state"] == "觀察"  # 基本面過、價格未站回季線，不接飛刀
    assert ps["long"]["batches"][0] > ps["long"]["batches"][2]
    for p in ps.values():
        assert p["stop"] and p["target1"] < p["target2"] and p["trail"] and p["timeStop"]


def test_uptrend_pullback_can_enter_rr_gate():
    closes = [100 + i * 0.8 for i in range(80)]
    ps = swing.plans(closes, rsi=55, yoy=20.0, mom=5.0)
    assert len(ps) == 3
    for p in ps:
        if p["state"] == "可進":
            assert p["rr"] >= 1.8


def test_mg_warn_blocks_enter():
    closes = [100 + i * 0.8 for i in range(80)]
    ps = swing.plans(closes, rsi=55, mg_warn=True, yoy=20.0, mom=5.0)
    assert all(p["state"] != "可進" for p in ps)


def test_plan_perf_tracking():
    snaps = [{"date": f"d{i}", "quotes": {"1234": {"close": 100 + i}}} for i in range(130)]
    hist = {"d0": {"ai": ["1234"], "close": {"1234": 100},
                   "plans": [{"code": "1234", "horizon": "mid", "entry": 100}]}}
    out = swingtrack.perf(hist, snaps)
    assert out["plans"]["d20"]["n"] == 1 and out["plans"]["d120"]["n"] == 1
    assert out["plans"]["d20"]["avg"] == round(20 - 0.571, 2)


def test_candidates_carry_plans():
    snaps = [{"date": f"2026-12-{10 + i:02d}",
              "quotes": {"1234": {"name": "測試", "close": c, "value": 2e8}}}
             for i, c in enumerate((100, 120, 80))]
    ext = {"1234": {"eps": 6.0, "pe": 10.0, "revYoY": 30.0, "revCumYoY": 30.0}}
    x = swing.build(snaps, ext, {"1234": "半導體"})["groups"][0]["items"][0]
    assert x["plans"] and x["plans"][-1]["horizon"] == "long"


def test_ema_shadow_cross_and_volume():
    closes = [100 - i * 0.3 for i in range(60)] + [82 + i * 1.2 for i in range(30)]
    e = swing.ema_shadow(closes, volr=1.5)
    assert e["ema12_26"]["state"] == "多頭" and e["volConfirm"] is True
    e2 = swing.ema_shadow(closes, volr=0.8)
    assert e2["signal"] is False  # 無量能確認不算訊號
    down = swing.ema_shadow([200 - i for i in range(90)], volr=2.0)
    assert down["ema12_26"]["state"] == "空頭" and down["signal"] is False
