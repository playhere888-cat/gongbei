"""推播 bug 修復回歸測試（2026-12-23）。"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dt import live, notify_filter as nf, output  # noqa: E402

GOOD = "https://discord.com/api/webhooks/123/abc"
GOOD2 = "https://discord.com/api/webhooks/456/def"


class TestRouteInvalid(unittest.TestCase):
    def test_invalid_category_falls_back(self):
        with mock.patch.dict(os.environ, {"DISCORD_WEBHOOK_REPORT": "bad", "DISCORD_WEBHOOK_URL": GOOD}):
            self.assertEqual(output.dc_route("report")[2], GOOD)

    def test_partial_send_remaining(self):
        calls = []

        def fake(url, chunk, username, sleep=None):
            calls.append(chunk)
            if len(calls) == 2:
                raise RuntimeError("boom")

        text = "\n".join(str(i) * 1000 for i in range(4))
        with mock.patch.object(output, "_post_chunk", fake):
            with self.assertRaises(output.PartialSendError) as cm:
                output.post_discord(text, url=GOOD)
        self.assertNotIn(calls[0], cm.exception.remaining)

    def test_429_retry(self):
        import io
        import urllib.error
        n = [0]

        def fake_urlopen(req, timeout=0):
            n[0] += 1
            if n[0] == 1:
                raise urllib.error.HTTPError(GOOD, 429, "slow", {}, io.BytesIO(b'{"retry_after":0.01}'))
            return mock.Mock()

        with mock.patch.object(output.urllib.request, "urlopen", fake_urlopen):
            self.assertTrue(output.post_discord("hi", url=GOOD))
        self.assertEqual(n[0], 2)


class TestSentPersist(unittest.TestCase):
    def test_roundtrip(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            ev, sp = os.path.join(d, "live_events.json"), os.path.join(d, "sent_state.json")
            with mock.patch.object(live, "EVENTS_PATH", ev), mock.patch.object(live, "SENT_PATH", sp):
                m1 = live.Monitor({}, live.live_cfg({}))
                m1.sent = {("entry", "2330"), ("pct", "2330", 3)}
                live.write_events(m1, "2026-12-24")
                m2 = live.Monitor({}, live.live_cfg({}))
                self.assertEqual(live.load_sent(m2, "2026-12-24"), 2)
                self.assertIn(("entry", "2330"), m2.sent)
                self.assertEqual(live.load_sent(m2, "2026-12-25"), 2)  # 不同日不新增


class TestNight(unittest.TestCase):
    def test_reverse_not_suppressed(self):
        a = {"pos": 0.9, "neg": 0.0}
        self.assertTrue(live.night_should_alert(-0.85, a))
        self.assertFalse(live.night_should_alert(1.1, a))
        self.assertFalse(live.night_should_alert(1.3, a))   # 2026-12-24 擴大門檻 0.4→0.8
        self.assertTrue(live.night_should_alert(1.71, a))
        self.assertFalse(live.night_should_alert(0.5, {"pos": 0, "neg": 0}))


class TestPreopen(unittest.TestCase):
    def test_no_trial_line_and_rr_warning(self):
        # 2026-12-24：試撮查不到刪行；候選風報比<1 標「不對不進」
        txt = live.preopen_report({}, {"picks": [
            {"symbol": "2323", "name": "中環", "riskReward": 0.8},
            {"symbol": "9958", "name": "世紀鋼", "riskReward": 1.5}]})
        self.assertNotIn("試撮", txt)
        self.assertIn("2323 中環（風報比 0.8 ⚠️風報比<1 不對不進）", txt)
        self.assertIn("9958 世紀鋼（風報比 1.5）", txt)
        txt2 = live.preopen_report({}, {"picks": []}, trial={"up": 10, "down": 5, "flat": 2})
        self.assertIn("試撮漲跌家數（收錄清單）：上漲 10、下跌 5、平盤 2", txt2)


class TestFilterEvents(unittest.TestCase):
    def test_new_events_default_on_and_offable(self):
        for ev in ("report", "system", "exit"):
            self.assertTrue(nf.allow(None, ev))
            self.assertFalse(nf.allow({"events": {ev: False}}, ev))


if __name__ == "__main__":
    unittest.main()
