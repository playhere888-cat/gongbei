import unittest

from dt.rotation import rotation_score


class TestRotationScore(unittest.TestCase):
    def test_strong_rotation_on(self):
        # 通信網路型：占比 1.8 倍、+5pp、廣度過半、法人買超
        s, on = rotation_score(3.0, 0.5, 1.82, 5.17, 60, 40, 3, 50.0, 500.0)
        self.assertGreaterEqual(s, 65)
        self.assertTrue(on)

    def test_small_sector_hype_not_on(self):
        # 倍數高但占比增加太小（小族群自嗨）不標輪替中
        s, on = rotation_score(5.0, 0.0, 3.0, 0.2, 9, 1, 2, 5.0, 20.0)
        self.assertFalse(on)

    def test_volume_selloff_not_on(self):
        # 占比上升但相對強弱為負（量大殺出）不標
        s, on = rotation_score(-4.0, 0.5, 1.8, 3.0, 20, 80, 0, -30.0, 800.0)
        self.assertFalse(on)
        self.assertLess(s, 40)

    def test_missing_inst_neutral(self):
        s, on = rotation_score(2.0, 0.0, 1.5, 1.0, 30, 20, 1, None, 200.0)
        self.assertTrue(0 <= s <= 100)


if __name__ == "__main__":
    unittest.main()
