"""輸出：候選網頁、picks.json、Discord 通知（webhook）。"""
import html
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime

from .debug import TZ, redact  # noqa: F401
from . import notify_filter as nf
from . import review

DISCLAIMER = "僅依公開資料與固定規則計算，不是投資建議；進場價為「昨高上方一檔」，未使用今日試撮價。"


def pages_url():
    if os.environ.get("PAGES_URL"):
        return os.environ["PAGES_URL"]
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in repo:
        o, n = repo.split("/", 1)
        return f"https://{o}.github.io/{n}/"
    return ""


def write_outputs(trade_date, result, reason, warnings, out_dir="docs"):
    os.makedirs(out_dir, exist_ok=True)
    try:  # 覆蓋前先把上一份候選存檔，盤後檢討要用
        with open(os.path.join(out_dir, "picks.json"), encoding="utf-8") as f:
            review.archive_picks(json.load(f))
    except (OSError, ValueError):
        pass
    picks = result["picks"] if result and not reason else []
    shorts = list((result.get("shorts") or {}).get("picks", [])) if result and not reason else []  # 網站/picks.json 不套通知篩選（篩選只管推播，見 notify_text）
    with open(os.path.join(out_dir, "picks.json"), "w", encoding="utf-8") as f:
        json.dump({"tradeDate": trade_date, "generatedAt": datetime.now(TZ).isoformat(timespec="seconds"), "reason": reason, "warnings": warnings, "picks": picks, "shorts": shorts,
                   "gap": (result or {}).get("gap") if not reason else None,
                   "outlookFilter": (result or {}).get("outlook_filter")},
                  f, ensure_ascii=False, indent=1)
    e = html.escape
    if picks:
        rows = "".join(
            f"<tr><td>{p['rank']}</td><td>{e(p['symbol'])}</td><td>{e(p['name'])}</td><td>{e(p['market'])}</td>"
            f"<td>{e(p['sector'])}</td><td>{p['volumeRatio']}</td><td class='en'>{p['entryPrice']}</td><td>{p['stopPrice']}</td>"
            f"<td>{p['targetPrice']}</td><td>{p['riskReward']}</td><td>{e(p['reason'])}</td></tr>" for p in picks)
        body = ("<div class='wrap'><table><tr><th>#</th><th>代號</th><th>名稱</th><th>市場</th><th>族群</th><th>量能倍數</th>"
                f"<th>進場</th><th>停損</th><th>目標</th><th>風報比</th><th>理由</th></tr>{rows}</table></div>")
    else:
        body = f"<p class='big'>今天資料不足、暫不出候選。</p><p>{e(reason or '沒有任何一檔通過全部條件')}</p>"
    if shorts:
        srows = "".join(
            f"<tr><td>{p['rank']}</td><td>{e(p['symbol'])}</td><td>{e(p['name'])}</td><td>{e(p['market'])}</td>"
            f"<td>{e(p['sector'])}</td><td>{p['volumeRatio']}</td><td class='en'>{p['entryPrice']}</td><td>{p['stopPrice']}</td>"
            f"<td>{p['targetPrice']}</td><td>{p['riskReward']}</td><td>{e(p['reason'])}</td></tr>" for p in shorts)
        body += ("<h2>做空候選（先賣後買）</h2><div class='wrap'><table><tr><th>#</th><th>代號</th><th>名稱</th><th>市場</th><th>族群</th>"
                 f"<th>量能倍數</th><th>空進</th><th>停損</th><th>目標</th><th>風報比</th><th>理由</th></tr>{srows}</table></div>")
    warn = "".join(f"<li>{e(w)}</li>" for w in warnings)
    page = f"""<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>當沖候選 {e(trade_date)}</title>
<style>:root{{--bg:#f6f7f9;--c:#fff;--t:#1c1e21;--m:#7a808a;--en:#1971c2}}
@media(prefers-color-scheme:dark){{:root{{--bg:#111318;--c:#1a1d24;--t:#e8eaee;--m:#8b919c;--en:#4dabf7}}}}
body{{margin:0;background:var(--bg);color:var(--t);font:13px/1.35 system-ui,"Noto Sans TC",sans-serif}}
main{{max-width:1000px;margin:0 auto;padding:12px 8px 28px}}h1{{font-size:1.25rem;margin:4px 0}}h2{{font-size:1.05rem;margin:14px 0 6px}}
.wrap{{overflow-x:auto}}table{{border-collapse:collapse;background:var(--c);width:100%}}
th,td{{padding:4px 6px;border-bottom:1px solid #8883;white-space:nowrap;text-align:left}}td:last-child{{white-space:normal;min-width:300px;font-size:12px;color:var(--m)}}
td.en{{color:var(--en);font-weight:600}}
.big{{font-size:1.1rem}}.m{{color:var(--m);font-size:12px;margin:4px 0}}.w{{background:#faad1422;padding:6px 10px 6px 24px;border-radius:8px;margin:6px 0}}</style></head>
<body><main><h1>當沖候選　{e(trade_date)}</h1>
<p class="m">資料日：{e(result['latest_date']) if result else '—'}　<a href="debug.html">除錯報告</a></p>
{('<ul class="w">' + warn + '</ul>') if warn else ''}{body}<p class="m">{e(DISCLAIMER)}</p></main></body></html>"""
    with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)


def _md(s):
    """Discord markdown 跳脫：股名裡的 *（如聖暉*）不要變成斜體標記。"""
    return "".join("\\" + ch if ch in "\\*_`~" else ch for ch in str(s))


def _outlook_line(outlook):
    """大盤預估一行：偏向＋美股隔夜重點（費半/S&P/VIX）＋台指夜盤。"""
    if not outlook:
        return None
    b, us = outlook.get("bias") or {}, outlook.get("us") or {}
    parts = []
    for sym, label in (("^SOX", "費半"), ("^SPX", "S&P"), ("^VIX", "VIX")):
        if sym in us:
            parts.append(f"{label} {us[sym]['chg']:+.2f}%")
    night = outlook.get("night_chg")
    if night is not None:
        parts.append(f"台指夜盤 {night:+.2f}%")
    icon = "🔴" if b.get("score", 0) <= -30 else "🟢" if b.get("score", 0) >= 30 else "🟡"
    return f"{icon} 大盤預估：{b.get('label', '')}（{b.get('score', 0):+.0f}）" + (f"｜{'、'.join(parts)}" if parts else "")


def _marks_line(p):
    """候選標記（斐波/乖離/量比/rr警示），標記觀察不計分。"""
    parts = []
    if p.get("fibZone"):
        parts.append(f"🧭 斐波{p['fibZone']}" + (f" {p['fibPos']:.2f}" if p.get("fibPos") is not None else ""))
    if p.get("ma20Dev") is not None:
        parts.append(f"MA20乖離 {p['ma20Dev']:+.1f}%")
    if p.get("volumeRatio") is not None:
        parts.append(f"量比 {p['volumeRatio']:.2f}")
    rr = p.get("riskReward")
    if rr is not None and rr < 1.2:
        parts.append("⚠️ 風報比<1.2")
    return ("\n" + "・".join(parts)) if parts else ""


def notify_text(trade_date, result, reason, warnings, run, debug_link=True, outlook=None, filt=None):
    filt = filt if filt is not None else nf.load_filter()
    _bias = ((outlook or {}).get("bias") or {}).get("score")
    def _ok(p, event):
        return nf.allow(filt, event, {**p, "biasScore": _bias})
    L = [f"**當沖候選 {_md(trade_date)}**" + (f"（資料日 {_md(result['latest_date'])}）" if result else "")]
    ol = _outlook_line(outlook)
    if ol:
        L.append(ol)
        if (outlook.get("bias") or {}).get("score", 0) <= -30 and result and result.get("picks"):
            L.append("⚠️ 大盤偏空訊號強：做多候選開盤若跌破停損就不要進場（詳見大盤預估頁）")
    g = (result or {}).get("gap") if not reason and nf.allow(filt, "gap") else None
    if g and g["rules"].get("short_enabled", True):
        r = g["rules"]
        reg = g.get("regime") or {}
        if r.get("short_mode") == "exhaust":
            if reg.get("label") in (r.get("skip_regimes") or []):
                L.append(f"🎯 **竭盡缺口做空**｜大盤{reg['label']}（離 20 日線 {reg.get('dist', 0):+.1f}%），今天暫停")
            else:
                L.append(f"🎯 **竭盡缺口做空**｜昨漲停、開高 {r['short_min']:g}%～{r['short_max']:g}%，盤中跌回昨收就推播放空、收盤買回"
                         f"（最多 {r['max_per_side']} 檔、每檔 1 張，候選池 {len(g['universe'])} 檔；大盤{reg.get('label', '—')}；"
                         f"新口徑績效樣本不足、觀察中）")
        else:
            L.append(f"🎯 **開盤跳空做空**｜09:00 開盤後推播：開盤漲 {r['short_min']:g}%～{r['short_max']:g}% → 開盤賣、收盤買回"
                     f"（最多 {r['max_per_side']} 檔、每檔 1 張，候選池 {len(g['universe'])} 檔；樣本不足、觀察中）")
    if reason or not (result and result["picks"]):
        L.append("今天資料不足、暫不出候選。" if reason else "今天沒有任何一檔通過全部條件。")
        if reason:
            L.append(_md(reason))
    else:
        L.append("📈 **做多候選**｜新口徑績效樣本不足（進場 11 筆），請控制部位")
        for p in [x for x in result["picks"] if _ok(x, "candidate_entry")]:
            L.append(f"\n**{p['rank']}. {_md(p['symbol'])} {_md(p['name'])}** {_md(p['sector'])}"
                     f"\n進 {p['entryPrice']} ／ 損 {p['stopPrice']} ／ 標 {p['targetPrice']}｜風報比 {p['riskReward']}"
                     + (f"\n開盤在 {p['openMin']:g}～{p.get('openHi', p['openMax']):g} 才做（開低不做；開到進場價以上算跳空不追）" if p.get("openMin") is not None else "")
                     + _marks_line(p)
                     + f"\n{_md(p['reason'])}" + (f"\n單筆上限約 {p['posMax'][0]:,}～{p['posMax'][1]:,} 萬" if p.get("posMax") else ""))
    shorts = [x for x in ((result.get("shorts") or {}).get("picks", []) if result and not reason else []) if _ok(x, "short_candidate")]
    if shorts:
        L.append("\n**── 做空候選（先賣後買）──**\n新口徑績效樣本不足（進場 6 筆）")
        for p in shorts:
            L.append(f"\n**{p['rank']}. {_md(p['symbol'])} {_md(p['name'])}** {_md(p['sector'])}"
                     f"\n空 {p['entryPrice']} ／ 損 {p['stopPrice']} ／ 標 {p['targetPrice']}｜風報比 {p['riskReward']}"
                     + _marks_line(p) + f"\n{_md(p['reason'])}")
        L.append("⚠️ 已排除不可當沖、暫停先賣後買的股票；平盤以下能否放空、借券請自行確認。")
    if warnings:
        L.append("\n⚠️ " + "\n⚠️ ".join(_md(w) for w in warnings))
    probs = run.problems()
    if probs:
        L.append(f"\n🔧 除錯：{_md(run.summary())}（" + "、".join(_md(s.name) for s in probs[:6]) + "）")
    url = pages_url()
    if url:
        L.append(f"\n完整候選：{url}" + (f"\n除錯報告：{url}debug-{run.name}.html" if debug_link else ""))
    L.append("\n" + DISCLAIMER)
    return "\n".join(L)


def _chunks(text, limit=1900):
    """Discord 單則 content 上限 2000 字：沿換行切成多則，每則不超限。"""
    out, cur = [], ""
    for line in str(text).split("\n"):
        while len(line) > limit:
            if cur:
                out.append(cur)
                cur = ""
            out.append(line[:limit])
            line = line[limit:]
        if cur and len(cur) + 1 + len(line) > limit:
            out.append(cur)
            cur = line
        else:
            cur = cur + "\n" + line if cur else line
    if cur:
        out.append(cur)
    return out or [""]


# Discord 分類（2026-12-23 使用者定版，簡化不細分）：每則只進一個頻道，不重複推。
# 不折騰定版（2026-12-23 使用者）：⚡當沖維持現有 DISCORD_WEBHOOK_URL
# （原舊一般 webhook 就綁在現 ⚡-當沖 頻道，不建 KEY、不換 URL；KEY 若有可優先但不要求）；
# 📋盤前盤後是新頻道，用新的 DISCORD_WEBHOOK_REPORT，沒設先備援 URL（⚡）帶標籤不漏。
# ⭐ALERTS、💥BIG、📈REBOUND、🌙OVERNIGHT 各用對應 secret，未填先進 ⚡（URL）帶分類標籤。
DC_CATEGORIES = {
    "daytrade": ("⚡當沖", ("DISCORD_WEBHOOK_URL",)),
    "watch": ("⭐我的追蹤", ("DISCORD_WEBHOOK_ALERTS", "DISCORD_WEBHOOK_URL")),
    "big": ("💥大單訊號", ("DISCORD_WEBHOOK_BIG", "DISCORD_WEBHOOK_URL")),
    "rebound": ("📈反彈訊號", ("DISCORD_WEBHOOK_REBOUND", "DISCORD_WEBHOOK_URL")),
    "overnight": ("🌙隔日沖", ("DISCORD_WEBHOOK_OVERNIGHT", "DISCORD_WEBHOOK_URL")),
    "report": ("📋盤前盤後", ("DISCORD_WEBHOOK_REPORT", "DISCORD_WEBHOOK_URL")),  # REPORT 新建；沒設備援 ⚡(URL) 帶標籤
}
_EVENT_CATEGORY = {
    "candidate_entry": "daytrade", "candidate_stop": "daytrade", "candidate_target": "daytrade",
    "candidate_breakeven": "daytrade", "short_candidate": "daytrade", "gap": "daytrade",
    "pick_long": "daytrade", "pick_short": "daytrade", "sig": "daytrade",
    "flow": "big", "streak": "big", "big": "big", "wall": "big",
    "price_alert": "watch", "overnight": "overnight", "rebound": "rebound",
}


def dc_category(category=None, event=None, text=""):
    if category in DC_CATEGORIES:
        return category
    if event in _EVENT_CATEGORY:
        return _EVENT_CATEGORY[event]
    t = text or ""
    if "盤中反彈訊號" in t:
        return "rebound"
    if "隔日沖" in t or "隔夜" in t:
        return "overnight"
    if "大單" in t or "大額成交" in t or "🧱" in t:
        return "big"
    if "到價" in t or "關鍵價位" in t:
        return "watch"
    if any(k in t for k in ("盤前", "即時監控啟動", "即時監控結束", "即時監控：", "訊號結果", "系統自檢", "除錯")):
        return "report"
    return "daytrade"


def valid_webhook(url):
    return isinstance(url, str) and url.startswith("https://discord.com/api/webhooks/")


def dc_route(category=None, event=None, text=""):
    """回 (分類, 顯示名稱, webhook url 或 None)。值無效（非完整 webhook 網址）視同沒設，往下備援 ⚡。"""
    cat = dc_category(category, event, text)
    label, envs = DC_CATEGORIES[cat]
    url = next((os.environ[e] for e in envs if valid_webhook(os.environ.get(e))), None)
    return cat, label, url


def dc_tag(text, category=None, event=None, url=None):
    """送進專屬頻道不加【分類】標籤（頻道名已標示，2026-12-24 使用者）；
    備援送 ⚡當沖（url 為一般 webhook 且非當沖類）才加標籤辨識來源。"""
    cat, label, _url = dc_route(category, event, text)
    if url and (cat == "daytrade" or url != os.environ.get("DISCORD_WEBHOOK_URL")):
        return str(text)
    tag = f"【{label}】"
    return text if str(text).startswith(tag) else tag + " " + str(text)


# 分工定版（2026-12-23 使用者「幫我分工」）：webhook 只做六分類推播與測試（一頻道一則）；
# 機器人（DISCORD_BOT_TOKEN）只做頻道管理（改名/排序/補建/刪語音），不發推播、不發測試。
# 通知程式不讀 DISCORD_BOT_TOKEN、不機器人直推；bot token 只在 discord_rename.py 管理部分。
class PartialSendError(RuntimeError):
    """長訊息送到一半失敗：remaining 是還沒送出的段落，備援只送這部分、不重複全文。"""
    def __init__(self, cause, remaining):
        super().__init__(repr(cause))
        self.cause, self.remaining = cause, remaining


def _post_chunk(url, chunk, username, sleep=time.sleep):
    for attempt in range(3):   # 429 依 retry_after 等待重試（最多 2 次）
        data = json.dumps({"content": chunk, "username": username}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "User-Agent": "daytrade-screener"})
        try:
            urllib.request.urlopen(req, timeout=20)
            return
        except urllib.error.HTTPError as ex:
            if ex.code != 429 or attempt == 2:
                raise
            wait = 1.0
            try:
                wait = float(json.loads(ex.read().decode("utf-8", "ignore")).get("retry_after") or 1.0)
            except Exception:  # noqa: BLE001
                pass
            sleep(min(max(wait, 0.1), 30.0))


def post_discord(text, username="當沖候選", url=None, category=None):
    """webhook 推送；成功回 True，失敗 raise（部分失敗 raise PartialSendError 帶未送段落）。"""
    url = url or os.environ.get("DISCORD_WEBHOOK_URL", "")
    if not valid_webhook(url):
        raise RuntimeError("Discord webhook 未設定或值無效")
    chunks = _chunks(text)
    for i, chunk in enumerate(chunks):
        try:
            _post_chunk(url, chunk, username)
        except Exception as ex:  # noqa: BLE001
            if i:
                raise PartialSendError(ex, "\n".join(chunks[i:])) from ex
            raise
    return True


def send_discord(run, text, category=None):
    cat, label, url = dc_route(category, text=text)
    with run.step("discord") as st:
        if not url:
            st.warn("沒有設定 Discord webhook，略過通知",
                    "Discord 頻道設定 → 整合 → Webhook 建一個，把網址加到 repo Settings → Secrets → Actions")
            return False
        try:
            post_discord(dc_tag(text, cat, url=url), username=label, url=url, category=cat)
            st.info("結果", "已送出")
            return True
        except Exception as ex:  # noqa: BLE001
            general = os.environ.get("DISCORD_WEBHOOK_URL", "")
            if valid_webhook(general) and url != general:
                # 分類 webhook 失效/值無效：改送 ⚡當沖（部分失敗只送未送段落，不重複）
                rest = ex.remaining if isinstance(ex, PartialSendError) else dc_tag(text, cat)
                try:
                    post_discord(rest + f"\n⚠️ {label}頻道送失敗，改送⚡當沖頻道", username=label, url=general)
                    st.warn(f"{label}頻道送失敗，已改送⚡當沖", redact(repr(ex))[:200])
                    return True
                except Exception as ex2:  # noqa: BLE001
                    ex = ex2
            body = getattr(ex, "read", lambda: b"")()[:300]
            st.fail(f"Discord 失敗: {redact(repr(ex))} {redact(body)}",
                    "404=webhook 已刪除或網址錯；401/403=webhook 無效；429=送太頻繁，稍後再試")
            return False
