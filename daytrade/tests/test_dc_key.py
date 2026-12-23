"""Discord 分類路由（2026-12-23）：6 類、每則只送一個頻道、未建新頻道先沿用舊 webhook。"""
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
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://main")
    return sent


def test_six_categories_route_once(monkeypatch):
    sent = _capture(monkeypatch)
    for env, cat in [("DISCORD_WEBHOOK_DAYTRADE", "daytrade"), ("DISCORD_WEBHOOK_ALERTS", "watch"),
                     ("DISCORD_WEBHOOK_BIG", "big"), ("DISCORD_WEBHOOK_REBOUND", "rebound"),
                     ("DISCORD_WEBHOOK_OVERNIGHT", "overnight"), ("DISCORD_WEBHOOK_REPORT", "report")]:
        monkeypatch.setenv(env, f"https://{cat}")
    st = _stats()
    for cat in ("daytrade", "watch", "big", "rebound", "overnight", "report"):
        assert live.dc_send("訊息", st, category=cat)
    assert [u for _t, _n, u in sent] == [f"https://{c}" for c in
                                         ("daytrade", "watch", "big", "rebound", "overnight", "report")]
    assert len(sent) == 6 and st["sent"] == 6  # 不重複推
    assert sent[0][0].startswith("【⚡當沖】") and sent[1][1] == "⭐我的追蹤"


def test_event_inference(monkeypatch):
    sent = _capture(monkeypatch)
    monkeypatch.setenv("DISCORD_WEBHOOK_BIG", "https://big")
    monkeypatch.setenv("DISCORD_WEBHOOK_OVERNIGHT", "https://on")
    st = _stats()
    live.dc_send("💥 大單打入", st, event="flow")
    live.dc_send("🌙 隔日沖點位進場", st, event="overnight")
    live.dc_send("📈 盤中反彈訊號（初步反彈）", st)          # 未建反彈頻道 → 一般頻道帶標籤
    live.dc_send("📡 即時監控啟動：10 檔", st)
    assert [u for _t, _n, u in sent] == ["https://big", "https://on", "https://main", "https://main"]
    assert sent[2][0].startswith("【📈反彈訊號】") and sent[3][0].startswith("【📋盤前盤後】")


def test_legacy_webhooks_reused(monkeypatch):
    """新 secret 未填：當沖/大單/隔日沖沿用舊重點頻道、我的追蹤沿用到價頻道、其餘一般頻道。"""
    sent = _capture(monkeypatch)
    monkeypatch.setenv("DISCORD_WEBHOOK_KEY", "https://key")
    monkeypatch.setenv("DISCORD_WEBHOOK_ALERTS", "https://alerts")
    st = _stats()
    live.dc_send("🎯 進場", st, event="candidate_entry")
    live.dc_send("🔥 大單連買", st, event="streak")
    live.dc_send("🌙 隔日沖", st, event="overnight")
    live.dc_send("🔔 2454 到價", st, alerts=True)
    assert [u for _t, _n, u in sent] == ["https://key", "https://key", "https://key", "https://alerts"]
    assert len(sent) == 4  # 舊 key 重複推已取消


def test_category_channel_fallback(monkeypatch):
    sent = []
    def fake(text, username=None, url=None):
        if url == "https://alerts":
            raise RuntimeError("404")
        sent.append((text, username, url))
        return True
    monkeypatch.setattr(live.output, "post_discord", fake)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://main")
    monkeypatch.setenv("DISCORD_WEBHOOK_ALERTS", "https://alerts")
    st = _stats()
    assert live.dc_send("🔔 2454 到價", st, alerts=True) is True
    assert len(sent) == 1 and sent[0][2] == "https://main" and "改送一般頻道" in sent[0][0]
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
    assert output.post_discord("hi", url="https://big-hook", category="big") is True
    assert seen == ["https://big-hook"]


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
