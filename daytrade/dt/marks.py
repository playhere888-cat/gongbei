"""候選標記觀察（2026-12-23 新增，使用者拍板）：斐波位置／MA20 乖離／目標距前高。
只顯示與分組累積，不改選股、計分、推播；觀察滿 20 筆進場再由週檢討決定是否變濾網。

定義（hist＝候選日前 60 個交易日的行情，含選股當日收盤，舊到新）：
- fibPos：進場價在 60 日高低區間的相對位置 (entry-lo)/(hi-lo)；<0.382 低檔、0.382~0.618 中段、>0.618 高檔。
- ma20Dev：進場價對 MA20（最近 20 日收盤均）乖離 %。
- tgtHiPct：目標價距 60 日高 %（負＝目標在前高下方，正＝目標穿越前高）。
資料不足（<20 日）回 {}，前端不顯示、不硬算。"""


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
