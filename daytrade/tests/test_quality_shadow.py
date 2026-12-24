import unittest
from dt.marks import quality_score, quality_tier
from dt.paper import BUCKETS, FLOW_CUTOFF


class TestQualityShadow(unittest.TestCase):
    def test_score(self):
        self.assertEqual(quality_score(3.0, "低檔", 5), 2)
        self.assertEqual(quality_score(2.0, "高檔", 20), -2)
        self.assertEqual(quality_score(None, None, None), 0)
        self.assertEqual(quality_tier(1), "高")
        self.assertEqual(quality_tier(0), "中")
        self.assertEqual(quality_tier(-1), "低")

    def test_buckets_reallocated(self):
        self.assertEqual(sum(p for _, p in BUCKETS.values()), 100)
        self.assertEqual(BUCKETS["flow"][1], 5)
        self.assertEqual(BUCKETS["shorts"][1], 15)
        self.assertEqual(BUCKETS["gapShorts"][1], 15)
        self.assertEqual(FLOW_CUTOFF, "11:00")
        self.assertTrue("10:59" < FLOW_CUTOFF <= "11:00")


class TestShadowFields(unittest.TestCase):
    def test_candle_and_turnover(self):
        from dt.marks import candle_quality, turnover_rate
        q = {"open": 100, "high": 110, "low": 99, "close": 109}
        r = candle_quality(q)
        self.assertGreater(r["candleQ"], 80)
        self.assertEqual(candle_quality({}), {})
        self.assertEqual(turnover_rate(1_000_000, 100_000), 1.0)
        self.assertIsNone(turnover_rate(100, None))
