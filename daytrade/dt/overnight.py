"""🌙 隔日沖觀察名單（收盤進場 → 隔日開盤出場；裸 K ＋量能過濾）。

規則來自 3 年日線回測（扣來回成本，現行口徑 0.571%：證交稅 0.3%＋手續費約 0.171%＋滑價 0.1%）：
  強勢漲停（多）：收漲停、盤中曾打開（低點比收盤低 1.5% 以上，收盤才買得到）
               ＋紅 K 實體 ≥ 60%、量 < 5 日均量 3 倍（不爆量）。所有行情都成立，空頭時最好避開大盤反彈日以外沒差。
  急跌翻紅（多）：跌 ≥ 5%、收在當日區間上半部 ＋收紅 K（開低走高）、量 < 5 日均量 2 倍、< 昨量 2.5 倍。
  跌停放空（空）：收跌停、盤中曾打開 ＋黑 K 實體 ≥ 60%、上影 < 30%、量 < 5 日均量 2 倍、開盤沒有大跳空（≥ −3%）。
  弱勢放空（空）：跌 7%～跌停前、收在最低 15% 區間 ＋實體 ≥ 60%、上影 < 10%、量 < 5 日均量 2 倍、開盤 ≥ −3%。
  放空兩類只在「空頭趨勢」且大盤近 3 日下跌時列出（大盤一反彈放空容易被軋）；樣本多來自 2026，2024／2025 是賠的，屬高風險。
爆量（≥ 5 日均量 2～3 倍）在四類都明顯變差：漲停爆量＝出貨、跌停爆量＝恐慌見底。

每天名單存 data/overnight/D.json（同一天重跑會覆蓋，推播後凍結；隔天有收盤後就結算 ro／rc），訊號績效看板讀這裡。
"""
import json
import os

from . import regime, seal, store
from .marks import mkt_min, turnover_rate

DIR = os.path.join("data", "overnight")
# 成本（%）：證交稅 0.3（非當沖）＋手續費來回約 0.171（0.1425%×0.6 折×2）＋滑價來回 0.1
# ＝0.571（2026-12-23 口徑修正；舊值 0.4 少計。歷史已結算列以 doc["costPct"] 標記實際扣的成本）
COST = 0.571
BORROW = 0.08   # 放空類借券費假設（2026-12-23 補扣）
KINDS = {"lu": ("強勢漲停", 1), "rev": ("急跌翻紅", 1), "ld": ("跌停放空", -1), "weak": ("弱勢放空", -1)}
# 建議出場（依 3 年回測）：急跌翻紅抱到隔日收盤較好（+3.8% vs 開盤出 +1.9%），其他隔日開盤出
EXIT = {"lu": "ro", "rev": "rc", "ld": "ro", "weak": "ro"}
EXIT_TEXT = {"ro": "隔日開盤出", "rc": "隔日收盤出"}


def _stock(c):
    return len(c) == 4 and c.isdigit() and not c.startswith("00")


def features(snaps, i, code):
    """第 i 天某檔的裸 K 與量能特徵；歷史不足 20 天回傳 None。"""
    q = snaps[i]["quotes"].get(code)
    if not q:
        return None
    op, hi, lo, cl, pc = q.get("open"), q.get("high"), q.get("low"), q.get("close"), q.get("prev_close")
    if not (op and hi and lo and cl and pc) or hi <= lo:
        return None
    hist = [snaps[j]["quotes"].get(code) for j in range(max(0, i - 20), i)]
    hist = [x for x in hist if x and x.get("volume")]
    if len(hist) < 20:
        return None
    rng = hi - lo
    v5 = sum(x["volume"] for x in hist[-5:]) / 5
    return {"chg": (cl / pc - 1) * 100, "pos": (cl - lo) / rng, "body": abs(cl - op) / rng, "red": cl > op,
            "ush": (hi - max(cl, op)) / rng, "lsh": (min(cl, op) - lo) / rng, "gap": (op / pc - 1) * 100,
            "vr5": q["volume"] / v5 if v5 else 99, "vy": q["volume"] / hist[-1]["volume"] if hist[-1]["volume"] else 99,
            "drop": lo < cl * 0.985, "pop": hi > cl * 1.015}


def kind_of(f):
    """符合哪一類（已含裸 K ＋量能過濾）；都不符合回傳 None。"""
    if f["chg"] >= 9.4 and f["drop"] and f["red"] and f["body"] >= 0.6 and f["vr5"] < 3:
        return "lu"
    if f["chg"] <= -5 and f["pos"] >= 0.5 and f["red"] and f["vr5"] < 2 and f["vy"] < 2.5:
        return "rev"
    if f["chg"] <= -9.4 and f["pop"] and f["body"] >= 0.6 and f["ush"] < 0.3 and f["vr5"] < 2 and f["gap"] >= -3:
        return "ld"
    if -9.4 < f["chg"] <= -7 and f["pos"] <= 0.15 and f["body"] >= 0.6 and f["ush"] < 0.1 and f["vr5"] < 2 and f["gap"] >= -3:
        return "weak"
    return None


def candle_text(f):
    """裸 K ＋量能一句話。"""
    k = "紅K" if f["red"] else "黑K"
    parts = [f"{'長' if f['body'] >= 0.6 else ''}{k}實體 {f['body'] * 100:.0f}%"]
    if f["ush"] >= 0.1:
        parts.append(f"上影 {f['ush'] * 100:.0f}%")
    if f["lsh"] >= 0.1:
        parts.append(f"下影 {f['lsh'] * 100:.0f}%")
    if abs(f["gap"]) >= 1:
        parts.append(f"開盤{'跳空' if abs(f['gap']) >= 3 else ''}{f['gap']:+.1f}%")
    vol = "量縮" if f["vr5"] < 0.8 else "量平" if f["vr5"] < 1.5 else "溫和放量"
    parts.append(f"{vol}（5日均量 {f['vr5']:.1f} 倍、昨量 {f['vy']:.1f} 倍）")
    return "、".join(parts)


def market_state(snaps, i):
    """（行情判斷, 大盤近 3 日報酬 %）：用到第 i 天收盤為止的資料。"""
    ds = [s["date"] for s in snaps[:i + 1]]
    by = {s["date"]: s for s in snaps[:i + 1]}
    rg = regime.regime_for("9999-12-31", load=lambda d: by.get(d), dates=ds)
    r = 1.0
    for s in snaps[max(0, i - 2):i + 1]:
        r *= 1 + (regime.day_return(s) or 0)
    return (rg or {}).get("label"), round((r - 1) * 100, 2)


def scan(snaps, i, umin=1e8, sectors=None, ext=None, seal_map=None, branch_map=None):
    """第 i 天收盤後的名單。sectors/ext/seal_map/branch_map 供封板品質影子（缺資料給中性分）。"""
    label, m3 = market_state(snaps, i)
    short_ok = label == "空頭趨勢" and m3 < 0
    rows = []
    for c, q in snaps[i]["quotes"].items():
        if not _stock(c) or (q.get("value") or 0) < mkt_min(umin, q.get("market")):
            continue
        f = features(snaps, i, c)
        k = f and kind_of(f)
        if not k or (KINDS[k][1] < 0 and not short_ok):
            continue
        row = {"c": c, "n": q.get("name", c), "k": k, "side": "long" if KINDS[k][1] > 0 else "short", "exit": EXIT[k],
               "close": q["close"], "chg": round(f["chg"], 2), "val": round(q["value"] / 1e8, 2),
               "vr5": round(f["vr5"], 2), "body": round(f["body"], 2), "ush": round(f["ush"], 2),
               "pos": round(f["pos"], 2), "gap": round(f["gap"], 2), "candle": candle_text(f),
               "sector": (sectors or {}).get(c), "mkt": q.get("market"),
               "turnoverRate": turnover_rate(q.get("volume"), ((ext or {}).get(c) or {}).get("sh"))}
        _enrich_row(row, seal_map, branch_map)
        rows.append(row)
    rows.sort(key=lambda r: (list(KINDS).index(r["k"]), -r["val"]))
    for k in KINDS:   # 封板品質影子排序（只記錄，不改名單/進場）
        for n, r in enumerate(sorted([x for x in rows if x["k"] == k], key=lambda x: -x["sealQ"]), 1):
            r["sealRank"] = n
    return {"date": snaps[i]["date"], "regime": label, "m3": m3, "shortOk": short_ok, "rows": rows}


def _enrich_row(row, seal_map=None, branch_map=None, rot_vr=None):
    """封板品質影子欄位：sealTime/openCnt（盤中取樣）、branch（分點集中度）、sealQ/sealTier。"""
    sm = (seal_map or {}).get(row["c"]) or {}
    if sm.get("sealTime"):
        row["sealTime"], row["openCnt"] = sm["sealTime"], sm.get("openCnt")
    br = (branch_map or {}).get(row["c"]) if branch_map is not None else None
    if br:
        row["branch"] = br
    elif branch_map is not None:
        row["branch"] = None
        row["branchNote"] = "分點查不到（官方需驗證碼）"
    row["sealQ"] = seal.seal_quality(vr5=row.get("vr5"), body=row.get("body"),
                                     seal_time=row.get("sealTime"), open_cnt=row.get("openCnt"),
                                     turnover_rate=row.get("turnoverRate"), rot_vr=rot_vr or row.get("rotVr"),
                                     branch_top1=(row.get("branch") or {}).get("top1"))
    row["sealTier"] = seal.seal_tier(row["sealQ"])
    if row.get("vr5") is not None and row["vr5"] >= 2:
        row["sealWarn"] = "量比≥2 爆量警示（影子）"
    return row


def load_seal_map(day, prev_close=None):
    """當日封板時間/開板次數：先讀盤中監控 live_events 的 seal，再以 1 分 K 存檔回推補齊。"""
    out = {}
    for path in (os.path.join("docs", "data", "live_events.json"),):
        try:
            doc = json.load(open(path, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if doc.get("date") == day:
            out.update(doc.get("seal") or {})
    try:
        import gzip
        bars = json.load(gzip.open(os.path.join("data", "minutes", f"{day}.json.gz"), "rt"))
    except Exception:  # noqa: BLE001
        bars = {}
    for c, b in bars.items():
        if c not in out and prev_close and prev_close.get(c):
            sm = seal.seal_from_bars(b, prev_close[c])
            if sm:
                out[c] = sm
    return out


def enrich_shadow(doc, snaps=None, sectors=None, ext=None, fetch=True):
    """對已產出名單補封板品質/分點影子欄位（只補 metadata，不改名單內容/凍結狀態）。"""
    if not doc or not doc.get("rows"):
        return doc
    day = doc["date"]
    prev = {}
    if snaps:
        for s in snaps:
            if s["date"] < day:
                prev = {c: q.get("prev_close") or q.get("close") for c, q in s["quotes"].items()}
        cur = next((s for s in snaps if s["date"] == day), None)
        if cur:
            prev = {c: q.get("prev_close") for c, q in cur["quotes"].items()}
    seal_map = load_seal_map(day, prev)
    rot = {}
    if sectors and snaps:
        from .rotation import sector_rotation
        rot = sector_rotation(snaps, sectors)
    for r in doc["rows"]:
        if sectors and not r.get("sector"):
            r["sector"] = sectors.get(r["c"])
        if ext and r.get("turnoverRate") is None:
            r["turnoverRate"] = turnover_rate(None, None)  # 無量資料不硬算
        r["rotVr"] = (rot.get(r.get("sector")) or {}).get("vr")
        branch_map = None
        _now = __import__("datetime").datetime.now(__import__("datetime").timezone(__import__("datetime").timedelta(hours=8)))
        _branch_ready = day < _now.strftime("%Y-%m-%d") or _now.hour >= 16  # 分點盤後16:00公布，之前不查免拖慢
        if fetch and _branch_ready and r["k"] in ("lu", "ld"):
            branch_map = {r["c"]: seal.fetch_branch(r["c"], r.get("mkt"))}
        _enrich_row(r, seal_map, branch_map, rot_vr=r.get("rotVr"))
    for k in KINDS:
        for n, r in enumerate(sorted([x for x in doc["rows"] if x["k"] == k], key=lambda x: -x["sealQ"]), 1):
            r["sealRank"] = n
    return doc


def load_entries(day, flow_dir=os.path.join("data", "flow")):
    """當天盤中「隔日沖進場通知」紀錄 {代號: 紀錄}；那天沒有留紀錄回 None。"""
    es = (store.load_json(os.path.join(flow_dir, f"{day}.json")) or {}).get("onEntry")
    return None if es is None else {e.get("code"): e for e in es}


def buyable(row, entries):
    """漲停／跌停股當時做不做得到（2026-12-25 使用者拍板：隔日沖績效只計入買得到的單）。
    True＝12:00 後有做得到的證據：通知當下另一邊有掛單，或當時成交價還沒到漲跌停價；
    False＝整天沒有做得到的紀錄；None＝那天沒留紀錄，或紀錄不足以判斷。沒收在漲跌停的（急跌翻紅、弱勢放空）一律 True。"""
    if row.get("k") not in ("lu", "ld"):
        return True
    if entries is None:
        return None
    e = entries.get(row.get("c"))
    if not e or e.get("side") != row.get("side"):
        return False
    if e.get("book"):
        return True   # 有委買賣資料且另一邊沒掛單時，盤中就不會留紀錄
    z, close = e.get("z"), row.get("close")
    return True if z and close and (z < close if row["k"] == "lu" else z > close) else None


def settle(doc, nxt):
    """用隔天快照結算：ro＝隔日開盤出、rc＝隔日收盤出（%，已扣成本）。"""
    for r in doc["rows"]:
        q = nxt["quotes"].get(r["c"]) or {}
        sg = 1 if r["side"] == "long" else -1
        if q.get("open") and q.get("close"):
            _c = COST + (BORROW if sg < 0 else 0)
            r["ro"] = round((q["open"] / r["close"] - 1) * 100 * sg - _c, 2)
            r["rc"] = round((q["close"] / r["close"] - 1) * 100 * sg - _c, 2)
    doc["settled"] = nxt["date"]
    doc["costPct"] = COST
    doc["borrowPct"] = BORROW
    return doc


def record(snaps, umin=1e8, sectors=None, ext=None):
    """存今天的名單（覆蓋）並結算之前還沒結算的；回傳今天的名單。"""
    os.makedirs(DIR, exist_ok=True)
    idx = {s["date"]: k for k, s in enumerate(snaps)}
    for fn in sorted(os.listdir(DIR)):
        d = fn[:-5]
        if not fn.endswith(".json") or d not in idx or idx[d] + 1 >= len(snaps):
            continue
        path = os.path.join(DIR, fn)
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        if doc.get("settled"):
            continue
        with open(path, "w", encoding="utf-8") as f:
            json.dump(settle(doc, snaps[idx[d] + 1]), f, ensure_ascii=False)
    today = enrich_shadow(scan(snaps, len(snaps) - 1, umin, sectors, ext), snaps, sectors, ext)
    path = os.path.join(DIR, today["date"] + ".json")
    old = None
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                old = json.load(f)
        except (OSError, ValueError):
            old = None
    if old and (old.get("settled") or old.get("frozen")):
        return old   # 已推播（使用者據此下單）或已結算：不再被晚上的正式資料覆蓋
    with open(path, "w", encoding="utf-8") as f:
        json.dump(today, f, ensure_ascii=False)
    return today


def freeze(day, **extra):
    """凍結當天名單（之後重建網站不覆蓋），讓結算的就是實際看到、下單的那份；extra 一併寫入（例如 risk）。"""
    path = os.path.join(DIR, f"{day}.json")
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return False
    doc.update(extra, frozen=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    return True


def backtest(snaps, umin=1e8, start=25):
    """網站用的回測（快照期間內）：{k: {n, days, ro, wo, rc, wc}}，放空只算空頭趨勢＋大盤近 3 日下跌的日子。"""
    acc = {k: [] for k in KINDS}
    for i in range(start, len(snaps) - 1):
        doc = settle(scan(snaps, i, umin), snaps[i + 1])
        for r in doc["rows"]:
            if "ro" in r:
                acc[r["k"]].append((r["ro"], r["rc"], doc["date"]))
    out = {}
    for k, a in acc.items():
        if a:
            n = len(a)
            out[k] = {"n": n, "days": len({x[2] for x in a}), "ro": round(sum(x[0] for x in a) / n, 2),
                      "wo": round(sum(x[0] > 0 for x in a) / n * 100), "rc": round(sum(x[1] for x in a) / n, 2),
                      "wc": round(sum(x[1] > 0 for x in a) / n * 100)}
    return out


def build(snaps, umin=1e8, write=True, sectors=None, ext=None):
    """網站：今天名單＋昨天名單結果＋回測。"""
    if len(snaps) < 25:
        return None
    today = record(snaps, umin, sectors, ext) if write else enrich_shadow(scan(snaps, len(snaps) - 1, umin, sectors, ext), snaps, sectors, ext, fetch=False)
    if write and today.get("rows") and any(r.get("sealQ") is None for r in today["rows"]):
        enrich_shadow(today, snaps, sectors, ext)   # 凍結名單只補影子 metadata，不改名單
        try:
            with open(os.path.join(DIR, today["date"] + ".json"), "w", encoding="utf-8") as f:
                json.dump(today, f, ensure_ascii=False)
        except OSError:
            pass
    prev = settle(scan(snaps, len(snaps) - 2, umin), snaps[-1])
    return {"today": today, "prev": prev, "names": {k: v[0] for k, v in KINDS.items()},
            "bt": backtest(snaps, umin), "btDays": len(snaps) - 26}


def notify_text(doc, top=5):
    """Discord：名單＋下單提醒（盤後定價 14:00～14:30）。沒有名單回傳 None。"""
    rows = (doc or {}).get("rows") or []
    if not rows:
        return None
    lines = [f"🌙 隔日沖觀察名單 {doc['date']}（{doc.get('regime') or '—'}・大盤近 3 日 {doc.get('m3', 0):+.1f}%）"]
    rk = doc.get("risk")
    if rk:
        lines.append(f"隔夜風險：做多 {LIGHT[rk.get('long')]}／放空 {LIGHT[rk.get('short')]}　{'、'.join(rk.get('notes') or [])}")
        lines.append(f"👉 {rk.get('advice')}")
    for k, (name, sg) in KINDS.items():
        rs = [r for r in rows if r["k"] == k]
        if not rs:
            continue
        how = ("現股買進" if sg > 0 else "融券賣出") + "→" + EXIT_TEXT[EXIT[k]]
        lines.append(f"{'🟥' if sg > 0 else '🟩'} {name}（{how}）")
        lines += [f"  {r['c']} {r['n']} {r['close']:g}（{r['chg']:+.1f}%）{r['val']:g} 億"
                       + (f" 封板品質{r['sealQ']}（影子#{r.get('sealRank', '-')}）" if r.get("sealQ") is not None else "")
                       + (" ⚠️分點集中賣壓" if (r.get("branch") or {}).get("warn") else "") for r in rs[:top]]
        if len(rs) > top:
            lines.append(f"  …另 {len(rs) - top} 檔見網站")
    lines.append("下單：14:00～14:30 盤後定價交易（以今日收盤價成交，不保證買到）；每檔小部位、分散。美股開盤後會再推夜盤避險提示。只是觀察名單，不是買賣建議。")
    return "\n".join(lines)


# ---------- 隔夜大盤風險（美股期貨／VIX）與夜盤避險 ----------
# 回測：隔日沖四類對「隔天大盤開盤跳空」的 beta 都約 1（強勢漲停 0.91、急跌翻紅 0.94、跌停放空 0.99、弱勢放空 1.03），
# 大盤開 −1.5% 以下時強勢漲停平均 −1.6%、開 +1.5% 以上 +3.8%；放空相反。所以避險用 1:1 名目金額的微台指（每點 10 元）。
US_LIVE = (("ES=F", "S&P 期貨"), ("NQ=F", "那斯達克期貨"), ("^VIX", "VIX"))
YAHOO_LIVE = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1d&interval=5m"


def fetch_us_live(cfg=None, get=None):
    """美股期貨與 VIX 即時：{sym: {name, price, prev, chg}}（chg＝相對前一交易日收盤／結算 %）；抓不到的略過。"""
    import urllib.parse
    import urllib.request
    cfg = cfg or {}

    def _get(url):
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=cfg.get("timeout", 20)) as r:
            return json.loads(r.read().decode("utf-8"))
    get = get or _get
    out = {}
    for sym, name in US_LIVE:
        try:
            res = (get(YAHOO_LIVE.format(sym=urllib.parse.quote(sym, safe="")))["chart"]["result"] or [None])[0]
            meta = res["meta"]
            px, prev = meta.get("regularMarketPrice"), meta.get("chartPreviousClose") or meta.get("previousClose")
            if px and prev:
                out[sym] = {"name": name, "price": round(px, 2), "prev": round(prev, 2), "chg": round((px / prev - 1) * 100, 2)}
        except Exception:  # noqa: BLE001, S112  單檔失敗略過（燈號會註明抓不到）
            continue
    return out


def risk_light(live, us=None):
    """隔夜風險燈號：{long: 燈, short: 燈, notes, advice}；燈＝green／yellow／red。
    live：fetch_us_live 的結果；us：大盤預估的美股收盤（outlook.json 的 us，取 S&P 近 5 日）。
    門檻是經驗值（美股期貨跌 0.8%、VIX 30 等），未回測；回測只確認了「隔天大盤跳空」對隔日沖影響很大。"""
    fut = [v["chg"] for k, v in live.items() if k in ("ES=F", "NQ=F")]
    vix = live.get("^VIX") or {}
    spx5 = ((us or {}).get("^SPX") or {}).get("chg5")
    notes = [f"{v['name']} {v['chg']:+.2f}%" + (f"（{v['price']:g}）" if k == "^VIX" else "") for k, v in live.items()]
    if spx5 is not None:
        notes.append(f"S&P 近 5 日 {spx5:+.1f}%")
    if not fut and not vix:
        return {"long": None, "short": None, "notes": ["美股期貨／VIX 抓不到，無法判斷"], "advice": "隔夜風險不明：部位比平常小"}
    lo, hi = (min(fut), max(fut)) if fut else (0.0, 0.0)
    v, vc = vix.get("price") or 0, vix.get("chg") or 0
    if lo <= -0.8 or v >= 30 or (v >= 25 and vc >= 10):
        lg = "red"
    elif lo <= -0.3 or v >= 22 or vc >= 5 or (spx5 is not None and spx5 <= -3):
        lg = "yellow"
    else:
        lg = "green"
    sg = "red" if hi >= 0.8 else "yellow" if hi >= 0.3 or (v and v < 15) else "green"
    adv = {"red": "做多隔日沖減半或不做", "yellow": "做多隔日沖部位減量，晚上看避險提示", "green": "做多照常"}[lg]
    adv += "；" + {"red": "放空先不做（美股強、隔天容易開高）", "yellow": "放空減量", "green": "放空照常"}[sg]
    return {"long": lg, "short": sg, "notes": notes, "advice": adv}


LIGHT = {"green": "🟢", "yellow": "🟡", "red": "🔴", None: "⚪"}


def hedge_plan(doc, fut, live, capital=1_000_000, trig=0.5):
    """夜盤避險提示：名單多空 → 淨方向；美股期貨或台指夜盤朝不利方向走超過 trig% 就建議用微台指反向避險。
    fut：台指期夜盤報價（fetch_fut_quote：last、rate）；capital：隔日沖部位金額（config overnight.capital）。
    回傳 {need, side, lots, text}；名單空白回傳 None。"""
    rows = (doc or {}).get("rows") or []
    if not rows:
        return None
    nl, ns = sum(r["side"] == "long" for r in rows), sum(r["side"] == "short" for r in rows)
    net = 1 if nl >= ns else -1          # 名單以做多為主 → 怕大盤跌
    px = (fut or {}).get("last")
    tx = (fut or {}).get("rate")
    us = [v["chg"] for k, v in (live or {}).items() if k in ("ES=F", "NQ=F")]
    vals = us + ([tx] if tx is not None else [])
    worst = (min(vals) if net > 0 else max(vals)) if vals else 0.0
    need = (worst <= -trig) if net > 0 else (worst >= trig)
    lots = max(1, round(capital / (px * 10))) if px else None
    side = "放空" if net > 0 else "買進"
    head = f"🌃 夜盤避險提示 {doc['date']} 隔日沖名單（多 {nl}／空 {ns}）"
    mk = "、".join([f"{v['name']} {v['chg']:+.2f}%" for v in (live or {}).values()] + ([f"台指夜盤 {tx:+.2f}%（{px:g}）"] if tx is not None and px else []))
    if need and lots:
        act = f"建議{side}約 {lots} 口微台指（每 {capital / 1e4:,.0f} 萬部位；beta≈1、微台每點 10 元），隔天開盤出隔日沖時同步平倉"
    elif need:
        act = f"建議{side}微台指避險（抓不到夜盤價，口數＝部位 ÷（台指 × 10））"
    else:
        act = "目前不需避險（美股／夜盤沒有明顯不利），睡前可再看一次"
    return {"need": need, "side": side, "lots": lots, "text": f"{head}\n{mk}\n👉 {act}\n只是提示，不是買賣建議。"}
