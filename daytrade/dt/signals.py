"""訊號績效看板：把每天的訊號結果累積起來，依「訊號類型 × 多空 × 時段」算勝率、平均、期望值。

來源（都是每天自動存的）：
- data/flow/D.json：大單打入（flow）、盤中選股（pick）每則訊號到收盤的報酬（已扣約 flow_cost_pct 成本，統計時再扣滑價 0.1%）
- data/reviews/D.json：做多候選、做空候選（2026-12-23 接回）、竭盡缺口做空的盤後檢討（每檔 1 張，netPct 已扣手續費、稅、滑價 0.1%，做空另含借券費假設 0.08%）
- data/overnight/D.json：隔日沖觀察名單（收盤進場 → 隔日開盤／收盤出；成本口徑 0.571%，歷史列依 costPct 補扣差額）；
  漲停／跌停只有當時買得到的才算進 on_lu／on_ld，其餘另列 on_lu_x／on_ld_x 對照（2026-12-25）
輸出 docs/data/signals.json（網站「訊號績效」表）。"""
import json
import os

from . import store
from .overnight import EXIT, buyable, load_entries
from . import smc

FLOW_DIR = os.path.join("data", "flow")
REVIEW_DIR = os.path.join("data", "reviews")
ON_DIR = os.path.join("data", "overnight")
LABEL = {"flow": "大單打入", "pick": "盤中選股", "streak": "大單連買/連賣", "ob_ratio": "開盤內外盤（觀察）", "long": "做多候選", "short": "做空候選", "gap": "竭盡缺口做空",
         "smc": "SMC影子（不推播）", "on_lu": "隔日沖・強勢漲停", "on_rev": "隔日沖・急跌翻紅", "on_ld": "隔日沖・跌停放空", "on_weak": "隔日沖・弱勢放空",
         "on_lu_x": "隔日沖・強勢漲停（買不到或無法確認）", "on_ld_x": "隔日沖・跌停放空（賣不到或無法確認）"}
BUCKETS = (("09:00", "10:00"), ("10:00", "11:00"), ("11:00", "12:00"), ("12:00", "13:31"))
FLOW_STOP_PCT = 3.0
SLIP_PCT = 0.1        # 滑價來回 0.1%（2026-12-23 口徑修正，盤中訊號統計時另扣）
ON_COST_PCT = 0.571   # 隔日沖成本口徑（稅 0.3＋手續費約 0.171＋滑價 0.1）   # 大單打入評估停損下限 -3%（2026-12-19 核准，比照模擬帳戶結算；live.py flow_stop_pct 同步）


_load = store.load_json


def stats(rets):
    """報酬（%）清單 → 筆數、勝率、平均（＝每筆期望值）、平均賺、平均賠、獲利因子。"""
    if not rets:
        return {"n": 0}
    w, l = [r for r in rets if r > 0], [r for r in rets if r <= 0]
    return {"n": len(rets), "win": round(len(w) / len(rets) * 100), "avg": round(sum(rets) / len(rets), 2),
            "avgWin": round(sum(w) / len(w), 2) if w else None, "avgLoss": round(sum(l) / len(l), 2) if l else None,
            "pf": round(sum(w) / -sum(l), 2) if l and sum(l) < 0 else None, "sum": round(sum(rets), 2)}


def collect(days=60):
    """最近 days 個交易日的每筆訊號：[{date, kind, side, t, ret}]（ret 為扣成本後 %）。"""
    rows = []
    fdays = sorted(f[:-5] for f in (os.listdir(FLOW_DIR) if os.path.isdir(FLOW_DIR) else []) if f.endswith(".json"))
    for d in fdays[-days:]:
        for e in (_load(os.path.join(FLOW_DIR, d + ".json")) or {}).get("events") or []:
            if e.get("ret") is not None and e.get("type") in ("flow", "pick", "streak", "ob_ratio", "sig"):
                ret = e["ret"] - SLIP_PCT
                ret = max(ret, -FLOW_STOP_PCT) if e["type"] == "flow" else ret   # 大單打入停損下限（歷史紀錄一併套用）
                kind = "sig_" + e["sig"] if e["type"] == "sig" and e.get("sig") else e["type"]
                rows.append({"date": d, "kind": kind, "side": e.get("side") or "long", "t": e.get("t", ""), "ret": ret,
                             "code": e.get("code"), "name": e.get("name")})
    rdays = sorted(f[:-5] for f in (os.listdir(REVIEW_DIR) if os.path.isdir(REVIEW_DIR) else []) if f.endswith(".json"))
    for d in rdays[-days:]:
        r = _load(os.path.join(REVIEW_DIR, d + ".json")) or {}
        for x in r.get("longs") or []:
            if x.get("netPct") is not None:
                rows.append({"date": d, "kind": "long", "side": "long", "t": "", "ret": x["netPct"],
                             "oldRet": x.get("oldNetPct"), "code": x.get("symbol"), "name": x.get("name")})
        for x in r.get("shorts") or []:
            if x.get("netPct") is not None:
                rows.append({"date": d, "kind": "short", "side": "short", "t": "", "ret": x["netPct"],
                             "oldRet": x.get("oldNetPct"), "code": x.get("symbol"), "name": x.get("name")})
        if r.get("gapMode") == "exhaust":   # 舊的開盤跳空做空不併進竭盡缺口的統計
            for x in r.get("gapShorts") or []:
                if x.get("netPct") is not None:
                    rows.append({"date": d, "kind": "gap", "side": "short", "t": "", "ret": x["netPct"]})
    odays = sorted(f[:-5] for f in (os.listdir(ON_DIR) if os.path.isdir(ON_DIR) else []) if f.endswith(".json"))
    for d in odays[-days:]:
        odoc = _load(os.path.join(ON_DIR, d + ".json")) or {}
        extra = round(ON_COST_PCT - (odoc.get("costPct") or 0.4), 3)   # 歷史列只扣 0.4%，補扣到新口徑
        entries = load_entries(d, FLOW_DIR)
        for x in odoc.get("rows") or []:
            ret = x.get(EXIT.get(x.get("k"), "ro"))   # 依建議出場（急跌翻紅是隔日收盤出）
            if ret is not None:
                _b = (0.08 - (odoc.get("borrowPct") or 0)) if x.get("side") == "short" else 0   # 歷史放空列補扣借券費
                rows.append({"date": d, "kind": "on_" + x["k"] + ("" if buyable(x, entries) else "_x"), "side": x["side"], "t": "", "ret": round(ret - extra - _b, 2),
                             "code": x.get("code") or x.get("symbol"), "name": x.get("name")})
    # SMC 影子（2026-12-24）：前向紙上記錄，不推播、不佔分倉；快照重算確定性產生
    try:
        ds = store.dates()[-90:]
        snaps = [s for s in (store.load(d) for d in ds) if s]
        rows += smc.collect_from_snapshots(snaps)
    except Exception:
        pass  # 影子失敗不影響核心訊號統計
    return rows


def build(out_dir="docs", days=60, recent=20):
    rows = collect(days)
    dates = sorted({r["date"] for r in rows})
    cut = dates[-recent] if len(dates) >= recent else (dates[0] if dates else "")
    out = {"from": dates[0] if dates else None, "to": dates[-1] if dates else None, "days": len(dates), "recent": recent, "groups": []}
    for kind in ("long", "short", "gap", "pick", "flow", "streak", "ob_ratio", "smc", "on_lu", "on_rev", "on_ld", "on_weak", "on_lu_x", "on_ld_x") + tuple(sorted({r["kind"] for r in rows if r["kind"].startswith("sig_")})):
        for side in ("long", "short"):
            rs = [r for r in rows if r["kind"] == kind and r["side"] == side]
            if not rs:
                continue
            g = {"kind": kind, "label": LABEL.get(kind, "策略訊號・" + kind[4:]), "side": side, "all": stats([r["ret"] for r in rs]),
                 "recent": stats([r["ret"] for r in rs if r["date"] >= cut])}
            olds = [r["oldRet"] for r in rs if r.get("oldRet") is not None]
            if olds:   # 舊離場口徑雙軌（固定停利/停損；2026-12-23 保本+移動上線）
                g["oldExit"] = stats(olds)
            cum, pts = 0.0, []
            for r in sorted(rs, key=lambda x: (x["date"], x["t"])):
                cum += r["ret"]; pts.append([r["date"], round(cum, 2)])
            g["cum"] = pts
            if kind in ("flow", "pick", "streak", "ob_ratio") or kind.startswith("sig_"):
                g["byTime"] = [{"from": a, "to": b, **stats([r["ret"] for r in rs if a <= r["t"][:5] < b])} for a, b in BUCKETS]
            out["groups"].append(g)
    out["rows"] = sorted((r for r in rows if r.get("code")), key=lambda r: (r["date"], r["t"]))[-300:]
    os.makedirs(os.path.join(out_dir, "data"), exist_ok=True)
    with open(os.path.join(out_dir, "data", "signals.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    return out
