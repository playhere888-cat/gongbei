"""候選標記觀察（2026-12-23 新增，使用者拍板）：斐波位置／MA20 乖離／目標距前高。
只顯示與分組累積，不改選股、計分、推播；觀察滿 20 筆進場再由週檢討決定是否變濾網。

定義（hist＝候選日前 60 個交易日的行情，含選股當日收盤，舊到新）：
- fibPos：進場價在 60 日高低區間的相對位置 (entry-lo)/(hi-lo)；<0.382 低檔、0.382~0.618 中段、>0.618 高檔。
- ma20Dev：進場價對 MA20（最近 20 日收盤均）乖離 %。
- tgtHiPct：目標價距 60 日高 %（負＝目標在前高下方，正＝目標穿越前高）。
資料不足（<20 日）回 {}，前端不顯示、不硬算。"""


TPEX_RATIO = 0.5   # 上櫃成交值門檻＝上市一半（2026-12-25 使用者定：上市櫃條件分開；
# 實查 20 日均成交值 ≥1 億：上市 307/1092 檔（28%）、上櫃 125/886 檔（14%），上櫃流動性整體較低）


def mkt_min(base, market, tpex=None):
    """成交值門檻依上市櫃分開：上市用 base、上櫃用 tpex（未給＝base 一半）。market 缺值視同上市（嚴）。"""
    if market == "TPEX":
        return tpex if tpex is not None else base * TPEX_RATIO
    return base


def fib_zone(pos):
    if pos is None:
        return None
    return "低檔" if pos < 0.382 else "高檔" if pos > 0.618 else "中段"


def cand_marks(hist, entry, target):
    """hist: [{high, low, close, volume?}, ...] 舊到新（候選日前）。回傳標記 dict（可能為 {}）。"""
    rows = [q for q in (hist or []) if isinstance(q, dict)
            and all(isinstance(q.get(k), (int, float)) and q[k] > 0 for k in ("high", "low", "close"))]
    if len(rows) < 20 or not entry:
        return {}
    win = rows[-60:]
    hi = max(q["high"] for q in win)
    lo = min(q["low"] for q in win)
    if hi <= lo:
        return {}
    pos = (entry - lo) / (hi - lo)
    ma20 = sum(q["close"] for q in rows[-20:]) / 20
    out = {"fibPos": round(pos, 3), "fibZone": fib_zone(pos), "fibDays": len(win),
           "ma20Dev": round((entry / ma20 - 1) * 100, 2)}
    if target:
        out["tgtHiPct"] = round((target / hi - 1) * 100, 2)
    vols = [q["volume"] for q in rows[-5:] if isinstance(q.get("volume"), (int, float)) and q["volume"] > 0]
    if vols:
        out["avgVol5"] = round(sum(vols) / len(vols))
    return out


def quality_score(vol_ratio, zone, ma_dev):
    """做多品質分影子（2026-12-24 使用者拍板 1-4 調整）：量比/斐波/乖離合成，只影子對照不改選股。
    證據：量比>2.5 PF 5.41、斐波低檔全勝高檔 PF 0.16、MA20 乖離>15% PF 0.21（樣本小，累積 20 筆再議）。"""
    s = 0
    if vol_ratio is not None:
        s += 1 if vol_ratio > 2.5 else -1 if vol_ratio < 1.5 else 0
    if zone == "低檔":
        s += 1
    elif zone == "高檔":
        s -= 1
    if ma_dev is not None and ma_dev > 15:
        s -= 1
    return s


def quality_tier(score):
    return "高" if score >= 1 else "低" if score <= -1 else "中"


def candle_quality(q):
    """K 棒品質影子（2026-12-24 追加）：實體比/收盤位置/上影合成 0–100，只標記不改選股。"""
    o, h, l, c = q.get("open"), q.get("high"), q.get("low"), q.get("close")
    if not all(isinstance(x, (int, float)) and x > 0 for x in (o, h, l, c)) or h <= l:
        return {}
    rng = h - l
    body = abs(c - o) / rng
    close_pos = (c - l) / rng
    upper = (h - max(o, c)) / rng
    return {"candleQ": round(40 * body + 40 * close_pos + 20 * (1 - upper)),
            "candleBody": round(body, 2), "closePos": round(close_pos, 2)}


def turnover_rate(volume, issued_lots):
    """周轉率影子 %：成交股數 / 發行股數（發行張數×1000）。資料缺回 None。"""
    if not volume or not issued_lots:
        return None
    return round(volume / (issued_lots * 1000) * 100, 2)
