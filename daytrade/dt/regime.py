"""大盤行情判斷（策略矩陣：先判斷行情，再挑策略）。

用每日收盤快照算「成交值加權」的大盤報酬（與回測相同），連乘成指數：
  距 20 日線 > +2% 且 20 日線 5 天斜率 > +0.5% → 多頭趨勢
  距 20 日線 < −2% 且 20 日線 5 天斜率 < −0.5% → 空頭趨勢
  其他 → 盤整
只用交易日「之前」的收盤資料（盤前就能判斷）。
"""
from . import store

_RET = {}   # 日期 → 當日大盤加權報酬（同一個行程內快取）


def day_return(snap):
    num = den = 0.0
    for q in (snap or {}).get("quotes", {}).values():
        c, ch, w = q.get("close"), q.get("change"), q.get("value")
        if not c or ch is None or not w:
            continue
        pc = c - ch
        if pc <= 0:
            continue
        r = max(-0.11, min(0.11, c / pc - 1))
        num += r * w
        den += w
    return num / den if den else None


def regime_for(trade_date, load=store.load, dates=None, look=26):
    """回傳 {label, dist, slope, asof} 或 None（資料不足）。"""
    ds = [d for d in (dates or store.dates()) if d < trade_date][-look:]
    if len(ds) < 25:
        return None
    lvl, x = [], 1.0
    for d in ds:
        if d not in _RET:
            _RET[d] = day_return(load(d))
        r = _RET[d]
        x *= 1 + (r or 0)
        lvl.append(x)
    ma = lambda k: sum(lvl[len(lvl) - k - 20:len(lvl) - k]) / 20
    ma_now, ma_5 = ma(0), ma(5)
    dist, slope = lvl[-1] / ma_now - 1, ma_now / ma_5 - 1
    label = "多頭趨勢" if dist > 0.02 and slope > 0.005 else "空頭趨勢" if dist < -0.02 and slope < -0.005 else "盤整"
    return {"label": label, "dist": round(dist * 100, 2), "slope": round(slope * 100, 2), "asof": ds[-1]}
