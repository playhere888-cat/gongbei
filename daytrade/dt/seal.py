"""封板品質影子評分＋分點集中度（2026-12-24 使用者拍板，依網路教學調整隔日沖）。

教學要點：封板早（10:30 前）且穩、縮量鎖籌（vr5 低）、開板次數少、實體堅挺、
族群領漲；單一/隔日沖分點買超占比 ≥20% 隔天賣壓沉重。
只影子記錄/排序對照，不擋單、不改選股；滿 20 個交易日再由週檢討決定是否升級門檻。
分點官方買賣日報表需驗證碼（TWSE BSR／櫃買 brokerBS），抓不到明確標查不到、不補值。
"""
import csv
import io
import re

WARN_PCT = 20.0   # 分點買超占比警示門檻（教學：≥20–30% 賣壓重）


def _clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def seal_from_bars(bars, prev_close, side=1):
    """1 分 K 取樣（[[HHMM, 收, 累計量], ...] 或 [HHMM, 開,高,低,收,量]）推封板時間/開板次數。
    回傳 {sealTime, openCnt, sealBars}；取樣稀疏，時間為近似（影子用途）。無封板回 {}。"""
    if not bars or not prev_close:
        return {}
    sealed, first, opens, n = False, None, 0, 0
    for b in bars:
        if not b or len(b) < 2:
            continue
        px = b[4] if len(b) >= 6 else b[1]
        if not px:
            continue
        pct = (px / prev_close - 1) * 100 * side
        now = pct >= 9.4
        if now:
            n += 1
            if first is None:
                first = str(b[0])
            if not sealed and first != str(b[0]):
                opens += 1   # 曾封板又打開、再封回
        sealed = now
    if first is None:
        return {}
    return {"sealTime": first[:2] + ":" + first[2:4], "openCnt": opens, "sealBars": n}


def seal_quality(vr5=None, body=None, seal_time=None, open_cnt=None,
                 turnover_rate=None, rot_vr=None, branch_top1=None):
    """封板品質分 0–100（影子）：縮量 25＋實體 20＋封板早 20＋開板少 15＋周轉健康 10＋族群 10。
    缺資料的因子給中性一半分，不因查不到就判死；分點占比 ≥20% 扣 15（賣壓警示）。"""
    pts = 0.0
    pts += 25 * _clamp((2.0 - vr5) / 1.5) if vr5 is not None else 12.5   # vr5≤0.5 滿分、≥2 零分
    pts += 20 * _clamp((body - 0.6) / 0.4) if body is not None else 10
    if seal_time:
        mins = int(seal_time[:2]) * 60 + int(seal_time[3:5]) - 540      # 自 09:00 起算
        pts += 20 * _clamp((240 - mins) / 180)                           # 10:00 前滿分、13:00 零分
    else:
        pts += 10
    pts += 15 * _clamp(1 - (open_cnt or 0) / 3) if open_cnt is not None else 7.5
    if turnover_rate is not None:                                        # 7–15% 健康、>20% 拋壓
        pts += 10 if 3 <= turnover_rate <= 15 else 5 if turnover_rate <= 20 else 0
    else:
        pts += 5
    pts += 10 * _clamp(((rot_vr or 1.0) - 1.0) / 1.0) if rot_vr else 5
    if branch_top1 is not None and branch_top1 >= WARN_PCT:
        pts -= 15
    return round(max(0, min(100, pts)))


def seal_tier(score):
    return "高" if score >= 65 else "低" if score < 45 else "中"


def branch_agg(rows):
    """分點買賣列 [(分點, 買進張, 賣出張), ...] → 集中度。占比＝買超/總買進量。
    回傳 {top1, top3, topBroker, warn}；無資料回 None。"""
    buys = [(n, b - s) for n, b, s in rows if b and b - s > 0]
    total_buy = sum(b for _, b, _ in rows if b)
    if not buys or not total_buy:
        return None
    buys.sort(key=lambda x: -x[1])
    top1 = round(buys[0][1] / total_buy * 100, 1)
    top3 = round(sum(v for _, v in buys[:3]) / total_buy * 100, 1)
    return {"top1": top1, "top3": top3, "topBroker": buys[0][0],
            "warn": top1 >= WARN_PCT or top3 >= 40}


def parse_branch_csv(text):
    """解析買賣日報表 CSV/TSV 文字（欄位含分點名稱、買進、賣出股數/張數）→ rows。解析不到回 []。"""
    rows = []
    for line in (text or "").splitlines():
        parts = [p.strip().strip('"') for p in re.split(r"[,\t]", line)]
        nums = []
        for p in parts:
            v = p.replace(",", "")
            if re.fullmatch(r"-?\d+(\.\d+)?", v or ""):
                nums.append(float(v))
        name = next((p for p in parts if p and not re.fullmatch(r"-?[\d,\.]+", p)
                     and len(p) >= 2 and not p.isdigit()), None)
        if name and len(nums) >= 2 and max(nums) > 0:
            rows.append((name, nums[0], nums[1]))
    return rows


def fetch_branch(code, market=None, get=None):
    """查分點集中度：官方 BSR 需驗證碼，通常抓不到 → 回 None（呼叫端標查不到，不補值）。
    get(url)->text 可注入測試；解析到資料才回 branch_agg。"""
    urls = [f"https://bsr.twse.com.tw/bshtm/bsContent.aspx?v=t&StkNo={code}",
            f"https://www.tpex.org.tw/zh-tw/mainboard/trading/info/brokerBS.html?code={code}"]
    if market == "TPEX":
        urls.reverse()
    if get is None:
        import urllib.request

        def get(url):
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=4) as r:
                return r.read().decode("utf-8", errors="replace")
    for url in urls:
        try:
            agg = branch_agg(parse_branch_csv(get(url)))
        except Exception:  # noqa: BLE001  抓不到就標查不到
            agg = None
        if agg:
            return agg
    return None
