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
  兩者不一致標 minuteDiff。日 K 推估的移動停利用當天最高點回落計算，偏樂觀；minuteCheck 是同一批交易的對照。只標示、不改檢討結果（要不要改用分 K 結算由使用者決定）。
  分 K 是取樣價，可能漏掉瞬間高低點；同一分鐘兩個都碰到記「同一分鐘」，無法判斷。
- 勝負：扣手續費、當沖稅、滑價來回 0.1%（做空另加借券費 0.08%）後淨損益 > 0 算勝（每檔 1 張，成本同盤後檢討 review.py，與 signals.json 同口徑）。
- 假設沒濾網（whatIf）：被「開盤不符」「跳空不追」擋掉的候選，假設照樣做（開盤已過進場價就開盤進場、停損目標同距離平移）
  的結果，給週檢討評估濾網值不值得留。只做參考，不併入正式績效。

perf.json 格式（schema "perf/1"）：
  summary.{all,last20,last5}：Stats；gapShort：竭盡缺口做空的 Stats（開盤／跌回昨收進、收盤出，無停損目標，不算觸價）
  Stats = {n 候選數, trades 實際進場筆數, win 勝筆, winRate %, avg 平均每筆淨報酬 %（＝期望值）, avgWin, avgLoss %,
           payoff 盈虧比（平均賺 ÷ 平均賠）, pf 獲利因子（總賺 ÷ 總賠）, sum 報酬加總 %, net 淨損益元（每檔 1 張）,
           maxDD 報酬加總曲線最大回落 %, loseStreak 最長連敗筆數}
  short：做空候選的 Stats（all、last5；不併入上面的做多統計）；shortPicks：做空逐筆
  minuteCheck.{long,short}：同一批交易「盤後檢討（日 K 推估先後）」對「1 分 K 核對（照盤中通知：到目標先出一半）」，
    {checked 核對得到的筆數, traded 進場筆數, daily: Stats, minute: Stats, flip 賺賠相反的筆數}；逐筆在 picks[].minute
  touch：{n, entry, stop, target}（候選中碰到的檔數）；results：各結果檔數
  byRank、byTag、byMarket、whatIf：[{label, ...Stats}]（筆數 < 10 時網頁標「樣本小」）
  daily：[{date, n, trades, win, sum, net, cum}]（舊到新）；curve：[[date, 累積報酬 %]]
  gapStop、gapMktOpen、maDevWatch：缺口做空停損試算、缺口做空依大盤開盤分組、月線乖離觀察（2026-12-28 起，見各函式說明；只記錄）
  picks：逐筆（新到舊），欄位見 _row()；pending：有候選但還沒有正式收盤檢討的日期
"""
import gzip
import json
import os
from datetime import datetime, timedelta, timezone

from . import review, store
from .marks import cand_marks

TZ = timezone(timedelta(hours=8))
PICK_DIR = review.PICK_DIR
REVIEW_DIR = review.REVIEW_DIR
MIN_DIR = os.path.join("data", "minutes")
TRADED = ("target", "stop", "close", "breakeven", "trail")


_load = store.load_json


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


LAST_TRADE = "1324"   # 13:25 起是收盤集合競價的試撮價，不是成交價
MIN_BARS = 10         # 分 K 太少（監控中途才啟動）就不拿來判斷


def clean_bars(bars, low, high):
    """去掉不是成交價的取樣：09:00 前、13:25 後的試撮，以及超出官方當天高低點的價格（2026-12-25：約 1.5% 的取樣有這問題）。"""
    out = []
    for b in bars or []:
        if not b or not "0900" <= str(b[0]) <= LAST_TRADE:
            continue
        px = b[1:5] if len(b) >= 6 else b[1:2]
        if all(isinstance(x, (int, float)) for x in px) and (not low or min(px) >= low - 1e-6) and (not high or max(px) <= high + 1e-6):
            out.append(b)
    return out


def minute_settle(bars, r, rc, short=False):
    """照盤中通知的做法，用 1 分 K 的實際先後重算一筆：碰進場價進場 → 碰停損（或走到目標 70% 後回到進場價）全出
    → 到目標先出一半，另一半自最高點回落目標距離 50% 出 → 都沒碰到收盤出。成本同盤後檢討。
    bars 要先過 clean_bars；價格取停損／停利線（跟盤後檢討一樣，不算滑過頭的部分）。
    取樣約 1～4 分鐘一筆，會漏掉瞬間高低點；分 K 不夠、沒取樣到進場或漏掉關鍵高低點就回 None（無法核對）。只供對照，不改正式檢討。"""
    sg = -1 if short else 1
    en, sp, tp, close = (r.get(k) for k in ("entry", "stop", "target", "close"))
    if len(bars or []) < MIN_BARS or not all((en, sp, tp, close)):
        return None
    en, sp, tp = en * sg, sp * sg, tp * sg
    span = tp - en
    if span <= 0:
        return None
    # 官方高低點碰過停損或目標、取樣卻從沒看到：不知道發生在什麼時候，不硬判
    seen = [x * sg for b in bars for x in ((b[2], b[3]) if len(b) >= 6 else (b[1],))]
    off = [x * sg for x in (r.get("high"), r.get("low")) if x]
    if off and ((max(off) >= tp > max(seen)) or (min(off) <= sp < min(seen))):
        return None
    entered, at_t = bool(r.get("gapEntry")), None
    be = half = False
    peak, res, ex = en, "close", close * sg
    for b in bars:
        px = [x * sg for x in ((b[2], b[3], b[4]) if len(b) >= 6 else (b[1],))]
        hi, lo = max(px), min(px)
        if not entered:
            if hi < en:
                continue
            entered, at_t = True, str(b[0])
            hi = lo = px[-1]      # 進場那一分鐘不知道先後，只看那分鐘最後的價格
        line = max(sp, en if be else sp, peak - review.TRAIL_FRAC * span if half else sp)
        if lo <= line:
            res, ex = ("trail" if half else "breakeven" if be else "stop"), line
            break
        peak = max(peak, hi)
        be = be or peak >= en + review.BE_AT * span
        half = half or peak >= tp
    if not entered:
        return None
    n, e, x = rc["shares"], abs(en), abs((tp + ex) / 2 if half else ex)
    buy, sell = (x * n, e * n) if short else (e * n, x * n)
    net = round(sell - buy) - review._cost(buy, sell, rc, short=short)
    return {"result": "half" if half else res, "exit": round(x, 2), "net": net, "netPct": round(net / (e * n) * 100, 2),
            **({"entryT": at_t} if at_t else {})}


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
    bars = clean_bars(bars, lo, hi) if ok else None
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
            ms = minute_settle(bars, r, rc)
            if ms:
                row["minute"] = ms
        elif r.get("amb"):
            row["order"] = {"by": "日K推估", "first": r["result"]}
    elif r.get("result") in ("openskip", "gap") and ok:
        row["whatIf"] = _whatif(p, r, rc)
    return row


def _short_row(d, p, r, bars, rc):
    """做空候選逐筆（2026-12-25 補上；以前選股績效只有做多與竭盡缺口）。"""
    row = {"date": d, "code": p["symbol"], "name": p.get("name", ""), "rank": p.get("rank") or r.get("rank"),
           "entry": r.get("entry"), "stop": r.get("stop"), "target": r.get("target"), "rr": p.get("riskReward"),
           "open": r.get("open"), "high": r.get("high"), "low": r.get("low"), "close": r.get("close"), "result": r.get("result")}
    if r.get("result") in TRADED:
        row.update(exitPrice=r.get("exit"), netPct=r.get("netPct"), net=r.get("net"), amb=bool(r.get("amb")))
        if r.get("oldNetPct") is not None:
            row.update(oldResult=r.get("oldResult"), oldNetPct=r.get("oldNetPct"), oldNet=r.get("oldNet"))
        ms = minute_settle(clean_bars(bars, r.get("low"), r.get("high")), r, rc, short=True)
        if ms:
            row["minute"] = ms
    return row


def minute_check(rows):
    """同一批交易：盤後檢討（日 K 推估）與 1 分 K 核對的結果並列。"""
    both = [r for r in rows if r.get("minute")]
    return {"checked": len(both), "traded": sum(1 for r in rows if r.get("netPct") is not None),
            "daily": stats(both), "minute": stats([{**r, **r["minute"]} for r in both]),
            "flip": sum(1 for r in both if (r["netPct"] > 0) != (r["minute"]["netPct"] > 0))}


def collect(cfg=None, days=None):
    """data/picks（盤前存檔）× data/reviews（正式檢討）→ 逐筆紀錄（舊到新）與還沒有正式檢討的日期。"""
    rc = review.review_cfg(cfg)
    days = days or rc["keep_days"]
    pick_days = sorted(f[:-5] for f in (os.listdir(PICK_DIR) if os.path.isdir(PICK_DIR) else []) if f.endswith(".json"))
    rows, short_rows, gap_rows, pending, have = [], [], [], [], []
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
            if doc.get("picks") or doc.get("shorts"):
                pending.append(d)
            continue
        have.append(d)
        by_sym = {x["symbol"]: x for x in rv.get("longs") or []}
        bars = _minutes(d) or {}
        for p in doc.get("picks") or []:
            r = by_sym.get(p["symbol"])
            if r:
                rows.append(_row(d, p, r, bars.get(p["symbol"]), rc, hist_for(d, p["symbol"])))
        by_short = {x["symbol"]: x for x in rv.get("shorts") or []}
        for p in doc.get("shorts") or []:
            if p["symbol"] in by_short:
                short_rows.append(_short_row(d, p, by_short[p["symbol"]], bars.get(p["symbol"]), rc))
        if rv.get("gapMode") == "exhaust":
            for x in rv.get("gapShorts") or []:
                gap_rows.append({"date": d, "code": x["symbol"], "name": x.get("name", ""), "result": x.get("result"),
                                 "entry": x.get("entry"), "exitPrice": x.get("exit"), "netPct": x.get("netPct"), "net": x.get("net")})
                if d >= WATCH_FROM and x.get("netPct") is not None:
                    gap_rows[-1]["mktOpen"] = mkt_open_gap(store.load(d))
                trial = gap_stop_trial(bars.get(x["symbol"]), x, rc) if d >= WATCH_FROM and x.get("netPct") is not None else None
                if trial:
                    gap_rows[-1]["stopTrial"] = trial
    return rows, short_rows, gap_rows, pending, have


WATCH_FROM = "2026-12-28"          # 2026-12-25 使用者拍板的觀察項目，從下一個交易日開始累積；只記錄，不改選股與通知
MA_DEV_MIN = 5.0                   # 月線乖離分界 %
GAP_STOPS = (3.0, 5.0)             # 竭盡缺口做空試算的停損 %（先定兩檔，不事後挑最好看的）


def gap_stop_trial(bars, r, rc, levels=GAP_STOPS):
    """竭盡缺口做空若設停損：進場（跌回昨收）後，1 分 K 取樣價漲到進場價 +N% 就回補，否則收盤回補。
    回補價用當下取樣價（不用停損價），比較接近急拉時買到的價格。回傳 {"3": netPct, "5": netPct} 或 None（無法核對）。
    收盤前沒取樣到、但收盤價已過停損：照收盤價算。全市場取樣（只有收盤價）第一筆就已跌回昨收：不知道何時進場，不硬判。"""
    e, close = r.get("entry"), r.get("close")
    if not e or not close:
        return None
    bars = clean_bars(bars, r.get("low"), r.get("high"))
    px = lambda b: b[4] if len(b) >= 6 else b[1]
    i = next((k for k, b in enumerate(bars) if (b[3] if len(b) >= 6 else b[1]) <= e), None)
    if i is None or (i == 0 and len(bars[0]) < 6) or len(bars) - i < MIN_BARS:
        return None
    n, out = rc["shares"], {}
    for lv in levels:
        line = e * (1 + lv / 100)
        ex = next((px(b) for b in bars[i + 1:] if px(b) >= line), close)
        net = round((e - ex) * n) - review._cost(ex * n, e * n, rc, short=True)
        out[f"{lv:g}"] = round(net / (e * n) * 100, 2)
    return out


def gap_stop_watch(gap_rows):
    """缺口做空停損試算彙總：同一批核對得到的交易，並列「不停損（現行）」與各停損。"""
    rows = [r for r in gap_rows if r["date"] >= WATCH_FROM]
    both = [r for r in rows if r.get("stopTrial")]
    worst = lambda xs: round(min(xs), 2) if xs else None
    groups = [("不停損（現行）", [r["netPct"] for r in both])] + \
             [(f"停損 {lv:g}%", [r["stopTrial"][f"{lv:g}"] for r in both]) for lv in GAP_STOPS]
    return {"from": WATCH_FROM, "traded": len(rows), "checked": len(both),
            "groups": [{"label": k, "worst": worst(xs), **stats([{"netPct": x} for x in xs])} for k, xs in groups]}


def mkt_open_gap(snap):
    """大盤開盤跳空 %：全市場個股（開盤價 ÷ 昨收 − 1）依成交金額加權，單檔以 ±10% 為限；沒有資料回 None。"""
    num = den = 0.0
    for q in ((snap or {}).get("quotes") or {}).values():
        if q.get("open") and q.get("prev_close") and q.get("value"):
            num += q["value"] * max(-0.1, min(0.1, q["open"] / q["prev_close"] - 1))
            den += q["value"]
    return round(num / den * 100, 2) if den else None


def gap_mkt_watch(gap_rows):
    """缺口做空依當天大盤開盤分兩組（2026-12-25 使用者拍板，只記錄）：回測 67 筆裡，大盤開低那 16 筆明顯較好，
    但這是看過結果才發現的，要用新資料驗證。days＝有交易的天數（同一天的多筆不算獨立樣本）。"""
    rs = [r for r in gap_rows if r["date"] >= WATCH_FROM and r.get("mktOpen") is not None and r.get("netPct") is not None]
    out = [{"label": k, "days": len({r["date"] for r in g}), **stats(g)}
           for k, g in (("大盤開低", [r for r in rs if r["mktOpen"] < 0]), ("大盤開平或開高", [r for r in rs if r["mktOpen"] >= 0]))]
    return {"from": WATCH_FROM, "n": len(rs), "groups": out}


def ma_dev_watch(rows):
    """月線乖離觀察：候選依昨收離月線不到 5%／5% 以上分兩組。
    除了照計畫的結果，另列 openClose＝所有候選「開盤買、收盤賣」的平均 %（未扣成本、不靠盤中先後推估，樣本也較多）。"""
    rs = [r for r in rows if r["date"] >= WATCH_FROM and r.get("ma20Dev") is not None]
    out = []
    for label, g in ((f"乖離<{MA_DEV_MIN:g}%", [r for r in rs if r["ma20Dev"] < MA_DEV_MIN]),
                     (f"乖離≥{MA_DEV_MIN:g}%", [r for r in rs if r["ma20Dev"] >= MA_DEV_MIN])):
        oc = [(r["close"] / r["open"] - 1) * 100 for r in g if r.get("open") and r.get("close")]
        out.append({"label": label, **stats(g), "openClose": round(sum(oc) / len(oc), 2) if oc else None})
    return {"from": WATCH_FROM, "days": len({r["date"] for r in rs}), "groups": out}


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
    rows, short_rows, gap_rows, pending, have = collect(cfg)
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
           "gapStop": gap_stop_watch(gap_rows),
           "gapMktOpen": gap_mkt_watch(gap_rows),
           "maDevWatch": ma_dev_watch(rows),
           "short": {"all": stats(short_rows), "last5": stats([r for r in short_rows if r["date"] in last(5)])},
           "minuteCheck": {"long": minute_check(rows), "short": minute_check(short_rows)},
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
           "picks": sorted(rows, key=lambda r: (r["date"], -(r.get("rank") or 99)), reverse=True),
           "shortPicks": sorted(short_rows, key=lambda r: (r["date"], -(r.get("rank") or 99)), reverse=True)}
    os.makedirs(os.path.join(out_dir, "data"), exist_ok=True)
    with open(os.path.join(out_dir, "data", "perf.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    return out
