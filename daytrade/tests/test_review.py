from dt import review

RC = review.review_cfg({})
P = {"symbol": "1111", "name": "測", "entryPrice": 100.0, "stopPrice": 98.0, "targetPrice": 104.0}


def q(o, h, l, c):
    return {"open": o, "high": h, "low": l, "close": c}


def test_long_paths():
    assert review.simulate(P, q(101, 105, 100, 103), RC)["result"] == "gap"
    assert review.simulate(P, q(99, 99.5, 97, 98), RC)["result"] == "miss"
    t = review.simulate(P, q(99, 105, 99, 103), RC)   # 達標後移動停損：高105回落2→103出場（舊口徑停利104）
    assert t["result"] == "trail" and t["exit"] == 103.0 and t["gross"] == 3000
    assert t["oldResult"] == "target" and t["oldExit"] == 104.0 and 0 < t["net"] < t["oldNet"]
    s = review.simulate(P, q(99.5, 101, 97.5, 97.8), RC)      # 開→高(進場)→低(停損)
    assert s["result"] == "stop" and s["exit"] == 98.0 and s["net"] < -2000
    # 開盤靠近低點：先走低（還沒進場，不算停損）→ 再拉上去進場、到目標
    w = review.simulate(P, q(99, 105, 97, 100), RC)
    assert w["result"] == "trail" and w["exit"] == 103.0 and w["amb"]
    # 開盤靠近高點：先上去進場 → 再殺到停損
    assert review.simulate(P, q(99.8, 104.5, 97, 100), RC)["result"] == "trail"   # 先贏後輸：移動停損102.5保住獲利
    assert review.simulate(P, q(99.8, 100.5, 97, 99), RC)["result"] == "stop"
    c = review.simulate(P, q(99, 102, 99, 101.5), RC)
    assert c["result"] == "close" and c["exit"] == 101.5 and c["pct"] == 1.5


def test_short_paths():
    S = {"symbol": "2", "name": "空", "entryPrice": 50.0, "stopPrice": 51.0, "targetPrice": 48.0}
    assert review.simulate(S, q(49.5, 50, 47, 48), RC, short=True)["result"] == "gap"
    t = review.simulate(S, q(50.5, 50.8, 47.5, 48.2), RC, short=True)   # 達標後移動線48.5未碰，收盤出
    assert t["result"] == "close" and t["exit"] == 48.2 and t["gross"] == 1800 and t["oldResult"] == "target"
    assert review.simulate(S, q(50.5, 51.2, 49.8, 50), RC, short=True)["result"] == "stop"
    assert review.simulate(S, None, RC, short=True)["result"] == "nodata"


def test_open_filter():
    p = {**P, "openMin": 99.0, "openMax": 101.0}
    assert review.simulate(p, q(98.5, 105, 98, 104), RC)["result"] == "openskip"
    assert review.simulate(p, q(99.5, 105, 99, 104), RC)["result"] == "close"   # 移動線103未碰，收盤104出
    assert review.simulate(p, q(100.5, 105, 100, 104), RC)["result"] == "gap"   # 預設：跳空不追


def test_gap_entry_open_variant():
    rc = {**RC, "gap_entry": "open"}
    p = {**P, "openMin": 99.0, "openMax": 101.0, "prevClose": 99.0}
    r = review.simulate(p, q(100.5, 105, 100, 104), rc)      # 開盤進場，停損目標平移 +0.5；移動線103未碰收盤出
    assert r["result"] == "close" and r["gapEntry"] and r["entry"] == 100.5 and r["exit"] == 104
    assert r["oldResult"] == "target" and r["oldExit"] == 104.5
    s = review.simulate(p, q(100.5, 101, 98.2, 99), rc)       # 開→高→低：碰平移後停損 98.5
    assert s["result"] == "stop" and s["exit"] == 98.5
    assert review.simulate(p, q(101.5, 105, 100, 104), rc)["result"] == "openskip"


def test_cost_and_summary():
    # 100 元買、104 元賣：手續費 86＋89、稅 156、滑價來回 0.1%×102000=102（2026-12-23 口徑）
    assert review._cost(100000, 104000, RC) == 86 + 89 + 156 + 102
    # 做空另加借券費假設 0.08%×賣出金額
    assert review._cost(48000, 50000, RC, short=True) == review._cost(48000, 50000, RC) + 40
    rows = [review.simulate(P, q(99, 105, 99, 103), RC), review.simulate(P, q(101, 105, 100, 103), RC)]
    s = review._sum(rows)
    assert s["n"] == 2 and s["trades"] == 1 and s["skip"] == 1 and s["winRate"] == 100


def test_provisional_then_final(tmp_path, monkeypatch):
    import json, os
    monkeypatch.chdir(tmp_path)
    os.makedirs("docs/data")
    doc = {"tradeDate": "2026-12-10", "picks": [dict(P, rank=1)], "shorts": []}
    d = review.provisional({}, doc, {"1111": q(99, 105, 99, 103)}, out_dir="docs")
    assert d["provisional"] and d["sum"]["trades"] == 1
    cur = json.load(open("docs/data/review.json"))
    assert cur["days"][0]["date"] == "2026-12-10" and cur["days"][0]["provisional"]
    # 正式版（收盤快照）產生後，build() 只留正式版
    monkeypatch.setattr(review.store, "dates", lambda: ["2026-12-10"])
    monkeypatch.setattr(review.store, "load", lambda d: {"quotes": {"1111": q(99, 105, 99, 103)}})
    json.dump(doc, open("docs/picks.json", "w"))
    out = review.build({}, out_dir="docs")
    assert len(out["days"]) == 1 and not out["days"][0].get("provisional")
    # 沒有正式版的日子，暫定版保留
    review.provisional({}, dict(doc, tradeDate="2026-12-11"), {"1111": q(99, 105, 99, 103)}, out_dir="docs")
    out = review.build({}, out_dir="docs")
    assert [x["date"] for x in out["days"]] == ["2026-12-11", "2026-12-10"]
    # 正式檢討算過就凍結：之後收盤價（或策略）變了也不改寫；force 才重算
    monkeypatch.setattr(review.store, "load", lambda d: {"quotes": {"1111": q(99, 99.5, 90, 91)}})
    before = out["days"][1]["sum"]
    assert review.build({}, out_dir="docs")["days"][1]["sum"] == before
    assert review.build({}, out_dir="docs", force=True)["days"][1]["sum"] != before


def test_archive_keeps_premarket_version(tmp_path, monkeypatch):
    import json, os
    monkeypatch.chdir(tmp_path)
    am = {"tradeDate": "2026-12-11", "generatedAt": "2026-12-11T08:19:00+08:00", "picks": [{"symbol": "A"}], "shorts": []}
    noon = {"tradeDate": "2026-12-11", "generatedAt": "2026-12-11T12:09:00+08:00", "picks": [], "shorts": [{"symbol": "B"}]}
    review.archive_picks(am)
    review.archive_picks(noon)                     # 盤中重選：不覆蓋盤前名單
    review.archive_picks(noon)
    with open(os.path.join("data", "picks", "2026-12-11.json"), encoding="utf-8") as f:
        assert json.load(f)["picks"] == [{"symbol": "A"}]
    assert os.path.exists(os.path.join("data", "picks", "2026-12-11-1209.json.late"))
    assert review.premarket_picks(noon)["picks"] == [{"symbol": "A"}]
    eve = {"tradeDate": "2026-12-14", "generatedAt": "2026-12-11T18:40:00+08:00", "picks": [{"symbol": "C"}]}
    review.archive_picks(eve)
    review.archive_picks({**eve, "generatedAt": "2026-12-12T06:10:00+08:00", "picks": [{"symbol": "D"}]})   # 盤前重選：覆蓋
    with open(os.path.join("data", "picks", "2026-12-14.json"), encoding="utf-8") as f:
        assert json.load(f)["picks"] == [{"symbol": "D"}]


def test_write_outputs_has_generated_at(tmp_path):
    import json as _j
    from dt import output
    res = {"latest_date": "2026-12-11", "picks": [], "shorts": {"picks": []}}
    output.write_outputs("2026-12-14", res, None, [], out_dir=str(tmp_path))
    d = _j.load(open(tmp_path / "picks.json", encoding="utf-8"))
    assert d["generatedAt"] and "fades" not in d


def test_gap_universe_picks_and_review():
    from dt import screen
    def s(qs): return {"quotes": qs}
    base = {"name": "x", "market": "TWSE", "value": 3e8, "close": 100.0}
    hist = [s({c: dict(base) for c in ("A", "B", "C", "D", "E")}) for _ in range(12)]
    latest = s({c: dict(base) for c in ("A", "B", "C", "D", "E")})
    latest["quotes"]["E"]["close"] = 5.0                     # 太便宜
    oc = {"gap": {"short_mode": "open"}}
    g = screen.gap_universe(oc, hist + [latest], {"twse_punish": {"D"}}, {"C": {"dt": False}})
    assert [u["symbol"] for u in g["universe"]] == ["A", "B"]
    g["regime"] = {"label": "盤整"}
    q = {"A": {"open": 92.0, "high": 96, "low": 91, "close": 95.0}, "B": {"open": 90.0, "high": 91, "low": 90, "close": 90.0}}
    gl, gs = screen.gap_picks(g, q)
    assert gl == [] and gs == []                                # 跌深買進已停用
    g2 = {**g, "rules": {**g["rules"], "long_enabled": True}}
    assert [p["symbol"] for p in screen.gap_picks(g2, q)[0]] == ["A"]   # 開啟時 B 開跌停（-10%）不做
    z = {"symbol": "A", "name": "空測", "entryPrice": 91.0, "stopPrice": 94.0, "targetPrice": 88.5}
    d = review.review_day({"tradeDate": "2026-12-14", "picks": [], "shorts": [z], "gap": g},
                          {"quotes": {"A": {"open": 92, "high": 93, "low": 88, "close": 89}, "B": q["B"]}}, RC)
    assert d["mode"] == 3 and d["sumShort"]["trades"] == 1 and d["shorts"][0]["result"] == "close" and d["shorts"][0]["oldResult"] == "target" and "gapLongs" not in d   # 做空候選接回結算（2026-12-23）
    # 開盤漲 7%～9.5% 做空（主要），開在漲停的不做；主要合計＝做多候選＋跳空做空
    q2 = {"A": {"open": 108.0, "high": 109, "low": 104, "close": 105.0}, "B": {"open": 110.0, "high": 110, "low": 110, "close": 110.0}}
    gl, gs = screen.gap_picks(g, q2)
    assert gl == [] and [p["symbol"] for p in gs] == ["A"]
    d = review.review_day({"tradeDate": "2026-12-14", "picks": [], "shorts": [], "gap": g}, {"quotes": q2}, RC)
    r = d["gapShorts"][0]
    assert r["entry"] == 108.0 and r["exit"] == 105.0 and 2400 < r["net"] < 2500   # 扣滑價 0.1%＋借券 0.08% 後 and d["sum"]["trades"] == 1


def test_exhaust_gap_short():
    from dt import screen
    def s(qs): return {"quotes": qs}
    base = {"name": "x", "market": "TWSE", "value": 3e8, "close": 100.0, "high": 100.0, "change": 0.0}
    hist = [s({c: dict(base) for c in ("A", "B", "C")}) for _ in range(12)]
    latest = s({c: dict(base) for c in ("A", "B", "C")})
    latest["quotes"]["A"].update(close=110.0, high=110.0, change=10.0)    # 昨漲停
    latest["quotes"]["B"].update(close=110.0, high=110.0, change=10.0)
    g = screen.gap_universe({}, hist + [latest])                           # 預設竭盡模式：只收昨漲停
    assert [u["symbol"] for u in g["universe"]] == ["A", "B"] and all(u["prevLimitUp"] for u in g["universe"])
    g["regime"] = {"label": "盤整"}
    q = {"A": {"open": 117.0, "high": 118, "low": 109.5, "close": 108.0},  # 開 +6.4%、跌回昨收 → 空在 110
         "B": {"open": 117.0, "high": 119, "low": 112.0, "close": 113.0}}  # 沒跌回昨收 → 不做
    assert [p["symbol"] for p in screen.gap_picks(g, q)[1]] == ["A"]
    assert [u["symbol"] for u in screen.exhaust_armed(g, q)] == ["A", "B"]
    d = review.review_day({"tradeDate": "2026-12-14", "picks": [], "gap": g}, {"quotes": q}, RC)
    r = d["gapShorts"][0]
    assert d["gapMode"] == "exhaust" and r["entry"] == 110.0 and r["exit"] == 108.0 and r["net"] > 0 and not d["gapPaused"]
    g["regime"] = {"label": "多頭趨勢"}                                     # 多頭趨勢暫停
    assert screen.gap_picks(g, q)[1] == [] and not screen.gap_active(g)
    d = review.review_day({"tradeDate": "2026-12-14", "picks": [], "gap": g}, {"quotes": q}, RC)
    assert d["gapShorts"] == [] and d["gapPaused"]



def test_breakeven_and_trail_boundaries():
    # 保本剛好70%：目標距離4，漲到102.8（70%）後回落到進場價100 → 保本出場（舊口徑停損98）
    b = review.simulate(P, q(99.5, 102.8, 99.5, 99.8), RC)
    assert b["result"] == "breakeven" and b["exit"] == 100.0 and b["oldResult"] == "close"
    # 差一點沒到70%（102.7）→ 不保本，跌破停損照停損
    n = review.simulate(P, q(99.8, 102.7, 97.5, 98), RC)
    assert n["result"] == "stop" and n["exit"] == 98.0
    # 6690型態：先漲到目標75%再殺到停損 → 保本出場，不再大賠
    big = {"symbol": "6690", "name": "安碁型", "entryPrice": 347.5, "stopPrice": 322.0, "targetPrice": 372.5}
    g = review.simulate(big, q(347, 366.3, 316, 333), RC)   # 高點=進場+75%目標距離
    assert g["result"] == "breakeven" and g["exit"] == 347.5 and g["oldResult"] == "stop" and g["net"] > g["oldNet"]
    # 移動回落剛好50%：高106（達標104），回落2（目標距離50%）到104 → 移動停損104
    t = review.simulate(P, q(99, 106, 99, 103.9), RC)
    assert t["result"] == "trail" and t["exit"] == 104.0
    # 達標後續漲不回落 → 收盤出，吃滿
    c = review.simulate(P, q(99, 108, 99, 107.5), RC)
    assert c["result"] == "close" and c["exit"] == 107.5 and c["net"] > c["oldNet"]


def test_short_breakeven_mirror():
    S = {"symbol": "2", "name": "空", "entryPrice": 50.0, "stopPrice": 51.0, "targetPrice": 48.0}
    # 跌到48.6（目標距離70%）後彈回進場價50 → 保本出場
    b = review.simulate(S, q(50.5, 50.8, 48.6, 50.2), RC, short=True)
    assert b["result"] == "breakeven" and b["exit"] == 50.0
    # 達標後移動：低47，彈回1（距離50%）到48 → 移動停損48
    t = review.simulate(S, q(50.5, 50.8, 47.0, 48.1), RC, short=True)
    assert t["result"] == "trail" and t["exit"] == 48.0


def test_marks_fib_groups():
    from dt.marks import cand_marks, fib_zone
    hist = [{"high": 110, "low": 90, "close": 100, "volume": 1000}] * 60
    m = cand_marks(hist, 95, 108)
    assert m["fibPos"] == 0.25 and m["fibZone"] == "低檔" and m["ma20Dev"] == -5.0
    assert m["tgtHiPct"] == round((108 / 110 - 1) * 100, 2) and m["avgVol5"] == 1000
    assert fib_zone(0.382) == "中段" and fib_zone(0.618) == "中段" and fib_zone(0.619) == "高檔"
    assert cand_marks(hist[:10], 95, 108) == {}   # 資料不足不硬算
