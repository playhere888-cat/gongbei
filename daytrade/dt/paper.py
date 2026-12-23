"""模擬交易帳戶：虛擬資金 NT$100 萬，照公杯會候選訊號紙上交易（每筆固定風險 1%、含成本），
用每日檢討的實際結果結算，累積權益曲線。驗證訊號用，不是真錢。

口徑（2026-12-23 修正，歷史全部重算）：
- 單日總曝險上限＝當日開始權益 100%：優先序隔日沖（依成交值排序）先、盤中訊號
  （竭盡缺口＋依觸發時間先到先得）次、做多/做空候選最後，超額整筆截斷不計
  （skippedTrades 揭露；2026-12-23 使用者定優先序，原候選先）。同檔同日只進一筆，後到截斷。先前無上限曾達權益 6.7 倍灌水。
- 成本：候選依實際股數重算手續費（0.1425%×0.6 折、低消 20 元）＋當沖稅 0.15%＋滑價來回 0.1%
  ＋做空借券費假設 0.08%；盤中訊號 ret 已扣 0.35% 再扣滑價 0.1%；隔日沖成本 0.571%
  （稅 0.3＋手續費約 0.171＋滑價 0.1），歷史列依 doc costPct 補扣差額。
- 盤中/隔日沖停損上限 -3% 保留，封頂救回金額另計 floorSaved 揭露（與訊號績效原始口徑差）。"""
import glob
import json
import os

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


def _cand_net(t, shares, short):
    """候選依實際股數重算淨損益（修正舊版 net×股數/1000 把低消 20 元等比例放大的誤差）。"""
    en, ex = t.get("entry"), t.get("exit")
    if not en or ex is None or not shares:
        return round((t.get("net") or 0) * shares / 1000)
    buy, sell = (ex * shares, en * shares) if short else (en * shares, ex * shares)
    fee = lambda amt: max(MIN_FEE, round(amt * FEE_RATE * FEE_DISCOUNT)) if amt else 0
    cost = fee(buy) + fee(sell) + round(sell * TAX_RATE) + round((buy + sell) / 2 * SLIP_PCT / 100)
    if short:
        cost += round(sell * BORROW_RATE)
    return round(sell - buy) - cost


def build(reviews_dir="data/reviews", flow_dir="data/flow",
          overnight_dir="data/overnight", taiex_path="data/taiex_hist.json"):
    equity = CAPITAL
    curve, trades = [], []
    skipped = 0            # 曝險上限截斷筆數
    floor_saved = 0        # -3% 封頂救回金額（原始 ret 低於 -3% 的部分）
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
            flow_by_date.setdefault(date, []).append(
                {"type": "on", "side": x.get("side"), "ret": ret, "_ret": round(ret - extra - ((0.08 - (d.get("borrowPct") or 0)) if x.get("side") == "short" else 0), 2),
                 "code": x.get("c"), "name": x.get("n"), "z": x.get("close"), "_val": x.get("val") or 0,
                 "_label": on_label.get(x.get("k"), "隔日沖"), "_notional": notional,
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
    for date in sorted(set(reviews) | set(flow_by_date)):
        cap = equity * EXPOSURE_CAP_PCT / 100   # 當日開始權益 100%
        used, day_net = 0, 0
        seen = set()   # 同檔同日只進一筆（優先序高者保留，2026-12-23）
        d = reviews.get(date) or {}
        evs = flow_by_date.get(date, [])
        # 曝險優先序（2026-12-23 使用者定）：隔日沖依成交值先、盤中訊號次、候選最後
        queue = [("ev", e) for e in sorted([e for e in evs if e["type"] == "on"], key=lambda e: -e.get("_val", 0))]
        queue += [("cand", "gapShorts", t) for t in d.get("gapShorts") or []]
        queue += [("ev", e) for e in sorted([e for e in evs if e["type"] != "on"], key=lambda e: e.get("t", ""))]
        for kind in ("longs", "shorts"):
            queue += [("cand", kind, t) for t in d.get(kind) or []]
        for item in queue:
            if item[0] == "cand":
                _, kind, t = item
                if t.get("result") in ("skip", None) or t.get("net") is None:
                    continue
                if t["symbol"] in seen:
                    skipped += 1
                    continue
                # 固定風險 1%：股數 = 風險預算 / 停損距離，單筆名目上限權益 25%
                dist = abs(t["entry"] - t["stop"]) if t.get("stop") else t["entry"] * 0.03
                shares = int(equity * 0.01 / dist) if dist else 0
                shares = min(shares, int(equity * 0.25 / t["entry"]))
                notional = shares * t["entry"]
                if used + notional > cap:
                    skipped += 1
                    continue
                used += notional
                seen.add(t["symbol"])
                net = _cand_net(t, shares, short=kind != "longs")
                day_net += net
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
                if e.get("code") and e["code"] in seen:
                    skipped += 1
                    continue
                notional = e.get("_notional") or (50_000 if e.get("side") == "short" else 100_000)
                if used + notional > cap:
                    skipped += 1
                    continue
                used += notional
                if e.get("code"):
                    seen.add(e["code"])
                ret = e["_ret"]
                if ret < -3.0:
                    floor_saved += round(notional * (-3.0 - ret) / 100)
                net = round(notional * max(ret, -3.0) / 100)  # 停損上限 -3%
                day_net += net
                trades.append({"date": date, "code": e.get("code", ""), "name": e.get("name", ""),
                               "kind": e.get("_label") or FLOW_LABEL[e["type"]] + ("多" if e.get("side") == "long" else "空"),
                               "result": "win" if net > 0 else "loss", "net": net, "pct": round(max(ret, -3.0), 2),
                               "whyIn": e.get("_whyIn", ""), "whyOut": e.get("_whyOut") or ("停損上限 -3%" if ret < -3.0 else "收盤出場"),
                               "shares": int(notional / e["z"]) if e.get("z") else 0, "entry": e.get("z"), "exit": e.get("close")})
        equity += day_net
        curve.append({"date": date, "equity": equity, "net": day_net, "exposure": round(used), "cap": round(cap)})
    trades.sort(key=lambda t: t["date"])
    wins = sum(1 for t in trades if t["net"] > 0)
    peak = CAPITAL
    max_dd = 0
    for c in curve:
        peak = max(peak, c["equity"])
        max_dd = min(max_dd, (c["equity"] - peak) / peak * 100)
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
    trades_by_day = {}
    for t in trades:
        trades_by_day.setdefault(t["date"], []).append(
            {"code": t["code"], "name": t["name"], "kind": t["kind"], "net": t["net"], "pct": t["pct"],
             "entry": t.get("entry"), "exit": t.get("exit"), "result": t.get("result"),
             "whyIn": t.get("whyIn", ""), "whyOut": t.get("whyOut", "")})
    return {"tradesByDay": trades_by_day, "byDay": by_day,
            "byRegime": by_regime(trades, taiex_changes(taiex_path)),
            "notes": notes, "capital": CAPITAL, "equity": equity, "pnl": equity - CAPITAL,
            "retPct": round((equity - CAPITAL) / CAPITAL * 100, 2),
            "trades": len(trades), "winRate": round(wins / len(trades) * 100) if trades else None,
            "maxDD": round(max_dd, 2), "curve": curve, "recent": trades[-10:][::-1],
            "exposureCapPct": EXPOSURE_CAP_PCT, "skippedTrades": skipped, "floorSaved": floor_saved}
