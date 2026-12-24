"""模擬交易帳戶：虛擬資金 NT$100 萬，照公杯會候選訊號紙上交易（每筆固定風險 1%、含成本），
用每日檢討的實際結果結算，累積權益曲線。驗證訊號用，不是真錢。

口徑（2026-12-23 修正，歷史全部重算）：
- 單日總曝險上限＝當日開始權益 100%：優先序隔日沖（依成交值排序）先、盤中訊號
  （竭盡缺口＋依觸發時間先到先得）次、做多/做空候選最後，超額整筆截斷不計
  （skippedTrades 揭露；2026-12-23 使用者定優先序，原候選先）。同檔同日只進一筆，後到截斷。先前無上限曾達權益 6.7 倍灌水。
- 成本：候選依實際股數重算手續費（0.1425%×0.6 折、低消 20 元）＋當沖稅 0.15%＋滑價來回 0.1%
  ＋做空借券費假設 0.08%；盤中訊號 ret 已扣 0.35% 再扣滑價 0.1%；隔日沖成本 0.571%
  （稅 0.3＋手續費約 0.171＋滑價 0.1），歷史列依 doc costPct 補扣差額。
- 盤中/隔日沖停損上限 -3% 保留，封頂救回金額另計 floorSaved 揭露（與訊號績效原始口徑差）。

口徑（2026-12-24 B 核心模式績效可信化，歷史全部重算，往自動交易門檻用）：
- 漲停/跌停成交率假設 50%：隔日沖強勢漲停（收盤漲停排隊買）與跌停放空名目減半，
  不再假設漲停必成交全額；其餘隔日沖照常。
- 停損滑價：候選停損出場再扣名目 0.2%；盤中/隔日沖封頂由 -3% 改 -3.2%（含滑價）。
- maxDD 改逐筆權益路徑（每筆結算後），不再只看每日收盤點。
- 舊口徑雙軌對照：oldEquity/oldRetPct 為同批交易以舊假設（全額成交、-3% 封頂、無停損滑價）重算。"""
import glob
import json
import os

from .marks import quality_score, quality_tier

CAPITAL = 1_000_000


FLOW_LABEL = {"flow": "大單打入", "pick": "盤中選股", "streak": "大單連買/連賣"}

# 分行情檢討（2026-12-20 新增，顯示/檢討用，不計分、不影響選股）：
# 以交易當日加權指數漲跌分行情。門檻 ±0.5%：與盤中做空趨勢濾網（大盤漲逾 +0.5% 不做空）
# 同一標準，且 0.5% 以下多屬盤中雜訊、方向意義低，歸震盪避免把雜訊日誤判成趨勢日。
REGIME_UP_PCT = 0.5
REGIME_LABELS = ("上漲", "震盪", "下跌")


def regime_of(chg_pct):
    if chg_pct is None:
        return None
    if chg_pct >= REGIME_UP_PCT:
        return "上漲"
    if chg_pct <= -REGIME_UP_PCT:
        return "下跌"
    return "震盪"


def taiex_changes(path="data/taiex_hist.json"):
    """data/taiex_hist.json（證交所 FMTQIK 收盤）→ {日期: 當日漲跌 %}。"""
    try:
        rows = json.load(open(path))
    except Exception:
        return {}
    out, prev = {}, None
    for date, close in sorted(rows):
        if prev:
            out[date] = round((close / prev - 1) * 100, 2)
        prev = close
    return out


def _agg(ts):
    gross_win = sum(t["net"] for t in ts if t["net"] > 0)
    gross_loss = -sum(t["net"] for t in ts if t["net"] < 0)
    wins = sum(1 for t in ts if t["net"] > 0)
    return {"n": len(ts), "win": wins,
            "winRate": round(wins / len(ts) * 100) if ts else None,
            "net": sum(t["net"] for t in ts),
            "pf": round(gross_win / gross_loss, 2) if gross_loss else None}


def by_regime(trades, changes):
    """逐筆交易依交易日大盤行情拆分；指數資料缺該日時歸「無指數資料」不硬分。"""
    groups = {}
    for t in trades:
        label = regime_of(changes.get(t["date"])) or "無指數資料"
        groups.setdefault(label, []).append(t)
    out = []
    for label in list(REGIME_LABELS) + ["無指數資料"]:
        ts = groups.get(label) or []
        if not ts and label == "無指數資料":
            continue
        days = sorted({t["date"] for t in ts})
        kinds = {}
        for t in ts:
            kinds.setdefault(t["kind"], []).append(t)
        out.append({"label": label, **_agg(ts),
                    "days": [{"date": d, "chg": changes.get(d)} for d in days],
                    "byKind": {k: _agg(v) for k, v in sorted(kinds.items())}})
    return out


EXPOSURE_CAP_PCT = 100   # 單日總名目曝險上限＝當日開始權益 100%
SLIP_PCT = 0.1           # 滑價來回 0.1%（盤中訊號 ret 另扣；候選/隔日沖已含在各自成本）
ON_COST_PCT = 0.571      # 隔日沖成本：稅 0.3＋手續費約 0.171＋滑價 0.1
FEE_RATE, FEE_DISCOUNT, TAX_RATE, MIN_FEE, BORROW_RATE = 0.001425, 0.6, 0.0015, 20, 0.0008
LIMIT_FILL = 0.5         # 漲停/跌停排隊成交率假設（2026-12-24，名目減半）
STOP_SLIP_PCT = 0.2      # 候選停損出場滑價（名目 %）
FLOOR_PCT = -3.2         # 盤中/隔日沖封頂含滑價（舊 -3.0）
# 分倉驗證（2026-12-24 使用者拍板）：每策略獨立曝險額度（當日權益 %），總封頂 100%。
# 隔日沖原佔 69/80 筆擠掉其他策略，降至 50% 保留候選/缺口/盤中訊號驗證額度。
BUCKETS = {"overnight": ("隔日沖", 50), "longs": ("做多候選", 15), "shorts": ("做空候選", 15),
           "gapShorts": ("竭盡缺口做空", 15), "flow": ("盤中訊號", 5)}
# 分倉再分配（2026-12-24 1-4 調整）：盤中訊號紙上淨利為負 PF 0.47，15%→5%；
# 做空/缺口各 10%→15%，總封頂維持 100%。
FLOW_CUTOFF = "11:00"    # 盤中訊號時段閘門：11:00 後只記錄結算不佔紙上曝險（11 時後 PF 0.51/0）
RISK_PCT = 0.75          # 單筆風險 0.75%（0.5–1% 區間中值，候選股數依此）
DAILY_STOP_PCT = -1.5    # 單日虧損達當日權益 -1.5% 停手（紙上閘門）
LOSE_STREAK_STOP = 2     # 連虧 2 筆當日停手
SHORT_HEADWIND_PCT = 1.0 # 做空逆風影子：指數當日漲幅 ≥+1% 的做空候選只記錄對照不寫死
RR_SHADOW = 1.2          # 做多 rr<1.2 影子對照門檻


def _cand_net(t, shares, short, stop_slip=True):
    """候選依實際股數重算淨損益（修正舊版 net×股數/1000 把低消 20 元等比例放大的誤差）。"""
    en, ex = t.get("entry"), t.get("exit")
    if not en or ex is None or not shares:
        return round((t.get("net") or 0) * shares / 1000)
    buy, sell = (ex * shares, en * shares) if short else (en * shares, ex * shares)
    fee = lambda amt: max(MIN_FEE, round(amt * FEE_RATE * FEE_DISCOUNT)) if amt else 0
    cost = fee(buy) + fee(sell) + round(sell * TAX_RATE) + round((buy + sell) / 2 * SLIP_PCT / 100)
    if short:
        cost += round(sell * BORROW_RATE)
    if stop_slip and t.get("result") in ("stop", "both"):
        cost += round(en * shares * STOP_SLIP_PCT / 100)
    return round(sell - buy) - cost


def build(reviews_dir="data/reviews", flow_dir="data/flow",
          overnight_dir="data/overnight", taiex_path="data/taiex_hist.json"):
    equity = CAPITAL
    curve, trades = [], []
    skipped = 0            # 曝險上限截斷筆數
    gated_skipped = 0      # 風控閘門（單日-1.5%/連虧2）擋下筆數
    shadow = []            # 逆風/rr/品質/投信 影子對照（候選逐筆）
    time_gated = 0         # 盤中訊號 11:00 後時段閘門擋下筆數（只記錄不佔曝險）
    late_flow = []         # 時段閘門擋下的盤中訊號影子結算
    picks_by_date = {}     # picks 封存（量比/斐波/乖離/標籤）供品質與投信影子回連
    _picks_dir = os.path.join(os.path.dirname(os.path.normpath(reviews_dir)), "picks")
    for f in sorted(glob.glob(os.path.join(_picks_dir, "*.json"))):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        picks_by_date[os.path.basename(f)[:-5]] = {pk.get("symbol"): pk for pk in d.get("picks") or []}
    ledger = {"actual": [], "truncated": [], "gated": []}  # 影子帳本三組（2026-12-24）
    funnel = {"total": 0, "triggered": 0, "miss": 0, "gap": 0, "openskip": 0, "nodata": 0, "other": 0}
    second_entry = []      # 第二進場影子：被開盤濾網/跳空擋掉者若照做的 whatIf 結算
    idx_changes = taiex_changes(taiex_path)
    floor_saved = 0        # 封頂救回金額（原始 ret 低於 FLOOR_PCT 的部分）
    old_net_total = 0      # 舊口徑雙軌：同批交易舊假設淨損益合計
    # 盤中訊號（大單打入/盤中選股/大單連買連賣）：每筆固定名目 NT$10 萬（做空 5 萬），ret 已扣 0.35% 成本、再扣滑價
    flow_by_date = {}
    for f in sorted(glob.glob(os.path.join(flow_dir, "*.json"))):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        date = os.path.basename(f)[:-5]
        for e in d.get("events") or []:
            if e.get("ret") is not None and e.get("type") in FLOW_LABEL:
                e = dict(e)
                e["_ret"] = round(e["ret"] - SLIP_PCT, 2)
                e["_whyIn"] = (e.get("t", "")[:5] + " 觸發" + (("・量比 " + str(e["ratio"])) if e.get("ratio") else "")).strip("・ ")
                flow_by_date.setdefault(date, []).append(e)
    # 隔日沖：依建議出場報酬結算（強勢漲停/急跌翻紅/跌停放空/弱勢放空），做空減半；依成交值排序供曝險截斷
    on_rows = []   # 封板品質影子：隔日沖逐筆（sealQ/成交值/結算%）
    on_label = {"lu": "隔日沖・強勢漲停", "rev": "隔日沖・急跌翻紅", "ld": "隔日沖・跌停放空", "weak": "隔日沖・弱勢放空"}
    on_exit = {"lu": "ro", "rev": "rc", "ld": "ro", "weak": "ro"}
    for f in sorted(glob.glob(os.path.join(overnight_dir, "*.json"))):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        date = os.path.basename(f)[:-5]
        extra = round(ON_COST_PCT - (d.get("costPct") or 0.4), 3)   # 歷史列只扣 0.4%，補扣到新口徑
        for x in d.get("rows") or []:
            ret = x.get(on_exit.get(x.get("k"), "ro"))
            if ret is None:
                continue
            notional = 50_000 if x.get("side") == "short" else 100_000
            on_rows.append({"date": date, "code": x.get("c"), "k": x.get("k"),
                            "sealQ": x.get("sealQ"), "sealTier": x.get("sealTier"),
                            "val": x.get("val") or 0,
                            "net": round(ret - extra - ((0.08 - (d.get("borrowPct") or 0)) if x.get("side") == "short" else 0), 2)})
            flow_by_date.setdefault(date, []).append(
                {"type": "on", "side": x.get("side"), "ret": ret, "_ret": round(ret - extra - ((0.08 - (d.get("borrowPct") or 0)) if x.get("side") == "short" else 0), 2),
                 "code": x.get("c"), "name": x.get("n"), "z": x.get("close"), "_val": x.get("val") or 0,
                 "_label": on_label.get(x.get("k"), "隔日沖"), "_notional": notional,
                 "_fill": LIMIT_FILL if x.get("k") in ("lu", "ld") else 1.0,
                 # 出場價顯示實際隔日開/收盤價：ret 已扣成本，反推時先加回 costPct（2026-12-23）
                 "close": round(x["close"] * (1 + ((ret + (d.get("costPct") or 0.4)) / 100 if x.get("side") != "short" else -(ret + (d.get("costPct") or 0.4)) / 100)), 2) if x.get("close") else None,
                 "_whyIn": "收盤進場（" + on_label.get(x.get("k"), "隔日沖") + "）",
                 "_whyOut": "隔日收盤出" if on_exit.get(x.get("k")) == "rc" else "隔日開盤出"})
    reviews = {}
    for f in sorted(glob.glob(os.path.join(reviews_dir, "*.json"))):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        if d.get("date"):
            reviews[d["date"]] = d
    for _d, _r in reviews.items():
        for t in _r.get("longs") or []:
            funnel["total"] += 1
            res = t.get("result")
            if res in ("target", "stop", "both", "close", "breakeven", "trail"):
                funnel["triggered"] += 1
            elif res in funnel:
                funnel[res] += 1
            else:
                funnel["other"] += 1
            wi = t.get("whatIf") or {}
            if res in ("gap", "openskip") and wi.get("netPct") is not None:
                second_entry.append({"date": _d, "code": t.get("symbol"), "reason": res,
                                     "pct": wi["netPct"], "net": round(100000 * wi["netPct"] / 100)})
    for date in sorted(set(reviews) | set(flow_by_date)):
        cap = equity * EXPOSURE_CAP_PCT / 100   # 當日開始權益 100%
        day_start = equity
        used, day_net = 0, 0
        bucket_used = {k: 0 for k in BUCKETS}
        lose_streak = 0
        gated = False
        seen = set()   # 同檔同日只進一筆（優先序高者保留，2026-12-23）
        d = reviews.get(date) or {}
        evs = flow_by_date.get(date, [])
        # 分倉後佇列依實際時序：盤中（缺口/訊號/候選）先、隔日沖收盤進場最後；
        # 各倉額度保留，不再互相擠掉（2026-12-24 取代隔日沖優先序）
        def _rr(t):
            return (abs(t["target"] - t["entry"]) / abs(t["entry"] - t["stop"])
                    if t.get("target") and t.get("stop") and t.get("entry") != t["stop"] else 0)
        # 額度依機會品質分配（2026-12-24 使用者拍板）：候選依風報比、盤中訊號依量比排序，
        # 不再先到先得；分倉額度保留盤中候選、總曝險維持 100% 不加槓桿
        queue = [("cand", "gapShorts", t) for t in sorted(d.get("gapShorts") or [], key=lambda t: -_rr(t))]
        queue += [("ev", e) for e in sorted([e for e in evs if e["type"] != "on"],
                                             key=lambda e: -(e.get("ratio") or 0))]
        for kind in ("longs", "shorts"):
            queue += [("cand", kind, t) for t in sorted(d.get(kind) or [], key=lambda t: -_rr(t))]
        queue += [("ev", e) for e in sorted([e for e in evs if e["type"] == "on"], key=lambda e: -e.get("_val", 0))]
        for item in queue:
            if item[0] == "cand":
                _, kind, t = item
                if t.get("result") in ("skip", None) or t.get("net") is None:
                    continue
                rr0 = (abs(t["target"] - t["entry"]) / abs(t["entry"] - t["stop"])
                       if t.get("target") and t.get("stop") and t["entry"] != t["stop"] else None)
                _pk = picks_by_date.get(date, {}).get(t["symbol"], {}) if kind == "longs" else {}
                shadow.append({"date": date, "kind": kind, "code": t["symbol"],
                               "net": t.get("netPct") or 0, "rr": rr0, "idxChg": idx_changes.get(date),
                               "qualityTier": _pk.get("qualityTier") or (quality_tier(quality_score(
                                   _pk.get("volumeRatio"), _pk.get("fibZone"), _pk.get("ma20Dev")))
                                   if _pk else None),
                               "tags": _pk.get("tags") or []})
                dist = abs(t["entry"] - t["stop"]) if t.get("stop") else t["entry"] * 0.03
                shares = int(day_start * RISK_PCT / 100 / dist) if dist else 0
                shares = min(shares, int(day_start * 0.25 / t["entry"]),
                             int(day_start * BUCKETS[kind][1] / 100 / t["entry"]))
                notional = shares * t["entry"]
                hypo = {"date": date, "code": t["symbol"], "kind": kind,
                        "net": _cand_net(t, shares, short=kind != "longs"),
                        "pct": round(_cand_net(t, shares, short=kind != "longs") / notional * 100, 2) if notional else 0}
                if t["symbol"] in seen:
                    skipped += 1; ledger["truncated"].append(hypo); continue
                if gated:
                    gated_skipped += 1; ledger["gated"].append(hypo); continue
                bcap = day_start * BUCKETS[kind][1] / 100
                if used + notional > cap or bucket_used[kind] + notional > bcap:
                    skipped += 1; ledger["truncated"].append(hypo); continue
                used += notional
                bucket_used[kind] += notional
                seen.add(t["symbol"])
                net = _cand_net(t, shares, short=kind != "longs")
                old_net_total += _cand_net(t, shares, short=kind != "longs", stop_slip=False)
                day_net += net
                lose_streak = lose_streak + 1 if net < 0 else 0
                if day_net <= day_start * DAILY_STOP_PCT / 100 or lose_streak >= LOSE_STREAK_STOP:
                    gated = True
                ledger["actual"].append(hypo)
                trades.append({"date": date, "code": t["symbol"], "name": t.get("name", ""),
                               "kind": {"longs": "做多候選", "shorts": "做空候選"}.get(kind, "竭盡缺口做空"),
                               "result": t["result"], "net": net,
                               "pct": round(net / notional * 100, 2) if notional else t.get("netPct"),
                               "shares": shares, "entry": t.get("entry"), "exit": t.get("exit"),
                               "whyIn": "候選觸發進場價",
                               "whyOut": {"target": "停利", "stop": "停損", "both": "停損", "close": "收盤出場",
                                          "breakeven": "保本出場（達目標70%後回進場價）",
                                          "trail": "移動停損（達標後回落目標距離50%）"}.get(t["result"], t["result"])})
            else:
                e = item[1]
                orig_notional = e.get("_notional") or (50_000 if e.get("side") == "short" else 100_000)
                notional = round(orig_notional * e.get("_fill", 1.0))
                bucket = "overnight" if e["type"] == "on" else "flow"
                hypo = {"date": date, "code": e.get("code", ""), "kind": bucket,
                        "net": round(notional * max(e["_ret"], FLOOR_PCT) / 100),
                        "pct": round(max(e["_ret"], FLOOR_PCT), 2)}
                if e["type"] != "on" and (e.get("t") or "")[:5] >= FLOW_CUTOFF:
                    time_gated += 1; late_flow.append({"net": hypo["pct"]}); continue
                if e.get("code") and e["code"] in seen:
                    skipped += 1; ledger["truncated"].append(hypo); continue
                if gated and (e["type"] != "on" or day_net <= day_start * DAILY_STOP_PCT / 100):
                    gated_skipped += 1; ledger["gated"].append(hypo); continue
                bcap = day_start * BUCKETS[bucket][1] / 100
                if used + orig_notional > cap or bucket_used[bucket] + orig_notional > bcap:
                    skipped += 1; ledger["truncated"].append(hypo); continue
                used += orig_notional
                bucket_used[bucket] += orig_notional
                if e.get("code"):
                    seen.add(e["code"])
                ret = e["_ret"]
                if ret < FLOOR_PCT:
                    floor_saved += round(notional * (FLOOR_PCT - ret) / 100)
                net = round(notional * max(ret, FLOOR_PCT) / 100)  # 封頂含滑價
                old_net_total += round(orig_notional * max(ret, -3.0) / 100)
                day_net += net
                if e["type"] != "on":  # 隔日沖收盤同時進場，結果隔日才知，不擋同批
                    lose_streak = lose_streak + 1 if net < 0 else 0
                    if day_net <= day_start * DAILY_STOP_PCT / 100 or lose_streak >= LOSE_STREAK_STOP:
                        gated = True
                ledger["actual"].append(hypo)
                trades.append({"date": date, "code": e.get("code", ""), "name": e.get("name", ""),
                               "kind": e.get("_label") or FLOW_LABEL[e["type"]] + ("多" if e.get("side") == "long" else "空"),
                               "result": "win" if net > 0 else "loss", "net": net, "pct": round(max(ret, FLOOR_PCT), 2),
                               "whyIn": e.get("_whyIn", ""), "whyOut": e.get("_whyOut") or ("封頂 -3.2%（含滑價）" if ret < FLOOR_PCT else "收盤出場"),
                               "shares": int(notional / e["z"]) if e.get("z") else 0, "entry": e.get("z"), "exit": e.get("close")})
        equity += day_net
        curve.append({"date": date, "equity": equity, "net": day_net, "exposure": round(used), "cap": round(cap)})
    trades.sort(key=lambda t: t["date"])
    wins = sum(1 for t in trades if t["net"] > 0)
    # maxDD 逐筆：每筆結算後權益路徑（2026-12-24，不再只看每日點）
    peak, max_dd, run_eq = CAPITAL, 0.0, CAPITAL
    for t in trades:
        run_eq += t["net"]
        peak = max(peak, run_eq)
        max_dd = min(max_dd, (run_eq - peak) / peak * 100)
    # 各策略一表（自動交易門檻：n>=20 且 PF>1.5）
    by_kind = {}
    for t in trades:
        by_kind.setdefault(t["kind"], []).append(t)
    kind_rows = []
    for kind, ts in by_kind.items():
        a = _agg(ts)
        pk, dd, cum = 0, 0, 0
        for t in ts:
            cum += t["net"]; pk = max(pk, cum); dd = min(dd, cum - pk)
        kind_rows.append({"kind": kind, **a,
                          "avgPct": round(sum(t["pct"] for t in ts if t.get("pct") is not None) /
                                          max(1, sum(1 for t in ts if t.get("pct") is not None)), 2),
                          "maxDD": round(dd / CAPITAL * 100, 2),
                          "autoReady": bool(a["n"] >= 20 and (a["pf"] or 0) > 1.5)})
    kind_rows.sort(key=lambda r: -r["net"])
    by_day = {}
    for t in trades:
        dd = by_day.setdefault(t["date"], {})
        k = dd.setdefault(t["kind"], {"n": 0, "net": 0, "win": 0})
        k["n"] += 1; k["net"] += t["net"]; k["win"] += 1 if t["net"] > 0 else 0
    notes = [
        {"date": "2026-12-17", "text": "模擬帳戶建立：做多候選＋竭盡缺口做空，每筆固定風險 1%"},
        {"date": "2026-12-18", "text": "加入當沖訊號（盤中選股/大單打入/大單連買連賣，每筆名目 10 萬）"},
        {"date": "2026-12-18", "text": "當沖停損上限 -3%、做空訊號倉位減半"},
        {"date": "2026-12-18", "text": "加入隔日沖四類（強勢漲停/急跌翻紅/跌停放空/弱勢放空）與做空候選；歷史全部回補重算"},
        {"date": "2026-12-20", "text": "新增分行情檢討（大盤當日漲跌 ±0.5% 分上漲/震盪/下跌），僅顯示不計分"},
        {"date": "2026-12-23", "text": "口徑修正：單日總曝險上限＝當日權益 100%%（超額截斷 %d 筆）、做空候選接回結算、"
         "隔日沖成本 0.4%%→0.571%%、全系統滑價來回 0.1%%、做空借券費假設 0.08%%；歷史重算，"
         "權益由舊口徑 NT$1,530,703（+53.07%%、202 筆）變為 NT$%s（%+.2f%%、%d 筆）"
         % (skipped, format(equity, ","), (equity - CAPITAL) / CAPITAL * 100, len(trades))},
        {"date": "2026-12-23", "text": "曝險優先序改隔日沖先、盤中訊號次、候選最後（使用者定）；歷史重算，"
         "權益由候選先 NT$1,079,607（+7.96%%、58 筆）變為 NT$%s（%+.2f%%、%d 筆），截斷 %d 筆"
         % (format(equity, ","), (equity - CAPITAL) / CAPITAL * 100, len(trades), skipped)},
        {"date": "2026-12-23", "text": "候選離場改保本＋移動停損（使用者拍板）：漲幅達目標距離 70%% 停損移進場價、"
         "達標後自最高點回落目標距離 50%% 出場（做空鏡像；竭盡缺口無目標距離維持收盤出）；舊口徑雙軌對照見選股績效頁。"
         "歷史重算後權益 NT$%s（%+.2f%%、%d 筆）"
         % (format(equity, ","), (equity - CAPITAL) / CAPITAL * 100, len(trades))},
    ]
    notes.append({"date": "2026-12-24", "text": "B 核心模式績效可信化：漲停/跌停成交率假設 50%%（名目減半）、"
                  "候選停損滑價 0.2%%、封頂 -3%%→-3.2%%、maxDD 改逐筆；同批交易舊口徑權益 NT$%s（%+.2f%%），"
                  "新口徑 NT$%s（%+.2f%%、%d 筆）。自動交易門檻：單策略 n≥20 且 PF>1.5。"
                  % (format(CAPITAL + old_net_total, ","), old_net_total / CAPITAL * 100,
                     format(equity, ","), (equity - CAPITAL) / CAPITAL * 100, len(trades))})
    trades_by_day = {}
    for t in trades:
        trades_by_day.setdefault(t["date"], []).append(
            {"code": t["code"], "name": t["name"], "kind": t["kind"], "net": t["net"], "pct": t["pct"],
             "entry": t.get("entry"), "exit": t.get("exit"), "result": t.get("result"),
             "whyIn": t.get("whyIn", ""), "whyOut": t.get("whyOut", "")})
    def _shadow_agg(rows):
        return {"n": len(rows), "avgPct": round(sum(r["net"] for r in rows) / len(rows), 2) if rows else None,
                "winRate": round(sum(1 for r in rows if r["net"] > 0) / len(rows) * 100) if rows else None}
    shadow_out = {
        "shortHeadwind": _shadow_agg([r for r in shadow if r["kind"] == "shorts"
                                      and (r["idxChg"] or -99) >= SHORT_HEADWIND_PCT]),
        "shortNormal": _shadow_agg([r for r in shadow if r["kind"] == "shorts"
                                    and (r["idxChg"] or -99) < SHORT_HEADWIND_PCT]),
        "longLowRr": _shadow_agg([r for r in shadow if r["kind"] == "longs"
                                  and r["rr"] is not None and r["rr"] < RR_SHADOW]),
        "longHighRr": _shadow_agg([r for r in shadow if r["kind"] == "longs"
                                   and r["rr"] is not None and r["rr"] >= RR_SHADOW]),
        "qualityHigh": _shadow_agg([r for r in shadow if r.get("qualityTier") == "高"]),
        "qualityMid": _shadow_agg([r for r in shadow if r.get("qualityTier") == "中"]),
        "qualityLow": _shadow_agg([r for r in shadow if r.get("qualityTier") == "低"]),
        "trustBuy": _shadow_agg([r for r in shadow if "投信買超" in (r.get("tags") or [])]),
        "trustNone": _shadow_agg([r for r in shadow if r["kind"] == "longs" and "投信買超" not in (r.get("tags") or [])]),
        "prevLu": _shadow_agg([r for r in shadow if "昨日漲停" in (r.get("tags") or [])]),
        "lateFlow": _shadow_agg(late_flow)}
    # 封板品質影子對照（2026-12-24）：高/低品質組＋每日依品質分取前5 vs 依成交值取前5（假設績效，不改進場）
    def _top5(key):
        by = {}
        for r in on_rows:
            if r.get(key) is not None:
                by.setdefault(r["date"], []).append(r)
        picked = [r for rows in by.values() for r in sorted(rows, key=lambda x: -x[key])[:5]]
        return _shadow_agg(picked)
    shadow_out.update({
        "sealHigh": _shadow_agg([r for r in on_rows if r.get("sealTier") == "高"]),
        "sealMid": _shadow_agg([r for r in on_rows if r.get("sealTier") == "中"]),
        "sealLow": _shadow_agg([r for r in on_rows if r.get("sealTier") == "低"]),
        "sealTop5": _top5("sealQ"), "valTop5": _top5("val")})
    try:   # 影子研究前4項（Day-type/ORB/VWAP回踩/盤中RS）：只統計不改選股推播
        from . import research as _research, store as _store
        shadow_out["research"] = _research.build(snaps=_store.load_last(30), idx_changes=idx_changes)
    except Exception:  # noqa: BLE001
        shadow_out["research"] = None
    bucket_rows = []
    kind_bucket = {"做多候選": "longs", "做空候選": "shorts", "竭盡缺口做空": "gapShorts"}
    for key, (label, pct) in BUCKETS.items():
        ts = [t for t in trades if (kind_bucket.get(t["kind"]) == key if key != "overnight" and key != "flow"
              else t["kind"].startswith("隔日沖") if key == "overnight"
              else t["kind"] not in kind_bucket and not t["kind"].startswith("隔日沖"))]
        bucket_rows.append({"key": key, "label": label, "capPct": pct, **_agg(ts)})
    notes.append({"date": "2026-12-24", "text": "分倉驗證＋風控閘門（使用者拍板）：隔日沖曝險上限 50%%、"
                  "做多 15%%/做空 10%%/缺口 10%%/盤中訊號 15%%，總封頂 100%%；單筆風險 0.75%%、單日 -1.5%% 停手、"
                  "連虧 2 筆停（擋下 %d 筆）；做空逆風（指數 ≥+1%%）先影子對照；做多 rr<1.2 已擋進場（2026-12-24）。"
                  "歷史重算權益 NT$%s（%+.2f%%、%d 筆）。" % (gated_skipped, format(equity, ","),
                  (equity - CAPITAL) / CAPITAL * 100, len(trades))})
    notes.append({"date": "2026-12-24", "text": "1-4 調整（使用者拍板）：做多品質分層影子（量比/斐波/乖離，"
                  "只標記對照不改選股）、盤中訊號紙上曝險限 11:00 前（擋下 %d 筆只記錄）、分倉再分配"
                  "盤中 15%%→5%%、做空/缺口各 10%%→15%%（總封頂 100%%）、投信買超加權影子排序（昨日漲停扣分）。"
                  "歷史重算權益 NT$%s（%+.2f%%、%d 筆）。" % (time_gated, format(equity, ","),
                  (equity - CAPITAL) / CAPITAL * 100, len(trades))})
    def _led(rows):
        a = _agg(rows)
        a["avgPct"] = round(sum(r["pct"] for r in rows) / len(rows), 2) if rows else None
        return a
    notes.append({"date": "2026-12-24", "text": "影子帳本＋漏斗＋額度依品質分配（使用者拍板）：曝險截斷與風控擋下"
                  "照原進出場結算不計權益三組對照；做多漏斗追蹤跳空/未觸及/開盤不符，第二進場影子分開結算不推播；"
                  "額度依風報比/量比/成交值排序不再先到先得，總曝險維持 100%%。歷史重算權益 NT$%s（%+.2f%%、%d 筆）。"
                  % (format(equity, ","), (equity - CAPITAL) / CAPITAL * 100, len(trades))})
    return {"ledger": {k: _led(v) for k, v in ledger.items()},
            "funnel": {**funnel, "triggerRate": round(funnel["triggered"] / funnel["total"] * 100) if funnel["total"] else None},
            "secondEntry": _led(second_entry),
            "buckets": bucket_rows, "shadow": shadow_out, "gatedSkipped": gated_skipped, "timeGated": time_gated,
            "tradesByDay": trades_by_day, "byDay": by_day,
            "byRegime": by_regime(trades, taiex_changes(taiex_path)),
            "notes": notes, "capital": CAPITAL, "equity": equity, "pnl": equity - CAPITAL,
            "retPct": round((equity - CAPITAL) / CAPITAL * 100, 2),
            "trades": len(trades), "winRate": round(wins / len(trades) * 100) if trades else None,
            "maxDD": round(max_dd, 2), "curve": curve, "recent": trades[-10:][::-1],
            "exposureCapPct": EXPOSURE_CAP_PCT, "skippedTrades": skipped, "floorSaved": floor_saved,
            "byKind": kind_rows, "oldEquity": CAPITAL + old_net_total,
            "oldRetPct": round(old_net_total / CAPITAL * 100, 2)}
