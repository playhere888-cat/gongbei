#!/usr/bin/env python3
"""用 Discord Bot token 代改公杯伺服器頻道名（GitHub Actions 手動觸發）。

Token 只從環境變數 DISCORD_BOT_TOKEN 讀（GitHub Actions secret），
不寫入檔案、不印出。改名清單（2026-12-23 定版）：
  追蹤* -> ⭐-我的追蹤 / 一般 -> ⚡-當沖 / 大單 -> 💥-大單訊號
  反彈 -> 📈-反彈訊號 / 隔日沖 -> 🌙-隔日沖 / 缺 📋-盤前盤後 則新建
  彩球不動。已是目標名則跳過（冪等，可重跑）。
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

API = "https://discord.com/api/v10"
RENAME = [
    (("追蹤",), "⭐-我的追蹤"),
    (("一般",), "⚡-當沖"),
    (("大單",), "💥-大單訊號"),
    (("反彈",), "📈-反彈訊號"),
    (("隔日沖",), "🌙-隔日沖"),
]
CREATE_IF_MISSING = "📋-盤前盤後"
TARGETS = {t for _, t in RENAME} | {CREATE_IF_MISSING}


def call(method, path, token, body=None):
    req = urllib.request.Request(
        API + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Authorization": f"Bot {token}",
            "Content-Type": "application/json",
            "User-Agent": "gongbei-discord-bot (rename, 1.0)",
            "X-Audit-Log-Reason": "gongbei channel rename 2026-12-23",
        },
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                return r.status, json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            raw = e.read()
            if e.code == 429 and attempt < 3:
                wait = json.loads(raw or b"{}").get("retry_after", 2)
                time.sleep(min(float(wait) + 0.5, 30))
                continue
            return e.code, json.loads(raw) if raw else {}
    return 429, {}


def plan(channels):
    """回傳 (renames, create)：renames=[(channel, new_name)]。純函數供測試。"""
    names = {c["name"] for c in channels}
    renames = []
    for keys, target in RENAME:
        if target in names:
            continue
        for c in channels:
            if c.get("type") == 0 and any(k in c["name"] for k in keys) \
                    and c["name"] not in TARGETS:
                renames.append((c, target))
                names.add(target)
                break
    create = CREATE_IF_MISSING if CREATE_IF_MISSING not in names else None
    return renames, create


def main():
    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    if token.lower().startswith("bot "):
        token = token[4:].strip()
    if not token:
        print("缺 DISCORD_BOT_TOKEN secret，先到 repo Settings > Secrets 新增")
        return 2
    status, me = call("GET", "/users/@me", token)
    if status != 200:
        print(f"token 驗證失敗 HTTP {status}：確認貼的是機器人頁重設權杖那串、貼完沒再重設")
        return 1
    print(f"Bot 登入成功：{me.get('username')}")
    status, guilds = call("GET", "/users/@me/guilds", token)
    if status != 200 or not guilds:
        print(f"讀不到伺服器 HTTP {status}：確認 Bot 已用公會安裝授權進公杯伺服器")
        return 1
    # 找含目標頻道關鍵字的伺服器（公杯），找不到就用第一個並列出
    chosen = None
    for g in guilds:
        s, chans = call("GET", f"/guilds/{g['id']}/channels", token)
        if s != 200:
            print(f"伺服器 {g.get('name')} 頻道讀取失敗 HTTP {s}（權限不足？需管理頻道）")
            continue
        hits = sum(1 for c in chans if any(k in c["name"] for keys, _ in RENAME for k in keys))
        print(f"伺服器 {g.get('name')}：文字頻道 {[c['name'] for c in chans if c.get('type') == 0]}")
        if hits >= 3 and chosen is None:
            chosen = (g, chans)
    if chosen is None:
        print("找不到含追蹤/一般/大單等頻道的伺服器，未做任何變更")
        return 1
    guild, channels = chosen
    renames, create = plan(channels)
    failed = 0
    for c, target in renames:
        s, _ = call("PATCH", f"/channels/{c['id']}", token, {"name": target})
        print(f"改名 {c['name']} -> {target}：HTTP {s}")
        failed += s != 200
        time.sleep(1)
    if create:
        s, _ = call("POST", f"/guilds/{guild['id']}/channels", token,
                    {"name": create, "type": 0})
        print(f"新建 {create}：HTTP {s}")
        failed += s not in (200, 201)
    s, chans = call("GET", f"/guilds/{guild['id']}/channels", token)
    if s == 200:
        print("改後頻道：", [c["name"] for c in chans if c.get("type") == 0])
        # 機器人直推測試：6 分類各一則，證明免 webhook 可推送
        for c in chans:
            if c.get("type") == 0 and c["name"] in TARGETS:
                s2, _ = call("POST", f"/channels/{c['id']}/messages", token,
                             {"content": f"✅ 機器人直推測試：{c['name']} 推送正常，免 webhook。"})
                print(f"測試推送 {c['name']}：HTTP {s2}")
                failed += s2 not in (200, 201)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
