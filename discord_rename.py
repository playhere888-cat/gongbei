#!/usr/bin/env python3
"""用 Discord Bot token 代改公杯伺服器頻道名＋排序（GitHub Actions 手動觸發）。

Token 只從環境變數 DISCORD_BOT_TOKEN 讀（GitHub Actions secret），
不寫入檔案、不印出。改名清單（2026-12-23 定版）：
  追蹤* -> ⭐-我的追蹤 / 一般 -> ⚡-當沖 / 大單 -> 💥-大單訊號
  反彈 -> 📈-反彈訊號 / 隔日沖 -> 🌙-隔日沖 / 缺 📋-盤前盤後 則新建

排序（2026-12-23 使用者定版）：公杯會 6 頻道連續排
  ⭐-我的追蹤 -> ⚡-當沖 -> 💥-大單訊號 -> 📈-反彈訊號
  -> 🌙-隔日沖 -> 📋-盤前盤後
彩球是另外的專案：不改名、不刪；與公杯頻道同分類時排在 6 個之後，
不同分類時不跨分類搬動，只在 log 回報。已是目標名/順序則跳過（冪等，可重跑）。
通知推送走 webhook，本程式不發測試訊息。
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
ORDER = ["⭐-我的追蹤", "⚡-當沖", "💥-大單訊號",
         "📈-反彈訊號", "🌙-隔日沖", "📋-盤前盤後"]
AFTER_KEYWORD = "彩球"  # 另外的專案：同分類排公杯 6 頻道之後，不改名不刪


def call(method, path, token, body=None):
    req = urllib.request.Request(
        API + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Authorization": f"Bot {token}",
            "Content-Type": "application/json",
            "User-Agent": "gongbei-discord-bot (rename, 1.1)",
            "X-Audit-Log-Reason": "gongbei channel rename/order 2026-12-23",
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


def _pos(c):
    return c.get("position", 0)


def display_order(channels):
    """依 Discord 顯示順序回傳文字頻道名：無分類先，再依分類 position。"""
    cats = sorted((c for c in channels if c.get("type") == 4),
                  key=lambda c: (_pos(c), str(c["id"])))
    cat_rank = {c["id"]: i + 1 for i, c in enumerate(cats)}
    texts = [c for c in channels if c.get("type") == 0]
    texts.sort(key=lambda c: (cat_rank.get(c.get("parent_id"), 0),
                              _pos(c), str(c["id"])))
    return [c["name"] for c in texts]


def plan_order(channels):
    """回傳 (moves, notes)：moves=[(channel, new_position)]。純函數供測試。

    只調整同分類內的 position，不跨分類搬頻道：
    - 公杯 6 頻道同分類：排成 ORDER 連續順序，彩球同分類排其後，
      分類內其他頻道保持相對順序排在最後。
    - 6 頻道分散不同分類：只排含最多公杯頻道的分類，其餘在 notes 回報。
    - 彩球不同分類：不動，notes 回報（彩球是另外的專案）。
    """
    notes = []
    by_name = {}
    for c in channels:
        if c.get("type") == 0 and c["name"] in ORDER and c["name"] not in by_name:
            by_name[c["name"]] = c
    targets = [by_name[n] for n in ORDER if n in by_name]
    missing = [n for n in ORDER if n not in by_name]
    if missing:
        notes.append(f"排序略過缺失頻道：{missing}")
    if not targets:
        return [], notes + ["找不到公杯 6 頻道，未排序"]

    # 主分類 = 含最多公杯頻道的 parent_id（平手取 ⭐ 所在分類）
    counts = {}
    for c in targets:
        counts[c.get("parent_id")] = counts.get(c.get("parent_id"), 0) + 1
    star_parent = by_name[ORDER[0]].get("parent_id") if ORDER[0] in by_name else None
    main_parent = max(counts, key=lambda p: (counts[p], p == star_parent))
    in_main = [c for c in targets if c.get("parent_id") == main_parent]
    outside = [c["name"] for c in targets if c.get("parent_id") != main_parent]
    if outside:
        notes.append(f"不同分類未跨分類搬動：{outside}（只排主分類內順序）")

    siblings = [c for c in channels
                if c.get("type") != 4 and c.get("parent_id") == main_parent]
    after = [c for c in siblings
             if c.get("type") == 0 and AFTER_KEYWORD in c["name"]
             and c["name"] not in ORDER]
    after.sort(key=lambda c: (_pos(c), str(c["id"])))
    chosen_ids = {c["id"] for c in in_main + after}
    rest = sorted((c for c in siblings if c["id"] not in chosen_ids),
                  key=lambda c: (_pos(c), str(c["id"])))
    desired = in_main + after + rest

    # 彩球不在主分類：不跨分類搬，只回報
    stray = [c["name"] for c in channels
             if c.get("type") == 0 and AFTER_KEYWORD in c["name"]
             and c.get("parent_id") != main_parent]
    if stray:
        notes.append(f"彩球在不同分類，未搬動：{stray}（另外的專案，不與公杯混排）")
    elif after:
        notes.append(f"彩球同分類，排在公杯 6 頻道之後：{[c['name'] for c in after]}")

    moves = [(c, i) for i, c in enumerate(desired) if _pos(c) != i]
    return moves, notes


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
    # 找含目標頻道關鍵字的伺服器（公杯）
    chosen = None
    for g in guilds:
        s, chans = call("GET", f"/guilds/{g['id']}/channels", token)
        if s != 200:
            print(f"伺服器 {g.get('name')} 頻道讀取失敗 HTTP {s}（權限不足？需管理頻道）")
            continue
        hits = sum(1 for c in chans if any(k in c["name"] for keys, _ in RENAME for k in keys))
        print(f"伺服器 {g.get('name')}：文字頻道 {display_order(chans)}")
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
        # 新建在其他公杯頻道同一分類，排序才連續
        parent = next((c.get("parent_id") for c in channels
                       if c.get("type") == 0 and c["name"] in TARGETS), None)
        body = {"name": create, "type": 0}
        if parent:
            body["parent_id"] = parent
        s, _ = call("POST", f"/guilds/{guild['id']}/channels", token, body)
        print(f"新建 {create}：HTTP {s}")
        failed += s not in (200, 201)

    # 排序：重讀頻道（改名/新建後），log 排序前 -> PATCH position -> 排序後
    s, chans = call("GET", f"/guilds/{guild['id']}/channels", token)
    if s != 200:
        print(f"排序前重讀頻道失敗 HTTP {s}")
        return 1
    print("排序前：", display_order(chans))
    moves, notes = plan_order(chans)
    for n in notes:
        print("排序註記：", n)
    if not moves:
        print("順序已正確，不需調整")
    for c, new_pos in moves:
        s, _ = call("PATCH", f"/channels/{c['id']}", token, {"position": new_pos})
        print(f"排序 {c['name']}：position {_pos(c)} -> {new_pos}，HTTP {s}")
        failed += s != 200
        time.sleep(1)
    s, chans = call("GET", f"/guilds/{guild['id']}/channels", token)
    if s == 200:
        print("排序後：", display_order(chans))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
