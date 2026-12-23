# Discord 台股通知分類（2026-12-23 定版）

只分 6 類，不再細分。每則只進一個頻道（舊「重點頻道重複推」已取消），訊息開頭帶分類標籤。

| 頻道（建議名） | 放什麼 | 通知建議 |
|---|---|---|
| ⭐-我的追蹤 | 追蹤股到價、關鍵價位（R1/R2/P/S1/S2、停損目標） | 開通知 |
| ⚡-當沖 | 當日候選名單、進場/停損/目標/保本、做空候選、竭盡缺口、盤中選股、收盤出場 | 開通知 |
| 🌙-隔日沖 | 隔日沖名單、點位進場、隔日出場、夜盤避險提示 | 開通知 |
| 💥-大單訊號 | 大單打入、大單連買連賣（大額成交/掛單牆目前不推、只顯示網站） | 靜音，盤中想看再開 |
| 📈-反彈訊號 | 大盤大跌後反彈分級（初步/強勢/接近翻紅，每級每天一次） | 靜音 |
| 📋-盤前盤後 | 盤前報告、監控啟動/結束/異常、訊號結果、系統自檢、診斷 | 靜音 |

不另開：波段、籌碼、新聞、每檔股票頻道——都進網站看，避免複雜。

## 不折騰定版（2026-12-23 12:51 使用者）
⚡-當沖 維持現有 `DISCORD_WEBHOOK_URL`（原舊一般 webhook 就綁在現 ⚡ 頻道），
**不建 KEY、不換 URL**（程式 KEY 若有可優先，但不要求、沒 KEY 不算缺）。
📋-盤前盤後 是新頻道，用新的 `DISCORD_WEBHOOK_REPORT`；沒設 REPORT 前備援 URL（⚡）帶【📋盤前盤後】標籤不漏。

| Secret | 頻道 | 狀態 |
|---|---|---|
| `DISCORD_WEBHOOK_ALERTS` | ⭐-我的追蹤 | 已有 |
| `DISCORD_WEBHOOK_URL` | ⚡-當沖（維持不換） | 已有 |
| `DISCORD_WEBHOOK_BIG` | 💥-大單訊號 | 已建（2026-12-23） |
| `DISCORD_WEBHOOK_REBOUND` | 📈-反彈訊號 | 已建（2026-12-23） |
| `DISCORD_WEBHOOK_OVERNIGHT` | 🌙-隔日沖 | 已建（2026-12-23） |
| `DISCORD_WEBHOOK_REPORT` | 📋-盤前盤後（新建） | 已建，六分類測試全通（2026-12-23 14:04） |


## 改回 webhook 推送（2026-12-23 使用者定版）
通知一律走各分類 webhook，程式不讀 `DISCORD_BOT_TOKEN`、不機器人直推。
bot token 只保留給 `discord_rename.py`（改頻道名/排序，workflow `discord-rename`）。
live/dt/night/selfcheck 四個 workflow 不需要、也不要加 `DISCORD_BOT_TOKEN` env。

### workflow 補 env 行（平台擋程式代推 workflow 檔，需在 GitHub 網頁編輯、commit 到 main）
每行格式：`DISCORD_WEBHOOK_BIG: ${{ secrets.DISCORD_WEBHOOK_BIG }}`（其餘類推，縮排跟同區塊一致）。
- `.github/workflows/live.yml`（現有 URL/ALERTS/KEY）：加 BIG、REBOUND、OVERNIGHT、REPORT 四行（KEY 行留著無妨，secret 不存在就是空值）
- `.github/workflows/dt.yml`（現有 URL/ALERTS）：加 BIG、REBOUND、OVERNIGHT、REPORT 四行（不用加 KEY）
- `.github/workflows/night.yml`（現有 URL）：加 OVERNIGHT 一行（夜盤避險走 🌙）
- `.github/workflows/selfcheck.yml`（現有 URL）：加 REPORT 一行（系統自檢走 📋，沒加先備援 URL=⚡ 帶標籤）

補齊前不漏：未補 env 的分類先進 ⚡-當沖（URL）帶分類標籤；補好下一輪排程自動分流，不用改程式。

## 頻道排序（2026-12-23 12:45 使用者截圖定版）
📋-盤前盤後 移進 ⚡-當沖 所在分類，排 🌙-隔日沖 之後，分類內連續：
⚡-當沖 → 💥-大單訊號 → 📈-反彈訊號 → 🌙-隔日沖 → 📋-盤前盤後。
語音頻道「一般」刪除；「語音頻道」分類變空一併刪除（分類內還有其他頻道則保留分類）。
彩球是另外的專案、⭐-我的追蹤 在個股追蹤通知分類：兩者不動、不混排。

`discord_rename.py` 已更新：改名/補建後重讀頻道，log 列調整前/後頻道樹，
跨分類搬 📋 用 PATCH channel parent_id＋position，刪語音用 DELETE channel，
冪等可重跑（已搬好/已刪跳過）。最後六分類各發一則 webhook 測試訊息，
只發 webhook、不機器人直發（避免每頻道重複兩則，2026-12-23 使用者截圖糾正）；
改名/排序仍用 bot token。
使用者一步：GitHub repo → Actions → discord-rename → Run workflow，跑完截圖確認。

## 伺服器完整版面設計（2026-12-23 使用者「直接幫我設計」）

分工定版：**機器人（大拇哥）只做頻道管理＋互動客服；webhook 只做六分類推播**，
一頻道一則、不重複。彩球是另外專案分開；⭐-我的追蹤 留在個股追蹤通知分類。

```
（無分類）# 彩球                 ← 另外專案，不動、不混排
📌-公杯會入口（新分類，唯讀面板）
  📢-公告            announcement type 5（社群未開退回文字頻道）
  💌-客服專區        embed 面板＋按鈕，釘選
  👩‍💼-ai客服助理     「我有問題」按鈕，釘選
✌️ 訊號分類（既有分類名不改）
  ⚡-當沖 → 💥-大單訊號 → 📈-反彈訊號 → 🌙-隔日沖 → 📋-盤前盤後
個股追蹤通知
  ⭐-我的追蹤        不動
```

### 權限建議
- 入口三頻道：@everyone 可看＋讀歷史、**不可發言**（發布腳本建頻道時已設
  permission overwrites）；面板按鈕不受發言權限影響，照常可按。
- 訊號五頻道＋⭐：建議同樣唯讀（只有 webhook/機器人發），避免洗版；
  第一版不自動改既有頻道權限，要改再說。
- 機器人身分組需：管理頻道、傳送訊息、嵌入連結、讀取訊息歷史、
  建立私密討論串、在討論串傳送訊息、管理討論串、管理訊息（釘選）。
  不給管理員。Developer Portal → Bot → Privileged Intents 全關即可
  （Interactions 不需要 Message Content Intent）。

### 面板文案與按鈕（程式：discord_rename.py panel_payload）
- 📢-公告：「系統更新、規則調整與重要通知都發在這裡」＋🌐網站、❓FAQ。
  內容更新公告：管理員在 📢 建 webhook 存 GitHub secret
  `DISCORD_WEBHOOK_ANNOUNCE` 後以 webhook 發 embed＋網站連結，
  或重跑 discord-rename 更新釘選公告面板（原地編輯不洗版）。
- 💌-客服專區「🛎️ 公杯會客服中心」：📝客服表單、⭐查我的追蹤、
  ⚡今日候選、📋盤前盤後、❓常見問題 FAQ、💡建議、🚨檢舉、🌐網站。
- 👩‍💼-ai客服助理：「有問題點按鈕開私密討論串」＋💬我有問題、❓FAQ、🌐網站。
- 表單/我有問題/建議/檢舉 → Modal（主題＋詳細）→ 開私密討論串
  （只有提問者與管理員），通知管理員身分組（選填 secret）。
- 查追蹤/候選/盤前盤後/FAQ → ephemeral 私密回覆網站連結＋免責，
  第一版不接即時數據、不接真錢、不下單。

## 客服面板部署（Cloudflare Worker，免費額度）
程式：`worker/gongbei-discord-panel/`（Interactions endpoint，Ed25519 驗簽）。
額度估算：Workers Free 100,000 requests/日（帳號共用、UTC 午夜重置）；
一次按鈕 = 1 request，Modal 開串另 3 次 Discord API subrequest
（免費上限 50/次），預估每日 <100 次，遠低於額度，不需付費、不需 KV。

使用者步驟（secret 只貼進目標服務，不進聊天）：
1. Cloudflare 後台 → Workers & Pages → Create → 連 GitHub repo
   `playhere888-cat/gongbei`，Root directory 填 `worker/gongbei-discord-panel`，
   Deploy。直達：https://dash.cloudflare.com/?to=/:account/workers-and-pages
2. 該 Worker → Settings → Variables and Secrets，新增三個 Secret：
   `DISCORD_BOT_TOKEN`（機器人頁權杖，與 GitHub secret 同一串）、
   `DISCORD_PUBLIC_KEY` 與 `DISCORD_APPLICATION_ID`
   （Developer Portal → 應用程式「大拇哥」→ General Information 頁複製，
   這兩個不是秘密但一樣只貼後台）。選填 `DISCORD_ADMIN_ROLE_ID`
   （伺服器設定 → 身分組 → 管理員身分組右鍵複製 ID，需先開開發者模式）。
   Developer Portal：https://discord.com/developers/applications
3. 複製 Worker 網址（`https://gongbei-discord-panel.<帳號>.workers.dev`），
   貼到 Developer Portal →「大拇哥」→ General Information →
   **Interactions Endpoint URL** → Save（Discord 會送 PING 驗證，
   Worker 驗簽通過才存得起來；存不起來先查 PUBLIC_KEY 是否貼錯）。
4. GitHub → Actions → discord-rename → Run workflow 發面板：
   https://github.com/playhere888-cat/gongbei/actions/workflows/discord-rename.yml
   跑完入口三頻道各有一則釘選面板；重跑原地更新不洗版。
5. 實測：💌-客服專區 按 📝客服表單 送出 → 應開私密討論串；
   ❓FAQ 應私密回覆。按鈕沒反應先查步驟 2/3。

未部署 Worker 前面板按鈕按了會顯示互動失敗（面板本身可先發）；
真正能按 = Worker 已部署＋三 secret 填好＋Endpoint URL 存檔成功。
