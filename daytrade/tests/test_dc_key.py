from dt import live


def _stats():
    return {"polls": 0, "fail": 0, "sent": 0, "dc_skipped": 0, "dc_fail": 0}


def test_key_channel(monkeypatch):
    sent = []
    monkeypatch.setattr(live.output, "post_discord", lambda text, username=None, url=None: sent.append((username, url)) or True)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://main")
    monkeypatch.setenv("DISCORD_WEBHOOK_KEY", "https://key")
    st = _stats()
    live.dc_send("📈 選股", st, key=True)
    live.dc_send("大額成交", st)
    assert ("重點訊號", "https://key") in sent and len(sent) == 3
    assert st["key_sent"] == 1 and st["sent"] == 2


def test_alerts_channel_fallback(monkeypatch):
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
    assert len(sent) == 1 and sent[0][2] is None and "改送一般頻道" in sent[0][0]
    assert st["alerts_fallback"] == 1 and st["sent"] == 1


def test_key_channel_unset(monkeypatch):
    sent = []
    monkeypatch.setattr(live.output, "post_discord", lambda text, username=None, url=None: sent.append(url) or True)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://main")
    monkeypatch.delenv("DISCORD_WEBHOOK_KEY", raising=False)
    st = _stats()
    live.dc_send("📈 選股", st, key=True)
    assert sent == [None] and "key_sent" not in st
