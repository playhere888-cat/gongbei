"""SMC 量化影子策略（2026-12-24 使用者拍板）：紙上記錄、不推播、不佔分倉曝險。

規則寫死、可重算（日 K）：
- 結構：左右各 2 根確認的 swing 高/低點（pivot）。
- BOS 多：收盤突破最近已確認 swing 高（20 根內），且前一根收盤未突破。
- 進場區：BOS 前 5 根內最後一根陰線＝訂單塊（OB），或最近 3 根內多頭 FVG
  （low[i] > high[i-2]）；至少一者存在。5 根內回測區間（low<=區頂且 close>=區底）
  → 次日開盤進場。
- 掃損反轉多：低點刺破前 swing 低但收盤收回其上，次根收盤站上掃損根高點
  → 再次日開盤進場。
- 空方鏡像。停損＝區底/掃損低點外 0.2%，停損距離 >4% 放棄；目標 2R；
  最多持有 5 根收盤出場；同根同時觸停損與目標以停損計（保守）。
- 成本：來回 0.571%（同隔日沖口徑），做空另加借券費假設 0.08%。
- 前向實測：只計進場日 >= START_DATE 的交易，歷史不回補灌水。
"""
START_DATE = "2026-12-25"
COST_PCT = 0.571
BORROW_PCT = 0.08
PIVOT = 2
BOS_LOOKBACK = 20
RETEST_DAYS = 5
HOLD_DAYS = 5
MAX_RISK_PCT = 4.0
TARGET_R = 2.0


def _pivots(bars):
    highs, lows = [], []
    for i in range(PIVOT, len(bars) - PIVOT):
        w = bars[i - PIVOT:i + PIVOT + 1]
        if bars[i]["h"] == max(b["h"] for b in w) and sum(b["h"] == bars[i]["h"] for b in w) == 1:
            highs.append((i, bars[i]["h"]))
        if bars[i]["l"] == min(b["l"] for b in w) and sum(b["l"] == bars[i]["l"] for b in w) == 1:
            lows.append((i, bars[i]["l"]))
    return highs, lows


def _zone(bars, i, side):
    """BOS 根 i 的進場區 (bottom, top)；無 OB 且無 FVG 回 None。"""
    zones = []
    for j in range(i - 1, max(-1, i - 6), -1):
        b = bars[j]
        if (side == "long" and b["c"] < b["o"]) or (side == "short" and b["c"] > b["o"]):
            zones.append((b["l"], b["h"]))
            break
    for j in range(max(2, i - 2), i + 1):
        if side == "long" and bars[j]["l"] > bars[j - 2]["h"]:
            zones.append((bars[j - 2]["h"], bars[j]["l"]))
        if side == "short" and bars[j]["h"] < bars[j - 2]["l"]:
            zones.append((bars[j]["h"], bars[j - 2]["l"]))
    if not zones:
        return None
    return (min(z[0] for z in zones), max(z[1] for z in zones))


def _settle(bars, entry_i, side, stop):
    """entry_i 開盤進場，回傳 (exit_i, ret_pct 扣成本) 或 None（資料不足未結算）。"""
    if entry_i >= len(bars):
        return None
    entry = bars[entry_i]["o"]
    if not entry:
        return None
    risk = (entry - stop) if side == "long" else (stop - entry)
    if risk <= 0 or risk / entry * 100 > MAX_RISK_PCT:
        return None
    target = entry + TARGET_R * risk if side == "long" else entry - TARGET_R * risk
    last = min(len(bars) - 1, entry_i + HOLD_DAYS - 1)
    exit_px, exit_i = None, last
    for k in range(entry_i, last + 1):
        b = bars[k]
        hit_stop = b["l"] <= stop if side == "long" else b["h"] >= stop
        hit_tgt = b["h"] >= target if side == "long" else b["l"] <= target
        if hit_stop:            # 同根雙觸保守以停損計
            exit_px, exit_i = stop, k
            break
        if hit_tgt:
            exit_px, exit_i = target, k
            break
    if exit_px is None:
        if last < entry_i + HOLD_DAYS - 1:
            return None         # 持有期未滿、尚未結算
        exit_px = bars[last]["c"]
    ret = (exit_px / entry - 1) * 100 if side == "long" else (1 - exit_px / entry) * 100
    ret -= COST_PCT + (BORROW_PCT if side == "short" else 0)
    return exit_i, round(ret, 2)


def detect_trades(bars, start_date=START_DATE):
    """bars: [{date,o,h,l,c}] 依日期排序。回傳已結算影子交易清單。"""
    bars = [b for b in bars if all(b.get(k) for k in ("o", "h", "l", "c"))]
    highs, lows = _pivots(bars)
    trades, busy_until = [], -1
    pending = []  # (entry_i, side, stop, setup)
    for i, b in enumerate(bars):
        # 已排定進場（回測/掃損確認後次日開盤）
        for p in [p for p in pending if p[0] == i]:
            pending.remove(p)
            if i <= busy_until or b["date"] < start_date:
                continue
            got = _settle(bars, i, p[1], p[2])
            if got:
                exit_i, ret = got
                trades.append({"date": b["date"], "side": p[1], "setup": p[3],
                               "entry": b["o"], "stop": round(p[2], 2), "ret": ret,
                               "exitDate": bars[exit_i]["date"]})
                busy_until = exit_i
        if i <= busy_until or i < PIVOT + 1:
            continue
        for side, pivs, sweep_pivs in (("long", highs, lows), ("short", lows, highs)):
            conf = [(j, v) for j, v in pivs if j + PIVOT < i and i - j <= BOS_LOOKBACK]
            level = conf[-1][1] if conf else None
            bos = level is not None and ((b["c"] > level and bars[i - 1]["c"] <= level) if side == "long"
                                         else (b["c"] < level and bars[i - 1]["c"] >= level))
            if bos:
                zone = _zone(bars, i, side)
                if zone:
                    bottom, top = zone
                    for k in range(i + 1, min(len(bars), i + 1 + RETEST_DAYS)):
                        rb = bars[k]
                        retest = (rb["l"] <= top and rb["c"] >= bottom) if side == "long" \
                            else (rb["h"] >= bottom and rb["c"] <= top)
                        if retest:
                            stop = bottom * 0.998 if side == "long" else top * 1.002
                            pending.append((k + 1, side, stop, "BOS+OB/FVG回測"))
                            break
            # 掃損反轉：刺破反向 swing 後收回，次根確認（多看 swing 低、空看 swing 高）
            sconf = [(j, v) for j, v in sweep_pivs if j + PIVOT < i and i - j <= BOS_LOOKBACK]
            slevel = sconf[-1][1] if sconf else None
            sweep = slevel is not None and ((b["l"] < slevel and b["c"] > slevel) if side == "long"
                                            else (b["h"] > slevel and b["c"] < slevel))
            if sweep and i + 1 < len(bars):
                nb = bars[i + 1]
                confirm = nb["c"] > b["h"] if side == "long" else nb["c"] < b["l"]
                if confirm:
                    stop = b["l"] * 0.998 if side == "long" else b["h"] * 1.002
                    pending.append((i + 2, side, stop, "掃損反轉"))
    return trades


from .marks import mkt_min


def collect_from_snapshots(snaps, min_avg_value=100_000_000):
    """全市場快照 → SMC 影子交易 rows（kind=smc）。流動性門檻同網站 universe。"""
    if len(snaps) < 30:
        return []
    last5 = snaps[-5:]
    rows = []
    for code, q in sorted(snaps[-1]["quotes"].items()):
        vals = [s["quotes"][code]["value"] for s in last5 if code in s["quotes"]]
        if not vals or sum(vals) / len(vals) < mkt_min(min_avg_value, q.get("market")):
            continue
        bars = []
        for s in snaps:
            r = s["quotes"].get(code)
            if r:
                bars.append({"date": s["date"], "o": r.get("open"), "h": r.get("high"),
                             "l": r.get("low"), "c": r.get("close")})
        for t in detect_trades(bars):
            rows.append({"date": t["date"], "kind": "smc", "side": t["side"], "t": "",
                         "ret": t["ret"], "code": code, "name": q.get("name"),
                         "setup": t["setup"]})
    return rows
