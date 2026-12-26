import unittest

from dt import overnight, seal
from dt.live import Monitor, live_cfg



class TestSeal(unittest.TestCase):
    def test_seal_from_bars(self):
        bars = [["0905", 105, 100], ["0930", 110, 500], ["1000", 108, 600], ["1030", 110, 700]]
        sm = seal.seal_from_bars(bars, 100)
        assert sm["sealTime"] == "09:30" and sm["openCnt"] == 1
        assert seal.seal_from_bars([["0905", 105, 1]], 100) == {}


    def test_seal_quality_ordering(self):
        good = seal.seal_quality(vr5=0.5, body=0.9, seal_time="09:40", open_cnt=0, turnover_rate=10, rot_vr=2)
        bad = seal.seal_quality(vr5=2.5, body=0.6, seal_time="13:00", open_cnt=3, turnover_rate=25, rot_vr=0.8)
        assert good >= 80 and bad < 30 and seal.seal_tier(good) == "高"
        assert seal.seal_quality(vr5=0.5, body=0.9, branch_top1=25) < seal.seal_quality(vr5=0.5, body=0.9)


    def test_branch_agg_warn(self):
        agg = seal.branch_agg([("甲分點", 300, 0), ("乙", 200, 50), ("丙", 500, 400)])
        assert agg["top1"] == 30.0 and agg["warn"] and agg["topBroker"] == "甲分點"
        assert seal.branch_agg([]) is None
        rows = seal.parse_branch_csv("甲分點,300,0\n乙分點,200,50")
        assert len(rows) == 2
        assert seal.fetch_branch("3017", get=lambda u: "驗證碼") is None  # 查不到不補值


    def test_enrich_row_shadow_only(self):
        row = {"c": "3017", "k": "lu", "vr5": 0.95, "body": 0.86, "val": 70.5}
        overnight._enrich_row(row, {"3017": {"sealTime": "09:40", "openCnt": 0}}, {"3017": None})
        assert row["sealQ"] >= 65 and row["sealTier"] == "高" and row["branch"] is None
        assert "查不到" in row["branchNote"]


    def test_live_seal_track(self):
        mon = Monitor({}, live_cfg({}))
        import datetime
        tz = datetime.timezone(datetime.timedelta(hours=8))
        t = lambda h, m: datetime.datetime(2026, 12, 28, h, m, tzinfo=tz).timestamp()
        mon.seal_track({"code": "3017", "z": 110, "y": 100}, t(9, 40))
        mon.seal_track({"code": "3017", "z": 108, "y": 100}, t(10, 0))
        mon.seal_track({"code": "3017", "z": 110, "y": 100}, t(10, 30))
        assert mon.seal["3017"]["sealTime"] == "09:40" and mon.seal["3017"]["openCnt"] == 1


class TestResearch(unittest.TestCase):
    def test_day_type_and_orb_vwap_rs(self):
        from dt import research
        assert research.day_type(2.0, 0.8, 1.0) == "趨勢多"
        assert research.day_type(-2.0, 0.2, -1.0) == "趨勢空"
        assert research.day_type(0.1, 0.5, 0.0) == "震盪"
        bars = [["0900", 100, 10], ["0910", 101, 20], ["0930", 102, 30], ["1300", 105, 100]]
        assert research.orb_trade(bars) is not None
        assert research.orb_trade([["0900", 100, 10]]) is None
        r = research.rs_forward(bars, 100, 1.0)
        assert r and r[0] > 0
        vw = [["0900", 100, 10], ["0920", 103, 20], ["0940", 101.5, 30],
              ["1000", 101.6, 40], ["1100", 103, 60], ["1300", 104, 100],
              ["1200", 103.5, 80], ["1030", 102.5, 50], ["0950", 101.7, 35], ["0935", 102, 25]]
        assert research.vwap_pullback_trade(vw) is None or isinstance(research.vwap_pullback_trade(vw), float)


class TestFibPullback(unittest.TestCase):
    def test_bos_fib_pullback_target(self):
        from dt import research
        # 波段低 100、高 101；0915 收 102 BOS；0920 新高 103（幅度 3，
        # 0.7–0.79 回撤區 = 100.63–100.90）；0925 回踩 100.8 進場；0930 到前高 103
        bars = [["0900", 100, 10], ["0905", 101, 10], ["0910", 100.5, 10],
                ["0915", 102, 10], ["0920", 103, 10], ["0925", 100.8, 10],
                ["0930", 103, 10], ["1300", 102, 10]]
        r = research.fib_pullback_trade(bars)
        assert r == round((103 / 100.8 - 1) * 100 - research.COST, 2), r

    def test_no_bos_and_break_low_invalid(self):
        from dt import research
        flat = [["0900", 100, 10], ["0905", 100.5, 10], ["0910", 100.2, 10],
                ["0915", 100.4, 10], ["0920", 100.3, 10], ["1300", 100.1, 10]]
        assert research.fib_pullback_trade(flat) is None
        broken = [["0900", 100, 10], ["0905", 101, 10], ["0910", 100.5, 10],
                  ["0915", 102, 10], ["0920", 103, 10], ["0925", 99.9, 10],
                  ["1300", 101, 10]]
        assert research.fib_pullback_trade(broken) is None

    def test_stop_and_close_exit(self):
        from dt import research
        bars = [["0900", 100, 10], ["0905", 101, 10], ["0910", 100.5, 10],
                ["0915", 102, 10], ["0920", 103, 10], ["0925", 100.8, 10],
                ["0930", 99.9, 10], ["1300", 101, 10]]
        r = research.fib_pullback_trade(bars)
        assert r == round((100 / 100.8 - 1) * 100 - research.COST, 2), r
