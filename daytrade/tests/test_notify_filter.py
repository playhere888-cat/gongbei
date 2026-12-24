import os
import tempfile
import unittest

from dt import notify_filter as nf
from dt import output


class TNotifyFilter(unittest.TestCase):
    def test_default_current_behavior(self):
        f = nf.load_filter(paths=["/nonexistent.json"])
        self.assertFalse(nf.allow(f, "big"))
        self.assertFalse(nf.allow(f, "wall"))
        self.assertFalse(nf.allow(f, "pick_short"))
        self.assertTrue(nf.allow(f, "pick_long"))
        self.assertTrue(nf.allow(f, "candidate_entry",
                                 {"fibZone": "高檔", "volumeRatio": 0.5, "riskReward": 0.8, "biasScore": -56}))

    def test_thresholds_boundary(self):
        f = nf._merge({"volRatioMin": 2.0, "rrMin": 1.2, "fibZones": ["low"], "biasZones": ["bear"]})
        base = {"fibZone": "低檔", "volumeRatio": 2.0, "riskReward": 1.2, "biasScore": -10}
        self.assertTrue(nf.allow(f, "candidate_entry", base))
        self.assertFalse(nf.allow(f, "candidate_entry", {**base, "volumeRatio": 1.99}))
        self.assertFalse(nf.allow(f, "candidate_entry", {**base, "riskReward": 1.19}))
        self.assertFalse(nf.allow(f, "candidate_entry", {**base, "fibZone": "中段"}))
        self.assertFalse(nf.allow(f, "candidate_entry", {**base, "biasScore": -9}))
        self.assertTrue(nf.allow(f, "candidate_entry", {}))

    def test_event_switch_and_broken_file(self):
        f = nf._merge({"events": {"flow": False, "big": True}})
        self.assertFalse(nf.allow(f, "flow"))
        self.assertTrue(nf.allow(f, "big"))
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            tf.write("{broken")
            path = tf.name
        try:
            self.assertEqual(nf.load_filter(paths=[path]), nf.DEFAULT)
        finally:
            os.unlink(path)

    def test_classify(self):
        self.assertEqual(nf.classify_text("🔔 2454 到價 突破 100"), "price_alert")
        self.assertEqual(nf.classify_text("🛑 x 觸及停損"), "candidate_stop")
        self.assertEqual(nf.classify_text("🔒 x 保本出場"), "candidate_breakeven")
        self.assertEqual(nf.classify_text("💰 x 大額成交 1 億"), "big")
        self.assertEqual(nf.classify_text("👀 x 接近做多進場價"), "candidate_near")
        self.assertEqual(nf.classify_text("🏁 x 移動停利出場"), "candidate_trailing")
        self.assertEqual(nf.classify_text("📈 初步反彈"), "rebound")

    def test_near_pct_bounds(self):
        self.assertEqual(nf._merge({"nearPct": 1.0})["nearPct"], 1.0)
        self.assertEqual(nf._merge({"nearPct": 0})["nearPct"], 0.5)
        self.assertEqual(nf._merge({"nearPct": 99})["nearPct"], 0.5)
        f = nf._merge({"events": {"candidate_near": False, "rebound": False}})
        self.assertFalse(nf.allow(f, "candidate_near"))
        self.assertFalse(nf.allow(f, "rebound"))


if __name__ == "__main__":
    unittest.main()


class TWriteOutputsShorts(unittest.TestCase):
    def test_write_outputs_with_shorts(self):
        # 2026-12-23 回歸：write_outputs 誤用 notify_text 內的 _ok，做空候選非空時 NameError 讓盤後更新失敗
        import json as _json
        pick = {"rank": 1, "symbol": "2330", "name": "台積電", "market": "TWSE", "sector": "半導體",
                "volumeRatio": 2.0, "entryPrice": 100, "stopPrice": 95, "targetPrice": 110,
                "riskReward": 2.0, "reason": "測試"}
        result = {"latest_date": "2026-12-23", "picks": [], "shorts": {"picks": [pick]}, "gap": None}
        with tempfile.TemporaryDirectory() as d:
            output.write_outputs("2026-12-24", result, None, [], out_dir=d)
            doc = _json.load(open(os.path.join(d, "picks.json"), encoding="utf-8"))
        self.assertEqual(doc["tradeDate"], "2026-12-24")
        self.assertEqual([x["symbol"] for x in doc["shorts"]], ["2330"])
