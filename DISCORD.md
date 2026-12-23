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

## 機器人直推免 webhook（2026-12-23）
不用建 3 個 webhook：程式有 `DISCORD_BOT_TOKEN` 就依頻道名直推 6 分類，失敗退舊 webhook。
workflow 需加一行 env：`DISCORD_BOT_TOKEN: ${{ secrets.DISCORD_BOT_TOKEN }}`（live/dt/night/selfcheck）。
secret 無法由 workflow 寫入，所以不走「bot 建 webhook 存 secret」。
