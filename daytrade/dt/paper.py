"""模擬交易帳戶：虛擬資金 NT$100 萬，照公杯會候選訊號紙上交易（每筆固定風險 1%、含成本），
用每日檢討的實際結果結算，累積權益曲線。驗證訊號用，不是真錢。"""
import glob
import json
import os

CAPITAL = 1_000_000


FLOW_LABEL = {"flow": "大單打入", "pick": "盤中選股", "streak": "大單連買/連賣"}


def build(reviews_dir="data/reviews", flow_dir="data/flow"):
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
    for f in sorted(glob.glob(os.path.join("data/overnight", "*.json"))):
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
    ]
    trades_by_day = {}
    for t in trades:
        trades_by_day.setdefault(t["date"], []).append(
            {"code": t["code"], "name": t["name"], "kind": t["kind"], "net": t["net"], "pct": t["pct"],
             "entry": t.get("entry"), "exit": t.get("exit"), "result": t.get("result"),
             "whyIn": t.get("whyIn", ""), "whyOut": t.get("whyOut", "")})
    return {"tradesByDay": trades_by_day, "byDay": by_day, "notes": notes, "capital": CAPITAL, "equity": equity, "pnl": equity - CAPITAL,
            "retPct": round((equity - CAPITAL) / CAPITAL * 100, 2),
            "trades": len(trades), "winRate": round(wins / len(trades) * 100) if trades else None,
            "maxDD": round(max_dd, 2), "curve": curve, "recent": trades[-10:][::-1]}
