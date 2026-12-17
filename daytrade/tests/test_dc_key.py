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


def test_key_channel_unset(monkeypatch):
    sent = []
    monkeypatch.setattr(live.output, "post_discord", lambda text, username=None, url=None: sent.append(url) or True)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://main")
    monkeypatch.delenv("DISCORD_WEBHOOK_KEY", raising=False)
    st = _stats()
    live.dc_send("📈 選股", st, key=True)
    assert sent == [None] and "key_sent" not in st
