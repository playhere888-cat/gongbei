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


def _inst_snaps(f_day, t_day, vol=1_000_000, n=20):
    return [{"date": f"d{i}", "quotes": {"1234": {"close": 100, "volume": vol, "value": 2e8}},
             "inst": {"1234": {"foreign": f_day, "trust": t_day}}} for i in range(n)]


def test_instpv_support_and_distribution():
    up = [100 + i for i in range(30)]  # 20日價漲
    d = swing.instpv(_inst_snaps(60_000, 40_000), "1234", up, volr=1.5,
                     ema=swing.ema_shadow(up, volr=1.5))
    assert d["kind"] == "支撐" and d["score"] >= 25 and d["instPct20"] == 10.0
    assert d["f20"] == 1200 and d["t5"] == 200
    down = [130 - i for i in range(30)]
    d2 = swing.instpv(_inst_snaps(-60_000, -40_000), "1234", down, volr=1.5,
                      ema=swing.ema_shadow(down, volr=1.5))
    assert d2["kind"] == "出貨" and d2["score"] <= -25


def test_instpv_contrarian_and_missing():
    down = [130 - i for i in range(30)]  # 法人買、價跌 = 逆勢接
    d = swing.instpv(_inst_snaps(50_000, 30_000), "1234", down, volr=1.2)
    assert d["kind"] == "逆勢接"
    m = swing.instpv([{"date": "d0", "quotes": {}}], "1234", [100, 101])
    assert m["missing"] is True and m["score"] == 0 and m["kind"] == "中性"
    # 極端法人占比 winsorize 封頂 15%，分數不爆表
    x = swing.instpv(_inst_snaps(900_000, 900_000), "1234", [100 + i for i in range(30)], volr=3)
    assert x["instPct20"] == 15.0 and x["score"] <= 100


def test_dir_event_dedup_perf():
    snaps = [{"date": f"d{i:02d}", "quotes": {"1234": {"close": 100 + i}}} for i in range(70)]
    hist = {f"d{i:02d}": {"ai": ["1234"], "close": {"1234": 100 + i},
                       "dir": [{"code": "1234", "entry": 100 + i, "score": 40, "kind": "支撐"}]}
            for i in range(5)}  # 連續5日同檔同方向只算1事件
    hist["d05"] = {"ai": [], "close": {}, "dir": []}  # 中斷一天後再出現＝新事件
    hist["d10"] = {"ai": ["1234"], "close": {"1234": 110},
                   "dir": [{"code": "1234", "entry": 110, "score": 40, "kind": "支撐"}]}
    out = swingtrack.perf(hist, snaps)
    assert out["dirEvents"] == 2
    assert out["dir"]["d20"]["支撐"]["n"] == 2


def _ma_snaps(closes):
    return [{"date": f"d{i:02d}", "quotes": {"1234": {"close": c, "high": c, "low": c}}}
            for i, c in enumerate(closes)]


def test_ma_exit_half_then_full_vs_trail():
    # 進場100 → 漲到120 → 回落：均線組應先破MA5減半、再破MA10全出；移停組全出
    closes = [100] * 15 + [104, 108, 112, 116, 120, 118, 114, 110, 106, 102, 98, 96, 95, 95, 95,
                           95, 95, 95, 95, 95, 95]
    snaps = _ma_snaps(closes)
    hist = {"d14": {"ai": [], "close": {}, "plans": [
        {"code": "1234", "horizon": "short", "entry": 100, "stop": 90}]}}
    out = swingtrack.ma_exit_perf(hist, snaps)
    assert out["events"] == 1 and out["open"] == 0
    assert out["maExit"]["n"] == 1 and out["trail"]["n"] == 1
    assert out["maExit"]["giveback"] is not None and out["trail"]["pf"] is None  # 單筆獲利無虧損 PF 不灌水


def test_ma_exit_open_not_counted_and_dedup():
    closes = [100 + i for i in range(20)]  # 進場後資料未滿20日且未觸發出場＝open
    snaps = _ma_snaps(closes)
    rec = {"code": "1234", "horizon": "short", "entry": 115, "stop": 100}
    hist = {f"d{i:02d}": {"ai": [], "close": {}, "plans": [dict(rec, entry=100 + i)]}
            for i in (15, 16, 17)}  # 連續3日同檔只算1事件
    out = swingtrack.ma_exit_perf(hist, snaps)
    assert out["events"] == 1 and out["open"] == 1 and out["maExit"]["n"] == 0


def test_ma_exit_stop_both_arms():
    closes = [100] * 15 + [98, 95, 92, 89, 88] + [88] * 16
    snaps = _ma_snaps(closes)
    hist = {"d14": {"ai": [], "close": {}, "plans": [
        {"code": "1234", "horizon": "short", "entry": 100, "stop": 90}]}}
    out = swingtrack.ma_exit_perf(hist, snaps)
    # 兩組都先破MA10出場（98，-2.57%），早於計畫停損90
    assert out["maExit"]["avg"] == round(-2 - 0.571, 2)
    assert out["trail"]["avg"] == round(-2 - 0.571, 2)


def test_record_plans_expanded_dedup(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    item = {"code": "1234", "close": 100, "plans": [{"horizon": "short", "state": "可進", "stop": 90}]}
    other = {"code": "5678", "close": 50, "plans": [{"horizon": "short", "state": "可進", "stop": 45}]}
    sw = {"date": "2026-12-28", "ai": {"items": [item], "cats": [{"items": [item]}]},
          "groups": [{"items": [item, other]}]}
    hist = swingtrack.record(sw)
    codes = [r["code"] for r in hist["2026-12-28"]["plans"]]
    assert codes == ["1234", "5678"]  # 展示條目擴圍＋去重
