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

## 現有頻道沿用（不用重建）
- 舊「到價提醒」頻道 → 改名 ⭐-我的追蹤（webhook 不變）
- 舊「重點訊號」頻道 → 改名 ⚡-當沖（webhook 不變）
- 舊一般頻道 → 改名 📋-盤前盤後（webhook 不變）

## 新增 3 個頻道（使用者一步）
在 Discord 各建頻道 → 頻道設定 → 整合 → Webhook → 複製網址，
到 GitHub repo Settings → Secrets and variables → Actions 新增：
- 💥-大單訊號 → `DISCORD_WEBHOOK_BIG`
- 📈-反彈訊號 → `DISCORD_WEBHOOK_REBOUND`
- 🌙-隔日沖 → `DISCORD_WEBHOOK_OVERNIGHT`

未建之前：大單/隔日沖先進 ⚡-當沖、反彈先進 📋-盤前盤後，都帶分類標籤，不會漏。
填好 secret 後下一輪排程自動分流，不用改程式。webhook 網址不要貼聊天。

## 改回 webhook 推送（2026-12-23 使用者定版）
通知一律走各分類 webhook，程式不讀 `DISCORD_BOT_TOKEN`、不機器人直推。
bot token 只保留給 `discord-rename.py`（改頻道名/測試，workflow `discord-rename`）。
live/dt/night/selfcheck 四個 workflow 不需要、也不要加 `DISCORD_BOT_TOKEN` env。

### 使用者步驟（一次做完）
1. Discord 在 💥-大單訊號、📈-反彈訊號、🌙-隔日沖 各建 webhook：
   頻道設定 → 整合 → Webhook → 新增 Webhook → 複製網址（不要貼聊天）。
2. GitHub repo → Settings → Secrets and variables → Actions → New repository secret，依序新增：
   - `DISCORD_WEBHOOK_BIG` = 💥-大單訊號 webhook 網址
   - `DISCORD_WEBHOOK_REBOUND` = 📈-反彈訊號 webhook 網址
   - `DISCORD_WEBHOOK_OVERNIGHT` = 🌙-隔日沖 webhook 網址
   順便確認清單裡有 `DISCORD_WEBHOOK_URL`、`DISCORD_WEBHOOK_ALERTS`、`DISCORD_WEBHOOK_KEY`；
   若沒有 `DISCORD_WEBHOOK_KEY`，在 ⚡-當沖 頻道建 webhook 補上（沒有它當沖先進一般頻道帶標籤）。
3. workflow 補 env 行（平台擋程式代推 workflow 檔，需在 GitHub 網頁編輯、commit 到 main）：
   - `.github/workflows/live.yml`（現有 URL/ALERTS/KEY）：加 BIG、REBOUND、OVERNIGHT 三行
   - `.github/workflows/dt.yml`（現有 URL/ALERTS）：加 KEY、BIG、REBOUND、OVERNIGHT 四行
   - `.github/workflows/night.yml`（現有 URL）：加 OVERNIGHT 一行
   - `.github/workflows/selfcheck.yml`：不用改（自檢走 URL=📋盤前盤後）
   每行格式：`DISCORD_WEBHOOK_BIG: ${{ secrets.DISCORD_WEBHOOK_BIG }}`（其餘類推，縮排跟同區塊一致）。
4. 改完告訴大拇哥讀回驗證；下一輪排程起 6 分類各進各頻道。

未建 webhook/未補 env 前不漏：大單/隔日沖先進 ⚡-當沖、反彈先進 📋-盤前盤後，都帶分類標籤。
注意：📋-盤前盤後是補建的新頻道、本身還沒有 webhook；`DISCORD_WEBHOOK_URL` 沿用舊一般頻道的 webhook，
若舊一般已改名 ⚡-當沖，盤前盤後訊息實際會進 ⚡-當沖 帶【📋盤前盤後】標籤；
要完全分開，在 📋-盤前盤後 建 webhook 存成 `DISCORD_WEBHOOK_REPORT` 並在 live/dt/selfcheck 加同名 env 行。

## 頻道排序（2026-12-23 使用者定版）
公杯會 6 頻道連續排：⭐-我的追蹤 → ⚡-當沖 → 💥-大單訊號 → 📈-反彈訊號 → 🌙-隔日沖 → 📋-盤前盤後。
彩球是另外的專案，不跟公杯會 6 分類混在一起：不改名、不刪；同分類時排在 6 個之後，
不同分類時不跨分類搬動（log 會註記）。

`discord_rename.py` 已加入排序：改名/補建後重讀頻道，log 列排序前/後，
用 PATCH channel position 只調整同分類內順序，冪等可重跑，不發測試訊息。
使用者一步：GitHub repo → Actions → discord-rename → Run workflow，跑完截圖確認順序。
