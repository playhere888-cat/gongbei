import gzip
import json
import os

from dt import perf, review


def test_stats_payoff_pf_drawdown():
    rows = [{"netPct": 2.0, "net": 2000}, {"netPct": -1.0, "net": -1000}, {"netPct": -1.0, "net": -1000},
            {"netPct": 4.0, "net": 4000}, {"result": "gap"}]
    s = perf.stats(rows)
    assert (s["n"], s["trades"], s["win"], s["winRate"]) == (5, 4, 2, 50)
    assert s["avg"] == 1.0 and s["avgWin"] == 3.0 and s["avgLoss"] == -1.0
    assert s["payoff"] == 3.0 and s["pf"] == 3.0 and s["sum"] == 4.0 and s["net"] == 4000
    assert s["maxDD"] == -2.0 and s["loseStreak"] == 2
    e = perf.stats([{"result": "miss"}])
    assert e["trades"] == 0 and e["winRate"] is None and e["payoff"] is None


def B(t, o, h, l, c):
    return [t, o, h, l, c, 0]


def test_minute_order():
    # 09:05 進場（碰 100）→ 09:20 碰目標 104 → 10:00 才跌到停損：先碰目標
    bars = [B("0901", 99, 99.5, 99, 99.5), B("0905", 99.5, 100.2, 99.5, 100), B("0920", 103, 104.2, 103, 104), B("1000", 98, 98, 97.5, 97.8)]
    assert perf.minute_order(bars, 100, 98, 104) == {"first": "target", "t": "0920"}
    bars2 = [B("0905", 99.5, 100.2, 99.5, 100), B("0910", 99, 99, 97.9, 98), B("1100", 104, 104.5, 103, 104)]
    assert perf.minute_order(bars2, 100, 98, 104)["first"] == "stop"
    assert perf.minute_order([B("0905", 99, 104.5, 97, 100)], 100, 98, 104)["first"] is None        # 同一分鐘
    assert perf.minute_order([B("0905", 97.5, 100.5, 97.5, 100)], 100, 98, 104)["first"] is None    # 進場那分鐘也碰停損
    assert perf.minute_order([B("0905", 99, 99.5, 99, 99)], 100, 98, 104) is None                   # 沒進場
    assert perf.minute_order([B("0905", 99.5, 100.5, 99.5, 101)], 100, 98, 104) == {"first": "none", "t": None}
    assert perf.minute_order([["0905", 100.5, 10], ["0910", 104, 20]], 100, 98, 104)["first"] == "target"   # 全市場格式 [HHMM, 收, 量]


def _write(path, doc, gz=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if gz:
        with gzip.open(path, "wt", encoding="utf-8") as f:
            json.dump(doc, f)
    else:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)


def test_build(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rc = review.review_cfg({})
    picks = [{"symbol": "1111", "name": "甲", "market": "TWSE", "rank": 1, "tags": ["族群帶頭"],
              "entryPrice": 100.0, "stopPrice": 98.0, "targetPrice": 104.0, "openMin": 98.0, "openMax": 101.0, "prevClose": 98.0},
             {"symbol": "2222", "name": "乙", "market": "TPEx", "rank": 2, "tags": [],
              "entryPrice": 50.0, "stopPrice": 49.0, "targetPrice": 52.0, "openMin": 49.0, "openMax": 50.5, "prevClose": 49.0},
             {"symbol": "3333", "name": "丙", "market": "TWSE", "rank": 3, "tags": ["投信買超"],
              "entryPrice": 20.0, "stopPrice": 19.5, "targetPrice": 21.0, "openMin": 19.6, "openMax": 20.2, "prevClose": 19.6}]
    q = {"1111": {"open": 99, "high": 105, "low": 97, "close": 100},      # 兩個都碰到（日 K 推估先低後高 → 停利）
         "2222": {"open": 51, "high": 53, "low": 50.5, "close": 52.5},   # 開盤 51 > 開盤區間 → 不做
         "3333": {"open": 19.8, "high": 20.5, "low": 19.7, "close": 20.45}}   # 進場後收盤出
    doc = {"tradeDate": "2026-12-21", "picks": picks}
    _write("data/picks/2026-12-21.json", doc)
    _write("data/picks/2026-12-22.json", {"tradeDate": "2026-12-22", "picks": picks[:1]})   # 還沒有正式檢討
    _write("data/reviews/2026-12-21.json", review.review_day(doc, {"quotes": q}, rc))
    # 1 分 K：其實先跌到停損（09:10）才拉上目標 → 與日 K 推估不一致
    _write("data/minutes/2026-12-21.json.gz", {"1111": [B("0905", 99, 100.2, 99, 100), B("0910", 98, 98, 97.5, 97.8), B("1000", 104, 105, 104, 104.5)]}, gz=True)
    out = perf.build({}, str(tmp_path / "docs"))
    assert json.load(open(tmp_path / "docs" / "data" / "perf.json"))["schema"] == "perf/1"
    assert out["days"] == 1 and out["pending"] == ["2026-12-22"]
    by = {r["code"]: r for r in out["picks"]}
    a = by["1111"]
    assert a["result"] == "trail" and a["oldResult"] == "target" and a["amb"] and a["touch"] == {"entry": True, "stop": True, "target": True}
    assert a["order"]["first"] == "stop" and a["minuteDiff"] and a["mfe"] == 5.0 and a["mae"] == -3.0
    b = by["2222"]
    assert b["result"] == "openskip" and "netPct" not in b and b["whatIf"]["result"] in ("target", "close")
    assert by["3333"]["result"] == "close" and by["3333"]["touch"]["target"] is False
    s = out["summary"]["all"]
    assert s["n"] == 3 and s["trades"] == 2 and s["win"] == 2
    assert out["touch"] == {"n": 3, "entry": 3, "stop": 1, "target": 2}
    assert out["minute"] == {"checked": 1, "diff": 1}
    assert [g["label"] for g in out["byRank"]] == ["第 1 名", "第 2～3 名"]
    assert {g["label"] for g in out["byMarket"]} == {"上市", "上櫃"}
    assert out["whatIf"][0]["label"].startswith("開盤不符")
    assert out["daily"][0]["trades"] == 2 and out["curve"][0][0] == "2026-12-21"
