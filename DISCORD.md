# Discord 台股通知分類（2026-12-23 定版）

## 分工定版（2026-12-23 使用者「幫我分工」）

| 角色 | 只做 | 不做 | 程式 / workflow |
|---|---|---|---|
| 機器人「大拇哥」（`DISCORD_BOT_TOKEN`） | 頻道管理：改名、排序、補建 📋-盤前盤後、刪語音頻道「一般」、客服面板建置/釘選 | 不發推播、不發測試訊息 | `discord_rename.py`（改名/排序/補建/刪除部分）、workflow `discord-rename` |
| Webhook（旺財等各頻道 webhook） | 六分類正式推播與測試，一頻道一則 | 不改頻道、不排序 | `daytrade/dt/output.py` `post_discord`/`send_discord`、`daytrade/dt/live.py` `dc_send`、`daytrade/run.py`、`daytrade/selfcheck.py`、`discord_rename.py` `send_tests`（測試） |

規則：正式推播程式不讀 `DISCORD_BOT_TOKEN`，live/dt/night/selfcheck 四個 workflow 不帶 bot token env；
只有 `discord-rename` workflow 帶 bot token（管理）＋六分類 webhook env（測試）。
測試每頻道只發 webhook 一則，不再機器人＋webhook 各一則重複。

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
| `DISCORD_WEBHOOK_REPORT` | 📋-盤前盤後（新建） | 已建（2026-12-23） |

六分類 webhook 已建齊並於 2026-12-23 14:04 實測全通（各頻道 HTTP 204，失敗 0 項）。

## 改回 webhook 推送（2026-12-23 使用者定版）
通知一律走各分類 webhook，程式不讀 `DISCORD_BOT_TOKEN`、不機器人直推。
bot token 只保留給 `discord_rename.py` 頻道管理（改名/排序/補建/刪語音，workflow `discord-rename`），
測試訊息也走 webhook。live/dt/night/selfcheck 四個 workflow 不需要、也不要加 `DISCORD_BOT_TOKEN` env。

### workflow env（2026-12-23 已補齊並讀回驗證）
live/dt/night/selfcheck 四個 workflow 已補 BIG、REBOUND、OVERNIGHT、REPORT env 行；
`discord-rename` 帶 bot token＋六分類 webhook env（管理＋測試）。

## 頻道排序（2026-12-23 12:45 使用者截圖定版）
📋-盤前盤後 移進 ⚡-當沖 所在分類，排 🌙-隔日沖 之後，分類內連續：
⚡-當沖 → 💥-大單訊號 → 📈-反彈訊號 → 🌙-隔日沖 → 📋-盤前盤後。
語音頻道「一般」刪除；「語音頻道」分類變空一併刪除（分類內還有其他頻道則保留分類）。
彩球是另外的專案、⭐-我的追蹤 在個股追蹤通知分類：兩者不動、不混排。

`discord_rename.py` 已更新：改名/補建後重讀頻道，log 列調整前/後頻道樹，
跨分類搬 📋 用 PATCH channel parent_id＋position，刪語音用 DELETE channel，
冪等可重跑（已搬好/已刪跳過）。最後六分類各發一則 webhook 測試訊息，
只發 webhook、不機器人直發（避免每頻道重複兩則，2026-12-23 使用者截圖糾正）；
改名/排序/補建/刪語音仍用 bot token。2026-12-23 已 Run 驗證：📋 就位、語音「一般」已刪、六頻道測試全通。

## 客服面板權限（2026-12-23 run #8 403 修復）
入口三頻道（📢-公告／💌-客服專區／👩‍💼-ai客服助理）唯讀設定：
`@everyone` overwrite 可檢視＋讀歷史、deny 傳送訊息；同時給機器人
「大拇哥」member overwrite（type 1）allow：檢視頻道、傳送訊息、
管理訊息、嵌入連結、讀取訊息歷史、釘選訊息（PIN_MESSAGES，
2026-02 起與管理訊息拆分）。只設 @everyone 唯讀會把機器人一起擋住
（頻道 overwrite 蓋過身分組基本權限），發布面板全 HTTP 403；
`discord_rename.py` 新建與既有頻道都會補機器人 overwrite，
合併保留其他身分組/成員設定，已正確則不 PATCH（冪等）。
機器人身分組仍需：管理頻道（建/改頻道）、管理身分組（改頻道
permission overwrites 需要，缺了修既有頻道權限會 403）、檢視頻道；
私密討論串另需建立私密討論串、在討論串傳送訊息、管理討論串。
