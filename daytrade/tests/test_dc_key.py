"""Discord 分類路由（2026-12-23 不折騰定版）：⚡當沖維持 URL、📋盤前盤後新建 REPORT、不用 KEY。"""
from dt import live, output


def _stats():
    return {"polls": 0, "fail": 0, "sent": 0, "dc_skipped": 0, "dc_fail": 0}


def _capture(monkeypatch):
    sent = []
    monkeypatch.setattr(live.output, "post_discord",
                        lambda text, username=None, url=None, category=None: sent.append((text, username, url)) or True)
    for e in ("DISCORD_WEBHOOK_DAYTRADE", "DISCORD_WEBHOOK_WATCH", "DISCORD_WEBHOOK_BIG",
              "DISCORD_WEBHOOK_REBOUND", "DISCORD_WEBHOOK_OVERNIGHT", "DISCORD_WEBHOOK_REPORT",
              "DISCORD_WEBHOOK_KEY", "DISCORD_WEBHOOK_ALERTS"):
        monkeypatch.delenv(e, raising=False)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.com/api/webhooks/main")
    return sent


def test_six_categories_route_once(monkeypatch):
    sent = _capture(monkeypatch)
    for env, cat in [("DISCORD_WEBHOOK_ALERTS", "watch"),
                     ("DISCORD_WEBHOOK_BIG", "big"), ("DISCORD_WEBHOOK_REBOUND", "rebound"),
                     ("DISCORD_WEBHOOK_OVERNIGHT", "overnight"), ("DISCORD_WEBHOOK_REPORT", "report")]:
        monkeypatch.setenv(env, f"https://discord.com/api/webhooks/{cat}")
    # ⚡當沖不建 KEY：維持現有 DISCORD_WEBHOOK_URL（_capture 已設 https://main）
    st = _stats()
    for cat in ("daytrade", "watch", "big", "rebound", "overnight", "report"):
        assert live.dc_send("訊息", st, category=cat)
    assert [u for _t, _n, u in sent] == ["https://discord.com/api/webhooks/main"] + [f"https://discord.com/api/webhooks/{c}" for c in
                                         ("watch", "big", "rebound", "overnight", "report")]
    assert len(sent) == 6 and st["sent"] == 6  # 不重複推
    # 2026-12-24：送進專屬頻道不加【分類】重複標籤，備援 ⚡ 才加
    assert sent[0][0] == "訊息" and sent[1][0] == "訊息" and sent[1][1] == "⭐我的追蹤"


def test_event_inference(monkeypatch):
    sent = _capture(monkeypatch)
    monkeypatch.setenv("DISCORD_WEBHOOK_BIG", "https://discord.com/api/webhooks/big")
    monkeypatch.setenv("DISCORD_WEBHOOK_OVERNIGHT", "https://discord.com/api/webhooks/on")
    st = _stats()
    live.dc_send("💥 大單打入", st, event="flow")
    live.dc_send("🌙 隔日沖點位進場", st, event="overnight")
    live.dc_send("📈 盤中反彈訊號（初步反彈）", st)          # 未建反彈 secret → ⚡當沖(URL) 帶標籤
    live.dc_send("📡 即時監控啟動：10 檔", st)
    assert [u for _t, _n, u in sent] == ["https://discord.com/api/webhooks/big", "https://discord.com/api/webhooks/on", "https://discord.com/api/webhooks/main", "https://discord.com/api/webhooks/main"]
    assert sent[2][0].startswith("【📈反彈訊號】") and sent[3][0].startswith("【📋盤前盤後】")


def test_legacy_webhooks_reused(monkeypatch):
    """舊 KEY/WATCH 路由已移除：KEY 不再被讀，當沖/大單/隔日沖 fallback URL、追蹤進 ALERTS。"""
    sent = _capture(monkeypatch)
    monkeypatch.setenv("DISCORD_WEBHOOK_KEY", "https://discord.com/api/webhooks/key")
    monkeypatch.setenv("DISCORD_WEBHOOK_ALERTS", "https://discord.com/api/webhooks/alerts")
    st = _stats()
    live.dc_send("🎯 進場", st, event="candidate_entry")
    live.dc_send("🔥 大單連買", st, event="streak")
    live.dc_send("🌙 隔日沖", st, event="overnight")
    live.dc_send("🔔 2454 到價", st, category="watch")
    assert [u for _t, _n, u in sent] == ["https://discord.com/api/webhooks/main", "https://discord.com/api/webhooks/main", "https://discord.com/api/webhooks/main", "https://discord.com/api/webhooks/alerts"]
    assert len(sent) == 4  # 舊 key 重複推已取消


def test_category_channel_fallback(monkeypatch):
    sent = []
    def fake(text, username=None, url=None):
        if url == "https://discord.com/api/webhooks/alerts":
            raise RuntimeError("404")
        sent.append((text, username, url))
        return True
    monkeypatch.setattr(live.output, "post_discord", fake)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.com/api/webhooks/main")
    monkeypatch.setenv("DISCORD_WEBHOOK_ALERTS", "https://discord.com/api/webhooks/alerts")
    st = _stats()
    assert live.dc_send("🔔 2454 到價", st, category="watch") is True
    assert len(sent) == 1 and sent[0][2] == "https://discord.com/api/webhooks/main" and "改送⚡當沖頻道" in sent[0][0]
    assert st["alerts_fallback"] == 1 and st["sent"] == 1


def test_no_webhook_skips(monkeypatch):
    sent = _capture(monkeypatch)
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    st = _stats()
    assert live.dc_send("🎯 進場", st, category="daytrade") is False
    assert sent == [] and st["dc_skipped"] == 1


def test_route_labels():
    assert [output.DC_CATEGORIES[c][0] for c in
            ("daytrade", "watch", "big", "rebound", "overnight", "report")] == \
        ["⚡當沖", "⭐我的追蹤", "💥大單訊號", "📈反彈訊號", "🌙隔日沖", "📋盤前盤後"]


def test_webhook_only_even_with_bot_token(monkeypatch):
    """改回 webhook 推送（2026-12-23）：就算有 bot token 也不機器人直推，一律走 webhook url。"""
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "tok")
    seen = []
    class _Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
    def fake_urlopen(req, timeout=None):
        seen.append(req.full_url)
        return _Resp()
    monkeypatch.setattr(output.urllib.request, "urlopen", fake_urlopen)
    assert output.post_discord("hi", url="https://discord.com/api/webhooks/big-hook", category="big") is True
    assert seen == ["https://discord.com/api/webhooks/big-hook"]


def test_no_webhook_no_bot_fallback(monkeypatch):
    """沒 webhook 就不送（bot token 不當備援）；send_discord 回 False。"""
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "tok")
    for e in ("DISCORD_WEBHOOK_BIG", "DISCORD_WEBHOOK_KEY", "DISCORD_WEBHOOK_URL"):
        monkeypatch.delenv(e, raising=False)
    try:
        output.post_discord("hi", category="big")
        raise AssertionError("should raise")
    except RuntimeError:
        pass


def test_daytrade_url_maintained_report_new_no_key(monkeypatch):
    """不折騰定版：沒 KEY 時 ⚡當沖用維持的 URL；📋盤前盤後用新建 REPORT，沒 REPORT 備援 URL 帶標籤。"""
    sent = _capture(monkeypatch)  # URL=https://main（⚡當沖），無 KEY/REPORT
    st = _stats()
    live.dc_send("🎯 進場", st, category="daytrade")
    live.dc_send("📋 盤前報告", st, category="report")
    assert [u for _t, _n, u in sent] == ["https://discord.com/api/webhooks/main", "https://discord.com/api/webhooks/main"]
    assert sent[1][0].startswith("【📋盤前盤後】")
    monkeypatch.setenv("DISCORD_WEBHOOK_REPORT", "https://discord.com/api/webhooks/report")
    live.dc_send("📋 盤前報告", st, category="report")
    live.dc_send("🎯 進場", st, category="daytrade")
    assert [u for _t, _n, u in sent[2:]] == ["https://discord.com/api/webhooks/report", "https://discord.com/api/webhooks/main"]
    assert not sent[2][0].startswith("【")   # 專屬頻道不加標籤；備援（sent[1]）才加


def test_division_bot_management_webhook_push_only():
    """分工定版防回歸：bot token 只在 discord_rename 管理，推播程式不讀 token、不機器人發訊息。"""
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    push_files = ["daytrade/dt/output.py", "daytrade/dt/live.py",
                  "daytrade/run.py", "daytrade/selfcheck.py"]
    for rel in push_files:
        src = (root / rel).read_text(encoding="utf-8")
        assert 'environ.get("DISCORD_BOT_TOKEN"' not in src and 'environ["DISCORD_BOT_TOKEN"]' not in src, rel
        assert "/messages" not in src or "webhook" in src.lower(), rel
    rename_src = (root / "discord_rename.py").read_text(encoding="utf-8")
    assert "DISCORD_BOT_TOKEN" in rename_src
    send_tests_src = rename_src.split("def send_tests", 1)[1].split("\ndef main", 1)[0]
    assert "api/webhooks/" in send_tests_src  # 測試只發 webhook
    assert "Bot {" not in send_tests_src and 'f"Bot ' not in send_tests_src  # 測試不機器人直發
