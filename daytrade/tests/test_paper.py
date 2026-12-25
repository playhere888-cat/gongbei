"""分行情檢討（2026-12-20）：行情定義門檻、逐筆拆分、PF 與缺指數資料處理。"""
import json

from dt import paper


def test_regime_thresholds():
    assert paper.regime_of(0.5) == "上漲"
    assert paper.regime_of(3.8) == "上漲"
    assert paper.regime_of(-0.5) == "下跌"
    assert paper.regime_of(-2.5) == "下跌"
    assert paper.regime_of(0.44) == "震盪"
    assert paper.regime_of(0.0) == "震盪"
    assert paper.regime_of(None) is None


def test_taiex_changes(tmp_path):
    f = tmp_path / "taiex.json"
    f.write_text(json.dumps([["2026-12-16", 100.0], ["2026-12-17", 103.8],
                             ["2026-12-18", 104.26]]))
    ch = paper.taiex_changes(str(f))
    assert ch == {"2026-12-17": 3.8, "2026-12-18": 0.44}
    assert paper.taiex_changes(str(tmp_path / "missing.json")) == {}


def test_by_regime_aggregation():
    trades = [
        {"date": "2026-12-17", "kind": "做多候選", "net": 1000},
        {"date": "2026-12-17", "kind": "做多候選", "net": -500},
        {"date": "2026-12-18", "kind": "竭盡缺口做空", "net": 300},
        {"date": "2026-12-15", "kind": "做多候選", "net": -200},
        {"date": "2026-12-21", "kind": "做多候選", "net": 100},  # 無指數資料
    ]
    changes = {"2026-12-17": 3.8, "2026-12-18": 0.44, "2026-12-15": -2.5}
    out = {g["label"]: g for g in paper.by_regime(trades, changes)}
    assert out["上漲"]["n"] == 2 and out["上漲"]["winRate"] == 50
    assert out["上漲"]["net"] == 500 and out["上漲"]["pf"] == 2.0
    assert out["上漲"]["days"] == [{"date": "2026-12-17", "chg": 3.8}]
    assert out["震盪"]["net"] == 300 and out["震盪"]["pf"] is None  # 無虧損 PF 不硬算
    assert out["下跌"]["net"] == -200 and out["下跌"]["pf"] == 0.0
    assert out["無指數資料"]["n"] == 1
    assert sum(g["n"] for g in out.values()) == len(trades)
    assert sum(g["net"] for g in out.values()) == sum(t["net"] for t in trades)


def _paper_dirs(tmp_path, monkeypatch):
    import os
    monkeypatch.chdir(tmp_path)
    for d in ("data/reviews", "data/flow", "data/overnight"):
        os.makedirs(d)


def _entries(day, codes, **kv):
    """隔日沖進場紀錄：只有留下「買得到」紀錄的漲停股才進帳（2026-12-25）。"""
    path = f"data/flow/{day}.json"
    json.dump({"events": [], "onEntry": [{"code": c, "side": "long", "t": "12:30:00", "z": 100.0, "book": True, **kv} for c in codes]},
              open(path, "w"))


def test_exposure_cap_boundary(tmp_path, monkeypatch):
    # 曝險上限＝當日權益 100%：10 筆隔日沖×10 萬剛好 100 萬全進，第 11 筆截斷（2026-12-23）
    _paper_dirs(tmp_path, monkeypatch)
    rows = [{"c": str(1000 + i), "n": "測", "k": "lu", "side": "long", "close": 100.0,
             "val": 100 - i, "ro": 1.0} for i in range(11)]
    json.dump({"date": "2026-12-22", "rows": rows, "settled": "2026-12-23"},
              open("data/overnight/2026-12-22.json", "w"))
    _entries("2026-12-22", [str(1000 + i) for i in range(11)])
    out = paper.build()
    # 分倉後隔日沖上限 50%：5 筆×10 萬進，其餘截斷（2026-12-24）
    assert out["trades"] == 5 and out["skippedTrades"] == 6
    assert out["curve"][0]["exposure"] == 500_000 and out["curve"][0]["cap"] == 1_000_000
    codes = {t["code"] for t in out["tradesByDay"]["2026-12-22"]}
    assert "1010" not in codes and "1000" in codes
    # 隔日沖成本補扣：ro 1.0 扣差額 0.171 → 0.83%
    assert out["tradesByDay"]["2026-12-22"][0]["pct"] == 0.83


def test_floor_saved_and_slippage(tmp_path, monkeypatch):
    # 盤中訊號扣滑價 0.1%、-3% 封頂救回金額揭露
    _paper_dirs(tmp_path, monkeypatch)
    json.dump({"events": [{"type": "pick", "side": "short", "t": "09:30:00", "ret": -5.0, "code": "1", "name": "空"}]},
              open("data/flow/2026-12-22.json", "w"))
    out = paper.build()
    t = out["tradesByDay"]["2026-12-22"][0]
    assert t["pct"] == -3.2 and t["net"] == round(-16_666 * 3.2 / 100)   # 做空名目＝盤中訊號額度 5 萬的 1/3（2026-12-25）
    assert out["floorSaved"] == round(16_666 * 1.9 / 100)  # 原始 -5.1%（含滑價）封頂救回 1.9%


def test_cand_net_min_fee_not_scaled():
    # 低消 20 元不隨股數等比例放大：小股數成本以實際金額重算
    t = {"entry": 10.0, "exit": 11.0, "net": 99999}
    net = paper._cand_net(t, 100, short=False)
    # 毛利 100；費 max(20, 1000×0.000855)=20、max(20,1100×..)=20；稅 round(1100×0.0015)=2；滑價 round(1050×0.001)=1
    assert net == 100 - 20 - 20 - 2 - 1
    net_s = paper._cand_net({"entry": 11.0, "exit": 10.0, "net": 0}, 100, short=True)
    assert net_s == 100 - 20 - 20 - 2 - 1 - round(1100 * 0.0008)


def test_exposure_priority_overnight_first(tmp_path, monkeypatch):
    # 優先序隔日沖先、候選最後：10 筆隔日沖佔滿 100 萬，候選被截斷（2026-12-23）
    _paper_dirs(tmp_path, monkeypatch)
    rows = [{"c": str(1000 + i), "n": "測", "k": "lu", "side": "long", "close": 100.0,
             "val": 100 - i, "ro": 1.0} for i in range(10)]
    json.dump({"date": "2026-12-22", "rows": rows, "settled": "2026-12-23"},
              open("data/overnight/2026-12-22.json", "w"))
    json.dump({"date": "2026-12-22",
               "longs": [{"symbol": "9999", "name": "候選", "entry": 100.0, "stop": 50.0,
                          "exit": 103.0, "result": "target", "net": 3000}],
               "shorts": [], "gapShorts": []},
              open("data/reviews/2026-12-22.json", "w"))
    _entries("2026-12-22", [str(1000 + i) for i in range(11)])
    out = paper.build()
    kinds = [t["kind"] for t in out["tradesByDay"]["2026-12-22"]]
    # 分倉：隔日沖 5 筆（50%）＋候選保留額度也進，不再被擠掉
    assert kinds.count("隔日沖・強勢漲停") == 5 and "做多候選" in kinds
    # 剛好 100% 全進：9 筆隔日沖＋候選名目 ≤10 萬時候選也進
    rows9 = rows[:9]
    json.dump({"date": "2026-12-22", "rows": rows9, "settled": "2026-12-23"},
              open("data/overnight/2026-12-22.json", "w"))
    out2 = paper.build()
    kinds2 = [t["kind"] for t in out2["tradesByDay"]["2026-12-22"]]
    assert "做多候選" in kinds2


def test_same_code_same_day_dedup(tmp_path, monkeypatch):
    # 同檔同日雙訊號只進一筆：大單先到保留，盤中選股截斷計入 skipped（2026-12-23）
    _paper_dirs(tmp_path, monkeypatch)
    json.dump({"events": [
        {"type": "flow", "side": "long", "t": "09:30:00", "ret": 1.0, "code": "1477", "name": "聚陽", "z": 100.0},
        {"type": "pick", "side": "long", "t": "10:00:00", "ret": 2.0, "code": "1477", "name": "聚陽", "z": 100.0},
        {"type": "pick", "side": "short", "t": "10:30:00", "ret": 1.0, "code": "9999", "name": "空", "z": 100.0}]},
        open("data/flow/2026-12-17.json", "w"))
    out = paper.build()
    ts = out["tradesByDay"]["2026-12-17"]
    assert [t["code"] for t in ts] == ["1477", "9999"] and out["skippedTrades"] == 1
    # 盤中做空 shares 用實際名目 5 萬算
    assert out["recent"][0]["shares"] == 500 or ts[-1]["pct"] == 0.9


def test_limit_fill_discount_and_by_kind(tmp_path, monkeypatch):
    # 漲停成交率 50%：名目減半、曝險以排隊金額計；byKind 自動門檻 n>=20 且 PF>1.5
    _paper_dirs(tmp_path, monkeypatch)
    rows = [{"c": str(1000 + i), "n": "測", "k": "lu", "side": "long", "close": 100.0,
             "val": 100 - i, "ro": 2.0} for i in range(10)]
    json.dump({"date": "2026-12-22", "rows": rows, "settled": "2026-12-23"},
              open("data/overnight/2026-12-22.json", "w"))
    _entries("2026-12-22", [str(1000 + i) for i in range(11)])
    out = paper.build()
    assert out["trades"] == 5 and out["curve"][0]["exposure"] == 500_000  # 分倉 50%
    # 每筆名目 5 萬×(2.0-0.171)% ≈ 915
    assert out["tradesByDay"]["2026-12-22"][0]["net"] == round(50_000 * 1.83 / 100)
    k = out["byKind"][0]
    assert k["kind"] == "隔日沖・強勢漲停" and k["n"] == 5 and k["autoReady"] is False  # n<20 未達門檻
    assert out["oldEquity"] > out["equity"]  # 舊口徑全額成交灌水對照
    assert out["maxDD"] <= 0


def test_buckets_gate_shadow(tmp_path, monkeypatch):
    # 分倉：隔日沖上限50%（5筆×10萬）、候選保留額度；連虧2停擋後續盤中；影子rr對照
    _paper_dirs(tmp_path, monkeypatch)
    rows = [{"c": str(1000 + i), "n": "測", "k": "lu", "side": "long", "close": 100.0,
             "val": 100 - i, "ro": 1.0} for i in range(11)]
    json.dump({"rows": rows}, open("data/overnight/2026-12-22.json", "w"))
    json.dump({"date": "2026-12-22", "longs": [
        {"symbol": "9999", "name": "低rr", "entry": 100.0, "stop": 97.0, "target": 102.0,
         "exit": 97.0, "result": "stop", "net": -3000, "netPct": -3.0},
        {"symbol": "9998", "name": "高rr", "entry": 100.0, "stop": 97.0, "target": 105.0,
         "exit": 105.0, "result": "target", "net": 5000, "netPct": 5.0}],
        "shorts": [], "gapShorts": []}, open("data/reviews/2026-12-22.json", "w"))
    _entries("2026-12-22", [str(1000 + i) for i in range(11)])
    out = paper.build()
    on = [b for b in out["buckets"] if b["key"] == "overnight"][0]
    assert on["n"] == 5 and on["capPct"] == 50
    assert out["shadow"]["longLowRr"]["n"] == 1 and out["shadow"]["longHighRr"]["n"] == 1
    # 連虧2：兩筆盤中虧損後第三筆被閘門擋
    json.dump({"events": [
        {"type": "pick", "side": "short", "t": "09:30:00", "ret": -1.0, "code": "1", "name": "a", "z": 100.0},
        {"type": "pick", "side": "short", "t": "10:00:00", "ret": -1.0, "code": "2", "name": "b", "z": 100.0},
        {"type": "pick", "side": "short", "t": "10:30:00", "ret": 2.0, "code": "3", "name": "c", "z": 100.0}]},
        open("data/flow/2026-12-21.json", "w"))
    out2 = paper.build()
    assert out2["gatedSkipped"] >= 1
    assert "3" not in {t["code"] for t in out2["tradesByDay"].get("2026-12-21", [])}

def test_tail_half_reason():
    assert paper.tail_half_reason({"fibZone": "高檔", "ma20Dev": 3}) == "斐波高檔"
    assert "乖離" in paper.tail_half_reason({"fibZone": "中段", "ma20Dev": 16.2})
    assert paper.tail_half_reason({"fibZone": "中段", "ma20Dev": 15.0}) is None
    assert paper.tail_half_reason({}) is None
    assert paper.tail_half_reason(None) is None


def test_overnight_counts_only_buyable(tmp_path, monkeypatch):
    # 隔日沖只算買得到的（2026-12-25 使用者拍板）：鎖死、紀錄不足的漲停不進帳，另列對照；沒收漲停的照算
    _paper_dirs(tmp_path, monkeypatch)
    row = lambda c, k="lu", **kv: {"c": c, "n": "測", "k": k, "side": "long", "close": 100.0, "val": 1, "ro": 2.0, "rc": 1.0, **kv}
    json.dump({"rows": [row("1"), row("2", ro=9.0), row("3"), row("4", k="rev")], "costPct": 0.571},
              open("data/overnight/2026-12-24.json", "w"))
    json.dump({"rows": [row("5")], "costPct": 0.571}, open("data/overnight/2026-12-18.json", "w"))   # 那天沒留紀錄
    _entries("2026-12-24", ["1"])
    doc = json.load(open("data/flow/2026-12-24.json"))
    doc["onEntry"].append({"code": "3", "side": "long", "t": "12:30:00", "z": 100.0, "book": False})   # 沒有委買賣資料、價格已在漲停
    json.dump(doc, open("data/flow/2026-12-24.json", "w"))
    out = paper.build()
    assert {t["code"] for ts in out["tradesByDay"].values() for t in ts} == {"1", "4"}
    assert out["shadow"]["onLocked"] == {"n": 1, "avgPct": 9.0, "winRate": 100}
    assert out["shadow"]["onUnknown"]["n"] == 2


def _cand(sym, result, exit_, entry=100.0, stop=97.0, target=105.0, short=False):
    if short:
        stop, target = 103.0, 95.0
    return {"symbol": sym, "name": sym, "entry": entry, "stop": stop, "target": target, "exit": exit_,
            "result": result, "net": 1, "netPct": 1.0}


def _acc(out):
    return {a["key"]: a for a in out["accounts"]}


def test_accounts_no_shared_room(tmp_path, monkeypatch):
    # 各策略獨立帳戶：共用帳戶裡做多每天只放得下一檔（額度 15%），自己的帳戶三檔都進
    _paper_dirs(tmp_path, monkeypatch)
    json.dump({"date": "2026-12-22", "longs": [_cand(str(i), "target", 105.0) for i in range(3)], "shorts": [], "gapShorts": []},
              open("data/reviews/2026-12-22.json", "w"))
    out = paper.build()
    a = _acc(out)["longs"]
    assert [b for b in out["buckets"] if b["key"] == "longs"][0]["n"] == 1 == a["sharedN"]
    assert a["n"] == 3 and a["equity"] == paper.CAPITAL + a["net"] == a["curve"][-1]["equity"]
    assert a["enough"] is False and a["first"] == "2026-12-22"


def test_accounts_stop_only_by_own_losses(tmp_path, monkeypatch):
    # 缺口做空連虧 2 筆：共用帳戶當天停手、擋掉做多；分開算時只停缺口自己，也不受同檔去重影響
    _paper_dirs(tmp_path, monkeypatch)
    json.dump({"date": "2026-12-22", "longs": [_cand("1", "target", 105.0)], "shorts": [],
               "gapShorts": [_cand(s, "close", 103.0, short=True) for s in ("1", "2", "3")]},
              open("data/reviews/2026-12-22.json", "w"))
    json.dump({"events": [{"type": "pick", "side": "short", "t": t, "ret": -1.0, "code": c, "name": c, "z": 100.0}
                          for t, c in (("09:30:00", "7"), ("09:40:00", "8"), ("09:50:00", "9"))]},
              open("data/flow/2026-12-22.json", "w"))
    out = paper.build()
    a = _acc(out)
    assert not [t for t in out["tradesByDay"]["2026-12-22"] if t["kind"] == "做多候選"]
    assert a["longs"]["n"] == 1 and a["longs"]["net"] > 0
    assert a["gapShorts"]["n"] == 2 and a["gapShorts"]["gated"] == 1   # 自己連虧 2 筆還是會停
    assert a["flow"]["n"] == 2 and a["flow"]["gated"] == 1


def test_accounts_keep_buyable_and_time_gate(tmp_path, monkeypatch):
    # 買不到的漲停、11:00 後的盤中訊號，分開算也一樣不進帳；沒交易的策略維持 100 萬
    _paper_dirs(tmp_path, monkeypatch)
    row = lambda c: {"c": c, "n": "測", "k": "lu", "side": "long", "close": 100.0, "val": 1, "ro": 2.0}
    json.dump({"rows": [row("1"), row("2")], "costPct": 0.571}, open("data/overnight/2026-12-24.json", "w"))
    _entries("2026-12-24", ["1"])
    doc = json.load(open("data/flow/2026-12-24.json"))
    doc["events"] = [{"type": "pick", "side": "long", "t": t, "ret": 1.0, "code": c, "name": c, "z": 100.0}
                     for t, c in (("10:00:00", "5"), ("11:30:00", "6"))]
    json.dump(doc, open("data/flow/2026-12-24.json", "w"))
    a = _acc(paper.build())
    assert [t["code"] for t in a["overnight"]["list"]] == ["1"]
    assert a["overnight"]["net"] == round(50_000 * 2.0 / 100)   # 漲停成交率 50% 照舊
    assert [t["code"] for t in a["flow"]["list"]] == ["5"] and a["flow"]["net"] == round(100_000 * 0.9 / 100)
    assert a["shorts"]["n"] == 0 and a["shorts"]["equity"] == paper.CAPITAL and a["shorts"]["maxDD"] == 0


def test_accounts_rank_enough_first(tmp_path, monkeypatch):
    # 滿 20 筆的排前面：一筆大賺不會排第一
    _paper_dirs(tmp_path, monkeypatch)
    for i in range(20):
        json.dump({"date": f"2026-11-{i + 1:02d}", "longs": [_cand("1", "close", 100.6)], "shorts": [], "gapShorts": []},
                  open(f"data/reviews/2026-11-{i + 1:02d}.json", "w"))
    json.dump({"date": "2026-12-22", "longs": [], "shorts": [_cand("2", "target", 80.0, short=True)], "gapShorts": []},
              open("data/reviews/2026-12-22.json", "w"))
    out = paper.build()["accounts"]
    assert out[0]["key"] == "longs" and out[0]["enough"] and out[1]["key"] == "shorts" and out[1]["retPct"] > out[0]["retPct"]
