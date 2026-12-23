#!/usr/bin/env python3
"""客服面板發布邏輯本機測試（mock Discord API，不連網）。
跑法：python3 -m unittest test_discord_panel -v
"""
import unittest
from unittest import mock

import discord_rename as dr


def custom_ids(payload):
    return [c.get("custom_id") for row in payload["components"]
            for c in row["components"] if c.get("custom_id")]


class PanelPayloadTest(unittest.TestCase):
    def test_service_buttons_match_worker(self):
        ids = custom_ids(dr.panel_payload("service"))
        self.assertEqual(ids, ["gongbei:ticket", "gongbei:watchlist",
                               "gongbei:candidates", "gongbei:report",
                               "gongbei:faq", "gongbei:suggest",
                               "gongbei:report_abuse"])

    def test_assistant_and_announce(self):
        self.assertIn("gongbei:question",
                      custom_ids(dr.panel_payload("assistant")))
        self.assertEqual(dr.panel_payload("announce")["embeds"][0]["title"],
                         "📢 公杯會公告")

    def test_find_panel_message_both_pin_shapes(self):
        msg = {"id": "m1", "author": {"id": "bot1"},
               "embeds": [{"title": "🛎️ 公杯會客服中心"}]}
        self.assertEqual(dr.find_panel_message([msg], "bot1",
                                               "🛎️ 公杯會客服中心"), "m1")
        self.assertEqual(dr.find_panel_message(
            {"items": [{"message": msg}]}, "bot1", "🛎️ 公杯會客服中心"), "m1")
        self.assertIsNone(dr.find_panel_message([msg], "other",
                                                "🛎️ 公杯會客服中心"))


class PublishPanelsTest(unittest.TestCase):
    def run_publish(self, channels, responses):
        calls = []

        def fake_call(method, path, token, body=None):
            calls.append((method, path, body))
            for key, val in responses.items():
                if key in f"{method} {path}":
                    return val(calls) if callable(val) else val
            return 200, {}

        with mock.patch.object(dr, "call", fake_call), \
                mock.patch.object(dr.time, "sleep", lambda *_: None):
            failed = dr.publish_panels("tok", {"id": "g1"}, channels, "bot1")
        return failed, calls

    def test_create_all_announcement_fallback_and_pin(self):
        seq = {"n": 0}

        def create(calls):
            seq["n"] += 1
            body = calls[-1][2]
            if body.get("type") == 5:  # 社群未開，公告頻道失敗
                return 400, {}
            return 201, {"id": f"c{seq['n']}", "name": body["name"],
                         "type": body["type"], "parent_id": body.get("parent_id"),
                         "position": body.get("position", 0)}

        failed, calls = self.run_publish([], {
            "POST /guilds/g1/channels": create,
            "GET /channels/": (200, {"items": []}),
            "/messages": lambda c: (201, {"id": "msg1"}) if c[-1][0] == "POST" else (204, {}),
        })
        self.assertEqual(failed, 0)
        creates = [b for m, p, b in calls if m == "POST" and p.endswith("/channels")]
        # 分類 + 公告(type5失敗後type0) + 客服 + AI助理
        self.assertEqual([b["type"] for b in creates], [4, 5, 0, 0, 0])
        self.assertEqual(creates[2]["permission_overwrites"][0]["deny"], "2048")
        pins = [p for m, p, b in calls if m == "PUT"]
        self.assertEqual(len(pins), 3)

    def test_existing_panels_updated_in_place_idempotent(self):
        channels = [
            {"id": "cat", "name": dr.ENTRY_CATEGORY, "type": 4, "position": 0},
            {"id": "a", "name": "📢-公告", "type": 5, "parent_id": "cat", "position": 0},
            {"id": "s", "name": "💌-客服專區", "type": 0, "parent_id": "cat", "position": 1},
            {"id": "ai", "name": "👩‍💼-ai客服助理", "type": 0, "parent_id": "cat", "position": 2},
        ]
        titles = {"a": "📢 公杯會公告", "s": "🛎️ 公杯會客服中心",
                  "ai": "👩‍💼 AI 客服助理"}

        def pins(calls):
            chan = calls[-1][1].split("/")[2]
            return 200, {"items": [{"message": {
                "id": f"m-{chan}", "author": {"id": "bot1"},
                "embeds": [{"title": titles[chan]}]}}]}

        failed, calls = self.run_publish(channels, {"GET /channels/": pins})
        self.assertEqual(failed, 0)
        self.assertFalse([c for c in calls if c[0] == "POST"])  # 不新建不洗版
        edits = [p for m, p, b in calls if m == "PATCH" and "/messages/" in p]
        self.assertEqual(len(edits), 3)


if __name__ == "__main__":
    unittest.main()
