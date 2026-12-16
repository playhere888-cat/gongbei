"""🌙 隔日沖觀察名單（收盤進場 → 隔日開盤出場；裸 K ＋量能過濾）。

規則來自 3 年日線回測（扣來回成本約 0.4%，含證交稅 0.3%）：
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

from . import regime

DIR = os.path.join("data", "overnight")
COST = 0.4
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


def scan(snaps, i, umin=1e8):
    """第 i 天收盤後的名單。"""
    label, m3 = market_state(snaps, i)
    short_ok = label == "空頭趨勢" and m3 < 0
    rows = []
    for c, q in snaps[i]["quotes"].items():
        if not _stock(c) or (q.get("value") or 0) < umin:
            continue
        f = features(snaps, i, c)
        k = f and kind_of(f)
        if not k or (KINDS[k][1] < 0 and not short_ok):
            continue
        rows.append({"c": c, "n": q.get("name", c), "k": k, "side": "long" if KINDS[k][1] > 0 else "short", "exit": EXIT[k],
                     "close": q["close"], "chg": round(f["chg"], 2), "val": round(q["value"] / 1e8, 2),
                     "vr5": round(f["vr5"], 2), "body": round(f["body"], 2), "candle": candle_text(f)})
    rows.sort(key=lambda r: (list(KINDS).index(r["k"]), -r["val"]))
    return {"date": snaps[i]["date"], "regime": label, "m3": m3, "shortOk": short_ok, "rows": rows}


def settle(doc, nxt):
    """用隔天快照結算：ro＝隔日開盤出、rc＝隔日收盤出（%，已扣成本）。"""
    for r in doc["rows"]:
        q = nxt["quotes"].get(r["c"]) or {}
        sg = 1 if r["side"] == "long" else -1
        if q.get("open") and q.get("close"):
            r["ro"] = round((q["open"] / r["close"] - 1) * 100 * sg - COST, 2)
            r["rc"] = round((q["close"] / r["close"] - 1) * 100 * sg - COST, 2)
    doc["settled"] = nxt["date"]
    return doc


def record(snaps, umin=1e8):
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
    today = scan(snaps, len(snaps) - 1, umin)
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


def freeze(day):
    """推播後凍結當天名單（之後重建網站不覆蓋），讓結算的就是實際看到、下單的那份。"""
    path = os.path.join(DIR, f"{day}.json")
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return False
    doc["frozen"] = True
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


def build(snaps, umin=1e8, write=True):
    """網站：今天名單＋昨天名單結果＋回測。"""
    if len(snaps) < 25:
        return None
    today = record(snaps, umin) if write else scan(snaps, len(snaps) - 1, umin)
    prev = settle(scan(snaps, len(snaps) - 2, umin), snaps[-1])
    return {"today": today, "prev": prev, "names": {k: v[0] for k, v in KINDS.items()},
            "bt": backtest(snaps, umin), "btDays": len(snaps) - 26}


def notify_text(doc, top=5):
    """Discord：名單＋下單提醒（盤後定價 14:00～14:30）。沒有名單回傳 None。"""
    rows = (doc or {}).get("rows") or []
    if not rows:
        return None
    lines = [f"🌙 隔日沖觀察名單 {doc['date']}（{doc.get('regime') or '—'}・大盤近 3 日 {doc.get('m3', 0):+.1f}%）"]
    for k, (name, sg) in KINDS.items():
        rs = [r for r in rows if r["k"] == k]
        if not rs:
            continue
        how = ("現股買進" if sg > 0 else "融券賣出") + "→" + EXIT_TEXT[EXIT[k]]
        lines.append(f"{'🟥' if sg > 0 else '🟩'} {name}（{how}）")
        lines += [f"  {r['c']} {r['n']} {r['close']:g}（{r['chg']:+.1f}%）{r['val']:g} 億" for r in rs[:top]]
        if len(rs) > top:
            lines.append(f"  …另 {len(rs) - top} 檔見網站")
    lines.append("下單：14:00～14:30 盤後定價交易（以今日收盤價成交，不保證買到）；每檔小部位、分散。只是觀察名單，不是買賣建議。")
    return "\n".join(lines)
