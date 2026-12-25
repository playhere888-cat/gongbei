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
                     "val": round(sum(vals) / len(vals) / 1e8, 1)})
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
                "dy": e.get("dy"), "pb": e.get("pb"), "ig": implied_g(e.get("pe")), "mgChg": e.get("mgChg"), "bigChg": e.get("bigChg")}
    themes = [{"cat": cat, "items": [theme_item(c) for c in codes]} for cat, codes in THEMES.items()]
    return {"date": snaps[-1]["date"], "asof": asof or {}, "n": len(rows), "groups": groups, "rules": RULES, "themes": themes,
            "ai": {"n": len(ai_rows), "items": ai_rows[:AI_TOP],
                   "cats": [{"cat": cat, "n": sum(1 for r in ai_rows if r["code"] in codes),
                             "items": [r for r in ai_rows if r["code"] in codes][:2]}
                            for cat, codes in AI_CATS.items()]},
            "cmp": {"ai": agg(ai_rows), "oth": agg(oth)},   # AI vs 其他產業（通過名單中位數）
            "orders": orders}
