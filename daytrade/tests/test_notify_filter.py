import os
import tempfile
import unittest

from dt import notify_filter as nf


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


if __name__ == "__main__":
    unittest.main()
