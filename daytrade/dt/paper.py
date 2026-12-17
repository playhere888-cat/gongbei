"""模擬交易帳戶：虛擬資金 NT$100 萬，照公杯會候選訊號紙上交易（每檔 1 張、含成本），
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
                day_net += t["net"]
                trades.append({"date": d["date"], "code": t["symbol"], "name": t.get("name", ""),
                               "kind": "做多候選" if kind == "longs" else "竭盡缺口做空",
                               "result": t["result"], "net": t["net"], "pct": t.get("netPct")})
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
