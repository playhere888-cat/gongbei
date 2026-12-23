import json
import os

from dt import signals


def test_signals_board(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    os.makedirs("data/flow"); os.makedirs("data/reviews")
    json.dump({"events": [{"type": "pick", "side": "long", "t": "09:40:00", "ret": 1.2},
                          {"type": "pick", "side": "long", "t": "11:10:00", "ret": -0.8},
                          {"type": "flow", "side": "short", "t": "10:05:00", "ret": 0.5},
                          {"type": "big", "side": "long", "t": "10:05:00", "ret": 9.9}]}, open("data/flow/2026-12-15.json", "w"))
    json.dump({"gapMode": "exhaust", "longs": [{"netPct": -1.5}, {"result": "miss"}], "shorts": [{"netPct": 1.0, "symbol": "9", "name": "空"}], "gapShorts": [{"netPct": 2.0}]},
              open("data/reviews/2026-12-15.json", "w"))
    json.dump({"gapMode": "open", "gapShorts": [{"netPct": -3.0}]}, open("data/reviews/2026-12-14.json", "w"))
    out = signals.build("docs")
    g = {(x["kind"], x["side"]): x for x in out["groups"]}
    assert set(g) == {("long", "long"), ("short", "short"), ("gap", "short"), ("pick", "long"), ("flow", "short")}   # 舊開盤跳空、大額成交不算
    p = g[("pick", "long")]["all"]
    assert p["n"] == 2 and p["win"] == 50 and p["avg"] == 0.1 and p["pf"] == 1.22   # 滑價 0.1% 另扣（2026-12-23）
    assert g[("pick", "long")]["byTime"][0]["n"] == 1 and g[("pick", "long")]["byTime"][2]["n"] == 1
    assert g[("gap", "short")]["all"]["avg"] == 2.0 and g[("long", "long")]["all"]["n"] == 1
    assert g[("short", "short")]["all"]["avg"] == 1.0   # 做空候選接回（2026-12-23）
    assert json.load(open("docs/data/signals.json"))["days"] == 1


def test_flow_stop_floor(tmp_path, monkeypatch):
    # 大單打入停損下限 -3%（2026-12-19）：歷史紀錄 -13.2% 以 -3% 計，盤中選股不套
    monkeypatch.chdir(tmp_path)
    os.makedirs("data/flow")
    json.dump({"events": [{"type": "flow", "side": "long", "t": "10:05:00", "ret": -13.2},
                          {"type": "pick", "side": "long", "t": "10:07:00", "ret": -5.75}]},
              open("data/flow/2026-12-16.json", "w"))
    rows = signals.collect()
    assert [r["ret"] for r in rows] == [-3.0, -5.85]   # 盤中選股扣滑價 0.1%
