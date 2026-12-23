import unittest
from dt import output

class TNoise(unittest.TestCase):
    def test_marks_line(self):
        line = output._marks_line({"fibZone": "中段", "fibPos": 0.594, "ma20Dev": 3.21,
                                   "volumeRatio": 2.5, "riskReward": 0.9})
        self.assertIn("斐波中段", line); self.assertIn("MA20乖離 +3.2%", line)
        self.assertIn("量比 2.50", line); self.assertIn("風報比<1.2", line)
    def test_marks_line_rr_ok_no_warn(self):
        self.assertNotIn("⚠️", output._marks_line({"riskReward": 1.2}))
        self.assertEqual(output._marks_line({}), "")
    def test_big_wall_no_push_source(self):
        src = open("dt/live.py", encoding="utf-8").read()
        self.assertIn('nf.allow(nf.load_filter(), "big")', src)
        self.assertIn('nf.allow(nf.load_filter(), "wall")', src)
        self.assertIn('type="big"', src); self.assertIn('type="wall"', src)  # 事件檔保留
    def test_pick_short_no_push_source(self):
        src = open("dt/live.py", encoding="utf-8").read()
        self.assertIn('"pick_long" if f[0] == "long" else "pick_short"', src)
        self.assertIn('type="pick"', src)  # 記錄結算保留
if __name__ == "__main__":
    unittest.main()

class TCandidateOnly(unittest.TestCase):
    def test_big_wall_candidate_only(self):
        src = open("dt/live.py", encoding="utf-8").read()
        self.assertIn('is_cand = t.get("side") in ("long", "short", "gap")', src)
        self.assertIn('if is_cand and tot >= self.thr(code, "big")', src)
        self.assertIn('if not est and is_cand:', src)
    def test_watchlist_fallback(self):
        src = open("dt/live.py", encoding="utf-8").read()
        self.assertIn('os.environ.get("WATCHLIST_URL")', src)
