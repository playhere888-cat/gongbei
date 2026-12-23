# 部署（需使用者一步）
Cloudflare 連接器目前 OAuth scope 不足（Workers/KV 403/401），無法代部署。
使用者在 Cloudflare 後台：Workers & Pages → Create → 連 GitHub repo playhere888-cat/gongbei，
根目錄 worker/gongbei-watchlist；建立 KV namespace 後把 id 填入 wrangler.toml 的 REPLACE_WITH_KV_NAMESPACE_ID。
部署後把 Worker URL 告訴大拇哥：填入網站 WATCHLIST_API（docs/app.js 與 dt/web.py）與監控 env WATCHLIST_URL=<url>/watchlist，即啟用加入/取消即同步。未部署前網站顯示「未同步伺服器」，監控 fallback docs/data/alerts.json。
