"""外銷訂單（經濟部統計處開放資料）：資訊與通信產品、電子產品接單金額與年增率。

訂單需求的官方領先指標：接單領先出貨 1～2 個月，每月約 20 日公布上月數字。
快取 data/orders.json，逾 20 小時才重抓；抓取失敗沿用快取。
"""
import csv
import io
import json
import os
import time
import urllib.parse
import urllib.request

BASE = "https://service.moea.gov.tw/EE520/opendata/"
FILES = {"ict": "經濟部統計處_外銷訂單_資訊通訊產品.csv",
         "elec": "經濟部統計處_外銷訂單_電子產品.csv"}
CACHE = os.path.join("data", "orders.json")


def _series(text):
    rows = {}
    for r in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        ym = str(r.get("資料期(民國年)", "")).strip()
        try:
            rows[ym] = float(r["統計值(金額)"])
        except (KeyError, TypeError, ValueError):
            continue
    return rows


def _summarize(rows):
    if not rows:
        return None
    ym = max(rows)
    y, m = int(ym[:-2]) + 1911, int(ym[-2:])
    prev = f"{int(ym[:-2]) - (1 if m == 1 else 0):03d}{12 if m == 1 else m - 1:02d}"
    last_y = f"{int(ym[:-2]) - 1:03d}{m:02d}"
    cur = rows[ym]
    pct = lambda base: round((cur / base - 1) * 100, 1) if base else None  # noqa: E731
    return {"ym": f"{y}-{m:02d}", "usd_m": cur, "yoy": pct(rows.get(last_y)), "mom": pct(rows.get(prev))}


def fetch():
    out = {}
    for key, fn in FILES.items():
        url = BASE + urllib.parse.quote(fn)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            text = resp.read().decode("utf-8-sig", "replace")
        out[key] = _summarize(_series(text))
    return out


def load():
    """讀快取；逾 20 小時嘗試重抓，失敗沿用舊快取。"""
    cached = None
    try:
        with open(CACHE, encoding="utf-8") as f:
            cached = json.load(f)
        if time.time() - os.path.getmtime(CACHE) < 20 * 3600:
            return cached
    except (OSError, ValueError):
        pass
    try:
        fresh = fetch()
        if any(fresh.values()):
            os.makedirs("data", exist_ok=True)
            with open(CACHE, "w", encoding="utf-8") as f:
                json.dump(fresh, f, ensure_ascii=False)
            return fresh
    except Exception:  # noqa: BLE001  抓不到就沿用快取，不擋建站
        pass
    return cached
