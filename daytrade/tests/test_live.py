import json, os, sys, tempfile, unittest
from datetime import datetime, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from unittest import mock

from dt import live
from dt.debug import TZ

LC = live.live_cfg({})


def msg(code, z, v, y=100.0, b="99.5_", a="100.5_"):
    return {"c": code, "n": code, "z": z, "v": str(v), "y": str(y), "b": b, "a": a}


class FakeClock:
    def __init__(self, t): self.t = t
    def now(self): return self.t
    def sleep(self, s): self.t += timedelta(seconds=s)


class FakeMis:
    def __init__(self, clock, script): self.clock, self.script, self.calls, self.ready = clock, script, [], True
    def fetch(self, exch):
        self.calls.append(self.clock.now())
        return b"{}", self.script(self.clock.now())


class TLive(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.cwd = os.getcwd(); os.chdir(self.d)
        os.environ.pop("DISCORD_WEBHOOK_URL", None)

    def tearDown(self):
        os.chdir(self.cwd)

    def T(self):
        return {"AAA": {"name": "A", "side": "long", "entry": 102.0, "stop": 100.0, "target": 105.0, "ex": "tse"}}

    def test_parse_msg_bad_volume_and_mid(self):
        q = live.parse_msg(msg("AAA", "-", "-"))
        self.assertEqual(q["v"], 0); self.assertTrue(q["est"]); self.assertEqual(q["z"], 100.0)
        self.assertFalse(live.parse_msg(msg("AAA", "101", 5))["est"])

    def test_estimated_price_does_not_trigger(self):
        mon = live.Monitor(self.T(), LC)
        q = live.parse_msg(msg("AAA", "-", 0, b="110_", a="111_"))  # 中間價 110.5 > 進場、> +9%
        self.assertEqual(mon.feed(q, 0), [])
        out = mon.feed(live.parse_msg(msg("AAA", "102", 10)), 15)
        self.assertTrue(any("進場價到了" in t for t in out)); self.assertTrue(any("跳空" in t for t in out))

    def test_entry_stop_target_sequence(self):
        mon = live.Monitor(self.T(), LC)
        self.assertEqual(mon.feed(live.parse_msg(msg("AAA", "101", 10)), 0), [])
        self.assertTrue(any("接近" in t for t in mon.feed(live.parse_msg(msg("AAA", "101.6", 11)), 15)))
        out = mon.feed(live.parse_msg(msg("AAA", "102", 12)), 30)
        self.assertTrue(any("進場確認" in t for t in out))
        self.assertTrue(any("到達目標" in t for t in mon.feed(live.parse_msg(msg("AAA", "105", 13)), 45)))
        self.assertEqual(mon.feed(live.parse_msg(msg("AAA", "105", 13)), 60), [])

    def test_big_trade_ignores_gap(self):
        mon = live.Monitor(self.T(), LC)
        mon.feed(live.parse_msg(msg("AAA", "101", 10)), 0)
        # 10 分鐘沒資料（連線失敗）後累積量大增：不能當成大單
        out = mon.feed(live.parse_msg(msg("AAA", "101", 10 + 1000)), 600)
        self.assertFalse(any("💰" in t for t in out))
        out = mon.feed(live.parse_msg(msg("AAA", "101.5", 10 + 1000 + 600)), 615)  # 15 秒 600 張×101.5 ≈ 6 千萬
        self.assertFalse(any("💰" in t for t in out))  # 2026-12-23 降噪：big 不推 DC
        self.assertTrue(any(e["type"] == "big" for e in mon.events))  # 事件檔保留供網站顯示

    def test_threshold_scales_with_average_value(self):
        T = {"AAA": {"name": "A", "side": None, "ex": "tse", "avgVal": 2e8},      # 均量 2 億 → 下限 3000 萬
             "BBB": {"name": "B", "side": None, "ex": "tse", "avgVal": 1e11},     # 均量 1000 億 → 上限 5 億
             "CCC": {"name": "C", "side": None, "ex": "tse"}}                     # 沒均量 → 固定 5000 萬
        mon = live.Monitor(T, LC)
        self.assertEqual(mon.thr("AAA", "big"), 3e7)
        self.assertEqual(mon.thr("BBB", "big"), 5e8)
        self.assertEqual(mon.thr("CCC", "big"), 5e7)

    def test_bid_wall_alert_once(self):
        T = {"AAA": {"name": "A", "side": "long", "entry": 200, "stop": 190, "target": 210, "ex": "tse", "avgVal": 2e8}}
        mon = live.Monitor(T, LC)
        m = dict(msg("AAA", "100", 10), b="99.5_99_", g="300_5_", a="100.5_", f="3_")   # 300 張 × 99.5 ≈ 2985 萬 ≥ 2000 萬
        out = mon.feed(live.parse_msg(m), 1000)
        self.assertFalse(any("委買大單" in x for x in out))  # 2026-12-23 降噪：wall 不推 DC
        self.assertTrue(any(e["type"] == "wall" for e in mon.events))
        n = len([e for e in mon.events if e["type"] == "wall"])
        mon.feed(live.parse_msg(m), 1015)
        self.assertEqual(len([e for e in mon.events if e["type"] == "wall"]), n)  # 同價位 10 分鐘內不重複記錄
        self.assertEqual(mon.events[-1]["type"], "wall")

    # ---- 盤中策略 ----
    def _q(self, z, v, h, l, o=100.0, y=100.0):
        return live.parse_msg({"c": "AAA", "n": "A", "z": str(z), "v": str(v), "y": str(y), "o": str(o), "h": str(h), "l": str(l),
                               "b": "", "a": ""})

    def _ts(self, hh, mm):
        return datetime(2026, 12, 10, hh, mm, tzinfo=TZ).timestamp()

    def _mon(self):
        return live.Monitor({"AAA": {"name": "A", "side": "long", "entry": 200.0, "stop": 190.0, "target": 210.0, "ex": "tse", "avgVal": 2e8}}, LC)

    def test_orb_range_recorded_without_trade_price(self):
        # 開盤前幾分鐘 MIS 常回 z="-"（只有中間價）：區間仍要用當日高低記錄
        mon = self._mon()
        mon.feed(self._q(100, 100, 100, 100), self._ts(9, 0))
        est = live.parse_msg({"c": "AAA", "n": "A", "z": "-", "v": "300", "y": "100", "o": "100", "h": "102", "l": "99",
                              "b": "101_", "a": "101.5_"})
        mon.feed(est, self._ts(9, 3))
        st = mon.state["AAA"]
        self.assertEqual((st["orH"], st["orL"]), (102.0, 99.0))
        mon.feed(self._q(101.8, 310, 102, 99), self._ts(9, 5))
        out = mon.feed(self._q(102.5, 900, 102.5, 99), self._ts(9, 6))
        self.assertTrue(any("ORB" in x and "99～102" in x for x in out), out)

    def test_orb_late_breakout_marked(self):
        mon = self._mon()
        mon.feed(self._q(100, 100, 101, 99), self._ts(9, 1))
        mon.feed(self._q(100.5, 200, 101, 99), self._ts(9, 3))
        mon.feed(self._q(100.8, 210, 101, 99), self._ts(9, 6))
        out = mon.feed(self._q(104, 900, 104, 99), self._ts(9, 7))
        self.assertTrue(any("ORB" in x and "不追" in x for x in out), out)

    def test_orb_breakout_with_volume(self):
        mon = self._mon()
        self.assertEqual(mon.feed(self._q(100, 100, 101, 99), self._ts(9, 1)), [])
        mon.feed(self._q(100.5, 200, 101, 99), self._ts(9, 3))
        self.assertFalse(any("ORB" in x for x in mon.feed(self._q(100.8, 210, 101, 99), self._ts(9, 6))))   # 沒突破
        out = mon.feed(self._q(101.5, 600, 101.5, 99), self._ts(9, 7))
        self.assertTrue(any("ORB" in x and "101" in x for x in out), out)
        self.assertFalse(any("ORB" in x for x in mon.feed(self._q(102, 900, 102, 99), self._ts(9, 8))))       # 只通知一次
        self.assertEqual([e["sig"] for e in mon.events if e["type"] == "sig"], ["ORB"])

    def test_orb_after_open_filter_skip_marked(self):
        mon = live.Monitor({"AAA": {"name": "A", "side": "long", "entry": 200.0, "stop": 190.0, "target": 210.0, "ex": "tse",
                                    "avgVal": 2e8, "openMin": 100.0, "openMax": 103.0}}, LC)
        out = mon.feed(self._q(97, 100, 98, 96, o=97), self._ts(9, 1))      # 開低 −3%：今天不做
        self.assertTrue(any("今天不做" in x for x in out), out)
        mon.feed(self._q(97.5, 200, 98, 96, o=97), self._ts(9, 3))
        mon.feed(self._q(97.8, 210, 98, 96, o=97), self._ts(9, 6))
        out = mon.feed(self._q(98.5, 600, 98.5, 96, o=97), self._ts(9, 7))
        self.assertTrue(any("ORB" in x and "僅參考" in x for x in out), out)
        self.assertTrue(mon.events[-1].get("skip"))

    def test_n_pattern(self):
        mon = self._mon()
        mon.feed(self._q(102.5, 1000, 102.5, 99.5), self._ts(9, 11))
        mon.feed(self._q(101.2, 1100, 102.5, 99.5), self._ts(9, 12))    # 回檔 1.3%，守住均價線
        out = mon.feed(self._q(102.6, 1600, 102.6, 99.5), self._ts(9, 13))
        self.assertTrue(any("N字突破" in x for x in out), out)

    def test_n_pattern_fails_below_vwap(self):
        mon = self._mon()
        mon.feed(self._q(102.5, 1000, 102.5, 99.5, o=101), self._ts(9, 11))
        mon.feed(self._q(100.5, 1100, 102.5, 99.5, o=101), self._ts(9, 12))   # 跌破均價線（約 101）→ 不算回檔守住
        out = mon.feed(self._q(102.6, 1600, 102.6, 99.5, o=101), self._ts(9, 13))
        self.assertFalse(any("N字突破" in x for x in out), out)

    def test_vwap_pullback_hold(self):
        mon = self._mon()
        mon.feed(self._q(101, 1000, 101, 99.5), self._ts(9, 11))
        self.assertEqual([x for x in mon.feed(self._q(100.2, 1010, 101, 99.5), self._ts(9, 12)) if "均價線" in x], [])
        out = mon.feed(self._q(100.9, 1020, 101, 99.5), self._ts(9, 13))
        self.assertTrue(any("回測均價線" in x for x in out), out)

    def test_no_strategy_signal_before_0905(self):
        mon = self._mon()
        mon.feed(self._q(100, 100, 100, 99), self._ts(9, 1))
        out = mon.feed(self._q(103, 5000, 103, 99), self._ts(9, 2))
        self.assertFalse(any(k in x for x in out for k in ("ORB", "N字", "均價線")), out)

    def test_entry_near_limit_warns(self):
        mon = live.Monitor({"AAA": {"name": "A", "side": "long", "entry": 108.0, "stop": 105.0, "target": 109.5, "ex": "tse"}}, LC)
        mon.feed(self._q(107, 10, 107, 100), 0)
        out = mon.feed(self._q(108, 20, 108, 100), 15)
        self.assertTrue(any("進場價到了" in x and "接近漲停" in x for x in out), out)

    # ---- 做空訊號 ----
    def _sq(self, z, v, h=None, l=None, o=100.0, y=100.0, b="", g="", a="", f=""):
        return live.parse_msg({"c": "AAA", "n": "A", "z": str(z), "v": str(v), "y": str(y), "o": str(o), "h": str(h or max(z, o)),
                               "l": str(l or min(z, o)), "b": b, "g": g, "a": a, "f": f})

    def _smon(self):
        return live.Monitor({"AAA": {"name": "A", "side": "short", "entry": 95.0, "stop": 99.0, "target": 92.0, "ex": "tse", "avgVal": 2e8}}, LC)

    def test_short_no_signal_before_0915(self):
        mon = self._smon()
        out = mon.feed(self._sq(99, 1000, b="98.9_98.8_98.7_", g="5_5_5_", a="99_99.1_99.2_", f="500_500_500_"), self._ts(9, 5))
        self.assertEqual([x for x in out if "賣壓" in x], [])

    def test_short_ask_pressure(self):
        mon = self._smon()
        out = mon.feed(self._sq(99, 1000, b="98.9_98.8_98.7_", g="50_40_30_", a="99_99.1_99.2_", f="500_400_300_"), self._ts(9, 20))
        self.assertTrue(any("五檔賣壓" in x for x in out), out)

    def test_short_vwap_reject(self):
        mon = self._smon()
        mon.feed(self._sq(99, 1000), self._ts(9, 20))
        mon.feed(self._sq(99.9, 1010), self._ts(9, 21))
        out = mon.feed(self._sq(99.1, 1020), self._ts(9, 22))
        self.assertTrue(any("過不去" in x for x in out), out)

    def test_short_exhaustion(self):
        mon = self._smon()
        mon.feed(self._sq(103, 1000, h=104), self._ts(9, 20))
        mon.feed(self._sq(103.5, 1100, h=104), self._ts(9, 21))
        out = mon.feed(self._sq(103.2, 3000, h=104), self._ts(9, 22))
        self.assertTrue(any("爆量漲不動" in x for x in out), out)

    def test_short_entry_market_open_low_and_crash(self):
        mon = self._smon()
        mon.index = {"z": 99.0, "y": 100.0, "o": 99.2}          # 大盤開低 0.8%
        mon.feed(self._sq(96, 1000, o=96), self._ts(9, 20))
        out = mon.feed(self._sq(95, 1100, o=96), self._ts(9, 21))
        self.assertTrue(any("進場確認" in x and "大盤開低" in x for x in out), out)
        mon.feed(self._sq(96, 1200, o=96), self._ts(9, 22))
        out = mon.feed(self._sq(94.4, 1300, o=96), self._ts(9, 23))
        self.assertTrue(any("急殺" in x and "不追空" not in x for x in out), out)

    def test_short_pm_fade_bounce(self):
        mon = self._smon()
        mon.index = {"z": 100.5, "y": 100.0, "o": 101.0}        # 大盤開高走低
        mon.feed(self._sq(97, 1000, o=99), self._ts(12, 1))
        mon.feed(self._sq(97.9, 1010, o=99), self._ts(12, 2))
        out = mon.feed(self._sq(97.4, 1020, o=99), self._ts(12, 3))
        self.assertTrue(any("午盤" in x for x in out), out)
        self.assertFalse(any("午盤" in x for x in mon.feed(self._sq(97.0, 1030, o=99), self._ts(12, 4))))

    def test_index_message_sets_market(self):
        self.assertIn("tse_t00.tw", live.resolve_ex({"AAA": {"ex": "tse"}}))

    def test_run_live_after_close_exits_quietly(self):
        clock = FakeClock(datetime(2026, 12, 9, 14, 21, tzinfo=TZ))
        stats_mis = FakeMis(clock, lambda t: [])
        code = live.run_live({"live": {"watch": ["AAA"]}}, None, sleep=clock.sleep, now_fn=clock.now, mis=stats_mis)
        self.assertEqual(code, 0); self.assertEqual(stats_mis.calls, [])

    def test_run_live_skips_preopen_and_runs(self):
        os.makedirs("docs")
        clock = FakeClock(datetime(2026, 12, 9, 8, 50, tzinfo=TZ))
        state = {"v": 0}
        def script(t):
            state["v"] += 10
            return [msg("AAA", "101", state["v"])]
        mis = FakeMis(clock, script)
        cfg = {"live": {"watch": ["AAA"], "end": "09:05"}}
        code = live.run_live(cfg, None, sleep=clock.sleep, now_fn=clock.now, mis=mis)
        self.assertEqual(code, 0)
        opening = datetime(2026, 12, 9, 9, 0, tzinfo=TZ)
        polls = [t for t in mis.calls[1:]]  # 第一次是 mis_probe
        self.assertTrue(polls and all(t >= opening for t in polls))
        rep = json.load(open("docs/debug-live.json", encoding="utf-8"))
        self.assertEqual(sum(1 for s in rep["steps"] if s["name"] == "heartbeat"), 0)

    def test_run_live_gives_up_when_never_succeeds(self):
        os.makedirs("docs")
        clock = FakeClock(datetime(2026, 12, 9, 9, 0, tzinfo=TZ))
        n = {"i": 0}
        def script(t):
            n["i"] += 1
            if n["i"] == 1:
                return [msg("AAA", "101", 1)]
            raise RuntimeError("HTTP 403")
        mis = FakeMis(clock, script)
        live.run_live({"live": {"watch": ["AAA"], "max_failures": 3}}, None, sleep=clock.sleep, now_fn=clock.now, mis=mis)
        self.assertLess(clock.now(), datetime(2026, 12, 9, 9, 10, tzinfo=TZ))


if __name__ == "__main__":
    unittest.main()


class OpenFilter(unittest.TestCase):
    def test_open_outside_range_skips_entry(self):
        T = {"AAA": {"name": "A", "side": "long", "entry": 106.5, "stop": 103.5, "target": 109.0, "ex": "tse",
                     "openMin": 105.0, "openMax": 108.0}}
        m = live.Monitor(T, LC)
        out = m.feed({"code": "AAA", "name": "A", "z": 104.0, "y": 105.0, "o": 104.0, "v": 10, "est": False}, 1000)
        self.assertTrue(any("今天不做" in x for x in out))
        out = m.feed({"code": "AAA", "name": "A", "z": 107.0, "y": 105.0, "o": 104.0, "v": 20, "est": False}, 1100)
        self.assertFalse(any("進場價到了" in x for x in out))

    def test_open_inside_range_allows_entry(self):
        T = {"AAA": {"name": "A", "side": "long", "entry": 106.5, "stop": 103.5, "target": 109.0, "ex": "tse",
                     "openMin": 105.0, "openMax": 108.0}}
        m = live.Monitor(T, LC)
        out = m.feed({"code": "AAA", "name": "A", "z": 105.5, "y": 105.0, "o": 105.5, "v": 10, "est": False}, 1000)
        self.assertFalse(any("今天不做" in x for x in out))
        out = m.feed({"code": "AAA", "name": "A", "z": 106.5, "y": 105.0, "o": 105.5, "v": 20, "est": False}, 1100)
        self.assertTrue(any("進場確認" in x for x in out))


class OpenAuctionAndGap(unittest.TestCase):
    def _q(self, z, v, o=None, y=100.0):
        d = {"c": "AAA", "n": "A", "z": str(z), "v": str(v), "y": str(y), "h": str(z), "l": str(z), "b": "", "a": ""}
        if o is not None:
            d["o"] = str(o)
        return live.parse_msg(d)

    def test_opening_auction_not_big_trade(self):
        m = live.Monitor({"AAA": {"name": "A", "side": "long", "entry": 200, "stop": 190, "target": 210, "ex": "tse"}}, LC)
        m.feed(self._q(100, 0), 1000)                 # 試撮：還沒有成交量
        out = m.feed(self._q(100, 50000, o=100), 1015)  # 09:00 集合競價 5 萬張
        self.assertFalse(any("近60秒成交" in x for x in out), out)
        out = m.feed(self._q(100.5, 80000, o=100), 1030)  # 開盤後真的大量成交
        self.assertFalse(any("近60秒成交" in x for x in out), out)  # 降噪不推 DC
        self.assertTrue(any(e["type"] == "big" for e in m.events), m.events)

    def test_gap_open_marks_reference_only(self):
        T = {"AAA": {"name": "A", "side": "long", "entry": 101.0, "stop": 98.0, "target": 104.0, "ex": "tse"}}
        m = live.Monitor(T, LC)
        out = m.feed(self._q(101.5, 10, o=101.5), 1000)
        self.assertTrue(any("依規則不追" in x and "+1.5%" in x for x in out), out)
        out = m.feed(self._q(104.5, 20, o=101.5), 1100)
        self.assertTrue(any("到達目標" in x and "僅參考" in x for x in out), out)


class InnerOuter(unittest.TestCase):
    def test_quote_rule(self):
        mk = lambda z, v, b, a: live.parse_msg({"c": "AAA", "n": "A", "z": str(z), "v": str(v), "y": "100", "o": "100", "h": "101", "l": "99",
                                                 "b": f"{b}_", "a": f"{a}_", "g": "10_", "f": "10_"})
        m = live.Monitor({"AAA": {"name": "A", "side": None, "ex": "tse"}}, LC)
        m.feed(mk(100, 100, 99.9, 100), 1000)
        m.feed(mk(100, 200, 99.9, 100), 1015)       # 成交在委賣價 → 外盤
        m.feed(mk(99.9, 300, 99.8, 100), 1030)      # 成交在上一刻委買價 → 內盤
        m.feed(mk(99.9, 400, 99.8, 100), 1045)      # 價不變、在委買委賣之間 → 不明
        self.assertEqual([x[2] for x in m.state["AAA"]["win"]], [1, -1, 0])



class WallMerge(unittest.TestCase):
    def test_walls_merged_and_escalate(self):
        T = {"AAA": {"name": "A", "side": "long", "entry": 200, "stop": 190, "target": 210, "ex": "tse", "avgVal": 2e8}}
        mon = live.Monitor(T, LC)
        m = dict(msg("AAA", "100", 10), b="99.5_", g="5_", a="100.5_101_101.5_", f="300_250_5_")
        out = mon.feed(live.parse_msg(m), 1000)
        self.assertFalse(any("委賣大單" in x for x in out))  # 2026-12-23 降噪：wall 不推 DC
        walls = [e for e in mon.events if e["type"] == "wall"]
        self.assertEqual({e["price"] for e in walls}, {100.5, 101})  # 事件檔逐價位保留
        m2 = dict(m, a="101_101.5_", f="320_5_")          # 冷卻中、沒有明顯更大 → 不再記錄
        mon.feed(live.parse_msg(m2), 1100)
        self.assertEqual(len([e for e in mon.events if e["type"] == "wall"]), len(walls))
        m3 = dict(m, a="102_", f="900_")                  # 比上次最大大一倍以上 → 再記錄
        mon.feed(live.parse_msg(m3), 1200)
        self.assertGreater(len([e for e in mon.events if e["type"] == "wall"]), len(walls))


class LastTradePrice(unittest.TestCase):
    def test_pz_used_when_z_missing(self):
        q = live.parse_msg({"c": "AAA", "n": "A", "z": "-", "pz": "120.5", "v": "100", "y": "117", "b": "120_", "a": "121_"})
        self.assertEqual((q["z"], q["est"]), (120.5, False))
        q = live.parse_msg({"c": "AAA", "n": "A", "z": "-", "pz": "-", "v": "100", "y": "117", "b": "120_", "a": "121_"})
        self.assertEqual((q["z"], q["est"]), (120.5, True))


class LiveIndex(unittest.TestCase):
    def test_fut_ticks_and_index_block(self):
        m = live.Monitor({}, LC)
        ts = datetime(2026, 12, 11, 9, 30, 10, tzinfo=TZ).timestamp()
        q = {"name": "台指期", "last": 37000, "ref": 38880, "diff": -1880, "rate": -4.83, "time": "093010", "vol": 1000}
        m.feed_fut(q, ts)
        m.feed_fut(dict(q, last=37100, vol=1500), ts + 30)          # 同分鐘：覆蓋價、量累加
        m.feed_fut(dict(q, last=37200, vol=2000), ts + 70)          # 下一分鐘
        self.assertEqual(m.fut_ticks, [["0930", 37100, 500], ["0931", 37200, 500]])
        m.index = live.parse_msg({"c": "t00", "z": "37262.15", "y": "38880.12", "o": "37000", "h": "37300", "l": "36900", "t": "09:31:00"})
        m.otc = live.parse_msg({"c": "o00", "z": "293.04", "y": "310.26", "o": "295", "h": "296", "l": "290", "t": "09:31:00"})
        blk = m.index_block(ts + 70)
        self.assertEqual(blk["ts"], "09:31:20")
        self.assertEqual(blk["twse"]["z"], 37262.15)
        self.assertEqual(blk["tpex"]["z"], 293.04)
        self.assertEqual(blk["fut"]["last"], 37200)
        self.assertEqual(len(blk["fut"]["ticks"]), 2)
        m.feed_fut(None, ts)                                        # 抓不到不壞
        self.assertEqual(m.fut["last"], 37200)


class FutNight(unittest.TestCase):
    def test_night_end(self):
        f = lambda h, m=0: datetime(2026, 12, 11, h, m, tzinfo=TZ)
        self.assertEqual(live.night_end(f(15, 0)).strftime("%d %H:%M"), "12 05:05")
        self.assertEqual(live.night_end(f(23, 30)).strftime("%d %H:%M"), "12 05:05")
        self.assertEqual(live.night_end(f(2, 0)).strftime("%d %H:%M"), "11 05:05")
        self.assertIsNone(live.night_end(f(11, 0)))
        self.assertIsNone(live.night_end(f(5, 30)))

    def test_futnight_loop_writes_night_index(self):
        import os, tempfile
        clock = [datetime(2026, 12, 11, 15, 0, 0, tzinfo=TZ)]
        def now_fn(): return clock[0]
        def sleep(s): clock[0] += timedelta(seconds=1800)
        q = {"name": "臺指期127", "sym": "TXFA7-M", "sess": "night", "last": 37000, "ref": 37695,
             "diff": -695, "rate": -1.84, "time": "150000", "date": "20261214", "vol": 100}
        old_q, old_seed, old_path = live.fetch_fut_quote, live.seed_fut_ticks, live.EVENTS_PATH
        live.fetch_fut_quote = lambda cfg, sess="day": dict(q)
        live.seed_fut_ticks = lambda cfg, sess="night": ([["1500", 37000, 5]], 100)
        with tempfile.TemporaryDirectory() as td:
            live.EVENTS_PATH = os.path.join(td, "live_events.json")
            try:
                live.run_futnight({}, None, sleep=sleep, now_fn=now_fn)
                doc = json.load(open(live.EVENTS_PATH))
            finally:
                live.fetch_fut_quote, live.seed_fut_ticks, live.EVENTS_PATH = old_q, old_seed, old_path
        self.assertEqual(doc["date"], "2026-12-14")
        self.assertEqual(doc["index"]["fut"]["sess"], "night")
        self.assertEqual(doc["index"]["fut"]["last"], 37000)
        self.assertGreaterEqual(len(doc["index"]["fut"]["ticks"]), 2)
        self.assertLessEqual(clock[0], datetime(2026, 12, 11, 15, 0, tzinfo=TZ) + timedelta(minutes=345 + 30))   # 6 小時上限前收尾


class CloseTime(unittest.TestCase):
    def _ts(self, hh, mm):
        return datetime(2026, 12, 10, hh, mm, tzinfo=TZ).timestamp()

    def test_no_alerts_in_closing_auction_and_no_late_entry(self):
        T = {"AAA": {"name": "A", "side": "long", "entry": 101.0, "stop": 98.0, "target": 104.0, "ex": "tse"}}
        m = live.Monitor(T, LC)
        q = lambda z, v: live.parse_msg({"c": "AAA", "n": "A", "z": str(z), "v": str(v), "y": "100", "o": "100", "h": str(z), "l": "99", "b": "", "a": ""})
        m.feed(q(100, 100), self._ts(12, 59))
        self.assertFalse(any("進場價到了" in x for x in m.feed(q(101.5, 200), self._ts(13, 5))))
        self.assertEqual(m.feed(q(104.5, 99999), self._ts(13, 30)), [])


class FutNightKeepDay(unittest.TestCase):
    def test_keeps_day_events_and_quotes(self):
        import json, os, tempfile
        d = tempfile.mkdtemp()
        cwd = os.getcwd()
        os.chdir(d)
        try:
            os.makedirs(os.path.dirname(live.EVENTS_PATH), exist_ok=True)
            with open(live.EVENTS_PATH, "w", encoding="utf-8") as f:
                json.dump({"date": "2026-12-11", "events": [{"t": "09:10:00", "type": "big"}],
                           "quotes": {"2330": {"p": 2010}}, "index": {"twse": {"z": 36915, "y": 38880}}}, f)
            mon = live.Monitor({}, LC)
            self.assertEqual(live._keep_day_session(mon, datetime(2026, 12, 11, 15, 1, tzinfo=TZ)), "2026-12-11")
            self.assertEqual(len(mon.events), 1); self.assertEqual(mon.quotes["2330"]["p"], 2010)
            self.assertEqual(mon.index_block(0)["twse"]["z"], 36915)
            mon2 = live.Monitor({}, LC)     # 凌晨第三段也保留前一天日盤
            self.assertEqual(live._keep_day_session(mon2, datetime(2026, 12, 12, 3, 0, tzinfo=TZ)), "2026-12-11")
            mon3 = live.Monitor({}, LC)     # 太舊就不留
            self.assertIsNone(live._keep_day_session(mon3, datetime(2026, 12, 20, 15, 0, tzinfo=TZ)))
        finally:
            os.chdir(cwd)


class TMinutes(unittest.TestCase):
    def setUp(self):
        os.environ.pop("DISCORD_WEBHOOK_URL", None)

    def q(self, code, z, o):
        m = msg(code, z, 10); m.update({"o": str(o), "h": str(max(o, float(z))), "l": str(min(o, float(z)))})
        return live.parse_msg(m)

    def test_save_minutes(self):
        import gzip
        d = tempfile.mkdtemp(); cwd = os.getcwd(); os.chdir(d)
        try:
            T = {"FFF": {"name": "F", "side": None, "ex": "tse"}}
            mon = live.Monitor(T, LC)
            t0 = datetime(2026, 12, 11, 9, 0, 10, tzinfo=TZ).timestamp()
            for i, z in enumerate(["100", "101", "99"]):
                mon.feed(self.q("FFF", z, 100), t0 + i * 15)
            p = live.save_minutes(mon, "2026-12-11")
            with gzip.open(p, "rt") as f:
                bars = json.load(f)
            self.assertEqual(bars["FFF"][0][:5], ["0900", 100.0, 101.0, 99.0, 99.0])
            self.assertIsNone(live.save_minutes(live.Monitor({}, LC), "2026-12-12"))
        finally:
            os.chdir(cwd)



class TFlow(unittest.TestCase):
    def setUp(self):
        os.environ.pop("DISCORD_WEBHOOK_URL", None)

    def q(self, code, z, v, o=100.0, b="99.9_", a="100.1_"):
        m = msg(code, str(z), v, b=b, a=a); m.update({"o": str(o), "h": str(max(o, z)), "l": str(min(o, z))})
        return live.parse_msg(m)

    def test_flow_long_short_and_cooldown(self):
        mon = live.Monitor({}, LC)
        mon.uinfo = {"UP": {"avgVal": 2e9}, "DN": {"avgVal": 2e9}, "EX": {"avgVal": 2e9, "x": ["處置"]}, "NS": {"avgVal": 2e9, "dts": True}}
        t0 = datetime(2026, 12, 11, 9, 30, tzinfo=TZ).timestamp()
        for c in mon.uinfo:
            mon.flow(self.q(c, 102 if c != "DN" else 98, 1000, b="101.9_" if c != "DN" else "97.9_", a="102_" if c != "DN" else "98.1_"), t0)
        # 60 秒後：門檻＝2e9×5%＝1 億；UP 多 1500 張×102.5 ≈ 1.5 億 外盤
        r = mon.flow(self.q("UP", 102.5, 2500, b="102.4_", a="102.5_"), t0 + 60)
        self.assertEqual(r[0], "long")
        self.assertEqual(mon.flow(self.q("DN", 97.8, 2500, b="97.8_", a="97.9_"), t0 + 60)[0], "short")
        self.assertIsNone(mon.flow(self.q("EX", 102.5, 2500), t0 + 60))       # 排除股
        self.assertIsNone(mon.flow(self.q("NS", 99, 2500), t0 + 60))          # 漲幅不足／方向不符
        self.assertIsNone(mon.flow(self.q("UP", 103, 4000, b="102.9_", a="103_"), t0 + 120))   # 冷卻中
        self.assertIsNone(mon.flow(self.q("UP", 103, 4100), t0 + 60 * 10))   # 量不夠
        mon.feed_quote(self.q("UP", 104, 5000)); mon.feed_quote(self.q("DN", 97, 5000))
        ev = mon.flow_eval()
        self.assertEqual(ev["long"]["n"], 1); self.assertGreater(ev["long"]["avg"], 0)
        self.assertEqual(ev["short"]["n"], 1)
        self.assertTrue(all("ret" in e for e in mon.events if e["type"] == "flow"))

    def test_flow_skips_open_and_gaps(self):
        mon = live.Monitor({}, LC)
        mon.uinfo = {"UP": {"avgVal": 2e9}}
        t0 = datetime(2026, 12, 11, 9, 1, tzinfo=TZ).timestamp()
        mon.flow(self.q("UP", 102, 1000), t0)
        self.assertIsNone(mon.flow(self.q("UP", 102.5, 3000, b="102.4_", a="102.5_"), t0 + 60))   # 09:05 前
        t1 = datetime(2026, 12, 11, 10, 0, tzinfo=TZ).timestamp()
        self.assertIsNone(mon.flow(self.q("UP", 103, 9000, b="102.9_", a="103_"), t1))           # 距上輪太久：只當基準


class TFlowRun(unittest.TestCase):
    setUp, tearDown = TLive.setUp, TLive.tearDown

    def test_run_live_universe_flow_end_to_end(self):
        os.makedirs(os.path.join("docs", "data"))
        with open(os.path.join("docs", "data", "market.json"), "w") as f:
            json.dump({"stocks": [{"code": "UUU", "name": "U", "mkt": "TWSE", "x": [], "t": [1000] * 5, "e": {"dt": True}}]}, f)
        clock = FakeClock(datetime(2026, 12, 9, 8, 59, tzinfo=TZ))
        n = {"u": 0}
        def script(t):
            n["u"] += 1
            z = 101 + n["u"] * 0.01
            m = msg("UUU", f"{z:.2f}", 1000 + n["u"] * 600, b=f"{z - 0.05:.2f}_", a=f"{z:.2f}_"); m["o"] = "100"; m["h"] = m["z"]; m["l"] = "100"
            return [msg("AAA", "101", n["u"] * 10), m]
        mis = FakeMis(clock, script)
        sent = []
        orig, orig_ev, orig_fut = live.dc_send, live.EVENTS_PATH, live.fetch_fut_quote
        live.dc_send = lambda text, stats, **kw: sent.append(text)
        live.fetch_fut_quote = lambda cfg, sess="day": None
        live.EVENTS_PATH = os.path.join(self.d, "docs", "data", "live_events.json")
        try:
            live.run_live({"live": {"watch": ["AAA"], "end": "09:30"}}, None, sleep=clock.sleep, now_fn=clock.now, mis=mis)
        finally:
            live.dc_send, live.EVENTS_PATH, live.fetch_fut_quote = orig, orig_ev, orig_fut
        self.assertTrue(any("大單打入" in s and "UUU" in s for s in sent), sent)
        self.assertTrue(any("今日大單打入訊號結果" in s for s in sent), sent)
        self.assertTrue(os.listdir(os.path.join("data", "flow")))
        self.assertTrue(os.listdir(os.path.join("data", "minutes")))


class RefreshCloseIndex(unittest.TestCase):
    def test_refresh_close_index_same_day_only(self):
        class M:
            def __init__(self, d): self.d = d
            def fetch(self, exch):
                return b"", [{"c": "t00", "z": "36814.39", "y": "38880.12", "t": "13:33:00", "d": self.d},
                             {"c": "o00", "z": "290.70", "y": "310.27", "t": "13:33:00", "d": self.d}]
        mon = live.Monitor({}, LC)
        mon.index = {"z": 36914.6, "y": 38880.12, "t": "13:30:00"}
        self.assertIn("36814.39", live.refresh_close_index(mon, "2026-12-11", M("20261211")))
        self.assertEqual(mon.index["z"], 36814.39); self.assertEqual(mon.otc["z"], 290.70)
        mon2 = live.Monitor({}, LC)
        self.assertIsNone(live.refresh_close_index(mon2, "2026-12-11", M("20261214")))   # 不同天不蓋

        class Bad:
            def fetch(self, exch): raise RuntimeError("x")
        self.assertIsNone(live.refresh_close_index(mon2, "2026-12-11", Bad()))


class TGapWatch(unittest.TestCase):
    def test_scan_picks_and_caps(self):
        gap = {"rules": {"long_gap": -7.0, "long_floor": -9.5, "short_enabled": False, "short_min": 7.0, "short_max": 9.5,
                         "max_per_side": 2, "capital": 1000000},
               "universe": [{"symbol": c, "name": c, "market": "TWSE", "prevClose": 100.0, "canShort": True} for c in ("A", "B", "C", "D")]}
        opens = {"A": "92", "B": "91", "C": "93", "D": "108"}

        class M:
            def fetch(self, exch):
                return b"", [{"c": e.split("_")[1][:-3], "n": "x", "z": opens[e.split("_")[1][:-3]], "o": opens[e.split("_")[1][:-3]],
                              "y": "100", "v": "10"} for e in exch]
        gw = live.GapWatch(gap, None)
        new = gw.scan(M(), datetime(2026, 12, 14, 9, 0, 30, tzinfo=TZ))
        self.assertEqual([p["symbol"] for p in new], ["B", "A"])     # 跌最深的先、最多 2 檔；D 漲（放空停用）
        self.assertTrue(gw.done)
        gap["rules"]["short_enabled"] = True
        new = live.GapWatch(gap, None).scan(M(), datetime(2026, 12, 14, 9, 0, 30, tzinfo=TZ))
        self.assertEqual([p["symbol"] for p in new if p["side"] == "short"], ["D"])
        self.assertIn("開盤跳空做空", live.GapWatch.text([p for p in new if p["side"] == "short"]))
        gap["rules"]["long_enabled"] = False
        new = live.GapWatch(gap, None).scan(M(), datetime(2026, 12, 14, 9, 0, 30, tzinfo=TZ))
        self.assertEqual([p["symbol"] for p in new], ["D"])        # 跌深買進停用：只剩做空
        self.assertEqual(live.GapWatch(None, None).scan(M(), datetime(2026, 12, 14, 9, 1, tzinfo=TZ)), [])

    def test_exhaust_arm_and_trigger(self):
        gap = {"rules": {"short_mode": "exhaust", "short_min": 5.0, "short_max": 9.5, "max_per_side": 5, "skip_regimes": ["多頭趨勢"]},
               "regime": {"label": "盤整", "dist": 0.3},
               "universe": [{"symbol": c, "name": c, "market": "TWSE", "prevClose": 100.0, "canShort": True, "prevLimitUp": True}
                            for c in ("A", "B", "C")]}
        px = {"A": ["106", "106"], "B": ["108", "108"], "C": ["103", "103"]}   # [開盤, 現價]

        class M:
            def fetch(self, exch):
                cs = [e.split("_")[1][:-3] for e in exch]
                return b"", [{"c": c, "n": c, "o": px[c][0], "z": px[c][1], "l": px[c][1], "y": "100", "v": "10"} for c in cs]
        gw = live.GapWatch(gap, None)
        self.assertTrue(gw.exhaust and gw.active)
        self.assertEqual(gw.scan(M(), datetime(2026, 12, 14, 9, 0, 30, tzinfo=TZ)), [])
        self.assertEqual([u["symbol"] for u in gw.armed], ["B", "A"])       # C 只開 +3% 不上膛
        self.assertIn("監控中", gw.armed_text())
        self.assertEqual(gw.watch(M(), datetime(2026, 12, 14, 9, 30, tzinfo=TZ)), [])
        px["A"][1] = "99.5"
        new = gw.watch(M(), datetime(2026, 12, 14, 10, 0, tzinfo=TZ))
        self.assertEqual([p["symbol"] for p in new], ["A"]); self.assertEqual(new[0]["entry"], 100.0)
        self.assertIn("竭盡缺口做空觸發", live.GapWatch.text(new))
        self.assertEqual(gw.watch(M(), datetime(2026, 12, 14, 10, 1, tzinfo=TZ)), [])   # 同檔不重複
        px["B"][1] = "100"
        self.assertEqual(gw.watch(M(), datetime(2026, 12, 14, 13, 5, tzinfo=TZ)), [])   # 13:00 後不進場
        gap["regime"] = {"label": "多頭趨勢", "dist": 4.0}
        gw = live.GapWatch(gap, None)
        gw.scan(M(), datetime(2026, 12, 14, 9, 0, 30, tzinfo=TZ))
        self.assertEqual(gw.armed, []); self.assertIn("暫停", gw.armed_text())


class TIntradayPick(unittest.TestCase):
    def test_pick_strong_weak_once(self):
        lc = live.live_cfg({})
        mon = live.Monitor({}, lc)
        mon.uinfo = {"A": {"avgVal": 1e9, "name": "甲"}, "B": {"avgVal": 1e9, "name": "乙", "dt": True},
                     "C": {"avgVal": 1e9, "name": "丙", "x": True}, "D": {"avgVal": 1e9, "name": "丁"},
                     "E": {"avgVal": 1e9, "name": "戊"}}
        # 平均每 5 分鐘成交值 = 10 億 ÷ 54 ≈ 1852 萬；量比 3 ≈ 5556 萬 ≈ 530 張 × 105
        bk = lambda b, a: {"bid": [[b, 1]], "ask": [[a, 1]]}
        t0 = datetime(2026, 12, 14, 10, 0, tzinfo=TZ).timestamp()
        clock = {"i": 0}
        def run(code, rows, y=100.0, o=101.0):
            out = None
            for v, z, b, a in rows:   # 最高／最低跟著成交價走（z 創高就是剛創新高）
                st = mon.ustate.get(code, {}).get("pk") or {}
                h, l = max(z, st.get("h") or z), min(z, st.get("l") or z)
                out = mon.pick({"code": code, "z": z, "y": y, "o": o, "h": h, "l": l, "v": v, "book": bk(b, a)}, t0 + 60 * clock["i"])
                clock["i"] += 1
            return out
        # 外盤（成交價 ≥ 上一輪委賣）為主、量比夠、剛創新高 → 強
        self.assertIsNone(run("A", [(1000, 104.9, 104.9, 105.0), (1200, 105.0, 104.9, 105.0)]))   # 量比不夠
        k, text = run("A", [(1500, 105.1, 105.0, 105.1), (1900, 105.2, 105.1, 105.2)])
        self.assertEqual(k, "long"); self.assertIn("A 甲", text); self.assertIn("剛創新高", text); self.assertIn("均量", text)
        self.assertIsNone(run("A", [(2500, 105.3, 105.2, 105.3)]))                                 # 每檔每天一次
        # 內盤為主、跌、剛破新低、在開盤之下、可當沖 → 弱（跌幅在 3% 內）
        k, _ = run("B", [(1000, 98.1, 98.0, 98.1), (1400, 98.0, 97.9, 98.0), (1900, 97.9, 97.8, 97.9)], o=99.0)
        self.assertEqual(k, "short")
        # 跌深不追空：個股已跌逾 3% → 不發做空訊號
        self.assertIsNone(run("B", [(1000, 95.1, 95.0, 95.1), (1700, 94.9, 94.8, 94.9)], o=99.0))
        self.assertIsNone(run("C", [(1000, 105.0, 104.9, 105.0), (1500, 105.1, 105.0, 105.1), (2000, 105.2, 105.1, 105.2)]))  # 排除股
        # 量大但買賣各半 → 不發
        self.assertIsNone(run("D", [(1000, 105.0, 104.9, 105.0), (1400, 105.1, 104.9, 105.0), (1800, 104.9, 104.9, 105.0)]))
        # 量大、主動買，但沒有創新高（早就在高點）→ 不發
        mon.ustate["E"] = {"pk": {"v": 900, "z": 105.0, "ts": t0 + 60 * clock["i"] - 60, "h": 106.0, "l": 100.0, "bb": 104.9, "ba": 105.0}}
        self.assertIsNone(run("E", [(1300, 105.0, 104.9, 105.0), (1700, 105.0, 104.9, 105.0)]))
        # 同時段基準：該時段平常量很大 → 量比不夠就不發
        m2 = live.Monitor({}, lc); m2.uinfo = {"A": {"avgVal": 1e9}}; m2.prof = {"A": [5000.0] * 271}
        mon, clock["i"] = m2, 0
        self.assertIsNone(run("A", [(1000, 105.0, 104.9, 105.0), (1500, 105.1, 105.0, 105.1), (1900, 105.2, 105.1, 105.2)]))
        mon = m2 = None
        mon = live.Monitor({}, lc); mon.uinfo = {"A": {"avgVal": 1e9}, "B": {"avgVal": 1e9, "dt": True}}; mon.prof = {"A": [200.0] * 271}
        clock["i"] = 0
        k, text = run("A", [(1000, 105.0, 104.9, 105.0), (1500, 105.1, 105.0, 105.1), (1900, 105.2, 105.1, 105.2)])
        self.assertEqual(k, "long"); self.assertIn("同時段", text)
        run("B", [(1000, 98.1, 98.0, 98.1), (1400, 98.0, 97.9, 98.0), (1900, 97.9, 97.8, 97.9)], o=99.0)
        mon.quotes = {"A": {"p": 106.0}, "B": {"p": 94.0}}
        ev = mon.flow_eval("pick")
        self.assertEqual(ev["long"]["n"], 1); self.assertEqual(ev["short"]["n"], 1)

    def test_pick_counts_est_quotes(self):
        """盤中 MIS 大多數時刻沒有成交價（est＝中間價）：量照記、價格用最近成交價，方向看中間價有沒有越過上一輪委買賣價。"""
        lc = live.live_cfg({})
        mon = live.Monitor({}, lc); mon.uinfo = {"A": {"avgVal": 1e9}, "B": {"avgVal": 1e9}}
        t0 = datetime(2026, 12, 14, 10, 0, tzinfo=TZ).timestamp()
        q = lambda c, v, z, b, a, h, est=False: {"code": c, "z": z, "est": est, "y": 100.0, "o": 101.0, "h": h, "l": 100.0, "v": v,
                                                "book": {"bid": [[b, 1]], "ask": [[a, 1]]}}
        self.assertIsNone(mon.pick(q("A", 1000, 105.0, 104.9, 105.0, 105.0), t0))
        self.assertIsNone(mon.pick(q("A", 1500, 105.05, 105.0, 105.1, 105.0, True), t0 + 60))   # 中間價 ≥ 上一輪委賣 → 買方
        k, _ = mon.pick(q("A", 1900, 105.2, 105.1, 105.2, 105.2), t0 + 120)
        self.assertEqual(k, "long")
        self.assertEqual(mon.ustate["A"]["pk"]["z"], 105.2)
        # 全部都是 est 而且中間價卡在買賣價之間 → 方向不明 → 不發
        self.assertIsNone(mon.pick(q("B", 1000, 105.0, 104.9, 105.0, 105.0), t0))
        for i, v in enumerate((1500, 1900, 2300)):
            self.assertIsNone(mon.pick(q("B", v, 104.95, 104.9, 105.0, 105.0 + 0.1 * (i + 1), True), t0 + 60 * (i + 1)))
        self.assertGreater(mon.pstat["unknown_side"], 0)


class TProfiles(unittest.TestCase):
    def test_load_profiles_same_time(self):
        import gzip, os, tempfile
        old = live.MIN_DIR
        with tempfile.TemporaryDirectory() as td:
            live.MIN_DIR = td
            try:
                for d, k in (("2026-12-10", 1), ("2026-12-11", 3), ("2026-12-14", 100)):
                    # 每分鐘成交 k 張（09:00～13:30）；12/14 是今天，不採用
                    rows = [[f"{9 + m // 60:02d}{m % 60:02d}", 10.0, k * (m + 1)] for m in range(271)]
                    with gzip.open(os.path.join(td, f"{d}.json.gz"), "wt", encoding="utf-8") as f:
                        json.dump({"A": rows, "B": rows[:20]}, f)
                p = live.load_profiles("2026-12-14")
            finally:
                live.MIN_DIR = old
        self.assertNotIn("B", p)                       # 分鐘數不足（收盤後才啟動）的不採用
        self.assertAlmostEqual(p["A"][60], 10.0)       # 5 分鐘：(1×5 + 3×5) / 2 天
        self.assertIsNone(p["A"][2])



class TRebound(unittest.TestCase):
    def test_levels_once_each(self):
        mon = live.Monitor({}, LC)
        ts = 1797210000
        # 跌幅不夠深（低點 -1%）→ 不發
        mon.index = {"z": 10050, "y": 10000, "l": 9900}
        self.assertEqual(mon.rebound(ts), [])
        # 2026-12-16 實際走勢：昨收 36102、低點 34848（-3.48%）
        mon.index = {"z": 34935, "y": 36102, "l": 34848}   # 還在低點附近 → 不發
        self.assertEqual(mon.rebound(ts), [])
        mon.index = {"z": 35587, "y": 36102, "l": 34848}   # 反彈 +2.12%、收復 59% → 初步+強勢（2026-12-23 降門檻）
        out = mon.rebound(ts)
        self.assertEqual(len(out), 2)
        self.assertIn("初步反彈", out[0])
        self.assertEqual(mon.rebound(ts), [])               # 同級不重發
        mon.index = {"z": 36033, "y": 36102, "l": 34848}   # 反彈 +3.40%、收復 94% → 接近翻紅
        out = mon.rebound(ts)
        self.assertEqual(len(out), 1)
        self.assertIn("接近翻紅", out[0])
        self.assertEqual(mon.rebound_info["level"], 3)
        self.assertEqual([e["type"] for e in mon.events], ["rebound"] * 3)


class TStreak(unittest.TestCase):
    def _q(self, v, z):
        return {"code": "AAA", "name": "A", "z": z, "y": 100.0, "o": 100.0, "v": v, "est": False,
                "book": {"bid": [(z - 0.5, 10)], "ask": [(z + 0.5, 10)]}}

    def test_consecutive_big_buy_phases(self):
        from datetime import datetime
        from dt.debug import TZ
        mon = live.Monitor({}, LC)
        mon.uinfo["AAA"] = {"avgVal": 2e9, "name": "A"}
        t0 = datetime(2026, 12, 16, 9, 10, tzinfo=TZ).timestamp()   # 開盤時段
        out = [mon.streak(self._q(1000 + 1500 * i, 101 + i), t0 + 60 * i) for i in range(6)]
        self.assertEqual([bool(o) for o in out], [False, False, False, True, False, True])  # 連3、連5
        self.assertIn("開盤大單連買", out[3][1])
        self.assertIn("連 5 輪", out[5][1])
        # 小量一輪 → 連續中斷；之後連賣 3 輪（尾盤）→ 連賣通知
        t1 = datetime(2026, 12, 16, 13, 5, tzinfo=TZ).timestamp()
        mon.streak(self._q(8600, 105), t1)                            # 量小，重置
        out = [mon.streak(self._q(8600 + 1500 * (i + 1), 104 - i), t1 + 60 * (i + 1)) for i in range(3)]
        self.assertTrue(out[2] and "尾盤大單連賣" in out[2][1])
        self.assertEqual([e["phase"] for e in mon.events if e["type"] == "streak"], ["開盤", "開盤", "尾盤"])


class TPickShortTrendAndFlowStop(unittest.TestCase):
    def test_pick_short_blocked_on_uptrend_index(self):
        # 多頭盤不選空（2026-12-19）：指數漲逾 +0.5% 時盤中選空不發；指數平盤則照發
        lc = live.live_cfg({})
        bk = lambda b, a: {"bid": [[b, 1]], "ask": [[a, 1]]}
        t0 = datetime(2026, 12, 14, 10, 0, tzinfo=TZ).timestamp()
        def run(mon, code):
            out = None
            for i, (v, z) in enumerate([(1000, 98.1), (1400, 98.0), (1900, 97.9)]):
                st = mon.ustate.get(code, {}).get("pk") or {}
                h, l = max(z, st.get("h") or z), min(z, st.get("l") or z)
                out = mon.pick({"code": code, "z": z, "y": 100.0, "o": 99.0, "h": h, "l": l, "v": v,
                                "book": bk(z - 0.1, z)}, t0 + 60 * i)
            return out
        mon = live.Monitor({}, lc); mon.uinfo = {"B": {"avgVal": 1e9, "name": "乙", "dt": True}}
        mon.index = {"z": 10100, "y": 10000}          # 指數 +1.0% 多頭盤
        self.assertIsNone(run(mon, "B"))
        mon2 = live.Monitor({}, lc); mon2.uinfo = {"B": {"avgVal": 1e9, "name": "乙", "dt": True}}
        mon2.index = {"z": 10020, "y": 10000}         # 指數 +0.2%，未達門檻
        k, _ = run(mon2, "B")
        self.assertEqual(k, "short")
        self.assertTrue(mon._idx_uptrend(0.5)); self.assertFalse(mon2._idx_uptrend(0.5))
        self.assertFalse(live.Monitor({}, lc)._idx_uptrend(0.5))   # 無指數資料不擋

    def test_flow_eval_stop_floor_only_flow(self):
        # 大單打入評估停損下限 -3%（2026-12-19）；盤中選股口徑不變
        mon = live.Monitor({}, live.live_cfg({}))
        mon.events = [{"type": "flow", "code": "A", "side": "long", "z": 100.0},
                      {"type": "pick", "code": "A", "side": "long", "z": 100.0}]
        mon.quotes = {"A": {"p": 86.8}}               # 到收盤 -13.2%
        mon.flow_eval("flow"); mon.flow_eval("pick")
        self.assertEqual(mon.events[0]["ret"], -3.0)
        self.assertLess(mon.events[1]["ret"], -13.0)


class TObRatio(unittest.TestCase):
    """開盤內外盤比觀察（2026-12-19）：09:00～09:04 推估外盤佔比＋特大買單，只記錄不推播。"""

    def _run(self, mon, code, rows):
        t0 = datetime(2026, 12, 21, 9, 0, tzinfo=TZ).timestamp()
        out = None
        for i, (v, z) in enumerate(rows):
            out = mon.ob_ratio({"code": code, "name": code, "z": z, "y": 100.0, "o": z, "v": v,
                                "book": {"bid": [[z - 0.1, 1]], "ask": [[z, 1]]}}, t0 + 60 * i)
        return out

    def test_open_outer_dominant_with_big_buy(self):
        mon = live.Monitor({}, live.live_cfg({}))
        mon.uinfo = {c: {"avgVal": 1e9, "name": c} for c in "ABCD"}
        # A：每輪成交價 ≥ 上一輪委賣（外盤），單輪 300 張×105 ≈ 3,150 萬 ≥ 特大門檻（大單門檻 5,000 萬×0.5）
        ev = self._run(mon, "A", [(1000, 105.0), (1300, 105.0), (1400, 105.1), (1450, 105.1), (1500, 105.2)])
        self.assertIsNotNone(ev)
        self.assertEqual(ev["type"], "ob_ratio"); self.assertEqual(ev["share"], 100)
        self.assertGreaterEqual(ev["big"], 25_000_000)
        # 每檔每天只結算一次
        self.assertIsNone(self._run(mon, "A", [(2000, 106.0)] * 5))
        # B：內盤為主（成交價 ≤ 上一輪委買）→ 不觸發
        self.assertIsNone(self._run(mon, "B", [(1000, 98.0), (1400, 97.8), (1800, 97.6), (1850, 97.5), (1900, 97.4)]))
        # C：資料缺失（只有 09:04 一筆、無增量可判方向）→ 不觸發
        t4 = datetime(2026, 12, 21, 9, 4, tzinfo=TZ).timestamp()
        self.assertIsNone(mon.ob_ratio({"code": "C", "z": 101.0, "y": 100.0, "v": 500,
                                        "book": {"bid": [[100.9, 1]], "ask": [[101.0, 1]]}}, t4))
        # D：外盤佔比高但量太小、無特大買單 → 不觸發
        self.assertIsNone(self._run(mon, "D", [(100, 105.0), (110, 105.0), (120, 105.1), (125, 105.1), (130, 105.2)]))
        self.assertEqual([e["code"] for e in mon.events], ["A"])
        # 收盤結算：訊號價 105.2 → 收盤 110.25，扣 0.35% 成本
        mon.quotes = {"A": {"p": 110.25}}
        out = mon.flow_eval("ob_ratio")
        self.assertEqual(out["long"]["n"], 1)
        self.assertAlmostEqual(mon.events[0]["ret"], round((110.25 / 105.2 - 1) * 100 - 0.35, 2))


class TOvernightEntry(unittest.TestCase):
    def test_noon_boundary_and_once(self):
        # 2026-12-21 使用者改定：隔日沖通知 13:00→12:00 後提供
        mon = live.Monitor({}, LC)
        q = {"code": "AAA", "name": "A", "z": 110.0, "y": 100.0, "l": 100.0, "h": 110.0, "v": 1000, "est": False}
        t1159 = datetime(2026, 12, 21, 11, 59, tzinfo=TZ).timestamp()
        t1200 = datetime(2026, 12, 21, 12, 0, tzinfo=TZ).timestamp()
        self.assertIsNone(mon.overnight_entry(q, t1159))          # 11:59 不觸發
        out = mon.overnight_entry(q, t1200)                       # 12:00 觸發
        self.assertIsNotNone(out)
        self.assertIn("強勢漲停・隔日沖進場", out[1])
        self.assertIsNone(mon.overnight_entry(q, t1200 + 60))     # 每檔每天一次
        self.assertEqual([e["type"] for e in mon.events], ["on_entry"])

    def test_lock_check_and_labels(self):
        # 2026-12-23：曾打開改判委買賣鎖死；跌停放空加未驗證標註；無 book fallback 標註
        mon = live.Monitor({}, LC)
        t = datetime(2026, 12, 23, 12, 30, tzinfo=TZ).timestamp()
        locked_up = {"code": "LU", "name": "L", "z": 110.0, "y": 100.0, "l": 100.0, "h": 110.0, "v": 1,
                     "book": {"bid": [(110.0, 500)], "ask": []}}
        self.assertIsNone(mon.overnight_entry(locked_up, t))       # 漲停委賣0買不到不推
        open_up = dict(locked_up, code="OU", book={"bid": [(110.0, 5)], "ask": [(110.0, 3)]})
        self.assertIsNotNone(mon.overnight_entry(open_up, t))      # 委賣>0 推
        locked_dn = {"code": "LD", "name": "D", "z": 90.0, "y": 100.0, "l": 90.0, "h": 100.0, "v": 1,
                     "book": {"bid": [], "ask": [(90.0, 500)]}}
        self.assertIsNone(mon.overnight_entry(locked_dn, t))       # 跌停委買0不推
        open_dn = dict(locked_dn, code="OD", book={"bid": [(90.0, 3)], "ask": [(90.0, 5)]})
        out = mon.overnight_entry(open_dn, t)
        self.assertIn("未驗證、需確認融券", out[1])
        no_book = {"code": "NB", "name": "N", "z": 110.0, "y": 100.0, "l": 100.0, "h": 110.0, "v": 1}
        self.assertIn("資料不足", mon.overnight_entry(no_book, t)[1])
        with tempfile.TemporaryDirectory() as td, mock.patch.object(live, "FLOW_DIR", td):   # 買得到的紀錄要存檔，隔日沖績效才查得到
            live.save_flow(mon, "2026-12-23", {})
            with open(os.path.join(td, "2026-12-23.json"), encoding="utf-8") as f:
                es = {e["code"]: e for e in json.load(f)["onEntry"]}
        self.assertEqual({c: e["book"] for c, e in es.items()}, {"OU": True, "OD": True, "NB": False})


class TUniverseSplit(unittest.TestCase):
    """2026-12-22 A 小改包：stocks 分檔後 live 收錄清單讀取與前端輪詢邊界。"""

    def test_load_universe_prefers_stocks_json(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "market.json"), "w") as f:
                json.dump({"stocks": [{"code": "OLD"}]}, f)
            self.assertEqual([x["code"] for x in live.load_universe_stocks(d)], ["OLD"])  # 舊版相容
            with open(os.path.join(d, "stocks.json"), "w") as f:
                json.dump({"stocks": [{"code": "NEW"}]}, f)
            self.assertEqual([x["code"] for x in live.load_universe_stocks(d)], ["NEW"])
            os.remove(os.path.join(d, "stocks.json")); os.remove(os.path.join(d, "market.json"))
            self.assertEqual(live.load_universe_stocks(d), [])

    def test_frontend_poll_boundaries_and_lazy_load(self):
        import re, subprocess
        app = open(os.path.join(os.path.dirname(__file__), "..", "..", "docs", "app.js"), encoding="utf-8").read()
        fn = re.search(r"function livePollMs\(day, mins\) \{.*?\n\}", app, re.S).group(0)
        cases = [(1, 479, 300000), (1, 480, 20000), (5, 839, 20000), (5, 840, 300000),
                 (5, 899, 300000), (5, 900, 20000), (6, 304, 20000), (6, 305, 300000),
                 (0, 600, 300000), (2, 0, 20000), (1, 0, 300000)]
        js = fn + "\n" + "\n".join(f"if (livePollMs({d},{m}) !== {v}) {{ console.error({d},{m}); process.exit(1); }}" for d, m, v in cases)
        subprocess.run(["node", "-e", js], check=True)
        self.assertIn('fetch("data/stocks.json"', app)
        self.assertIn("證據不足", app)


class TSevenAdjust20261223(unittest.TestCase):
    def test_rebound_today_replay_no_trigger(self):
        mon = live.Monitor({}, LC)
        mon.index = {"z": 37271.13, "y": 38667.49, "l": 37263.14}  # 2026-12-23 收盤：反彈0.02%
        self.assertEqual(mon.rebound(1798000000), [])
        self.assertEqual(mon.rebound_info["level"], 0)

    def test_notify_gate_and_final_confirm(self):
        import run as R
        from datetime import datetime
        from dt.debug import TZ
        self.assertEqual(R.notify_gate_wait_sec(datetime(2026, 12, 24, 6, 40, tzinfo=TZ)), 1200)
        self.assertEqual(R.notify_gate_wait_sec(datetime(2026, 12, 24, 7, 5, tzinfo=TZ)), 0)
        prev = {"tradeDate": "2026-12-24", "picks": [{"symbol": "1111"}], "shorts": []}
        same = {"picks": [{"symbol": "1111"}], "shorts": {"picks": []}}
        diff = {"picks": [{"symbol": "2222"}], "shorts": {"picks": []}}
        self.assertIn("無差異", R.final_confirm_text(prev, same, "2026-12-24"))
        t = R.final_confirm_text(prev, diff, "2026-12-24")
        self.assertIn("新增 2222", t); self.assertIn("移除 1111", t)
