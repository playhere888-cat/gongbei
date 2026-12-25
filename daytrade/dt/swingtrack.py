"""波段推薦績效追蹤：每天存當日 AI 前5 與各產業前2，追蹤入選後 5/10/20 日報酬。"""
import json
import os

from . import store

PATH = os.path.join("data", "swing_hist.json")


def _load():
    return store.load_json(PATH, {})


def record(sw):
    """把今日波段名單存檔（同日覆蓋），回傳歷史 dict。"""
    if not sw or not sw.get("date"):
        return _load()
    hist = _load()
    codes = [i["code"] for i in (sw.get("ai") or {}).get("items", [])]
    items = (sw.get("ai") or {}).get("items", [])
    # 短中長計畫影子追蹤（2026-12-25）：只記錄「可進」計畫，隔日後以 20/60/120 日報酬對照，不下單
    plan_recs = [{"code": i["code"], "horizon": pl["horizon"], "entry": i["close"],
                  "stop": pl.get("stop"), "target1": pl.get("target1")}
                 for i in items for pl in (i.get("plans") or []) if pl.get("state") == "可進"]
    ema_recs = [{"code": i["code"], "entry": i["close"]} for i in items
                if (i.get("ema") or {}).get("signal")]
    # 法人價量方向分影子（2026-12-25）：記錄方向分/分類，perf 以事件去重（同檔同方向連續只算首日）
    dir_recs = [{"code": i["code"], "entry": i["close"], "score": (i.get("instpv") or {}).get("score"),
                 "kind": (i.get("instpv") or {}).get("kind")}
                for i in items if i.get("instpv") and not i["instpv"].get("missing")]
    hist[sw["date"]] = {"ai": codes, "close": {i["code"]: i["close"] for i in items},
                        "plans": plan_recs, "ema": ema_recs, "dir": dir_recs}
    hist = dict(sorted(hist.items())[-120:])
    os.makedirs("data", exist_ok=True)
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(hist, f, ensure_ascii=False)
    return hist


def perf(hist, snaps):
    """snaps 為舊→新快照；算 AI 前5 入選後 5/10/20 個交易日的平均報酬（%）。"""
    dates = [s["date"] for s in snaps]
    pos = {d: i for i, d in enumerate(dates)}
    out = {}
    for n in (5, 10, 20):
        rets = []
        for d, rec in hist.items():
            i = pos.get(d)
            if i is None or i + n >= len(snaps):
                continue
            fut = snaps[i + n]["quotes"]
            for code, c0 in (rec.get("close") or {}).items():
                q = fut.get(code)
                if q and c0:
                    rets.append((q["close"] / c0 - 1) * 100)
        out[f"d{n}"] = {"n": len(rets), "avg": round(sum(rets) / len(rets), 2) if rets else None,
                        "win": round(sum(r > 0 for r in rets) / len(rets) * 100) if rets else None}
    out["days"] = len(hist)
    pp = {}
    for n in (20, 60, 120):
        rets = []
        for d, rec in hist.items():
            i = pos.get(d)
            if i is None or i + n >= len(snaps):
                continue
            fut = snaps[i + n]["quotes"]
            for pr in rec.get("plans") or []:
                q = fut.get(pr["code"])
                if q and pr.get("entry"):
                    rets.append((q["close"] / pr["entry"] - 1) * 100 - 0.571)  # 含來回成本
        pp[f"d{n}"] = {"n": len(rets), "avg": round(sum(rets) / len(rets), 2) if rets else None,
                       "win": round(sum(r > 0 for r in rets) / len(rets) * 100) if rets else None}
    out["plans"] = pp
    ee = {}
    for n in (5, 10, 20):
        rets = []
        for d, rec in hist.items():
            i = pos.get(d)
            if i is None or i + n >= len(snaps):
                continue
            fut = snaps[i + n]["quotes"]
            for pr in rec.get("ema") or []:
                q = fut.get(pr["code"])
                if q and pr.get("entry"):
                    rets.append((q["close"] / pr["entry"] - 1) * 100 - 0.571)
        ee[f"d{n}"] = {"n": len(rets), "avg": round(sum(rets) / len(rets), 2) if rets else None,
                       "win": round(sum(r > 0 for r in rets) / len(rets) * 100) if rets else None}
    out["ema"] = ee
    # 方向分事件去重追蹤 20/60 日（含成本）：同檔同分類在連續記錄日重複出現只算第一次，避免 n 灌水
    events, prev = [], set()
    for d in sorted(hist):
        cur = {(r["code"], r.get("kind")) for r in hist[d].get("dir") or []}
        for r in hist[d].get("dir") or []:
            if (r["code"], r.get("kind")) not in prev:
                events.append((d, r))
        prev = cur
    dd = {}
    for n in (20, 60):
        by_kind = {}
        for d, r in events:
            i = pos.get(d)
            if i is None or i + n >= len(snaps) or not r.get("entry"):
                continue
            q = snaps[i + n]["quotes"].get(r["code"])
            if q:
                by_kind.setdefault(r.get("kind") or "中性", []).append((q["close"] / r["entry"] - 1) * 100 - 0.571)
        dd[f"d{n}"] = {k: {"n": len(v), "avg": round(sum(v) / len(v), 2),
                           "win": round(sum(x > 0 for x in v) / len(v) * 100)} for k, v in by_kind.items()}
    out["dir"] = dd
    out["dirEvents"] = len(events)
    return out
