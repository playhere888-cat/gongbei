"""選股績效追蹤（2026-12-21 新增）：每天收盤後，把每檔做多候選「有沒有碰到進場價、停損、目標價」與照計畫操作的結果
逐筆記下來，累積勝率、盈虧比、平均報酬，輸出 docs/data/perf.json（網站「🎯 選股績效」與每週策略檢討都讀這份）。

只做紀錄與統計，不改任何選股、停損停利、通知規則；結果直接取自已凍結的盤後檢討（data/reviews/D.json），
所以和「檢討・績效」頁、模擬帳戶用的是同一套模擬，數字不會兩套。

每筆的判斷（做多候選）：
- 觸價：當天最高 ≥ 進場價＝碰到進場；最低 ≤ 停損＝碰到停損；最高 ≥ 目標＝碰到目標（只看當天有沒有碰到，不管先後、也不管有沒有進場）。
- 結果：照盤後檢討——開盤不在開盤區間＝不做（openskip）；開盤已 ≥ 進場價＝跳空不追（gap）；盤中碰到進場價才進場，
  進場後先碰停損就停損；漲幅達目標距離 70% 保本（breakeven）、達標後移動停損（trail，2026-12-23 起）；
  都沒碰到收盤出場（close）；沒碰到進場價＝未觸發（miss）。舊口徑（固定停利）另列 exitCompare 雙軌對照。
- 標記觀察（2026-12-23）：斐波位置/MA20 乖離/目標距前高/量比/rr 分組累積（byFib/byMaDev/byVol/byRr），
  只顯示不計分；觸發量能 trigVolRatio＝進場觸發分鐘累計量 ÷（近5日均量×已過交易時間比例），1 分 K 取樣估計。
- 同一天停損、目標都碰到時誰先：盤後檢討用日 K 推估（開盤靠近低點＝先低後高，反之先高後低）。
  有盤中 1 分 K（data/minutes/D.json.gz，約 15 秒取樣）時另外用分 K 看實際先碰哪個，記在 order；
  兩者不一致標 minuteDiff。只標示、不改檢討結果（要不要改用分 K 結算由使用者決定）。
  分 K 是取樣價，可能漏掉瞬間高低點；同一分鐘兩個都碰到記「同一分鐘」，無法判斷。
- 勝負：扣手續費、當沖稅、滑價來回 0.1%（做空另加借券費 0.08%）後淨損益 > 0 算勝（每檔 1 張，成本同盤後檢討 review.py，與 signals.json 同口徑）。
- 假設沒濾網（whatIf）：被「開盤不符」「跳空不追」擋掉的候選，假設照樣做（開盤已過進場價就開盤進場、停損目標同距離平移）
  的結果，給週檢討評估濾網值不值得留。只做參考，不併入正式績效。

perf.json 格式（schema "perf/1"）：
  summary.{all,last20,last5}：Stats；gapShort：竭盡缺口做空的 Stats（開盤／跌回昨收進、收盤出，無停損目標，不算觸價）
  Stats = {n 候選數, trades 實際進場筆數, win 勝筆, winRate %, avg 平均每筆淨報酬 %（＝期望值）, avgWin, avgLoss %,
           payoff 盈虧比（平均賺 ÷ 平均賠）, pf 獲利因子（總賺 ÷ 總賠）, sum 報酬加總 %, net 淨損益元（每檔 1 張）,
           maxDD 報酬加總曲線最大回落 %, loseStreak 最長連敗筆數}
  touch：{n, entry, stop, target}（候選中碰到的檔數）；results：各結果檔數
  byRank、byTag、byMarket、whatIf：[{label, ...Stats}]（筆數 < 10 時網頁標「樣本小」）
  daily：[{date, n, trades, win, sum, net, cum}]（舊到新）；curve：[[date, 累積報酬 %]]
  picks：逐筆（新到舊），欄位見 _row()；pending：有候選但還沒有正式收盤檢討的日期
"""
import gzip
import json
import os
from datetime import datetime, timedelta, timezone

from . import review, store
from .marks import cand_marks, fib_zone

TZ = timezone(timedelta(hours=8))
PICK_DIR = review.PICK_DIR
REVIEW_DIR = review.REVIEW_DIR
MIN_DIR = os.path.join("data", "minutes")
TRADED = ("target", "stop", "close", "breakeven", "trail")


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _minutes(d):
    try:
        with gzip.open(os.path.join(MIN_DIR, f"{d}.json.gz"), "rt", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError, EOFError):
        return None


def stats(rows):
    """rows：逐筆（含沒進場的）。只拿有 netPct 的算勝率等。"""
    tr = [r for r in rows if r.get("netPct") is not None]
    rets = [r["netPct"] for r in tr]
    w, l = [x for x in rets if x > 0], [x for x in rets if x <= 0]
    aw = sum(w) / len(w) if w else None
    al = sum(l) / len(l) if l else None
    cum = peak = dd = 0.0
    streak = worst = 0
    for x in rets:
        cum += x
        peak = max(peak, cum)
        dd = min(dd, cum - peak)
        streak = streak + 1 if x <= 0 else 0
        worst = max(worst, streak)
    return {"n": len(rows), "trades": len(tr), "win": len(w),
            "winRate": round(len(w) / len(tr) * 100) if tr else None,
            "avg": round(sum(rets) / len(rets), 2) if rets else None,
            "avgWin": round(aw, 2) if aw is not None else None, "avgLoss": round(al, 2) if al is not None else None,
            "payoff": round(aw / -al, 2) if aw is not None and al else None,
            "pf": round(sum(w) / -sum(l), 2) if l and sum(l) < 0 else None,
            "sum": round(sum(rets), 2), "net": sum(r.get("net") or 0 for r in tr),
            "maxDD": round(dd, 2), "loseStreak": worst}


def minute_order(bars, entry, stop, target, from_open=False):
    """用 1 分 K 看進場後先碰停損還是目標。bars：[[HHMM, 開, 高, 低, 收, 累計量]]（全市場只有 [HHMM, 收, 量]）。
    回傳 {"first": "stop"/"target"/"none"(收盤前都沒碰到)/None(無法判斷), "t": HHMM, "note": 說明}；沒進場回 None。"""
    entered = from_open
    for b in bars or []:
        if not b or str(b[0]) < "0900":
            continue
        hi, lo = (b[2], b[3]) if len(b) >= 6 else (b[1], b[1])
        if not isinstance(hi, (int, float)) or not isinstance(lo, (int, float)):
            continue
        first_bar = False
        if not entered:
            if hi < entry:
                continue
            entered, first_bar = True, True
        hs, ht = lo <= stop, hi >= target
        if hs and ht:
            return {"first": None, "t": b[0], "note": "同一分鐘都碰到"}
        if hs and first_bar:
            return {"first": None, "t": b[0], "note": "進場那一分鐘也碰到停損"}
        if hs:
            return {"first": "stop", "t": b[0]}
        if ht:
            return {"first": "target", "t": b[0]}
    return {"first": "none", "t": None} if entered else None


def _whatif(p, r, rc):
    """被開盤濾網或跳空規則擋掉的候選：假設照樣做的結果（開盤已過進場價就開盤進場）。"""
    q = {k: r.get(k) for k in ("open", "high", "low", "close")}
    p2 = {**p, "openMin": -1, "openMax": float("inf")}
    s = review.simulate(p2, q, {**rc, "gap_entry": "open"})
    return {"result": s["result"], "netPct": s.get("netPct"), "net": s.get("net"),
            **({"entry": s["entry"], "exit": s.get("exit")} if s.get("exit") is not None else {})}


def _trig_vol(bars, entry, avg_vol5):
    """觸發量能落檔：第一根碰到進場價的 1 分 K，累計量 vs 近5日均量（按已過交易時間 09:00~13:30 比例調整）。
    bars 取樣可能稀疏，屬估計；無 bars/均量回 None。"""
    if not bars or not entry or not avg_vol5:
        return None
    for b in bars:
        if not b or str(b[0]) < "0900" or len(b) < 6:
            continue
        if isinstance(b[2], (int, float)) and b[2] >= entry and isinstance(b[5], (int, float)):
            hh, mm = int(str(b[0])[:2]), int(str(b[0])[2:4])
            frac = max((hh * 60 + mm - 540) / 270, 1 / 270)
            return {"trigTime": str(b[0]), "trigCumVol": b[5],
                    "trigVolRatio": round(b[5] * 1000 / (avg_vol5 * frac), 2)}   # 分K累計量單位張，快照均量單位股
    return None


def _row(d, p, r, bars, rc, hist=None):
    en0, sp0, tp0 = p["entryPrice"], p["stopPrice"], p["targetPrice"]
    o, hi, lo, c = r.get("open"), r.get("high"), r.get("low"), r.get("close")
    ok = all(isinstance(x, (int, float)) and x > 0 for x in (o, hi, lo, c))
    row = {"date": d, "code": p["symbol"], "name": p.get("name", ""), "rank": p.get("rank") or r.get("rank"),
           "mkt": p.get("market"), "sector": p.get("sector"), "tags": p.get("tags") or [],
           "entry": en0, "stop": sp0, "target": tp0, "rr": p.get("riskReward"),
           "open": o, "high": hi, "low": lo, "close": c, "result": r.get("result")}
    if ok:
        row["touch"] = {"entry": hi >= en0, "stop": lo <= sp0, "target": hi >= tp0}
        row["mfe"] = round((hi / en0 - 1) * 100, 2)     # 當天最高離進場價 %
        row["mae"] = round((lo / en0 - 1) * 100, 2)     # 當天最低離進場價 %
        row["closePct"] = round((c / en0 - 1) * 100, 2)
    mk = {k: p[k] for k in ("fibPos", "fibZone", "ma20Dev", "tgtHiPct", "avgVol5") if p.get(k) is not None}
    if not mk and hist:
        mk = cand_marks(hist, en0, tp0)
    if mk:
        row.update(mk)
    row["volRatio"] = p.get("volumeRatio")
    if r.get("result") in TRADED:
        row.update(exitPrice=r.get("exit"), netPct=r.get("netPct"), pct=r.get("pct"), net=r.get("net"), amb=bool(r.get("amb")))
        if r.get("oldNetPct") is not None:
            row.update(oldResult=r.get("oldResult"), oldNetPct=r.get("oldNetPct"), oldNet=r.get("oldNet"))
        tv = _trig_vol(bars, r.get("entry") or en0, (mk or {}).get("avgVol5"))
        if tv:
            row.update(tv)
        if r.get("gapEntry"):
            row.update(gapEntry=True, tradeEntry=r.get("entry"), tradeStop=r.get("stop"), tradeTarget=r.get("target"))
        mo = minute_order(bars, r.get("entry"), r.get("stop"), r.get("target"), from_open=bool(r.get("gapEntry"))) if bars else None
        if mo:
            row["order"] = {"by": "1分K", **mo}
            fr = mo.get("first")
            if (fr == "stop" and r["result"] in ("target", "trail", "breakeven", "close")) or \
               (fr == "target" and r["result"] == "stop"):   # 分K先碰停損但日K結算獲利出場＝不一致
                row["minuteDiff"] = True
        elif r.get("amb"):
            row["order"] = {"by": "日K推估", "first": r["result"]}
    elif r.get("result") in ("openskip", "gap") and ok:
        row["whatIf"] = _whatif(p, r, rc)
    return row


def collect(cfg=None, days=None):
    """data/picks（盤前存檔）× data/reviews（正式檢討）→ 逐筆紀錄（舊到新）與還沒有正式檢討的日期。"""
    rc = review.review_cfg(cfg)
    days = days or rc["keep_days"]
    pick_days = sorted(f[:-5] for f in (os.listdir(PICK_DIR) if os.path.isdir(PICK_DIR) else []) if f.endswith(".json"))
    rows, gap_rows, pending, have = [], [], [], []
    snap_dates = store.dates()
    snap_cache = {}

    def hist_for(d, code):
        prev = [x for x in snap_dates if x < d][-60:]
        out = []
        for x in prev:
            if x not in snap_cache:
                snap_cache[x] = store.load(x) or {}
            q = (snap_cache[x].get("quotes") or {}).get(code)
            if q:
                out.append(q)
        return out
    for d in pick_days[-days:]:
        doc = _load(os.path.join(PICK_DIR, d + ".json")) or {}
        rv = _load(os.path.join(REVIEW_DIR, d + ".json"))
        if not rv:
            if doc.get("picks"):
                pending.append(d)
            continue
        have.append(d)
        by_sym = {x["symbol"]: x for x in rv.get("longs") or []}
        bars = _minutes(d) or {}
        for p in doc.get("picks") or []:
            r = by_sym.get(p["symbol"])
            if r:
                rows.append(_row(d, p, r, bars.get(p["symbol"]), rc, hist_for(d, p["symbol"])))
        if rv.get("gapMode") == "exhaust":
            for x in rv.get("gapShorts") or []:
                gap_rows.append({"date": d, "code": x["symbol"], "name": x.get("name", ""), "result": x.get("result"),
                                 "entry": x.get("entry"), "exitPrice": x.get("exit"), "netPct": x.get("netPct"), "net": x.get("net")})
    return rows, gap_rows, pending, have


def _groups(rows, keyf, order=None):
    g = {}
    for r in rows:
        for k in keyf(r):
            g.setdefault(k, []).append(r)
    keys = order or sorted(g, key=lambda k: -len(g[k]))
    return [{"label": k, **stats(g[k])} for k in keys if k in g]


def _rank_label(r):
    k = r.get("rank")
    return ["第 1 名"] if k == 1 else ["第 2～3 名"] if k in (2, 3) else ["第 4 名以後"] if k else ["無排名"]


def build(cfg=None, out_dir="docs"):
    rows, gap_rows, pending, have = collect(cfg)
    rc = review.review_cfg(cfg)
    last = lambda n: set(have[-n:])
    daily, cum, curve = [], 0.0, []
    for d in have:
        rs = [r for r in rows if r["date"] == d]
        s = stats(rs)
        cum += s["sum"]
        daily.append({"date": d, "n": s["n"], "trades": s["trades"], "win": s["win"], "sum": s["sum"], "net": s["net"], "cum": round(cum, 2)})
        if s["trades"]:
            curve.append([d, round(cum, 2)])
    results = {}
    for r in rows:
        results[r["result"]] = results.get(r["result"], 0) + 1
    tch = [r for r in rows if r.get("touch")]
    wi = [{**r, "netPct": r["whatIf"].get("netPct"), "net": r["whatIf"].get("net")} for r in rows if r.get("whatIf")]
    out = {"schema": "perf/1", "updated": datetime.now(TZ).strftime("%Y-%m-%d %H:%M"),
           "from": have[0] if have else None, "to": have[-1] if have else None, "days": len(have),
           "cost": {k: rc[k] for k in ("fee_rate", "fee_discount", "tax_rate", "min_fee", "shares", "slippage_rate", "borrow_rate")},  # 與 review/signals 同口徑：滑價 0.1%、借券 0.08%（2026-12-23）
           "summary": {"all": stats(rows), "last20": stats([r for r in rows if r["date"] in last(20)]),
                       "last5": stats([r for r in rows if r["date"] in last(5)])},
           "gapShort": stats(gap_rows),
           "touch": {"n": len(tch), **{k: sum(1 for r in tch if r["touch"][k]) for k in ("entry", "stop", "target")}},
           "results": results,
           "minute": {"checked": sum(1 for r in rows if (r.get("order") or {}).get("by") == "1分K"),
                      "diff": sum(1 for r in rows if r.get("minuteDiff"))},
           "byRank": _groups(rows, _rank_label, ["第 1 名", "第 2～3 名", "第 4 名以後", "無排名"]),
           "byTag": _groups(rows, lambda r: r["tags"] or ["無標籤"]),
           "byMarket": _groups(rows, lambda r: [{"TWSE": "上市", "TPEX": "上櫃"}.get((r.get("mkt") or "").upper(), "其他")]),
           "byFib": _groups(rows, lambda r: ["斐波" + r["fibZone"]] if r.get("fibZone") else [],
                            ["斐波低檔", "斐波中段", "斐波高檔"]),
           "byMaDev": _groups(rows, lambda r: ["乖離<5%"] if r.get("ma20Dev") is not None and r["ma20Dev"] < 5 else
                              ["乖離5~15%"] if r.get("ma20Dev") is not None and r["ma20Dev"] <= 15 else
                              ["乖離>15%"] if r.get("ma20Dev") is not None else [],
                              ["乖離<5%", "乖離5~15%", "乖離>15%"]),
           "byVol": _groups(rows, lambda r: ["量比>2.5"] if (r.get("volRatio") or 0) > 2.5 else
                            ["量比1.5~2.5"] if (r.get("volRatio") or 0) >= 1.5 else
                            ["量比<1.5"] if r.get("volRatio") is not None else [],
                            ["量比>2.5", "量比1.5~2.5", "量比<1.5"]),
           "byRr": _groups(rows, lambda r: ["rr<1.2⚠️"] if r.get("rr") is not None and r["rr"] < 1.2 else
                           ["rr≥1.2"] if r.get("rr") is not None else [], ["rr<1.2⚠️", "rr≥1.2"]),
           "exitCompare": {"new": stats(rows),
                           "old": stats([{**r, "netPct": r.get("oldNetPct"), "net": r.get("oldNet")}
                                         for r in rows if r.get("oldNetPct") is not None]),
                           "note": "新＝保本70%＋達標移動停損（2026-12-23 起，歷史重算）；舊＝固定停利/停損。20 筆進場後週檢討比較。"},
           "whatIf": _groups(wi, lambda r: [{"openskip": "開盤不符（濾網擋掉）", "gap": "跳空開高（不追）"}[r["result"]]]),
           "daily": daily, "curve": curve, "pending": pending,
           "picks": sorted(rows, key=lambda r: (r["date"], -(r.get("rank") or 99)), reverse=True)}
    os.makedirs(os.path.join(out_dir, "data"), exist_ok=True)
    with open(os.path.join(out_dir, "data", "perf.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    return out
