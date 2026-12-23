#!/usr/bin/env python3
"""用 Discord Bot token 代改公杯伺服器頻道名＋排序（GitHub Actions 手動觸發）。

分工定版（2026-12-23 使用者「幫我分工」）：機器人「大拇哥」只做頻道管理
（改名、排序、補建、刪語音「一般」、客服面板建置/釘選），不發推播、不發測試訊息；
webhook 只做六分類推播與測試，一頻道一則（本檔 send_tests 只發 webhook）。

Token 只從環境變數 DISCORD_BOT_TOKEN 讀（GitHub Actions secret），
不寫入檔案、不印出。改名清單（2026-12-23 定版）：
  追蹤* -> ⭐-我的追蹤 / 一般 -> ⚡-當沖 / 大單 -> 💥-大單訊號
  反彈 -> 📈-反彈訊號 / 隔日沖 -> 🌙-隔日沖 / 缺 📋-盤前盤後 則新建

頻道調整（2026-12-23 12:45 使用者截圖定版）：
  📋-盤前盤後 移進 ⚡-當沖 所在分類，排 🌙-隔日沖 之後：
  ⚡-當沖 -> 💥-大單訊號 -> 📈-反彈訊號 -> 🌙-隔日沖 -> 📋-盤前盤後 連續。
  刪除語音頻道「一般」（type=2）；其「語音頻道」分類變空則一併刪除。
彩球是另外的專案、⭐-我的追蹤 在個股追蹤通知分類：兩者不動。
已搬好/已刪則跳過（冪等，可重跑）。最後對六分類頻道各發一則 webhook
「測試」訊息（只發 webhook 一則，不機器人直發，避免每頻道重複兩則；
webhook 網址不印出）。改名/排序仍用 bot token。

客服面板（2026-12-23 使用者「直接幫我設計」）：入口分類
「📌-公杯會入口」建/找 📢-公告（announcement type 5，社群未開則退回
文字頻道）/ 💌-客服專區 / 👩‍💼-ai客服助理，發 embed 面板＋按鈕並釘選；
已發面板以釘選訊息標題辨識、原地編輯更新，不重複洗版。按鈕互動由
worker/gongbei-discord-panel（Cloudflare Worker）接，custom_id 前綴 gongbei:。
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
# 六分類頻道 -> webhook env（測試只發 webhook 一則，不機器人直發）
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

# --- 客服面板（入口分類＋公告/客服/AI助理，設計見 DISCORD.md）---
ENTRY_CATEGORY = "📌-公杯會入口"
PANEL_CHANNELS = [  # (頻道名, 優先 type, 面板種類)；公告 type 5 需社群功能
    ("📢-公告", 5, "announce"),
    ("💌-客服專區", 0, "service"),
    ("👩‍💼-ai客服助理", 0, "assistant"),
]
SITE_URL = "https://playhere888-cat.github.io/gongbei/"
# Discord 權限位元（官方 Permissions 文件）
PERM_VIEW_CHANNEL = 1 << 10        # 檢視頻道
PERM_SEND_MESSAGES = 1 << 11       # 傳送訊息
PERM_MANAGE_MESSAGES = 1 << 13     # 管理訊息
PERM_EMBED_LINKS = 1 << 14         # 嵌入連結
PERM_READ_MESSAGE_HISTORY = 1 << 16  # 讀取訊息歷史
PERM_PIN_MESSAGES = 1 << 51        # 釘選訊息（2026-02 起與管理訊息拆分）
# @everyone：可看＋讀歷史，不可發言，面板頻道唯讀。
# 注意：@everyone 的 deny 也會擋住機器人自己（頻道 overwrite 蓋過
# 身分組基本權限），必須另外給機器人 member overwrite allow，
# 否則發布面板 POST /messages 全 HTTP 403（2026-12-23 run #8 根源）。
READONLY_OVERWRITE_ALLOW = str(PERM_VIEW_CHANNEL | PERM_READ_MESSAGE_HISTORY)
READONLY_OVERWRITE_DENY = str(PERM_SEND_MESSAGES)
BOT_PANEL_OVERWRITE_ALLOW = str(
    PERM_VIEW_CHANNEL | PERM_SEND_MESSAGES | PERM_MANAGE_MESSAGES
    | PERM_EMBED_LINKS | PERM_READ_MESSAGE_HISTORY | PERM_PIN_MESSAGES)


def _btn(label, custom_id, style=1, emoji=None):
    b = {"type": 2, "style": style, "label": label, "custom_id": custom_id}
    if emoji:
        b["emoji"] = {"name": emoji}
    return b


def _link_btn(label, url, emoji=None):
    b = {"type": 2, "style": 5, "label": label, "url": url}
    if emoji:
        b["emoji"] = {"name": emoji}
    return b


def panel_payload(kind):
    """面板訊息 payload（embed＋按鈕）。純函數供測試，custom_id 對 Worker。"""
    if kind == "announce":
        return {
            "embeds": [{
                "title": "📢 公杯會公告",
                "description": ("系統更新、規則調整與重要通知都發在這裡。\n"
                                "內容更新公告由管理員以 webhook／機器人發 embed，"
                                "完整數據回網站看。"),
                "color": 0xFEE75C,
                "footer": {"text": "僅供學習與資訊整理，不構成投資建議、不代下單"},
            }],
            "components": [{"type": 1, "components": [
                _link_btn("開啟公杯會網站", SITE_URL, "🌐"),
                _btn("常見問題", "gongbei:faq", 2, "❓"),
            ]}],
        }
    if kind == "assistant":
        return {
            "embeds": [{
                "title": "👩‍💼 AI 客服助理",
                "description": ("有問題點下方按鈕，填寫後系統會開一個只有你與"
                                "管理員看得到的私密討論串。\n"
                                "可以問：網站使用、Discord 通知設定、訊號名詞、"
                                "停損與風控觀念。\n"
                                "請勿在主頻道貼密碼、token 或付款資料。"),
                "color": 0x5865F2,
                "footer": {"text": "主頻道只保留入口；問題與回覆都進私密討論串"},
            }],
            "components": [{"type": 1, "components": [
                _btn("我有問題", "gongbei:question", 1, "💬"),
                _btn("常見問題", "gongbei:faq", 2, "❓"),
                _link_btn("公杯會網站", SITE_URL, "🌐"),
            ]}],
        }
    return {  # service
        "embeds": [{
            "title": "🛎️ 公杯會客服中心",
            "description": ("這個頻道不留對話，需要辦事情請點下面的按鈕；"
                            "表單/建議/檢舉會開私密討論串，管理員在裡面處理。\n"
                            "📝客服表單—最常用。通知沒收到、資料異常、帳號問題\n"
                            "⭐查我的追蹤／⚡今日候選／📋盤前盤後—回網站看即時數據\n"
                            "❓常見問題—私密回覆，不洗版\n"
                            "💡建議／🚨檢舉—開私密討論串通知管理員"),
            "color": 0x5865F2,
            "footer": {"text": "僅供學習與資訊整理，不構成投資建議、不代下單"},
        }],
        "components": [
            {"type": 1, "components": [
                _btn("客服表單", "gongbei:ticket", 1, "📝"),
                _btn("查我的追蹤", "gongbei:watchlist", 2, "⭐"),
                _btn("今日候選", "gongbei:candidates", 2, "⚡"),
            ]},
            {"type": 1, "components": [
                _btn("盤前盤後", "gongbei:report", 2, "📋"),
                _btn("常見問題 FAQ", "gongbei:faq", 2, "❓"),
                _btn("建議", "gongbei:suggest", 3, "💡"),
            ]},
            {"type": 1, "components": [
                _btn("檢舉", "gongbei:report_abuse", 4, "🚨"),
                _link_btn("公杯會網站", SITE_URL, "🌐"),
            ]},
        ],
    }


def find_panel_message(pins, bot_id, title):
    """從釘選清單找本機器人發的同標題面板訊息 id（冪等更新用）。"""
    items = pins.get("items") if isinstance(pins, dict) else pins
    for item in items or []:
        msg = item.get("message", item) if isinstance(item, dict) else {}
        if str(msg.get("author", {}).get("id")) != str(bot_id):
            continue
        if any(e.get("title") == title for e in msg.get("embeds", [])):
            return msg.get("id")
    return None


def _panel_overwrites(guild_id, bot_id, existing=None):
    """面板頻道 permission_overwrites：@everyone 唯讀＋機器人自己可發/釘。

    existing 為頻道現有 overwrites：保留其他身分組/成員的設定，只覆寫
    @everyone（type 0、id=guild_id）與機器人（type 1 member、id=bot_id）
    兩筆（PATCH permission_overwrites 是整組取代，不合併會洗掉別人設定）。
    """
    desired = {
        (str(guild_id), 0): {"id": guild_id, "type": 0,
                             "allow": READONLY_OVERWRITE_ALLOW,
                             "deny": READONLY_OVERWRITE_DENY},
    }
    if bot_id:
        desired[(str(bot_id), 1)] = {"id": bot_id, "type": 1,
                                     "allow": BOT_PANEL_OVERWRITE_ALLOW,
                                     "deny": "0"}
    merged = []
    seen = set()
    for ow in existing or []:
        key = (str(ow.get("id")), ow.get("type"))
        if key in desired:
            if key not in seen:
                merged.append(desired[key])
                seen.add(key)
        else:
            merged.append({"id": ow.get("id"), "type": ow.get("type"),
                           "allow": str(ow.get("allow", "0")),
                           "deny": str(ow.get("deny", "0"))})
    for key, ow in desired.items():
        if key not in seen:
            merged.append(ow)
    return merged


def _overwrites_equal(a, b):
    def norm(items):
        return sorted((str(o.get("id")), o.get("type"),
                       str(o.get("allow", "0")), str(o.get("deny", "0")))
                      for o in items or [])
    return norm(a) == norm(b)


def publish_panels(token, guild, channels, bot_id):
    """建/找入口分類與三面板頻道，發/更新釘選面板。回傳失敗數。"""
    failed = 0
    guild_id = guild["id"]
    by_name = {}
    for c in channels:
        by_name.setdefault(c["name"], c)

    category = by_name.get(ENTRY_CATEGORY)
    if category is None or category.get("type") != 4:
        s, category = call("POST", f"/guilds/{guild_id}/channels", token,
                           {"name": ENTRY_CATEGORY, "type": 4, "position": 0})
        print(f"新建入口分類 {ENTRY_CATEGORY}：HTTP {s}")
        if s not in (200, 201):
            return 1
    parent_id = category["id"]

    for pos, (name, want_type, kind) in enumerate(PANEL_CHANNELS):
        chan = by_name.get(name)
        if chan is None or chan.get("type") not in (0, 5):
            body = {"name": name, "type": want_type, "parent_id": parent_id,
                    "position": pos,
                    "permission_overwrites": _panel_overwrites(guild_id,
                                                               bot_id)}
            s, chan = call("POST", f"/guilds/{guild_id}/channels", token, body)
            if s not in (200, 201) and want_type == 5:
                # 公告頻道需社群功能，未開退回一般文字頻道
                print(f"新建 {name} announcement 失敗 HTTP {s}，退回文字頻道")
                body = dict(body, type=0)
                s, chan = call("POST", f"/guilds/{guild_id}/channels", token, body)
            print(f"新建面板頻道 {name}：HTTP {s}")
            if s not in (200, 201):
                failed += 1
                continue
        else:
            # 既有頻道也要修 overwrite（run #8 已建三頻道只設 @everyone
            # 唯讀、機器人被自己擋住 403）：合併保留其他設定，補機器人
            # member allow；位置/分類不對一併修。已正確則不 PATCH（冪等）。
            overwrites = _panel_overwrites(
                guild_id, bot_id, chan.get("permission_overwrites"))
            if (chan.get("parent_id") != parent_id or _pos(chan) != pos
                    or not _overwrites_equal(
                        overwrites, chan.get("permission_overwrites"))):
                s, _ = call("PATCH", f"/channels/{chan['id']}", token,
                            {"parent_id": parent_id, "position": pos,
                             "lock_permissions": False,
                             "permission_overwrites": overwrites})
                print(f"面板頻道 {name} 修權限/位置（@everyone 唯讀＋"
                      f"機器人可發/釘）：HTTP {s}")
                failed += s != 200

        payload = panel_payload(kind)
        title = payload["embeds"][0]["title"]
        s, pins = call("GET", f"/channels/{chan['id']}/messages/pins", token)
        if s != 200:  # 舊版 pins endpoint 後備
            s, pins = call("GET", f"/channels/{chan['id']}/pins", token)
        msg_id = find_panel_message(pins, bot_id, title) if s == 200 else None
        if msg_id:
            s, _ = call("PATCH", f"/channels/{chan['id']}/messages/{msg_id}",
                        token, payload)
            print(f"更新面板 {name}（原地編輯不洗版）：HTTP {s}")
            failed += s != 200
        else:
            s, msg = call("POST", f"/channels/{chan['id']}/messages",
                          token, payload)
            print(f"發布面板 {name}：HTTP {s}")
            if s not in (200, 201):
                failed += 1
                continue
            s2, _ = call("PUT",
                         f"/channels/{chan['id']}/messages/pins/{msg['id']}",
                         token)
            if s2 not in (200, 204):
                s2, _ = call("PUT", f"/channels/{chan['id']}/pins/{msg['id']}",
                             token)
            print(f"釘選面板 {name}：HTTP {s2}")
            failed += s2 not in (200, 204)
        time.sleep(1)
    print(f"客服面板發布完成：失敗 {failed} 項")
    return failed


def send_tests(channels):
    """六分類頻道各發一則 webhook 測試（只發 webhook，不機器人直發，
    避免每頻道重複兩則；正式推播已定版 webhook）。回傳失敗數，網址不印出。"""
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
        failed += publish_panels(token, guild, chans, me.get("id"))
        failed += send_tests(chans)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
