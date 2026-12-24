"""SMC 影子策略測試（2026-12-24）：BOS+回測、掃損、近失不進場、空方鏡像、雙觸保守。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dt import smc  # noqa: E402


def bars(rows, start="2026-12-01"):
    y, m, d = map(int, start.split("-"))
    out = []
    for i, (o, h, l, c) in enumerate(rows):
        out.append({"date": f"{y:04d}-{m:02d}-{d + i:02d}", "o": o, "h": h, "l": l, "c": c})
    return out


# swing 高 110（第5根）→ 回落 → BOS 收 112（陰線 OB 在前）→ 回測 108 → 次日進場 → 達 2R
BOS_LONG = [
    (100, 102, 99, 101), (101, 104, 100, 103), (103, 106, 102, 105),
    (105, 108, 104, 107), (107, 110, 106, 108), (108, 109, 105, 106),
    (106, 107, 103, 104), (104, 105, 102, 103), (103, 106, 102, 105),
    (105, 107, 104, 106), (106, 108, 105, 104),   # 陰線 OB 105-108
    (104, 113, 104, 112),                          # BOS 收破 110
    (111, 112, 107, 110),                          # 回測區間
    (108.5, 118, 108, 117),                        # 進場 108.5，目標約 115.9 達標
    (117, 121, 116, 120),
    (120, 121, 119, 120),
]


class TestSmc(unittest.TestCase):
    def test_bos_ob_retest_long(self):
        ts = smc.detect_trades(bars(BOS_LONG), start_date="2026-12-01")
        self.assertEqual(len(ts), 1)
        self.assertEqual(ts[0]["side"], "long")
        self.assertGreater(ts[0]["ret"], 5)  # 約 +9.5% 扣成本

    def test_forward_only(self):
        # 進場日在 START_DATE 前不計（前向實測不回補）
        ts = smc.detect_trades(bars(BOS_LONG, "2026-12-01"))
        self.assertEqual(ts, [])

    def test_no_bos_no_trade(self):
        rows = list(BOS_LONG)
        rows[11] = (104, 109, 104, 108)  # 未收破 swing 高
        rows[12] = (108, 109, 107, 108)
        self.assertEqual(smc.detect_trades(bars(rows), start_date="2026-12-01"), [])

    def test_sweep_reversal_long(self):
        rows = [
            (110, 111, 108, 109), (109, 110, 106, 107), (107, 108, 104, 105),
            (105, 106, 103, 104), (104, 105, 102, 103),   # swing 低 102
            (103, 105, 102.5, 104), (104, 106, 103, 105),
            (105, 106, 101, 104.5),                       # 掃損刺破 102 收回
            (104.5, 108, 104, 107),                       # 確認站上掃損根高 106
            (104.5, 112, 104, 111),                       # 進場 104.5，目標約 111.9 達標
            (111, 120, 110, 119),
            (119, 120, 118, 119),
        ]
        ts = smc.detect_trades(bars(rows), start_date="2026-12-01")
        self.assertEqual(len(ts), 1)
        self.assertEqual(ts[0]["setup"], "掃損反轉")
        self.assertGreater(ts[0]["ret"], 5)

    def test_short_mirror_and_stop_first(self):
        rows = [(220 - o, 220 - l, 220 - h, 220 - c) for (o, h, l, c) in BOS_LONG]
        ts = smc.detect_trades(bars(rows), start_date="2026-12-01")
        self.assertEqual(len(ts), 1)
        self.assertEqual(ts[0]["side"], "short")
        self.assertGreater(ts[0]["ret"], 5)
        # 同根雙觸停損與目標 → 停損計
        got = smc._settle(bars([(100, 130, 80, 100)]), 0, "long", 97)
        self.assertLess(got[1], 0)


if __name__ == "__main__":
    unittest.main()
