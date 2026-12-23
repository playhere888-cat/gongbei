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
        # 每個新建面板頻道都要有機器人自己的 member overwrite，
        # 否則 @everyone deny 發言會把機器人一起擋住（run #8 全 403）
        for body in creates[2:]:
            bot_ow = [o for o in body["permission_overwrites"]
                      if o["id"] == "bot1" and o["type"] == 1]
            self.assertEqual(len(bot_ow), 1)
            allow = int(bot_ow[0]["allow"])
            for bit in (dr.PERM_VIEW_CHANNEL, dr.PERM_SEND_MESSAGES,
                        dr.PERM_MANAGE_MESSAGES, dr.PERM_EMBED_LINKS,
                        dr.PERM_READ_MESSAGE_HISTORY, dr.PERM_PIN_MESSAGES):
                self.assertTrue(allow & bit)
            self.assertEqual(bot_ow[0]["deny"], "0")
        pins = [p for m, p, b in calls if m == "PUT"]
        self.assertEqual(len(pins), 3)

    def test_existing_panels_updated_in_place_idempotent(self):
        ok_ow = dr._panel_overwrites("g1", "bot1")
        channels = [
            {"id": "cat", "name": dr.ENTRY_CATEGORY, "type": 4, "position": 0},
            {"id": "a", "name": "📢-公告", "type": 5, "parent_id": "cat", "position": 0,
             "permission_overwrites": ok_ow},
            {"id": "s", "name": "💌-客服專區", "type": 0, "parent_id": "cat", "position": 1,
             "permission_overwrites": ok_ow},
            {"id": "ai", "name": "👩‍💼-ai客服助理", "type": 0, "parent_id": "cat", "position": 2,
             "permission_overwrites": ok_ow},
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
        # 權限已正確：不 PATCH 頻道本身
        self.assertFalse([c for c in calls
                          if c[0] == "PATCH" and "/messages/" not in c[1]])
        edits = [p for m, p, b in calls if m == "PATCH" and "/messages/" in p]
        self.assertEqual(len(edits), 3)

    def test_existing_broken_overwrites_repaired_preserving_others(self):
        # run #8 現況：三頻道已建、只有 @everyone 唯讀、機器人被擋 403
        broken = [{"id": "g1", "type": 0, "allow": "66560", "deny": "2048"},
                  {"id": "admin-role", "type": 0, "allow": "2048", "deny": "0"}]
        channels = [
            {"id": "cat", "name": dr.ENTRY_CATEGORY, "type": 4, "position": 0},
            {"id": "a", "name": "📢-公告", "type": 0, "parent_id": "cat",
             "position": 0, "permission_overwrites": list(broken)},
            {"id": "s", "name": "💌-客服專區", "type": 0, "parent_id": "cat",
             "position": 1, "permission_overwrites": list(broken)},
            {"id": "ai", "name": "👩‍💼-ai客服助理", "type": 0, "parent_id": "cat",
             "position": 2, "permission_overwrites": list(broken)},
        ]
        failed, calls = self.run_publish(channels, {
            "GET /channels/": (200, {"items": []}),
            "/messages": lambda c: (201, {"id": "msg1"})
            if c[-1][0] == "POST" else (204, {}),
        })
        self.assertEqual(failed, 0)
        patches = [b for m, p, b in calls
                   if m == "PATCH" and "/messages/" not in p]
        self.assertEqual(len(patches), 3)
        for body in patches:
            ows = {(o["id"], o["type"]): o
                   for o in body["permission_overwrites"]}
            self.assertEqual(ows[("g1", 0)]["deny"], "2048")
            self.assertIn(("bot1", 1), ows)
            self.assertTrue(int(ows[("bot1", 1)]["allow"])
                            & dr.PERM_SEND_MESSAGES)
            self.assertTrue(int(ows[("bot1", 1)]["allow"])
                            & dr.PERM_PIN_MESSAGES)
            # 其他身分組 overwrite 保留，不被整組取代洗掉
            self.assertEqual(ows[("admin-role", 0)]["allow"], "2048")
        # 修好權限後三頻道都發布＋釘選
        posts = [p for m, p, b in calls if m == "POST" and p.endswith("/messages")]
        self.assertEqual(len(posts), 3)
        self.assertEqual(len([c for c in calls if c[0] == "PUT"]), 3)


if __name__ == "__main__":
    unittest.main()
