// 公杯會追蹤清單同步 Worker：網站加入/取消即寫入 KV，盤中監控讀取。
// 限制：只接受公杯會網站來源、CORS 鎖定、清單上限 50 檔、代碼格式驗證。
const ORIGIN = "https://playhere888-cat.github.io";
function cors() {
  return {"Access-Control-Allow-Origin": ORIGIN, "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
          "Access-Control-Allow-Headers": "Content-Type", "Content-Type": "application/json"};
}
export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "OPTIONS") return new Response(null, {headers: cors()});
    if (url.pathname !== "/watchlist") return new Response("not found", {status: 404, headers: cors()});
    if (request.method === "GET") {
      const v = await env.WATCHLIST.get("alerts");
      return new Response(v || JSON.stringify({alerts: []}), {headers: cors()});
    }
    if (request.method === "POST") {
      if (request.headers.get("Origin") !== ORIGIN) return new Response("forbidden", {status: 403, headers: cors()});
      let d; try { d = await request.json(); } catch { return new Response("bad json", {status: 400, headers: cors()}); }
      const alerts = (d.alerts || []).filter(a => /^\d{4,6}[A-Z]?$/.test(String(a.code || ""))).slice(0, 50)
        .map(a => ({code: String(a.code), kind: "levels", name: String(a.name || "").slice(0, 20)}));
      await env.WATCHLIST.put("alerts", JSON.stringify({alerts}));
      return new Response(JSON.stringify({ok: true, count: alerts.length}), {headers: cors()});
    }
    return new Response("method", {status: 405, headers: cors()});
  }
};
