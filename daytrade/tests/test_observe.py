"""2026-12-25 使用者拍板：做多先只觀察、缺口做空停損試算、月線乖離觀察。"""
import json
import os

from dt import live, perf, review
from dt.screen import long_observe

RC = review.review_cfg({})


def _picks(tmp_path):
    base = {"market": "TWSE", "riskReward": 1.3}
    p = tmp_path / "picks.json"
    p.write_text(json.dumps({"picks": [{"symbol": "AAA", "name": "A", "entryPrice": 102.0, "stopPrice": 100.0, "targetPrice": 106.0, **base}],
                             "shorts": [{"symbol": "BBB", "name": "B", "entryPrice": 98.0, "stopPrice": 100.0, "targetPrice": 94.0, **base}]}))
    return str(p)


def q(code, z, v, o=100.0):
    return {"code": code, "name": code, "z": z, "y": 100.0, "o": o, "h": max(z, o), "l": min(z, o), "v": v, "est": False}


def _run(cfg, tmp_path):
    m = live.Monitor(live.load_targets(cfg, _picks(tmp_path)), live.live_cfg(cfg))
    long_out = m.feed(q("AAA", 101, 10), 0) + m.feed(q("AAA", 102, 20), 10) + m.feed(q("AAA", 100, 30), 20)
    short_out = m.feed(q("BBB", 99, 10), 0) + m.feed(q("BBB", 98, 20), 10)
    return m, long_out, short_out


def test_observe_mutes_long_plan_only(tmp_path):
    m, lo, sh = _run({"long": {"observe_only": True}}, tmp_path)
    assert not any(k in x for x in lo for k in ("進場", "停損", "目標", "保本")), lo
    assert ("entry", "AAA") in m.sent and ("stop", "AAA") in m.sent and m.observed >= 2   # 狀態照走
    assert any("做空進場確認" in x for x in sh), sh
    assert "AAA" not in (live.daytrade_exit_text(m) or "") and "BBB" in live.daytrade_exit_text(m)


def test_observe_off_keeps_alerts(tmp_path):
    m, lo, _ = _run({}, tmp_path)
    assert any("做多進場確認" in x for x in lo) and any("🛑" in x for x in lo) and m.observed == 0


def test_observe_keeps_price_alert(tmp_path):
    cfg = {"long": {"observe_only": True}, "live": {"price_alerts": [{"id": "x", "code": "AAA", "price": 101.5, "dir": "up"}]}}
    _, lo, _ = _run(cfg, tmp_path)
    assert any("到價" in x for x in lo)


def test_repo_config_observes_long():
    import os
    with open(os.path.join(os.path.dirname(__file__), "..", "config.json"), encoding="utf-8") as f:
        assert long_observe(json.load(f)) is True
    assert long_observe({}) is False


def B(t, p):
    return [t, p, p, p, p, 0]


def _bars(after, first=101.0):
    return [B("0905", first), B("0910", 100.0)] + [B(f"{10 + i // 60:02d}{i % 60:02d}", p) for i, p in enumerate(after)]


def test_gap_stop_trial():
    r = {"entry": 100.0, "close": 109.0, "high": 110.0, "low": 97.0}
    t = perf.gap_stop_trial(_bars([99, 98, 99, 101, 103.4, 104, 106, 107, 108, 109]), r, RC)
    cost = 0.5
    assert abs(t["3"] - (-3.4 - cost)) < 0.1 and abs(t["5"] - (-6 - cost)) < 0.1      # 用取樣價回補，不是停損價
    calm = {"entry": 100.0, "close": 98.0, "high": 106.0, "low": 97.0}
    t = perf.gap_stop_trial(_bars([99] * 10, first=106.0), calm, RC)                    # 進場前的高價不算停損
    assert t["3"] == t["5"] and 1.4 < t["3"] < 1.6
    assert perf.gap_stop_trial(_bars([99] * 3), calm, RC) is None                       # 取樣太少
    assert perf.gap_stop_trial([[f"10{i:02d}", 99, 1] for i in range(20)], calm, RC) is None   # 不知道何時進場


def test_watches_start_date_and_groups():
    g = [{"date": "2026-12-18", "netPct": -9.0, "stopTrial": {"3": -3.5, "5": -5.5}},
         {"date": "2026-12-28", "netPct": -9.0, "stopTrial": {"3": -3.5, "5": -5.5}},
         {"date": "2026-12-29", "netPct": 2.0}]
    w = perf.gap_stop_watch(g)
    assert (w["traded"], w["checked"]) == (2, 1)
    assert [x["worst"] for x in w["groups"]] == [-9.0, -3.5, -5.5]
    rows = [{"date": "2026-12-24", "ma20Dev": 1, "open": 10, "close": 11},
            {"date": "2026-12-28", "ma20Dev": 4.9, "open": 100, "close": 99, "netPct": -1.0},
            {"date": "2026-12-28", "ma20Dev": 5.0, "open": 100, "close": 102}]
    m = perf.ma_dev_watch(rows)
    assert m["days"] == 1 and [(x["n"], x["trades"], x["openClose"]) for x in m["groups"]] == [(1, 1, -1.0), (1, 0, 2.0)]
    assert perf.gap_stop_watch([])["groups"][0]["worst"] is None


def test_gap_mkt_open_watch():
    q = lambda o, pc, v: {"open": o, "prev_close": pc, "value": v}
    assert perf.mkt_open_gap({"quotes": {"1": q(99, 100, 300), "2": q(102, 100, 100), "3": q(None, 100, 999)}}) == -0.25
    assert perf.mkt_open_gap({"quotes": {"1": q(50, 100, 1)}}) == -10.0      # 除權息等極端值封頂
    assert perf.mkt_open_gap(None) is None
    g = lambda d, m, n: {"date": d, "mktOpen": m, "netPct": n, "net": n * 1000}
    w = perf.gap_mkt_watch([g("2026-12-24", -1, 9), g("2026-12-28", -0.3, 2), g("2026-12-28", -0.3, 4),
                            g("2026-12-29", 0, -1), g("2026-12-30", None, 5)])
    a, b = w["groups"]
    assert w["n"] == 3 and (a["trades"], a["days"], a["avg"]) == (2, 1, 3) and (b["trades"], b["avg"]) == (1, -1)


def test_short_max_picks_is_two():
    from dt import screen
    cfg = json.load(open(os.path.join(os.path.dirname(__file__), "..", "config.json"), encoding="utf-8"))
    assert cfg["short"]["max_picks"] == 2 and screen.SHORT_DEFAULT["max_picks"] == 2   # 2026-12-25 使用者拍板
