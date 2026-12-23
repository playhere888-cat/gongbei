#!/usr/bin/env python3
"""用 Discord Bot token 代改公杯伺服器頻道名＋排序（GitHub Actions 手動觸發）。

Token 只從環境變數 DISCORD_BOT_TOKEN 讀（GitHub Actions secret），
不寫入檔案、不印出。改名清單（2026-12-23 定版）：
  追蹤* -> ⭐-我的追蹤 / 一般 -> ⚡-當沖 / 大單 -> 💥-大單訊號
  反彈 -> 📈-反彈訊號 / 隔日沖 -> 🌙-隔日沖 / 缺 📋-盤前盤後 則新建

頻道調整（2026-12-23 12:45 使用者截圖定版）：
  📋-盤前盤後 移進 ⚡-當沖 所在分類，排 🌙-隔日沖 之後：
  ⚡-當沖 -> 💥-大單訊號 -> 📈-反彈訊號 -> 🌙-隔日沖 -> 📋-盤前盤後 連續。
  刪除語音頻道「一般」（type=2）；其「語音頻道」分類變空則一併刪除。
彩球是另外的專案、⭐-我的追蹤 在個股追蹤通知分類：兩者不動。
已搬好/已刪則跳過（冪等，可重跑）。最後對六分類頻道各發一則「測試」訊息
（機器人直發；webhook env 有設定時一併測 webhook，不印出網址）。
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
SEQUENCE = ["⚡-當沖", "💥-大單訊號", "📈-反彈訊號",
            "🌙-隔日沖", "📋-盤前盤後"]  # ⚡ 所在分類內的連續順序
PROTECTED = ("⭐-我的追蹤",)  # 不動；彩球（另外專案）以關鍵字判斷不動
PROTECTED_KEYWORD = "彩球"
DELETE_VOICE_NAME = "一般"  # 只刪 type=2 且名為「一般」的語音頻道
DELETE_EMPTY_CATEGORY_KEYWORD = "語音頻道"
# 六分類頻道 -> webhook env（workflow 有帶才測 webhook；沒帶只測機器人直發）
WEBHOOK_ENV = {
    "⭐-我的追蹤": "DISCORD_WEBHOOK_ALERTS",
    "⚡-當沖": "DISCORD_WEBHOOK_URL",
    "💥-大單訊號": "DISCORD_WEBHOOK_BIG",
    "📈-反彈訊號": "DISCORD_WEBHOOK_REBOUND",
    "🌙-隔日沖": "DISCORD_WEBHOOK_OVERNIGHT",
    "📋-盤前盤後": "DISCORD_WEBHOOK_REPORT",
}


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


def _is_protected(c):
    return c["name"] in PROTECTED or PROTECTED_KEYWORD in c["name"]


def display_tree(channels):
    """頻道樹文字：無分類頻道先，再依分類 position 列子頻道。供 log。"""
    def label(c):
        icon = {0: "#", 2: "🔊"}.get(c.get("type"), f"[type{c.get('type')}]")
        return f"{icon} {c['name']}"
    lines = []
    loose = sorted((c for c in channels
                    if c.get("type") != 4 and not c.get("parent_id")),
                   key=lambda c: (_pos(c), str(c["id"])))
    lines += [label(c) for c in loose]
    cats = sorted((c for c in channels if c.get("type") == 4),
                  key=lambda c: (_pos(c), str(c["id"])))
    for cat in cats:
        lines.append(f"[分類] {cat['name']}")
        kids = sorted((c for c in channels
                       if c.get("type") != 4 and c.get("parent_id") == cat["id"]),
                      key=lambda c: (_pos(c), str(c["id"])))
        lines += [f"  {label(c)}" for c in kids]
    return "\n".join(lines)


def plan_layout(channels):
    """回傳 (moves, deletes, notes)。純函數供測試。

    moves=[(channel, new_parent_id, new_position)]：把 📋-盤前盤後 跨分類
    移進 ⚡-當沖 所在分類，分類內排 SEQUENCE 連續順序（其餘同分類頻道
    保持相對順序排後）。只有 📋 跨分類；💥/📈/🌙 若不在該分類只回報不搬。
    deletes=[channel,...]：語音「一般」(type=2) 先刪，其「語音頻道」分類
    刪後變空（或本來就空）再刪分類；分類內還有其他頻道則保留分類。
    彩球、⭐-我的追蹤 不動（不進 moves/deletes）。已完成則全空（冪等）。
    """
    notes = []
    # --- 刪除計畫：語音「一般」＋變空的「語音頻道」分類 ---
    voices = [c for c in channels
              if c.get("type") == 2 and c["name"] == DELETE_VOICE_NAME]
    delete_ids = {c["id"] for c in voices}
    deletes = list(voices)
    for cat in channels:
        if cat.get("type") != 4 or DELETE_EMPTY_CATEGORY_KEYWORD not in cat["name"]:
            continue
        remaining = [c for c in channels
                     if c.get("type") != 4 and c.get("parent_id") == cat["id"]
                     and c["id"] not in delete_ids]
        if remaining:
            notes.append(f"分類「{cat['name']}」內還有 {[c['name'] for c in remaining]}，"
                         "保留分類只刪語音頻道")
        else:
            deletes.append(cat)
            delete_ids.add(cat["id"])
            notes.append(f"分類「{cat['name']}」刪語音頻道後變空，一併刪除")
    if not voices:
        notes.append("語音頻道「一般」不存在（已刪或本來沒有），跳過")

    # --- 搬移/排序計畫：📋 進 ⚡ 分類排 SEQUENCE ---
    by_name = {}
    for c in channels:
        if c.get("type") == 0 and c["name"] in SEQUENCE and c["name"] not in by_name:
            by_name[c["name"]] = c
    anchor = by_name.get(SEQUENCE[0])
    if anchor is None:
        return [], deletes, notes + [f"找不到 {SEQUENCE[0]}，未搬移/排序"]
    target_parent = anchor.get("parent_id")

    desired = []
    for name in SEQUENCE:
        c = by_name.get(name)
        if c is None:
            notes.append(f"排序略過缺失頻道：{name}")
        elif name == CREATE_IF_MISSING or c.get("parent_id") == target_parent:
            desired.append(c)  # 📋 可跨分類搬入，其餘須已在分類內
        else:
            notes.append(f"{name} 不在 ⚡ 分類，未跨分類搬動（只搬 📋）")

    siblings = sorted((c for c in channels
                       if c.get("type") != 4
                       and c.get("parent_id") == target_parent
                       and c["id"] not in delete_ids
                       and not _is_protected(c)),
                      key=lambda c: (_pos(c), str(c["id"])))
    desired_ids = {c["id"] for c in desired}
    rest = [c for c in siblings if c["id"] not in desired_ids]
    desired_seq = desired + rest
    if [c["id"] for c in siblings] == [c["id"] for c in desired_seq]:
        notes.append("📋 已在 ⚡ 分類且順序正確，不需搬移")
        return [], deletes, notes
    moves = [(c, target_parent, i) for i, c in enumerate(desired_seq)
             if c.get("parent_id") != target_parent or _pos(c) != i]
    for c, parent, pos in moves:
        if c.get("parent_id") != target_parent:
            notes.append(f"跨分類搬移 {c['name']} -> ⚡ 所在分類 position {pos}")
    notes.append("彩球、⭐-我的追蹤 不動")
    return moves, deletes, notes

def send_tests(channels, token):
    """六分類頻道各發一則測試：機器人直發必測，webhook env 有值再測 webhook。
    回傳失敗數。webhook 網址不印出。"""
    failed = 0
    by_name = {c["name"]: c for c in channels if c.get("type") == 0}
    for name, env in WEBHOOK_ENV.items():
        # 每頻道獨立容錯：單一頻道/webhook 出錯只標記該頻道失敗，
        # 不中斷後面頻道（曾因 BIG webhook 值無效丟 ValueError 整支崩潰）。
        try:
            c = by_name.get(name)
            if c is None:
                print(f"測試 {name}：頻道不存在，跳過")
                failed += 1
                continue
            try:
                s, _ = call("POST", f"/channels/{c['id']}/messages", token,
                            {"content": f"🧪 測試：公杯會分類推播測試（{name}）"})
                print(f"測試 {name} 機器人直發：HTTP {s}")
                failed += s not in (200, 201)
            except Exception as e:  # 連線層錯誤等，不中斷
                print(f"測試 {name} 機器人直發：失敗（{type(e).__name__}）")
                failed += 1
            url = os.environ.get(env, "").strip()
            if not url:
                print(f"測試 {name} webhook（{env}）：env 未帶入，略過")
            elif not url.startswith(("https://discord.com/api/webhooks/",
                                     "https://discordapp.com/api/webhooks/")):
                # 值無效（貼錯/截斷/非 webhook 網址）：標記失敗，不送、不崩潰、不印值
                print(f"測試 {name} webhook（{env}）：值無效（非 Discord webhook 網址），標記失敗")
                failed += 1
            else:
                try:
                    req = urllib.request.Request(
                        url, method="POST",
                        data=json.dumps(
                            {"content": f"🧪 測試：公杯會 webhook 推播測試（{name}）"}
                        ).encode(),
                        headers={"Content-Type": "application/json",
                                 "User-Agent": "gongbei-discord-bot (rename, 1.1)"})
                    with urllib.request.urlopen(req, timeout=30) as r:
                        print(f"測試 {name} webhook（{env}）：HTTP {r.status}")
                        failed += r.status not in (200, 204)
                except urllib.error.HTTPError as e:
                    print(f"測試 {name} webhook（{env}）：HTTP {e.code}")
                    failed += 1
                except Exception as e:  # URLError/ValueError/Timeout 等
                    print(f"測試 {name} webhook（{env}）：失敗（{type(e).__name__}）")
                    failed += 1
        except Exception as e:  # 最外層保險，確保六頻道都測到
            print(f"測試 {name}：未預期錯誤（{type(e).__name__}），標記失敗續測")
            failed += 1
        time.sleep(1)
    print(f"六分類測試完成：失敗 {failed} 項")
    return failed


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
        # 新建在 ⚡-當沖 所在分類（或其改名前身），排序才連續；不要建進 ⭐ 分類
        renamed_to = {c["id"]: t for c, t in renames}
        parent = next((c.get("parent_id") for c in channels
                       if c.get("type") == 0
                       and (c["name"] == "⚡-當沖" or renamed_to.get(c["id"]) == "⚡-當沖")),
                      None)
        body = {"name": create, "type": 0}
        if parent:
            body["parent_id"] = parent
        s, _ = call("POST", f"/guilds/{guild['id']}/channels", token, body)
        print(f"新建 {create}：HTTP {s}")
        failed += s not in (200, 201)

    # 調整：重讀頻道（改名/新建後），log 調整前樹 -> 搬移/刪除 -> 調整後樹
    s, chans = call("GET", f"/guilds/{guild['id']}/channels", token)
    if s != 200:
        print(f"調整前重讀頻道失敗 HTTP {s}")
        return 1
    print("調整前頻道樹:\n" + display_tree(chans))
    moves, deletes, notes = plan_layout(chans)
    for n in notes:
        print("調整註記：", n)
    if not moves and not deletes:
        print("已是目標狀態，不需調整")
    for c, parent, new_pos in moves:
        body = {"parent_id": parent, "position": new_pos, "lock_permissions": False}
        s, _ = call("PATCH", f"/channels/{c['id']}", token, body)
        print(f"搬移/排序 {c['name']}：parent {c.get('parent_id')} -> {parent}，"
              f"position {_pos(c)} -> {new_pos}，HTTP {s}")
        failed += s != 200
        time.sleep(1)
    for c in deletes:
        kind = "分類" if c.get("type") == 4 else "語音頻道"
        s, _ = call("DELETE", f"/channels/{c['id']}", token)
        print(f"刪除{kind} {c['name']}：HTTP {s}")
        failed += s != 200
        time.sleep(1)
    s, chans = call("GET", f"/guilds/{guild['id']}/channels", token)
    if s == 200:
        print("調整後頻道樹:\n" + display_tree(chans))
        failed += send_tests(chans, token)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
