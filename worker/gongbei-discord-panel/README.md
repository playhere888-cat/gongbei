# gongbei-discord-panel

公杯會 Discord 客服面板的 Interactions endpoint（Cloudflare Worker，免費額度）。
完整設計、版面與部署步驟見 repo 根目錄 `DISCORD.md`「客服面板」段。

- 按鈕：📝客服表單 / ⭐查我的追蹤 / ⚡今日候選 / 📋盤前盤後 / ❓FAQ / 💡建議 / 🚨檢舉 / 💬我有問題
- Modal 提交後開私密討論串（type 12）並通知管理員身分組（選填 secret）。
- 查追蹤/候選/盤前盤後第一版回網站連結＋免責，不接真錢、不下單。
- 額度：Workers Free 100,000 requests/日（帳號共用）；一次按鈕 1 request，
  Modal 開串另有 3 次 Discord API subrequest（免費上限 50/次），預估每日 <100。
- 本機測試：`node --test test/panel.test.mjs`
