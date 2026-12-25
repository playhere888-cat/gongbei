"""籌碼追蹤：當日收盤外資／投信買賣超，挑出籌碼明顯變化的個股，附追蹤建議與歷史統計。

分類（每檔只歸一類，依序判斷）：
  both       土洋同買：外資、投信同買（各 ≥ 成交量 1%），合計買超 ≥ 成交量 8%
  trust_turn 投信轉買：投信前 5 日沒買（合計 ≤ 0），今天買超 ≥ 成交量 3%
  trust_run  投信連買：投信連買 ≥ 3 天，今天買超 ≥ 成交量 2%
  foreign_turn 外資轉買：外資前 3 日都賣超，今天買超 ≥ 成交量 8%
  div        法人逆勢買：外資＋投信買超 ≥ 成交量 10%，但股價收跌 ≥ 1%
  both_sell  土洋同賣：外資、投信同賣，合計賣超 ≥ 成交量 8%（警示）
  trust_out  投信轉賣：投信先前連買 ≥ 3 天，今天賣超 ≥ 成交量 2%（警示）
另外都要求：普通股、近 5 日均成交值 ≥ umin、該類主角（投信類看投信、外資轉買看外資、其餘看兩者合計）淨額 ≥ min_amt。

歷史統計：用過去有法人資料的每一天跑同樣規則，算訊號後隔日、5 日的收盤報酬與上漲比例（未扣成本，只供參考）。
"""

from .marks import mkt_min

KINDS = {
    "both": ("土洋同買", 1),
    "trust_turn": ("投信轉買", 1),
    "trust_run": ("投信連買", 1),
    "foreign_turn": ("外資轉買", 1),
    "div": ("法人逆勢買", 1),
    "both_sell": ("土洋同賣", -1),
    "trust_out": ("投信轉賣", -1),
}


def _stock(c):
    return len(c) == 4 and c.isdigit() and not c.startswith("00")


def _seq(snaps, i, code, key, n):
    """第 i 天之前（不含）最近 n 天的法人買賣超（張），由近到遠；沒有法人資料的天停止。"""
    out = []
    for j in range(i - 1, max(-1, i - 1 - n), -1):
        ins = snaps[j].get("inst")
        if not ins:
            break
        out.append(((ins.get(code) or {}).get(key) or 0) / 1000)
    return out


def classify(snaps, i, umin=1e8, min_amt=2e7):
    """第 i 天的籌碼變化名單：[{c, n, kind, close, chg, f, t, fp, tp, amt, fDays, tDays, lo, hi}]。"""
    s = snaps[i]
    ins = s.get("inst") or {}
    if not ins:
        return []
    out = []
    for c, q in s["quotes"].items():
        r = ins.get(c)
        if not (r and _stock(c) and q.get("close") and q.get("volume") and q.get("prev_close")):
            continue
        vals = [snaps[j]["quotes"][c]["value"] for j in range(max(0, i - 4), i + 1) if c in snaps[j]["quotes"]]
        if not vals or sum(vals) / len(vals) < mkt_min(umin, q.get("market")):
            continue
        vol = q["volume"] / 1000
        f, t = (r.get("foreign") or 0) / 1000, (r.get("trust") or 0) / 1000
        if vol <= 0:
            continue
        fp, tp, chg = f / vol * 100, t / vol * 100, (q["close"] / q["prev_close"] - 1) * 100
        fh, th = _seq(snaps, i, c, "foreign", 10), _seq(snaps, i, c, "trust", 10)   # 連買天數最多看 10 日
        t_run = 1 if t > 0 else 0
        for x in th:
            if x > 0 and t_run:
                t_run += 1
            else:
                break
        prev_t_run = 0
        for x in th:
            if x > 0:
                prev_t_run += 1
            else:
                break
        kind = None
        if f > 0 and t > 0 and fp + tp >= 8 and min(fp, tp) >= 1:
            kind = "both"
        elif t > 0 and tp >= 3 and len(th) >= 5 and sum(th[:5]) <= 0:
            kind = "trust_turn"
        elif t_run >= 3 and tp >= 2:
            kind = "trust_run"
        elif f > 0 and fp >= 8 and len(fh) >= 3 and all(x < 0 for x in fh[:3]):
            kind = "foreign_turn"
        elif f + t > 0 and fp + tp >= 10 and chg <= -1:
            kind = "div"
        elif f < 0 and t < 0 and fp + tp <= -8:
            kind = "both_sell"
        elif t < 0 and tp <= -2 and prev_t_run >= 3:
            kind = "trust_out"
        if not kind:
            continue
        # 金額看該類的主角：投信類看投信、外資轉買看外資，其餘看外資＋投信
        amt = (t if kind.startswith("trust") else f if kind == "foreign_turn" else f + t) * 1000 * q["close"]
        if abs(amt) < min_amt:
            continue
        f_days = _days([f] + fh)
        out.append({"c": c, "n": q.get("name", c), "kind": kind, "close": q["close"], "chg": round(chg, 2),
                    "f": round(f), "t": round(t), "fp": round(fp, 1), "tp": round(tp, 1), "amt": round(amt / 1e8, 2),
                    "fDays": f_days, "tDays": _days([t] + th), "lo": q.get("low"), "hi": q.get("high")})
    return out


def _days(seq):
    """正＝連買天數、負＝連賣天數（seq 由近到遠，含今天）。"""
    if not seq or not seq[0]:
        return 0
    sign, n = (1 if seq[0] > 0 else -1), 0
    for x in seq:
        if x * sign > 0:
            n += 1
        else:
            break
    return n * sign


def advice(r):
    """一句追蹤建議（看價位，不是買賣指令）。"""
    lo, hi = r.get("lo"), r.get("hi")
    k = r["kind"]
    if k == "both":
        return f"土洋同步站買方：明天守 {lo:g}（今日低點）籌碼續強；開高不追，回測不破再看；外資或投信轉賣就降評"
    if k == "trust_turn":
        return f"投信剛開始布局，常會連買數天：追蹤投信是否續買；收盤跌破 {lo:g} 代表沒人護盤"
    if k == "trust_run":
        return f"投信連買 {r['tDays']} 天：作帳行情延續中，守 {lo:g} 續追蹤；投信一轉賣就出場觀望"
    if k == "foreign_turn":
        return f"外資由賣轉買：看明天能否續買、站上 {hi:g}（今日高點）才算確認；只買一天常是回補"
    if k == "div":
        return f"股價跌、法人逆勢接：留意 {lo:g} 能否守住，止跌翻紅才跟；續跌代表賣壓更大"
    if k == "both_sell":
        return f"土洋同賣：短線避開做多；反彈到 {hi:g} 附近是壓力，做空可等反彈不過"
    if k == "trust_out":
        return f"投信連買後轉賣（可能獲利了結）：持有者減碼，跌破 {lo:g} 走弱機率高"
    return ""


def backtest(snaps, umin=1e8, min_amt=2e7, start=None):
    """過去每一天跑 classify，統計隔日／5 日收盤報酬（%）：{kind: {n, d1, w1, d5, w5}}。"""
    acc = {}
    end = len(snaps) - 1
    base = {"d1": [], "d5": []}
    for i in range(start or 0, end):
        if not snaps[i].get("inst"):
            continue
        for c, q in snaps[i]["quotes"].items():   # 基準：同期間所有同門檻股票（看訊號有沒有比大盤好）
            if not (_stock(c) and q.get("close") and q.get("value", 0) >= mkt_min(umin, q.get("market"))):
                continue
            for k, n in (("d1", 1), ("d5", 5)):
                q2 = snaps[i + n]["quotes"].get(c) if i + n <= end else None
                if q2 and q2.get("close"):
                    base[k].append((q2["close"] / q["close"] - 1) * 100)
        for r in classify(snaps, i, umin, min_amt):
            a = acc.setdefault(r["kind"], {"d1": [], "d5": []})
            for k, n in (("d1", 1), ("d5", 5)):
                if i + n <= end:
                    q = snaps[i + n]["quotes"].get(r["c"])
                    if q and q.get("close"):
                        a[k].append((q["close"] / r["close"] - 1) * 100)
    out = {"base": {"n": len(base["d1"]), "d1": round(sum(base["d1"]) / len(base["d1"]), 2) if base["d1"] else None,
                    "w1": round(sum(x > 0 for x in base["d1"]) / len(base["d1"]) * 100) if base["d1"] else None,
                    "n5": len(base["d5"]), "d5": round(sum(base["d5"]) / len(base["d5"]), 2) if base["d5"] else None,
                    "w5": round(sum(x > 0 for x in base["d5"]) / len(base["d5"]) * 100) if base["d5"] else None}}
    for kind, a in acc.items():
        d1, d5 = a["d1"], a["d5"]
        out[kind] = {"n": len(d1),
                     "d1": round(sum(d1) / len(d1), 2) if d1 else None, "w1": round(sum(x > 0 for x in d1) / len(d1) * 100) if d1 else None,
                     "n5": len(d5),
                     "d5": round(sum(d5) / len(d5), 2) if d5 else None, "w5": round(sum(x > 0 for x in d5) / len(d5) * 100) if d5 else None}
    return out


def build(snaps, sectors=None, umin=1e8, min_amt=2e7, top=8):
    """網站用：今天名單（每類前 top 檔，依淨額）、昨天名單今天表現、歷史統計。"""
    i = len(snaps) - 1
    while i >= 0 and not snaps[i].get("inst"):
        i -= 1
    if i < 1:
        return None
    rows = classify(snaps, i, umin, min_amt)
    for r in rows:
        r["sec"] = (sectors or {}).get(r["c"], "")
        r["adv"] = advice(r)
    groups = {}
    for k in KINDS:
        g = sorted((r for r in rows if r["kind"] == k), key=lambda r: -abs(r["amt"]))
        if g:
            groups[k] = g[:top]
    # 昨天名單今天表現（隔天收盤報酬、法人有沒有延續）
    prev = None
    j = i - 1
    while j >= 0 and not snaps[j].get("inst"):
        j -= 1
    if j >= 0:
        today_q, today_i = snaps[i]["quotes"], snaps[i].get("inst") or {}
        res = []
        for r in classify(snaps, j, umin, min_amt):
            q = today_q.get(r["c"])
            if not q or not q.get("close"):
                continue
            ti = today_i.get(r["c"]) or {}
            f, t = (ti.get("foreign") or 0) / 1000, (ti.get("trust") or 0) / 1000
            sign = KINDS[r["kind"]][1]
            res.append({"c": r["c"], "n": r["n"], "kind": r["kind"], "chg": round((q["close"] / r["close"] - 1) * 100, 2),
                        "f": round(f), "t": round(t), "cont": (f + t) * sign > 0})
        res.sort(key=lambda x: (list(KINDS).index(x["kind"]), -x["chg"] * KINDS[x["kind"]][1]))
        prev = {"date": snaps[j]["date"], "rows": res,
                "hit": round(sum(1 for x in res if x["chg"] * KINDS[x["kind"]][1] > 0) / len(res) * 100) if res else None}
    first = next((k for k, s in enumerate(snaps) if s.get("inst")), 0)
    return {"date": snaps[i]["date"], "names": {k: v[0] for k, v in KINDS.items()},
            "groups": groups, "total": len(rows), "prev": prev,
            "stats": backtest(snaps[:i + 1], umin, min_amt, start=first), "days": i - first + 1}
