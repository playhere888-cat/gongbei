"""波段個股推薦：大盤修正後、各產業挑估值低且 EPS／營收成長動能強的 2 檔。

明年 EPS 是模型估計（不是法人共識）：
  今年 EPS ≈ 前三季累計 EPS × 4/3
  明年 EPS ≈ 今年 EPS × (1 + 成長率)，成長率 = 單月營收年增與累計營收年增的平均，限制在 −20%～+40%
排序看四件事（各自在通過名單內排名後加權）：明年本益比低 35%、營收成長 25%、EPS 動能 25%、
營收品質 15%（單月年增高於累計年增＝近月加速，加月增率）
（EPS 動能 = 今年年化 EPS ÷ 近四季 EPS − 1，近四季 EPS 由收盤價 ÷ 本益比反推）。
"""

TOP = 2
GROWTH_CAP = (-20.0, 40.0)
RULES = {"min_value": 1e8,      # 近 20 日均成交金額（上市）
         "min_value_tpex": 5e7,  # 上櫃門檻一半（2026-12-25 上市櫃分開）
         "min_pe": 6.0,         # 目前本益比太低通常是景氣循環高峰（例如記憶體），明年 EPS 很難再成長
         "min_g": 5.0, "fpe": (5.0, 20.0), "max_peg": 1.0,
         "min_mom": -5.0,       # 今年年化 EPS 至少是近四季的 95%
         "max_dd": -10.0}       # 從近半年高點回檔至少 10%



# AI 概念股名單：依台灣 AI 產業地圖 10 大熱門產業鏈分類
AI_CATS = {
    "先進封裝 CoWoS/SoIC": ["2330", "3711", "2449", "6257", "3264", "6239", "8150"],
    "CCL 銅箔基板": ["2383", "6274", "6213", "6672", "4939"],
    "高階玻纖布": ["1815", "1802", "4554", "5475"],
    "IC 載板/ABF": ["3037", "8046", "3189", "4958", "6271"],
    "AI 伺服器/整機櫃": ["2382", "3231", "6669", "2317", "2356", "2376", "2324", "4938", "2357", "2377"],
    "液冷散熱": ["3017", "3324", "3653", "8996"],
    "矽光子/CPO/光通訊": ["3081", "6442", "3163", "3363", "4979", "3450", "4908", "2345", "6285"],
    "記憶體 DRAM/NAND/HBM": ["2408", "2344", "8299", "3260", "6770", "6531"],
    "被動元件 MLCC": ["2327", "2492", "3026", "2375"],
    "AI 電源供應/BBU": ["2308", "2301", "6781", "3211", "6282", "6415", "6138"],
    "晶片/ASIC/IP": ["2454", "3443", "3661", "2379", "3034", "3529", "6643", "6533", "5269", "4919"],
    "設備/檢測": ["6515", "2360", "3583", "3131", "6187", "6640", "2467", "3413", "6196", "3030", "6223", "6510"],
}
AI_CODES = {c for codes in AI_CATS.values() for c in codes}
# 2027 三主題（艾綸說精選，2026-12-18 使用者要求追蹤；先顯示觀察、不計分）
THEMES = {
    "🛡️ 資安": ["7765", "6690", "6590"],
    "🛰️ 太空": ["3491", "7717", "6285"],
    "🔲 ASIC": ["2454", "3661", "3443"],
}
AI_TOP = 5
# 隱含成長率（2026-12-22 使用者同意先顯示不計分）：葛拉漢 V=EPS×(8.5+2g)×4.4/Y 倒推
# g=(PE×Y/4.4−8.5)/2，EPS 用近四季（PE 反推）；Y=台灣10年公債殖利率 1.93%（2026-12-21，TPEx）
# 台灣利率低，隱含 g 普遍偏低甚至為負，看相對高低不看絕對值；不進分數與篩選。
Y_TW = 1.93
def implied_g(pe):
    return round((pe * Y_TW / 4.4 - 8.5) / 2, 1) if pe and pe > 0 else None

def _pct_rank(vals, reverse=False):
    order = sorted(range(len(vals)), key=lambda i: vals[i], reverse=reverse)
    n = max(len(vals) - 1, 1)
    out = [0.0] * len(vals)
    for r, i in enumerate(order):
        out[i] = 1 - r / n
    return out


# 波段短中長進出場計畫（2026-12-25 使用者選定三列一次做；影子顯示+追蹤，不改選股計分、非投資建議）
# 教訓背景：選對股抱錯段（臻鼎 659→262）缺的是出場紀律——進場區/停損/分批停利/移動停利/時間停損先寫成規則。
def _ma(closes, n):
    return sum(closes[-n:]) / len(closes[-n:]) if len(closes) >= n else None

def _atr(closes, highs, lows, n=14):
    trs = []
    for i in range(1, len(closes)):
        h = highs[i] if i < len(highs) and highs[i] else max(closes[i], closes[i-1])
        l = lows[i] if i < len(lows) and lows[i] else min(closes[i], closes[i-1])
        trs.append(max(h - l, abs(h - closes[i-1]), abs(l - closes[i-1])))
    return sum(trs[-n:]) / len(trs[-n:]) if trs else (closes[-1] * 0.02 if closes else None)

def plans(closes, highs=None, lows=None, rsi=None, mg_warn=False, yoy=None, mom=None):
    """回傳 [短,中,長] 計畫 dict：state 觀察/可進/失效、進場區、停損、目標1/2、移動停利、時間停損、rr、失效條件。"""
    if not closes:
        return []
    highs, lows = highs or [], lows or []
    cl, atr = closes[-1], _atr(closes, highs, lows) or closes[-1] * 0.02
    ma10, ma20, ma60, ma120 = _ma(closes, 10), _ma(closes, 20), _ma(closes, 60), _ma(closes, 120)
    hi, lo20 = max(closes), min(closes[-20:])
    lo60 = min(closes[-60:])
    def r2(x): return round(x, 2) if x is not None else None
    def mk(horizon, label, state, elo, ehi, trigger, stop, t1, t2, trail, tstop, invalid):
        entry = (elo + ehi) / 2 if elo and ehi else cl
        risk = entry - stop if stop and entry > stop else None
        resist = next((x for x in (ma60, hi) if x and x > entry * 1.02), t2)
        rr = round((resist - entry) / risk, 2) if risk and resist else None
        if state == "可進" and (rr is None or rr < 1.8 or mg_warn):
            state = "觀察"
            invalid = invalid + (["融資未退"] if mg_warn else []) + ([f"rr {rr} < 1.8"] if rr is not None and rr < 1.8 else [])
        return {"horizon": horizon, "label": label, "state": state, "entryLow": r2(elo), "entryHigh": r2(ehi),
                "trigger": trigger, "stop": r2(stop), "target1": r2(t1), "target2": r2(t2),
                "trail": trail, "timeStop": tstop, "rr": rr, "invalid": invalid}
    out = []
    # 短線 5–20 日：站回 MA20 後回測 MA10–20
    if ma20:
        elo, ehi = sorted((ma10 or ma20, ma20))
        elo, ehi = elo - 0.5 * atr, ehi + 0.5 * atr
        entry = (elo + ehi) / 2
        stop = max(lo20 - 0.5 * atr, entry * 0.92)
        risk = max(entry - stop, atr * 0.5)
        state = "失效" if cl < ma20 * 0.97 else ("可進" if cl >= ma20 and (rsi is None or 45 <= rsi <= 65) else "觀察")
        out.append(mk("short", "短 5–20日", state, elo, ehi, "站回月線後回測守住", stop,
                      entry + 1.5 * risk, entry + 2.5 * risk, "守 MA10 或高點-2ATR", "10日未達+0.5R減碼",
                      ["跌破月線3%"] if state == "失效" else []))
    # 中線 1–3 月：MA20>MA60 趨勢中回測 MA20–60
    if ma20 and ma60:
        elo, ehi = sorted((ma20, ma60))
        entry = (elo + ehi) / 2
        stop = max(min(ma60 * 0.97, lo60), entry * 0.88)
        risk = max(entry - stop, atr)
        trend = ma20 > ma60
        state = "失效" if (cl < ma60 * 0.95 or (not trend and cl < ma20)) else ("可進" if trend and elo * 0.98 <= cl <= ehi * 1.05 else "觀察")
        out.append(mk("mid", "中 1–3月", state, elo, ehi, "月線>季線回測不破", stop,
                      entry + 2 * risk, entry + 3.5 * risk, "守 MA20 或高點-15%", "40日未達+1R檢討",
                      ["月線<季線且價在月線下"] if state == "失效" else []))
    # 長線 3–12 月：估值回檔分批 + 基本面閘門 + 站回 MA60 啟動
    fund_ok = (yoy is None or yoy >= 0) and (mom is None or mom >= -5)
    batches = [round(hi * f, 2) for f in (0.85, 0.75, 0.65)]
    entry = batches[1]
    price_ok = bool(ma60 and cl >= ma60)
    state = "失效" if not fund_ok else ("可進" if price_ok and cl <= batches[0] else "觀察")
    p = mk("long", "長 3–12月", state, batches[2], batches[0], "回檔分批+站回季線啟動",
           entry * 0.8, entry * 1.5, entry * 2.0, "高點-20%或破MA120", "兩季營收/EPS無進展退出",
           [] if fund_ok else ["營收年增或EPS動能轉弱"])
    p["batches"] = batches
    if fund_ok and not price_ok:
        p["invalid"] = p["invalid"] + ["基本面過、價格未站回季線（不接飛刀）"]
    out.append(p)
    return out


# EMA 上穿影子（2026-12-25 使用者「可以，請進行進步」）：12/26 與 50/200 黃金交叉＋量能確認
# 只記錄對照、不改選股計分；交叉後績效由 swingtrack 追蹤，滿樣本再議是否升級。
def _ema(closes, n):
    if not closes:
        return []
    k = 2 / (n + 1)
    out = [closes[0]]
    for c in closes[1:]:
        out.append(out[-1] + k * (c - out[-1]))
    return out

def ema_shadow(closes, volr=None):
    if len(closes) < 30:
        return None
    def cross(fast_n, slow_n):
        f, sl = _ema(closes, fast_n), _ema(closes, slow_n)
        state = "多頭" if f[-1] > sl[-1] else "空頭"
        days = None
        for i in range(len(closes) - 1, 0, -1):
            if (f[i] - sl[i]) * (f[i - 1] - sl[i - 1]) <= 0 and f[i] != sl[i]:
                days = len(closes) - 1 - i
                break
        return {"state": state, "crossDaysAgo": days,
                "fresh": days is not None and days <= 5 and state == "多頭"}
    a, b = cross(12, 26), cross(50, 200)
    vol_ok = volr is not None and volr >= 1.2
    return {"ema12_26": a, "ema50_200": b, "volr": volr, "volConfirm": vol_ok,
            "signal": bool((a["fresh"] or b["fresh"]) and vol_ok)}


# 法人＋價量方向分影子（2026-12-25 使用者同意加進波段影子；統整建議：法人/量/趨勢各算一次防雜訊）
# 單一方向分 -100~+100 = 法人20日占量% 50 + 價量方向 30 + EMA狀態 20；只顯示徽章+追蹤，不改選股條件與計分。
# 升級門檻先寫死：影子滿60交易日、事件去重 n>=30、高/低組20/60日超額單調為正，才談進計分（上限15%）。
def _clamp(x, lo, hi):
    return max(lo, min(hi, x))

def instpv(snaps, code, closes, volr=None, ema=None):
    """法人(外資/投信5/20日)+價量+EMA 合成方向分；資料不足回中性（score 0、missing True）不判死。"""
    rows = [x for x in snaps[-20:] if x.get("inst")]
    chg20 = round((closes[-1] / closes[-20] - 1) * 100, 1) if len(closes) >= 20 and closes[-20] else None
    if len(rows) < 5 or not closes:
        return {"score": 0, "kind": "中性", "missing": True, "instDays": len(rows),
                "f5": None, "t5": None, "f20": None, "t20": None,
                "fPct20": None, "tPct20": None, "instPct20": None, "chg20": chg20, "volr": volr}
    def net(rs, key):
        return sum(((r["inst"].get(code) or {}).get(key) or 0) for r in rs)
    vol20 = sum(((r["quotes"].get(code) or {}).get("volume") or 0) for r in rows)
    f5, t5, f20, t20 = net(rows[-5:], "foreign"), net(rows[-5:], "trust"), net(rows, "foreign"), net(rows, "trust")
    def pct(x):
        return round(_clamp(x / vol20 * 100, -15, 15), 2) if vol20 else None  # winsorize 防極端值主導
    fp, tp = pct(f20), pct(t20)
    ip = round(_clamp((f20 + t20) / vol20 * 100, -15, 15), 2) if vol20 else None
    inst_part = _clamp((ip or 0) / 10, -1, 1) * 50
    pv_part = 0.0
    if chg20 is not None:
        pv_part = _clamp(chg20 / 15, -1, 1) * 20
        if volr is not None and chg20:
            pv_part += (1 if chg20 > 0 else -1) * _clamp(volr - 1, -0.5, 1) * 10
    ema_part = 0.0
    if ema:
        ema_part += 6 if ema["ema12_26"]["state"] == "多頭" else -6
        ema_part += 8 if ema["ema50_200"]["state"] == "多頭" else -8
        if ema.get("signal"):
            ema_part += 6
    score = int(round(_clamp(inst_part + pv_part + _clamp(ema_part, -20, 20), -100, 100)))
    if ip is not None and chg20 is not None and ip >= 3 and chg20 <= -3:
        kind = "逆勢接"
    elif score >= 25 and (ip or 0) > 0 and (chg20 or 0) > 0:
        kind = "支撐"
    elif score <= -25 and (ip or 0) < 0 and (chg20 or 0) < 0:
        kind = "出貨"
    else:
        kind = "中性"
    return {"score": score, "kind": kind, "missing": False, "instDays": len(rows),
            "f5": round(f5 / 1000), "t5": round(t5 / 1000),
            "f20": round(f20 / 1000), "t20": round(t20 / 1000),
            "fPct20": fp, "tPct20": tp, "instPct20": ip, "chg20": chg20, "volr": volr}


def candidates(snaps, ext, sectors=None, excl=None, rules=None):
    """回傳通過條件的個股（含分數），未分產業。"""
    R = {**RULES, **(rules or {})}
    sectors, excl = sectors or {}, excl or {}
    bad = set()
    for v in excl.values():
        if isinstance(v, (list, dict)):
            bad |= set(v)
    last = snaps[-1]
    leaders = {}
    for c, e in ext.items():
        sec, cap = sectors.get(c), (e or {}).get("cap")
        if sec and cap and cap > leaders.get(sec, (None, 0))[1]:
            leaders[sec] = (c, cap)
    leader_codes = {c for c, _ in leaders.values()}
    rows = []
    for c, q in last["quotes"].items():
        if not (len(c) == 4 and c.isdigit() and not c.startswith("00")) or c in bad:
            continue
        e, cl = ext.get(c) or {}, q.get("close")
        vals = [s["quotes"][c]["value"] for s in snaps[-20:] if c in s["quotes"]]
        _mv = R["min_value_tpex"] if q.get("market") == "TPEX" else R["min_value"]
        if not cl or not vals or sum(vals) / len(vals) < _mv:
            continue
        eps9, yoy, cyoy, pe = e.get("eps"), e.get("revYoY"), e.get("revCumYoY"), e.get("pe")
        if not eps9 or eps9 <= 0 or yoy is None or cyoy is None or not pe or pe < R["min_pe"]:
            continue
        hist = [s["quotes"][c]["close"] for s in snaps if c in s["quotes"]]
        hi, lo = max(hist), min(hist)
        e26, ttm = eps9 * 4 / 3, cl / pe
        graw = 0.5 * yoy + 0.5 * cyoy
        g = max(GROWTH_CAP[0], min(GROWTH_CAP[1], graw))
        e27 = e26 * (1 + g / 100)
        fpe = cl / e27 if e27 > 0 else None
        mom = (e26 / ttm - 1) * 100
        dd = (cl / hi - 1) * 100
        if (fpe is None or g < R["min_g"] or yoy < 0 or not R["fpe"][0] <= fpe <= R["fpe"][1]
                or fpe / g > R["max_peg"] or mom < R["min_mom"] or dd > R["max_dd"]):
            continue
        closes = [x["quotes"][c]["close"] for x in snaps if c in x["quotes"] and x["quotes"][c].get("close")]
        def ma(n):
            return sum(closes[-n:]) / len(closes[-n:]) if len(closes) >= n else None
        ma20, ma60 = ma(20), ma(60)
        rsi = None
        if len(closes) >= 15:
            dif = [closes[i] - closes[i - 1] for i in range(len(closes) - 14, len(closes))]
            gain = sum(d for d in dif if d > 0) / 14; loss = -sum(d for d in dif if d < 0) / 14
            rsi = round(100 - 100 / (1 + gain / loss)) if loss else 100
        v5 = sum(vals[-5:]) / len(vals[-5:]); v20 = sum(vals) / len(vals)
        rows.append({"code": c, "name": q.get("name", c), "sec": sectors.get(c) or "其他", "close": cl, "leader": c in leader_codes,
                     "pe": round(pe, 1), "fpe": round(fpe, 1), "peg": round(fpe / g, 2), "g": round(graw, 1),
                     "yoy": round(yoy, 1), "cyoy": round(cyoy, 1), "rev": e.get("rev"),
                     "revMoM": round(e["revMoM"], 1) if e.get("revMoM") is not None else None,
                     "accel": round(yoy - cyoy, 1), "eps9": round(eps9, 2), "e26": round(e26, 2),
                     "e27": round(e27, 2), "mom": round(mom, 1), "dd": round(dd, 1),
                     "pos": round((cl - lo) / (hi - lo) * 100) if hi > lo else 50,
                     "ma20": round((cl / ma20 - 1) * 100, 1) if ma20 else None,
                     "ma60": round((cl / ma60 - 1) * 100, 1) if ma60 else None,
                     "rsi": rsi, "volr": round(v5 / v20, 2) if v20 else None,
                     "mgChg": e.get("mgChg"), "bigChg": e.get("bigChg"),
                     "roe": round(e["eps"] * e["pb"] / cl * 100, 1) if e.get("eps") and e.get("pb") and cl else None,
                     "dy": e.get("dy"), "pb": e.get("pb"), "ig": implied_g(pe),
                     "val": round(sum(vals) / len(vals) / 1e8, 1),
                     "plans": plans(closes,
                                    [x["quotes"][c].get("high") for x in snaps if c in x["quotes"] and x["quotes"][c].get("close")],
                                    [x["quotes"][c].get("low") for x in snaps if c in x["quotes"] and x["quotes"][c].get("close")],
                                    rsi=rsi, mg_warn=(e.get("mgChg") or 0) > 100, yoy=yoy, mom=mom),
                     "ema": (_ema_s := ema_shadow(closes, volr=round(v5 / v20, 2) if v20 else None)),
                     "instpv": instpv(snaps, c, closes, volr=round(v5 / v20, 2) if v20 else None, ema=_ema_s)})
    if rows:
        a = _pct_rank([r["fpe"] for r in rows])
        b = _pct_rank([min(r["g"], GROWTH_CAP[1]) for r in rows], reverse=True)  # 爆量成長不額外加分
        m = _pct_rank([r["mom"] for r in rows], reverse=True)
        # 營收品質：單月年增高於累計年增＝近月加速（accel），再加月增率；兩者各半
        q1 = _pct_rank([r["accel"] for r in rows], reverse=True)
        q2 = _pct_rank([r["revMoM"] if r["revMoM"] is not None else -999 for r in rows], reverse=True)
        for r, x, y, z, w, v in zip(rows, a, b, m, q1, q2):
            r["score"] = round(100 * (0.35 * x + 0.25 * y + 0.25 * z + 0.15 * (0.5 * w + 0.5 * v)))
            # 融資未退懲罰（2026-12-18 使用者套入：融資斷頭賣壓未出清的反彈弱勢股扣分）
            mg = r.get("mgChg") or 0
            r["mgWarn"] = mg > 100
            if mg > 100:
                r["score"] = max(0, r["score"] - min(15, round(mg / 200)))
    return rows


def build(snaps, ext, sectors=None, excl=None, asof=None, top=TOP, orders=None):
    rows = candidates(snaps, ext, sectors, excl)
    by = {}
    for r in rows:
        by.setdefault(r["sec"], []).append(r)
    groups = []
    for sec, a in by.items():
        a.sort(key=lambda r: (-r["score"], r["fpe"]))
        groups.append({"sec": sec, "n": len(a), "items": a[:top]})
    groups.sort(key=lambda g: -g["items"][0]["score"])
    ai_rows = sorted((r for r in rows if r["code"] in AI_CODES), key=lambda r: (-r["score"], r["fpe"]))
    oth = [r for r in rows if r["code"] not in AI_CODES]

    def med(rs, k):
        vals = sorted(r[k] for r in rs if r.get(k) is not None)
        return round(vals[len(vals) // 2], 1) if vals else None

    def agg(rs):
        return {"n": len(rs), "score": med(rs, "score"), "fpe": med(rs, "fpe"), "g": med(rs, "g"),
                "revMoM": med(rs, "revMoM"), "dd": med(rs, "dd")}

    by_code = {r["code"]: r for r in rows}
    def theme_item(c):
        if c in by_code:
            return {**by_code[c], "pass": True}
        q = snaps[-1]["quotes"].get(c) or {}
        closes = [x["quotes"][c]["close"] for x in snaps if c in x["quotes"] and x["quotes"][c].get("close")]
        cl = q.get("close")
        def ma(n):
            return round((cl / (sum(closes[-n:]) / len(closes[-n:])) - 1) * 100, 1) if cl and len(closes) >= n else None
        rsi = None
        if len(closes) >= 15:
            dif = [closes[i] - closes[i - 1] for i in range(len(closes) - 14, len(closes))]
            gain = sum(d for d in dif if d > 0) / 14; loss = -sum(d for d in dif if d < 0) / 14
            rsi = round(100 - 100 / (1 + gain / loss)) if loss else 100
        e = ext.get(c) or {}
        return {"code": c, "name": q.get("name", c), "close": cl, "pass": False,
                "pe": round(e["pe"], 1) if e.get("pe") else None,
                "dd": round((cl / max(closes) - 1) * 100, 1) if cl and closes else None,
                "ma20": ma(20), "ma60": ma(60), "rsi": rsi,
                "roe": round(e["eps"] * e["pb"] / cl * 100, 1) if e.get("eps") and e.get("pb") and cl else None,
                "dy": e.get("dy"), "pb": e.get("pb"), "ig": implied_g(e.get("pe")), "mgChg": e.get("mgChg"), "bigChg": e.get("bigChg"),
                "plans": plans(closes, rsi=rsi, mg_warn=(e.get("mgChg") or 0) > 100,
                               yoy=e.get("revYoY"), mom=None) if closes else [],
                "ema": (_te := ema_shadow(closes) if closes else None),
                "instpv": instpv(snaps, c, closes, ema=_te) if closes else None}
    themes = [{"cat": cat, "items": [theme_item(c) for c in codes]} for cat, codes in THEMES.items()]
    return {"date": snaps[-1]["date"], "asof": asof or {}, "n": len(rows), "groups": groups, "rules": RULES, "themes": themes,
            "ai": {"n": len(ai_rows), "items": ai_rows[:AI_TOP],
                   "cats": [{"cat": cat, "n": sum(1 for r in ai_rows if r["code"] in codes),
                             "items": [r for r in ai_rows if r["code"] in codes][:2]}
                            for cat, codes in AI_CATS.items()]},
            "cmp": {"ai": agg(ai_rows), "oth": agg(oth)},   # AI vs 其他產業（通過名單中位數）
            "orders": orders}
