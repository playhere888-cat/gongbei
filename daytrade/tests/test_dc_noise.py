"""Discord 降噪優先四項（2026-12-24 使用者拍板）：追蹤啟用/到價、跨階、隔日沖批次。"""
import copy
import unittest

from dt import live


def _lc(alerts=None):
    lc = copy.deepcopy(live.live_cfg({}))
    lc["price_alerts"] = alerts or []
    return lc


def _q(code="AAA", z=100.0, y=100.0, v=10):
    return {"code": code, "name": code, "z": z, "y": y, "o": z, "h": z, "l": z,
            "v": v, "est": False, "book": {"bid": [], "ask": []}}



class TDcNoise(unittest.TestCase):
    def test_price_alert_open_already_crossed_is_baseline_only(self):
        alerts = [{"id": "a1", "code": "AAA", "name": "A", "label": "R1 第一壓力", "price": 100, "dir": "up"}]
        mon = live.Monitor({"AAA": {"name": "A", "side": None}}, _lc(alerts))
        assert not any("到價" in x for x in mon.feed(_q(z=101), 0))       # 開盤已越過不推
        assert not any("到價" in x for x in mon.feed(_q(z=99), 60))
        assert not any("到價" in x for x in mon.feed(_q(z=101), 120))     # 已建基準且標記，不補推

        mon2 = live.Monitor({"AAA": {"name": "A", "side": None}}, _lc(alerts))
        assert not any("到價" in x for x in mon2.feed(_q(z=99), 0))
        assert any("到價" in x for x in mon2.feed(_q(z=101), 60))         # 盤中穿越才推


    def test_pivot_opposite_direction_cooldown(self):
        alerts = [
            {"id": "p-up", "code": "AAA", "name": "A", "label": "P 樞紐（站上）", "price": 100, "dir": "up"},
            {"id": "p-down", "code": "AAA", "name": "A", "label": "P 樞紐（跌破）", "price": 100, "dir": "down"},
        ]
        mon = live.Monitor({"AAA": {"name": "A", "side": None}}, _lc(alerts))
        mon.feed(_q(z=99), 0)                                             # 跌破邊先建基準
        assert any("P 樞紐（站上）" in x for x in mon.feed(_q(z=101), 60))
        # 模擬反向提醒仍可用（例如重啟/重新同步後）：30 分鐘內不推，冷卻後才推
        mon.sent.discard(("pa", "p-down"))
        assert not any("P 樞紐（跌破）" in x for x in mon.feed(_q(z=99), 120))
        mon.sent.discard(("pa", "p-down"))
        assert any("P 樞紐（跌破）" in x for x in mon.feed(_q(z=99), 60 + 1800))


    def test_pct_steps_only_highest_and_tracked_routes_watch(self):
        mon = live.Monitor({"AAA": {"name": "A", "side": "long", "entry": 200, "stop": 190, "target": 210}}, _lc())
        for z in (103, 105, 107):
            assert not any("漲跌幅" in x for x in mon.feed(_q(z=z), z))
        assert any("漲跌幅 +9.0%" in x for x in mon.feed(_q(z=109), 109))
        assert live.feed_dc_category("📈 AAA 漲跌幅 +9.0% 現價 109", {"side": None}) == "watch"
        assert live.feed_dc_category("📈 AAA 漲跌幅 +9.0% 現價 109", {"side": "long"}) is None


    def test_activation_merged_one_message(self):
        text = live.activation_text(["2454 聯發科（R1 100）", "3661 世芯-KY（R1 200）"])
        assert text.startswith("🔔 追蹤提醒已啟用（2 檔）")
        assert text.count("已啟用") == 1 and "2454" in text and "3661" in text
        assert live.activation_text([]) is None


    def test_overnight_batch_every_10_minutes_top8_and_short_count(self):
        batch = live.OvernightBatch()
        batch.add([(100, "🌙 AAA", "long"), (300, "🌙 BBB", "long"), (200, "🌙 CCC", "short")], 0)
        assert batch.flush(599) is None
        batch.add([(400, "🌙 DDD", "long")], 300)
        text = batch.flush(600)
        assert text.index("DDD") < text.index("BBB") < text.index("AAA")
        assert "跌停放空 1 檔" in text

        batch.add([(100, "🌙 EEE", "short")], 700)
        assert batch.flush(800, force=True) is None                       # 只有跌停放空不推
        batch.add([(100, "🌙 FFF", "long")], 900)
        assert "跌停放空 1 檔" in batch.flush(900, force=True)            # 13:20 強制送出並帶累計計數
