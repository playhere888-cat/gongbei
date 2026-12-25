// 公杯會手機寬度逐鍵 sweep（可重跑）：node tools/sweep.mjs [url]
// 預設本機 docs/ 靜態伺服器；檢查 JS 錯誤、水平溢出、按鈕可點、details 展開、捲動保留。
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";

const root = new URL("../docs", import.meta.url).pathname;
const mime = { ".html": "text/html", ".js": "text/javascript", ".json": "application/json", ".css": "text/css" };
let server = null, url = process.argv[2];
if (!url) {
  server = createServer(async (req, res) => {
    let p = normalize(join(root, decodeURIComponent(req.url.split("?")[0])));
    if (p.endsWith("/")) p += "index.html";
    try { res.end(await readFile(p)); } catch { res.statusCode = 404; res.end("nf"); }
  });
  await new Promise(r => server.listen(0, r));
  url = `http://127.0.0.1:${server.address().port}/index.html`;
}
const chrome = process.env.CHROME || `${process.env.HOME}/.cache/ms-playwright/chromium_headless_shell-1260/chrome-headless-shell-linux64/chrome-headless-shell`;
const proc = spawn(chrome, ["--headless", "--disable-gpu", "--no-sandbox", "--remote-debugging-port=0", "about:blank"], { stdio: ["ignore", "pipe", "pipe"] });
const wsUrl = await new Promise((resolve, reject) => {
  let buf = "";
  proc.stderr.on("data", d => { buf += d; const m = buf.match(/ws:\/\/\S+/); if (m) resolve(m[0]); });
  setTimeout(() => reject(new Error("chrome start timeout: " + buf.slice(-300))), 15000);
});
const ws = new WebSocket(wsUrl);
await new Promise(r => ws.addEventListener("open", r, { once: true }));
let id = 0; const pending = new Map(); const errors = [];
ws.addEventListener("message", ev => {
  const m = JSON.parse(ev.data);
  if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
  if (m.method === "Runtime.exceptionThrown") errors.push(m.params.exceptionDetails?.text || "exception");
  if (m.method === "Log.entryAdded" && m.params.entry.level === "error" && !/fonts\.(googleapis|gstatic)\.com/.test(m.params.entry.url || "")) errors.push(m.params.entry.text); // 外部字體載入失敗有系統字 fallback，不算 JS 錯誤
});
const send = (method, params = {}, sessionId) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params, sessionId })); });
const { result: { targetId } } = await send("Target.createTarget", { url: "about:blank" });
const { result: { sessionId } } = await send("Target.attachToTarget", { targetId, flatten: true });
const S = (m, p) => send(m, p, sessionId);
await S("Page.enable"); await S("Runtime.enable"); await S("Log.enable");
await S("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
const ev = async expr => {
  const r = await S("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
  if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails).slice(0, 300));
  return r.result?.result?.value;
};
const sleep = ms => new Promise(r => setTimeout(r, ms));
await S("Page.navigate", { url });
await sleep(6000);
let pass = 0, fail = 0; const fails = [];
const check = (name, ok, extra = "") => { if (ok) pass++; else { fail++; fails.push(name + " " + extra); } console.log((ok ? "PASS " : "FAIL ") + name + (extra ? " " + extra : "")); };

check("頁面載入有內容", await ev(`document.body.innerText.length > 200`), await ev(`document.title`));
check("無水平溢出", await ev(`document.documentElement.scrollWidth <= 391`), await ev(`document.documentElement.scrollWidth + "px"`));
// 逐鍵：點所有可見按鈕/分頁（每點後回首頁狀態檢查無錯誤、無溢出）
const labels = await ev(`[...document.querySelectorAll("button")].filter(b=>b.offsetParent).map(b=>b.innerText.trim().slice(0,20)).filter(Boolean)`);
console.log("可見按鈕:", labels.join(" | "));
for (const lab of [...new Set(labels)].slice(0, 14)) {
  if (["精簡", "詳細", "⚡ 交易模式", "🔬 研究模式"].includes(lab)) { await ev(`(()=>{const b=[...document.querySelectorAll("button")].find(x=>x.innerText.trim()==="選股"); if(b)b.click();})()`); await sleep(600);
    await ev(`(()=>{const b=[...document.querySelectorAll("button")].find(x=>x.innerText.trim()==="當沖"); if(b)b.click();})()`); await sleep(600); }
  const clicked = await ev(`(()=>{const b=[...document.querySelectorAll("button")].find(x=>x.offsetParent&&x.innerText.trim().startsWith(${JSON.stringify(lab.slice(0, 12))})); if(!b) return false; b.click(); return true;})()`);
  await sleep(700);
  const ov = await ev(`document.documentElement.scrollWidth`);
  check(`點「${lab}」`, clicked && ov <= 391, `scrollWidth=${ov}`);
}
// details 展開
const det = await ev(`(()=>{const d=document.querySelector("details:not([open]) > summary"); if(!d) return "none"; d.click(); return d.parentNode.open;})()`);
check("details 可展開", det === true || det === "none", String(det));
// 捲動保留：render(true) 後 scrollY 不變
await ev(`window.scrollTo(0, 600)`);
await sleep(300);
const y0 = await ev(`window.scrollY`);
await ev(`window.__dtRender(true)`);
await sleep(300);
const y1 = await ev(`window.scrollY`);
check("render(true) 保留捲動", Math.abs(y1 - y0) <= 2, `${y0}->${y1}`);
// 2026-12-25 擴充：分頁列四鈕全見、標籤不換行、搜尋輸入、桌機、client 頁
await ev(`(()=>{const b=[...document.querySelectorAll("button")].find(x=>x.innerText.trim()==="選股"); if(b)b.click();})()`); await sleep(600);
await ev(`(()=>{const b=[...document.querySelectorAll("button")].find(x=>x.innerText.trim()==="當沖"); if(b)b.click();})()`); await sleep(600);
const subRight = await ev(`Math.max(...[...document.querySelectorAll(".subnav button")].map(b=>b.getBoundingClientRect().right))`);
check("手機分頁列可捲動不溢出頁面", await ev(`document.documentElement.scrollWidth <= 391`), `right=${Math.round(subRight)}`);
check("標籤不換行", await ev(`[...document.querySelectorAll(".badge,.pill")].every(e=>getComputedStyle(e).whiteSpace==="nowrap")`));
await ev(`(()=>{const b=[...document.querySelectorAll("button")].find(x=>x.innerText.includes("影子計劃")); if(b)b.click();})()`); await sleep(900);
check("影子計劃頁有內容無溢出", await ev(`document.body.innerText.includes("封板品質") && document.body.innerText.includes("方向分") && document.documentElement.scrollWidth <= 391`), await ev(`document.documentElement.scrollWidth + "px"`));
await ev(`(()=>{const b=[...document.querySelectorAll("button")].find(x=>x.innerText.trim()==="查詢"); if(b)b.click();})()`); await sleep(700);
const typed = await ev(`(()=>{const e=document.querySelector("#q"); if(!e) return "none"; e.focus(); document.execCommand("insertText",false,"2330"); return e.value;})()`);
await sleep(700);
check("搜尋輸入可打字出建議", typed === "2330" && await ev(`document.body.innerText.includes("台積電")`), String(typed));
await S("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
await S("Page.navigate", { url }); await sleep(5000);
check("桌機無水平溢出", await ev(`document.documentElement.scrollWidth <= 1281`), await ev(`document.documentElement.scrollWidth + "px"`));
if (!process.argv[2]) {
  await S("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await S("Page.navigate", { url: url.replace("index.html", "client.html") }); await sleep(4000);
  check("client頁手機無溢出有內容", await ev(`document.documentElement.scrollWidth <= 391 && document.body.innerText.length > 200`), await ev(`document.documentElement.scrollWidth + "px"`));
}
check("無 JS 錯誤", errors.length === 0, errors.slice(0, 3).join("; "));
console.log(`\nSWEEP ${pass} PASS / ${fail} FAIL`);
if (fails.length) console.log("失敗:", fails.join("\n"));
ws.close(); proc.kill(); server?.close();
process.exit(fail ? 1 : 0);
