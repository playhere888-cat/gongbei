"""模擬交易帳戶：虛擬資金 NT$100 萬，照公杯會候選訊號紙上交易（每筆固定風險 1%、含成本），
用每日檢討的實際結果結算，累積權益曲線。驗證訊號用，不是真錢。"""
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


def build(reviews_dir="data/reviews", flow_dir="data/flow",
          overnight_dir="data/overnight", taiex_path="data/taiex_hist.json"):
    equity = CAPITAL
    curve = []
    trades = []
    # 當沖盤中訊號（大單打入/盤中選股/大單連買連賣）：每筆固定名目 NT$10 萬，ret 已扣成本
    flow_by_date = {}
    for f in sorted(glob.glob(os.path.join(flow_dir, "*.json"))):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        date = os.path.basename(f)[:-5]
        for e in d.get("events") or []:
            if e.get("ret") is not None and e.get("type") in FLOW_LABEL:
                e = dict(e); e["_whyIn"] = (e.get("t", "")[:5] + " 觸發" + (("・量比 " + str(e["ratio"])) if e.get("ratio") else "")).strip("・ "); flow_by_date.setdefault(date, []).append(e)
    # 隔日沖：依建議出場報酬結算（強勢漲停/急跌翻紅/跌停放空/弱勢放空），做空減半
    on_label = {"lu": "隔日沖・強勢漲停", "rev": "隔日沖・急跌翻紅", "ld": "隔日沖・跌停放空", "weak": "隔日沖・弱勢放空"}
    on_exit = {"lu": "ro", "rev": "rc", "ld": "ro", "weak": "ro"}
    for f in sorted(glob.glob(os.path.join(overnight_dir, "*.json"))):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        date = os.path.basename(f)[:-5]
        for x in d.get("rows") or []:
            ret = x.get(on_exit.get(x.get("k"), "ro"))
            if ret is None:
                continue
            notional = 50_000 if x.get("side") == "short" else 100_000
            flow_by_date.setdefault(date, []).append(
                {"type": "on", "side": x.get("side"), "ret": ret, "code": x.get("c"), "name": x.get("n"),
                 "z": x.get("close"), "_label": on_label.get(x.get("k"), "隔日沖"), "_notional": notional,
                 "close": round(x["close"] * (1 + (ret / 100 if x.get("side") != "short" else -ret / 100)), 2) if x.get("close") else None,
                 "_whyIn": "收盤進場（" + on_label.get(x.get("k"), "隔日沖") + "）",
                 "_whyOut": "隔日收盤出" if on_exit.get(x.get("k")) == "rc" else "隔日開盤出"})
    review_dates = set()
    for f in sorted(glob.glob(os.path.join(reviews_dir, "*.json"))):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        day_net = 0
        for kind in ("longs", "shorts", "gapShorts"):
            for t in d.get(kind) or []:
                if t.get("result") in ("skip", None) or t.get("net") is None:
                    continue
                # 固定風險 1%：股數 = 風險預算 / 停損距離，單筆名目上限權益 25%
                dist = abs(t["entry"] - t["stop"]) if t.get("stop") else t["entry"] * 0.03
                shares = int(equity * 0.01 / dist) if dist else 0
                shares = min(shares, int(equity * 0.25 / t["entry"]))
                net = round(t["net"] * shares / 1000)
                day_net += net
                trades.append({"date": d["date"], "code": t["symbol"], "name": t.get("name", ""),
                               "kind": {"longs": "做多候選", "shorts": "做空候選"}.get(kind, "竭盡缺口做空"),
                               "result": t["result"], "net": net, "pct": t.get("netPct"), "shares": shares,
                               "entry": t.get("entry"), "exit": t.get("exit"), "whyIn": "候選觸發進場價",
                               "whyOut": {"target": "停利", "stop": "停損", "both": "停損", "close": "收盤出場"}.get(t["result"], t["result"])})
        review_dates.add(d["date"])
        for e in flow_by_date.get(d["date"], []):
            notional = e.get("_notional") or (50_000 if e.get("side") == "short" else 100_000)
            net = round(notional * max(e["ret"], -3.0) / 100)  # 停損上限 -3%
            day_net += net
            trades.append({"date": d["date"], "code": e.get("code", ""), "name": e.get("name", ""),
                           "kind": e.get("_label") or FLOW_LABEL[e["type"]] + ("多" if e.get("side") == "long" else "空"),
                           "result": "win" if net > 0 else "loss", "net": net, "pct": round(max(e["ret"], -3.0), 2),
                           "whyIn": e.get("_whyIn", ""), "whyOut": e.get("_whyOut") or ("停損上限 -3%" if e["ret"] < -3.0 else "收盤出場"),
                           "shares": int(100_000 / e["z"]) if e.get("z") else 0, "entry": e.get("z"), "exit": e.get("close")})
        equity += day_net
        curve.append({"date": d["date"], "equity": equity, "net": day_net})
    for date in sorted(set(flow_by_date) - review_dates):
        day_net = 0
        for e in flow_by_date[date]:
            notional = e.get("_notional") or (50_000 if e.get("side") == "short" else 100_000)
            net = round(notional * max(e["ret"], -3.0) / 100)  # 停損上限 -3%
            day_net += net
            trades.append({"date": date, "code": e.get("code", ""), "name": e.get("name", ""),
                           "kind": e.get("_label") or FLOW_LABEL[e["type"]] + ("多" if e.get("side") == "long" else "空"),
                           "result": "win" if net > 0 else "loss", "net": net, "pct": round(max(e["ret"], -3.0), 2),
                           "whyIn": e.get("_whyIn", ""), "whyOut": e.get("_whyOut") or ("停損上限 -3%" if e["ret"] < -3.0 else "收盤出場"),
                           "shares": int(100_000 / e["z"]) if e.get("z") else 0, "entry": e.get("z"), "exit": e.get("close")})
        equity += day_net
        curve.append({"date": date, "equity": equity, "net": day_net})
    curve.sort(key=lambda c: c["date"])
    trades.sort(key=lambda t: t["date"])
    wins = sum(1 for t in trades if t["net"] > 0)
    peak = CAPITAL
    max_dd = 0
    for c in curve:
        peak = max(peak, c["equity"])
        max_dd = min(max_dd, (c["equity"] - peak) / peak * 100)
    by_day = {}
    for t in trades:
        d = by_day.setdefault(t["date"], {})
        k = d.setdefault(t["kind"], {"n": 0, "net": 0, "win": 0})
        k["n"] += 1; k["net"] += t["net"]; k["win"] += 1 if t["net"] > 0 else 0
    notes = [
        {"date": "2026-12-17", "text": "模擬帳戶建立：做多候選＋竭盡缺口做空，每筆固定風險 1%"},
        {"date": "2026-12-18", "text": "加入當沖訊號（盤中選股/大單打入/大單連買連賣，每筆名目 10 萬）"},
        {"date": "2026-12-18", "text": "當沖停損上限 -3%、做空訊號倉位減半"},
        {"date": "2026-12-18", "text": "加入隔日沖四類（強勢漲停/急跌翻紅/跌停放空/弱勢放空）與做空候選；歷史全部回補重算"},
        {"date": "2026-12-20", "text": "新增分行情檢討（大盤當日漲跌 ±0.5% 分上漲/震盪/下跌），僅顯示不計分"},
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
            "maxDD": round(max_dd, 2), "curve": curve, "recent": trades[-10:][::-1]}
