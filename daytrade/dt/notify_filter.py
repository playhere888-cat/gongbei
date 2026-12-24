"""通知篩選條件（2026-12-23 使用者拍板全套）：事件開關＋斐波/量比/rr/偏向門檻。

設定檔 notify_filter.json（daytrade/ 與 docs/data/ 各一份，內容一致；
網站改完產生同步指令貼給大拇哥寫入 repo）。缺失/損壞一律用預設，不崩。
預設＝現行行為：big/wall/盤中選股空/sig 不推（sig 只顯示結算）、其餘推、無門檻。
不符合條件不推 DC，但事件記錄/結算照常；被篩掉由呼叫端計數。
"""
import copy
import json
import os

EVENTS = {
    "candidate_near": "接近進場預警", "candidate_entry": "候選進場", "candidate_stop": "候選停損",
    "candidate_target": "候選目標", "candidate_breakeven": "候選保本",
    "candidate_trailing": "移動停利", "rebound": "反彈訊號",
    "short_candidate": "做空候選", "gap": "竭盡缺口",
    "pick_long": "盤中選股多", "pick_short": "盤中選股空",
    "flow": "大單打入", "streak": "大單連買連賣",
    "price_alert": "到價提醒", "overnight": "隔日沖名單/進場",
    "big": "大額成交", "wall": "掛單牆", "sig": "策略訊號(sig)",
    "report": "盤前盤後報告", "system": "監控啟動/結束/異常", "exit": "出場提醒",
}
DEFAULT = {
    "events": {k: k not in ("big", "wall", "pick_short", "sig") for k in EVENTS},  # sig 2026-12-24 停推只顯示
    "fibZones": ["low", "mid", "high"],
    "volRatioMin": 0,
    "rrMin": 0,
    "biasZones": ["bull", "neutral", "bear"],
    "nearPct": 0.5,  # 接近進場預警距離 %（2026-12-24 推播選項）
}
_FIB = {"低檔": "low", "中段": "mid", "高檔": "high", "low": "low", "mid": "mid", "high": "high"}


def _merge(raw):
    out = copy.deepcopy(DEFAULT)
    if not isinstance(raw, dict):
        return out
    ev = raw.get("events")
    if isinstance(ev, dict):
        for k in EVENTS:
            if isinstance(ev.get(k), bool):
                out["events"][k] = ev[k]
    for k in ("fibZones", "biasZones"):
        if isinstance(raw.get(k), list) and raw[k]:
            out[k] = [x for x in raw[k] if isinstance(x, str)]
    for k in ("volRatioMin", "rrMin"):
        if isinstance(raw.get(k), (int, float)) and raw[k] >= 0:
            out[k] = float(raw[k])
    if isinstance(raw.get("nearPct"), (int, float)) and 0 < raw["nearPct"] <= 5:
        out["nearPct"] = float(raw["nearPct"])
    return out


def load_filter(paths=None):
    cands = paths or [os.environ.get("NOTIFY_FILTER", ""), "notify_filter.json",
                      os.path.join("docs", "data", "notify_filter.json"),
                      os.path.join(os.path.dirname(__file__), "..", "notify_filter.json")]
    for p in cands:
        if p and os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as f:
                    return _merge(json.load(f))
            except Exception:  # noqa: BLE001
                return copy.deepcopy(DEFAULT)
    return copy.deepcopy(DEFAULT)


def bias_zone(score):
    if score is None:
        return None
    return "bull" if score >= 10 else "bear" if score <= -10 else "neutral"


def allow(filt, event, meta=None):
    f = _merge(filt) if filt else copy.deepcopy(DEFAULT)
    if event and not f["events"].get(event, True):
        return False
    m = meta or {}
    zone = _FIB.get(m.get("fibZone") or "")
    if zone and zone not in f["fibZones"]:
        return False
    vr = m.get("volumeRatio")
    if isinstance(vr, (int, float)) and vr < f["volRatioMin"]:
        return False
    rr = m.get("riskReward")
    if isinstance(rr, (int, float)) and rr < f["rrMin"]:
        return False
    bz = bias_zone(m.get("biasScore"))
    if bz and bz not in f["biasZones"]:
        return False
    return True


def classify_text(text):
    t = text or ""
    if "到價" in t:
        return "price_alert"
    if "接近" in t and "進場" in t:
        return "candidate_near"
    if "移動停利" in t:
        return "candidate_trailing"
    if "保本" in t:
        return "candidate_breakeven"
    if "反彈" in t:
        return "rebound"
    if "觸及停損" in t:
        return "candidate_stop"
    if "到達目標" in t:
        return "candidate_target"
    if "進場" in t or "今天不做" in t:
        return "candidate_entry"
    if "大額成交" in t:
        return "big"
    if "🧱" in t:
        return "wall"
    if t[:1] in ("🔊", "🟢", "📐", "⚡", "🧯", "🔻", "📉"):
        return "sig"
    return None
