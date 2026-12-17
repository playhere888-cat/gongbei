"""模擬交易帳戶：虛擬資金 NT$100 萬，照公杯會候選訊號紙上交易（每筆固定風險 1%、含成本），
用每日檢討的實際結果結算，累積權益曲線。驗證訊號用，不是真錢。"""
import glob
import json
import os

CAPITAL = 1_000_000


def build(reviews_dir="data/reviews"):
    equity = CAPITAL
    curve = []
    trades = []
    for f in sorted(glob.glob(os.path.join(reviews_dir, "*.json"))):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        day_net = 0
        for kind in ("longs", "gapShorts"):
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
                               "kind": "做多候選" if kind == "longs" else "竭盡缺口做空",
                               "result": t["result"], "net": net, "pct": t.get("netPct"), "shares": shares})
        equity += day_net
        curve.append({"date": d["date"], "equity": equity, "net": day_net})
    wins = sum(1 for t in trades if t["net"] > 0)
    peak = CAPITAL
    max_dd = 0
    for c in curve:
        peak = max(peak, c["equity"])
        max_dd = min(max_dd, (c["equity"] - peak) / peak * 100)
    return {"capital": CAPITAL, "equity": equity, "pnl": equity - CAPITAL,
            "retPct": round((equity - CAPITAL) / CAPITAL * 100, 2),
            "trades": len(trades), "winRate": round(wins / len(trades) * 100) if trades else None,
            "maxDD": round(max_dd, 2), "curve": curve, "recent": trades[-10:][::-1]}
