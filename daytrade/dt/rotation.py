"""族群輪動觀察標籤（2026-12-21 新增，來源：阮蕙慈 Reel 操作口訣）。

規則：新族群出大量、龍頭漲停帶小弟；個股三天未過高守五日線。
只顯示觀察、不計分、不改選股／通知規則；觀察兩週後檢討（2027-01-04）。
"""
RULES = {"vol_ratio_min": 1.5,   # 族群今日成交值 / 前 20 日平均成交值 ≥ 此值＝出大量
         "look": 20,
         "min_members": 5,       # 族群至少幾檔才判斷
         "limitup_pct": 9.4,     # 漲停認定（與隔日沖一致）
         "up_ratio_min": 0.6}    # 族群上漲家數比（龍頭帶小弟）


def _stock(c):
    return len(c) == 4 and c.isdigit() and not c.startswith("00")


def sector_rotation(snaps, sectors):
    """回傳 {產業別: {vr, lu, up, n}}，只含符合「出大量＋龍頭漲停帶小弟」的族群。"""
    look = RULES["look"]
    if len(snaps) < 6 or not sectors:
        return {}
    win = snaps[-(look + 1):]
    vals = []
    for sn in win:
        v = {}
        for c, q in sn["quotes"].items():
            g = sectors.get(c)
            if g and _stock(c) and q.get("value"):
                v[g] = v.get(g, 0.0) + q["value"]
        vals.append(v)
    last = win[-1]["quotes"]
    out = {}
    for g, today_val in vals[-1].items():
        members = [c for c, q in last.items()
                   if sectors.get(c) == g and _stock(c) and q.get("close") and q.get("prev_close")]
        if len(members) < RULES["min_members"]:
            continue
        prev = [v.get(g, 0.0) for v in vals[:-1]]
        base = sum(prev) / len(prev) if prev else 0
        if not base:
            continue
        vr = today_val / base
        if vr < RULES["vol_ratio_min"]:
            continue
        chgs = [(last[c]["close"] / last[c]["prev_close"] - 1) * 100 for c in members]
        lu = sum(x >= RULES["limitup_pct"] for x in chgs)
        up = sum(x > 0 for x in chgs)
        if lu >= 1 and up / len(members) >= RULES["up_ratio_min"]:
            out[g] = {"vr": round(vr, 2), "lu": lu, "up": up, "n": len(members)}
    return out


def defense_5d(highs, closes):
    """三天未過高且跌破五日線 → True（防守提醒）。資料不足回 False。

    三天未過高：最近 3 日最高價都沒超過再往前 10 日的最高價。
    """
    h = [x for x in highs if x]
    c = [x for x in closes if x]
    if len(h) < 13 or len(c) < 5:
        return False
    if max(h[-3:]) > max(h[-13:-3]):
        return False
    ma5 = sum(c[-5:]) / 5
    return c[-1] < ma5


def _clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def rotation_score(chg1, mkt_chg, ratio, delta_pp, up, dn, lu, f5, val):
    """族群輪替分數 0–100（2026-12-24，只顯示不計分選股）。

    四因子：相對強弱 30（族群今日漲幅−全市場成交值加權漲幅，±3% 封頂）
    ＋成交值占比 30（占比倍數 0.8→1.5 給 15、占比增加 0→2pp 給 15）
    ＋廣度 25（上漲家數比 15＋漲停家數 0→5 檔給 10）
    ＋法人同向 15（外資＋投信 5 日買超占族群成交值 0→10%；無資料給中性 7）。
    回傳 (分數, 是否輪替中)：達標需分數≥65 且倍數≥1.3、占比增加≥0.5pp、
    上漲比≥45%、相對強弱>0，避免小族群自嗨或量大殺出被誤標。
    """
    rs = (chg1 or 0.0) - (mkt_chg or 0.0)
    pts = _clamp((rs + 3) / 6) * 30
    pts += _clamp(((ratio or 0.0) - 0.8) / 0.7) * 15
    pts += _clamp((delta_pp or 0.0) / 2) * 15
    breadth = up / (up + dn) if (up + dn) else 0.0
    pts += breadth * 15 + _clamp((lu or 0) / 5) * 10
    if f5 is None:
        pts += 7
    elif f5 > 0 and val:
        pts += _clamp((f5 / val) / 0.10) * 15
    score = round(pts)
    on = (score >= 65 and (ratio or 0) >= 1.3 and (delta_pp or 0) >= 0.5
          and breadth >= 0.45 and rs > 0)
    return score, on
