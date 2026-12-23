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
| `DISCORD_WEBHOOK_REPORT` | 📋-盤前盤後（新建） | 只差這個 |

使用者只剩一步：Discord 在 📋-盤前盤後 建 webhook（頻道設定 → 整合 → Webhook → 新增 → 複製網址，不要貼聊天），
到 GitHub repo Settings → Secrets and variables → Actions 新增 `DISCORD_WEBHOOK_REPORT` 貼網址。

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
