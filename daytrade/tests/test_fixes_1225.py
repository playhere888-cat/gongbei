"""2026-12-25 抓錯回歸測試：每一條都是當時真的發生過的問題。"""
import json
import os
from datetime import datetime, timedelta

import pytest

from dt import disposal, live, overview, paper, perf, review
from dt.debug import TZ, Run


class Clock:
    def __init__(self, t): self.t = t
    def now(self): return self.t
    def sleep(self, s): self.t += timedelta(seconds=s)


def msg(code, z, v, **kw):
    return {"c": code, "n": code, "z": str(z), "v": str(v), "y": "100", "o": "100", "h": str(z), "l": "100", "b": "", "a": "", **kw}


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    os.makedirs("docs/data")
    monkeypatch.setattr(live, "EVENTS_PATH", str(tmp_path / "docs/data/live_events.json"))
    monkeypatch.setattr(live, "SENT_PATH", str(tmp_path / "sent.json"))
    sent = []
    monkeypatch.setattr(live, "dc_send", lambda text, stats, **kw: sent.append(text))
    return sent


# ---------- 全市場掃描 ----------
def test_scan_by_elapsed_time_when_mis_is_slow(site):
    # 每次抓取要 25 秒：以前數輪詢次數，要 3～4 分鐘才掃一次，超過 150 秒的樣本全部作廢
    json.dump({"stocks": [{"code": f"U{i}", "mkt": "TWSE", "t": [100] * 5} for i in range(3)]}, open("docs/data/stocks.json", "w"))
    clock, scans = Clock(datetime(2026, 12, 9, 9, 0, tzinfo=TZ)), []

    class Slow:
        def fetch(self, exch):
            clock.sleep(25)
            if any("U0" in e for e in exch):
                scans.append(clock.now())
            return b"{}", [msg("AAA", 101, 10 + len(scans))]
    live.run_live({"live": {"watch": ["AAA"], "end": "09:20"}}, None, sleep=clock.sleep, now_fn=clock.now, mis=Slow())
    gaps = [(b - a).total_seconds() for a, b in zip(scans, scans[1:])]
    assert len(gaps) > 5 and max(gaps) <= 110
    summary = [s for s in json.load(open("docs/debug-live.json"))["steps"] if s["name"] == "summary"][0]
    assert "間隔中位數秒" in json.dumps(summary, ensure_ascii=False)


def test_scan_survives_bad_chunk_and_bad_row():
    mon = live.Monitor({}, live.live_cfg({}))
    clock = Clock(datetime(2026, 12, 9, 10, 0, tzinfo=TZ))

    class M:
        def fetch(self, chunk):
            if chunk == ["bad"]:
                raise TimeoutError
            return b"", [None, msg(chunk[0], 101, 5)]     # None：格式壞掉的一筆
    scan = {"rounds": 0, "failed_chunks": 0, "bad_rows": 0, "gaps": []}
    live.scan_universe(mon, M(), [["A"], ["bad"], ["B"], ["bad"], ["C"]], clock.now, scan)
    assert set(mon.quotes) == {"A", "B", "C"}
    assert scan["failed_chunks"] == 2 and scan["bad_rows"] == 3
    live.scan_universe(mon, M(), [["bad"]] * 10, clock.now, scan)
    assert scan["failed_chunks"] == 5                      # 連續失敗 3 批就先放棄這一輪


def test_mis_timeout_is_short():
    seen = []

    class Op:
        def open(self, req, timeout=None):
            seen.append(timeout)
            raise TimeoutError
    m = live.Mis(sleep=lambda s: None)
    m.ready, m.op = True, Op()
    with pytest.raises(TimeoutError):
        m.fetch(["tse_t00.tw"])
    assert max(seen) <= 6


def test_live_cfg_does_not_share_default_lists():
    live.live_cfg({})["price_alerts"].append({"id": "x"})
    assert live.live_cfg({})["price_alerts"] == []


# ---------- 重啟 ----------
def test_restart_keeps_day_records(site):
    a = live.Monitor({}, live.live_cfg({}))
    ts = datetime(2026, 12, 9, 10, 0, tzinfo=TZ).timestamp()
    a._event(ts, type="pick", code="1111", side="long", z=10)
    a.seal["2222"] = {"sealTime": "09:30", "openCnt": 1, "sealed": True}
    a.preopen = {"text": "開盤前"}
    a.sent.add(("tgt", "3333"))
    live.write_events(a, "2026-12-09", ts)
    b = live.Monitor({}, live.live_cfg({}))
    live.load_day(b, "2026-12-09")
    assert b.events == a.events and b.preopen == a.preopen and b.seal["2222"]["openCnt"] == 1
    assert ("tgt", "3333") in b.sent and b.ustate["1111"]["picked"]
    c = live.Monitor({}, live.live_cfg({}))
    live.load_day(c, "2026-12-10")                          # 隔天不接
    assert not c.events and not c.seal and not c.sent


@pytest.mark.parametrize("side,z,line", [("long", 104.2, 104.0), ("short", 95.8, 96.0)])
def test_trailing_stop_after_restart(side, z, line):
    # 重啟後只記得「到過目標」：以前 KeyError，移動停利通知從此不發
    t = {"name": "A", "side": side, "entry": 102.0 if side == "long" else 98.0, "stop": 100.0 if side == "long" else 100.0,
         "target": 106.0 if side == "long" else 94.0, "ex": "tse"}
    mon = live.Monitor({"AAA": t}, live.live_cfg({}))
    mon.sent.add(("tgt", "AAA"))
    lo = side == "long"
    st = {}
    assert mon._manage(t, st, "AAA", lo, z, False, "AAA") == [] and st["trail"] == line
    assert "移動停利" in mon._manage(t, st, "AAA", lo, line, False, "AAA")[0]


def test_gapwatch_restore():
    gap = {"universe": [{"symbol": "1234", "name": "甲", "market": "TWSE", "prevClose": 50.0}], "rules": {"short_mode": "exhaust", "max_per_side": 3}}
    gw, T = live.GapWatch(gap, None), {}
    gw.restore([{"type": "gap", "code": "1234", "name": "甲", "side": "short", "z": 50.0, "pct": 6.0}, {"type": "pick", "code": "9"}], T)
    assert [p["symbol"] for p in gw.picked] == ["1234"] and gw.picked[0]["entry"] == 50.0 and T["1234"]["side"] == "gap"


# ---------- 夜盤、休市 ----------
def test_night_keeps_seal_preopen_rebound(site):
    json.dump({"date": "2026-12-09", "events": [{"type": "pick"}], "quotes": {}, "seal": {"1": {"sealTime": "09:10", "openCnt": 2}},
               "preopen": {"text": "x"}, "index": {"rebound": {"level": 1}}}, open(live.EVENTS_PATH, "w"))
    mon = live.Monitor({}, live.live_cfg({}))
    assert live._keep_day_session(mon, datetime(2026, 12, 9, 21, 0, tzinfo=TZ)) == "2026-12-09"
    live.write_events(mon, "2026-12-09")
    d = json.load(open(live.EVENTS_PATH))
    assert d["seal"]["1"]["openCnt"] == 2 and d["preopen"]["text"] == "x" and d["index"]["rebound"]["level"] == 1


@pytest.mark.parametrize("now,runs", [((2026, 12, 25, 14, 55), False), ((2026, 12, 26, 2, 55), False),
                                      ((2026, 12, 24, 20, 55), True), ((2026, 12, 25, 2, 55), True)])
def test_no_night_session_on_holiday(site, monkeypatch, now, runs):
    calls = []
    monkeypatch.setattr(live, "seed_fut_ticks", lambda *a: calls.append(1) or ([], 0))
    monkeypatch.setattr(live, "refresh_close_index", lambda *a: None)
    clock = Clock(datetime(*now, tzinfo=TZ))
    live.run_futnight({"skip_dates": ["2026-12-25"], "overnight": {"hedge": False}, "live": {"night_max_min": 1}}, None,
                      sleep=clock.sleep, now_fn=clock.now)
    assert bool(calls) is runs


def test_trading_day_from():
    skip = ["2026-12-25"]
    assert disposal.trading_day_from("2026-12-24", skip) == "2026-12-24"
    assert disposal.trading_day_from("2026-12-25", skip) == "2026-12-28"
    assert disposal.trading_day_from("2026-12-26", skip) == "2026-12-28"


def test_night_rate_only_latest_session():
    ov = {"fut": {"night": {"date": "20261223", "rate": 2.14}}}
    assert overview.night_rate(ov, "2026-12-23") == 2.14
    assert overview.night_rate(ov, "2026-12-24") is None     # 前一晚的舊資料
    assert overview.night_rate({}, "2026-12-24") is None


def test_taifex_403_not_retried(monkeypatch):
    import urllib.error
    n = []

    def boom(req, timeout=0):
        n.append(1)
        raise urllib.error.HTTPError("u", 403, "Forbidden", {}, None)
    monkeypatch.setattr(overview.urllib.request, "urlopen", boom)
    with Run("t").step("x") as st:
        with pytest.raises(ValueError):
            overview._taifex(st, "getQuoteList", {}, {})
    assert len(n) == 1


# ---------- 模擬帳戶、績效 ----------
def test_long_flow_signal_fits_bucket(tmp_path, monkeypatch):
    # 盤中訊號額度降到 5% 後，做多每筆仍是 10 萬，一筆都進不來
    monkeypatch.chdir(tmp_path)
    for d in ("reviews", "flow", "overnight"):
        os.makedirs(f"data/{d}")
    json.dump({"events": [{"type": "flow", "side": "long", "t": "09:30:00", "ret": 1.0, "code": "1", "z": 10.0}]}, open("data/flow/2026-12-22.json", "w"))
    out = paper.build()
    assert out["trades"] == 1 and out["skippedTrades"] == 0
    assert out["curve"][0]["exposure"] <= paper.CAPITAL * paper.BUCKETS["flow"][1] / 100


def B(t, p):
    return [t, p, p, p, p, 0]


FILL = [B(f"10{m:02d}", 126.0) for m in range(10)]


def test_minute_settle_stop_before_target():
    # 12/24 關貿做空：先彈到停損 130 才殺低。日 K 推估記成 +6.2%，1 分 K 是停損
    r = {"entry": 127.0, "stop": 130.0, "target": 121.0, "high": 133.5, "low": 115.5, "close": 119.0}
    bars = [B("0958", 127)] + FILL + [B("1034", 130), B("1054", 131.5), B("1216", 120.5), B("1258", 115.5)]
    rc = review.review_cfg({})
    m = perf.minute_settle(bars, r, rc, short=True)
    assert m["result"] == "stop" and m["exit"] == 130.0 and m["netPct"] < -2.5
    # 停損沒先碰到：到目標先出一半、另一半自低點 115.5 回彈 3 元（118.5）出
    ok = perf.minute_settle([B("0901", 131), B("0958", 127)] + FILL + [B("1216", 120.5), B("1258", 115.5), B("1320", 119)], r, rc, short=True)
    assert ok["result"] == "half" and ok["exit"] == round((121 + 118.5) / 2, 2)


def test_minute_settle_refuses_when_sampling_missed_it():
    rc = review.review_cfg({})
    r = {"entry": 100.0, "stop": 97.0, "target": 104.0, "high": 104.5, "low": 99.0, "close": 100.0}
    assert perf.minute_settle([B("0905", 100)] + [B(f"10{m:02d}", 101) for m in range(12)], r, rc) is None   # 官方到過目標、取樣沒看到
    assert perf.minute_settle([B("0905", 100), B("0906", 104.5)], r, rc) is None                               # 樣本太少


def test_clean_bars_drops_auction_and_out_of_range():
    bars = [B("0859", 100), B("0901", 100), B("0905", 120), ["0906", 101, 5], B("1324", 99), B("1326", 100)]
    assert [b[0] for b in perf.clean_bars(bars, 98, 110)] == ["0901", "0906", "1324"]


def test_perf_includes_shorts(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for d in ("picks", "reviews"):
        os.makedirs(f"data/{d}")
    p = {"symbol": "1", "name": "甲", "rank": 1, "entryPrice": 99.0, "stopPrice": 101.0, "targetPrice": 95.0}
    doc = {"tradeDate": "2026-12-21", "picks": [], "shorts": [p]}
    json.dump(doc, open("data/picks/2026-12-21.json", "w"))
    rv = review.review_day(doc, {"quotes": {"1": {"open": 100, "high": 100.5, "low": 97, "close": 97.5}}}, review.review_cfg({}))
    json.dump(rv, open("data/reviews/2026-12-21.json", "w"))
    out = perf.build({}, "docs")
    assert out["short"]["all"]["trades"] == 1 and out["short"]["all"]["win"] == 1
    assert out["summary"]["all"]["trades"] == 0            # 做多統計不受影響
    assert out["shortPicks"][0]["code"] == "1"


# ---------- 網頁只有 docs/ 一份 ----------
def test_publish_site_only_refreshes_version(tmp_path, monkeypatch):
    from dt import web
    web.publish_site(str(tmp_path))
    for n in web.SITE_FILES:
        assert (tmp_path / n).stat().st_size > 0
    monkeypatch.setattr(web, "SITE_DIR", os.path.realpath(tmp_path))
    before = (tmp_path / "index.html").read_text(encoding="utf-8")
    (tmp_path / "app.js").write_text("// 直接改的內容", encoding="utf-8")
    web.publish_site(str(tmp_path))
    after = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert (tmp_path / "app.js").read_text(encoding="utf-8") == "// 直接改的內容"      # 不會被蓋回舊版
    strip = lambda s: __import__("re").sub(r"app\.js\?v=\w+", "", s)
    assert before != after and strip(before) == strip(after)
