"""網頁輸出：K 線與條件查詢頁。

網頁本體是 docs/index.html 和 docs/app.js（直接改那裡；explore.html 為舊連結轉址）。這裡產生 docs/data/market.json（核心）＋docs/data/stocks.json（個股歷史，前端延遲載入）。
所有指標（均線、壓力支撐、條件篩選、進場條件試算）在瀏覽器計算，這裡只負責整理資料。
"""
import hashlib
import json
import os
import re
import shutil
from datetime import datetime

from . import store
from . import chips, disposal, orders, overnight, overview, paper, review, rotation, swing, swingtrack, timemachine
from .extra import load_extra
from .debug import TZ, die
from .marks import mkt_min
from .screen import LONG_DEFAULT, short_cfg


_load = store.load_json


def build_web(run, cfg, out_dir="docs"):
    with run.step("web") as st:
        wc = cfg.get("web", {})
        hist = wc.get("history_days", 130)
        umin = wc.get("universe_min_turnover", 100_000_000)
        ds = store.dates()[-hist:]
        pairs = [(d, s) for d in ds if (s := store.load(d))]
        if len(pairs) < len(ds):
            st.warn(f"{len(ds) - len(pairs)} 天快照讀不到（檔案壞了），K 線跳過那幾天", "看 data/snapshots 的檔案，必要時 backfill 補回")
        ds, snaps = [d for d, _ in pairs], [s for _, s in pairs]
        if len(ds) < 2:
            die(st, f"快照只有 {len(ds)} 天，畫不出 K 線", "先執行 backfill（days 建議 130，60MA 需要至少 60 天）")
        latest = snaps[-1]
        _pdoc = _load(os.path.join(out_dir, "picks.json"), {})
        picks = (_pdoc.get("picks") or []) + (_pdoc.get("shorts") or [])   # 時光機含做空候選（稽核：picksTm 空物件）
        picks_tm = {}
        for pk in picks:
            closes = [x["quotes"][pk["symbol"]]["close"] for x in snaps if pk["symbol"] in x["quotes"]]
            tm = timemachine.simulate(pk.get("entryPrice"), pk.get("stopPrice"), pk.get("targetPrice"),
                                      timemachine.sigma_from_closes(closes))
            if tm:
                picks_tm[pk["symbol"]] = tm
        pick_codes = {p["symbol"] for p in picks}
        sectors = _load(os.path.join("data", "sectors.json"), {}).get("map", {})
        rot = rotation.sector_rotation(snaps, sectors)  # 族群輪動觀察（2026-12-21，只顯示不計分）
        excl = _load(os.path.join("data", "exclusions.json"), {})
        inst = latest.get("inst") or {}
        ext = load_extra()
        disp = disposal.load()
        dmap = {}  # 每檔的處置／注意狀態
        for c, n in (disp.get("notice") or {}).items():
            dmap[c] = {"cons": n["cons"], "c10": n["c10"], "c30": n["c30"], "today": n["today"]}
        for r in disp.get("exited", []):
            dmap.setdefault(r["code"], {}).update(st="exited", end=r["end"])
        for r in disp.get("risk", []):
            dmap.setdefault(r["code"], {}).update(st="risk", second=r.get("second"))
        for r in disp.get("active", []):
            dmap.setdefault(r["code"], {}).update(st="in", start=r["start"], end=r["end"], min=r.get("minutes"), lv=r.get("level"),
                                                  left=r.get("daysLeft"))
        inst_snaps = []  # 由新到舊、連續有法人資料的快照（回補的快照沒有法人）
        for s in reversed(snaps):
            if not s.get("inst"):
                break
            inst_snaps.append(s["inst"])
        last5 = snaps[-5:]
        stocks = []
        for code, q in sorted(latest["quotes"].items()):
            vals = [s["quotes"][code]["value"] for s in last5 if code in s["quotes"]]
            st_ = dmap.get(code, {})
            if not ((vals and sum(vals) / len(vals) >= mkt_min(umin, q.get("market"))) or code in pick_codes or st_.get("st") or st_.get("today")):
                continue
            ser = {k: [] for k in "ohlcvt"}
            for s in snaps:
                r = s["quotes"].get(code)
                if r:
                    ser["o"].append(r.get("open")); ser["h"].append(r["high"]); ser["l"].append(r["low"])
                    ser["c"].append(r["close"]); ser["v"].append(round(r["volume"] / 1000)); ser["t"].append(round(r["value"] / 1e6))
                else:
                    for k in ser:
                        ser[k].append(None)
            ins = inst.get(code)
            e = dict(ext["stocks"].get(code, {}))
            for k, name in (("foreign", "f"), ("trust", "i")):
                seq = [s.get(code, {}).get(k, 0) / 1000 for s in inst_snaps]
                if seq:
                    e[name + "5"] = round(sum(seq[:5]))  # 近 5 日合計（張）
                    streak, sign = 0, (1 if seq[0] > 0 else -1 if seq[0] < 0 else 0)
                    while sign and streak < len(seq) and seq[streak] * sign > 0:
                        streak += 1
                    e[name + "Days"] = streak * sign  # 正＝連買天數、負＝連賣天數
            if code in dmap:
                e["disp"] = dmap[code]
            if sectors.get(code) in rot:
                e["rot"] = rot[sectors[code]]
            stocks.append({"e": e, "code": code, "name": q["name"], "mkt": q["market"], "sec": sectors.get(code, ""),
                           "x": [k for k, v in excl.items() if v and code in v],
                           "f": round(ins["foreign"] / 1000) if ins else None,
                           "i": round(ins["trust"] / 1000) if ins else None,
                           "pc": q.get("prev_close"), **ser})
        try:
            ov = build_overview(snaps, sectors, ext, dmap)
        except Exception as ex:  # noqa: BLE001  總覽失敗不影響其他頁
            st.warn(f"總覽計算失敗：{ex!r}"[:300])
            ov = None
        try:  # 波段推薦（查詢頁）
            sw = swing.build(snaps, ext["stocks"], sectors, excl, asof=ext.get("asof"), orders=orders.load())
            if sw: sw["perf"] = swingtrack.perf(swingtrack.record(sw), snaps)
        except Exception as ex:  # noqa: BLE001
            st.warn(f"波段推薦計算失敗：{ex!r}"[:300])
            sw = None
        try:  # 盤後檢討：候選對照當日開高低收（失敗不影響其他頁）。要在模擬帳戶之前，不然帳戶少算今天
            rv = review.build(cfg, out_dir)
            st.info("盤後檢討", [d["date"] for d in rv["days"][:5]])
        except Exception as ex:  # noqa: BLE001
            st.warn(f"盤後檢討產生失敗：{ex!r}"[:300])
        c = cfg["criteria"]
        doc = {"ov": ov, "swing": sw, "picksTm": picks_tm, "paper": paper.build(), "outlook": _load(os.path.join("data", "outlook.json"), None),
               "updated": datetime.now(TZ).strftime("%Y-%m-%d %H:%M"), "dataDate": latest["date"], "dates": ds,
               "universe_min_turnover": umin, "universe_min_turnover_tpex": mkt_min(umin, "TPEX"),
               "criteria": {k: c.get(k) for k in ("avg_days", "vol_ratio_min", "turnover_min", "turnover_min_tpex", "amp5_min", "limit_down_pct", "max_picks")},
               "price": cfg["price"], "short": short_cfg(cfg),
               "disp": {k: disp.get(k, []) for k in ("active", "upcoming", "exited", "risk", "noticed")} if disp else None,
               "dispDate": disp.get("td") if disp else None,
               "asof": {**ext.get("asof", {}), "inst": latest["date"] if inst else None, "instDays": len(inst_snaps)}, "long": {**LONG_DEFAULT, **cfg.get("long", {})}}
        os.makedirs(os.path.join(out_dir, "data"), exist_ok=True)
        with open(os.path.join(out_dir, "data", "market.json"), "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
        # 個股歷史拆獨立檔：2MB 級資料不擋首屏，前端畫完候選後延遲載入（live.py 讀這份取收錄清單）
        with open(os.path.join(out_dir, "data", "stocks.json"), "w", encoding="utf-8") as f:
            json.dump({"dataDate": latest["date"], "dates": ds, "stocks": stocks}, f, ensure_ascii=False, separators=(",", ":"))
        try:  # 訊號績效看板（大單、盤中選股、做多候選、竭盡缺口做空的累積勝率與期望值）
            from . import signals
            sg = signals.build(out_dir)
            st.info("訊號績效", f"{sg['days']} 天、{len(sg['groups'])} 組")
        except Exception as ex:  # noqa: BLE001
            st.warn(f"訊號績效產生失敗：{ex!r}"[:300])
        try:  # 選股績效：每檔候選觸價紀錄與累積勝率、盈虧比（docs/data/perf.json，週檢討也讀這份）
            from . import perf
            pf = perf.build(cfg, out_dir)
            st.info("選股績效", f"{pf['days']} 天、{pf['summary']['all']['trades']} 筆進場")
        except Exception as ex:  # noqa: BLE001
            st.warn(f"選股績效產生失敗：{ex!r}"[:300])
        publish_site(out_dir)
        size = os.path.getsize(os.path.join(out_dir, "data", "stocks.json"))
        st.info("K線資料", f"{len(stocks)} 檔 × {len(ds)} 天（{ds[0]}～{ds[-1]}），stocks.json {size / 1e6:.1f} MB")
        if len(ds) < 60:
            st.warn(f"只有 {len(ds)} 天歷史，60MA 會是空的", "執行 backfill，days 填 130")


SITE_DIR = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs"))
SITE_FILES = ("index.html", "app.js", "lwc.js", "explore.html", "icon.svg", "manifest.webmanifest")


def publish_site(out_dir):
    """網頁本體就是 docs/ 裡的檔案（index.html、app.js），直接改那裡；這裡不再產生一份蓋過去（2026-12-25）。
    只做一件事：app.js 內容變了就更新 index.html 裡的版本號，手機／Discord 內建瀏覽器才不會一直用舊的快取。"""
    if os.path.realpath(out_dir) != SITE_DIR:   # 輸出到別的資料夾（測試）才需要複製
        for name in SITE_FILES:
            shutil.copyfile(os.path.join(SITE_DIR, name), os.path.join(out_dir, name))
    with open(os.path.join(out_dir, "app.js"), "rb") as f:
        ver = hashlib.sha1(f.read()).hexdigest()[:10]
    path = os.path.join(out_dir, "index.html")
    with open(path, encoding="utf-8") as f:
        page = f.read()
    new = re.sub(r'src="app\.js(\?v=\w+)?"', f'src="app.js?v={ver}"', page)
    if new != page:
        with open(path, "w", encoding="utf-8") as f:
            f.write(new)


def limit_ups(snaps, i, top=10):
    """第 i 天的漲停股（普通股、成交值 5000 萬以上）依成交值排序：量比、連板、開盤即漲停、外資／投信（張）。"""
    from .screen import round_down
    stock = lambda c: len(c) == 4 and c.isdigit() and not c.startswith("00")
    s, inst, out = snaps[i], snaps[i].get("inst") or {}, []
    for c, q in s["quotes"].items():
        pc = q.get("prev_close")
        if not (stock(c) and pc and q.get("close") and q.get("value", 0) >= 5e7) or (q["close"] / pc - 1) * 100 < 9.4:
            continue
        vols = [snaps[j]["quotes"][c]["volume"] for j in range(max(0, i - 5), i) if c in snaps[j]["quotes"]]
        streak = 1
        for j in range(i - 1, max(-1, i - 10), -1):
            h = snaps[j]["quotes"].get(c)
            if h and h.get("prev_close") and (h["close"] / h["prev_close"] - 1) * 100 >= 9.4:
                streak += 1
            else:
                break
        r = inst.get(c) or {}
        out.append({"c": c, "n": q.get("name", c), "close": q["close"], "chg": round((q["close"] / pc - 1) * 100, 2),
                    "val": round(q["value"] / 1e8, 2), "ratio": round(q["volume"] / (sum(vols) / len(vols)), 2) if vols and sum(vols) else None,
                    "streak": streak, "open": q.get("open", 0) >= round_down(pc * 1.1),
                    "f": round(r["foreign"] / 1000) if "foreign" in r else None, "t": round(r["trust"] / 1000) if "trust" in r else None})
    out.sort(key=lambda x: -x["val"])
    return (out if top is None else out[:top]), len(out)


def limit_up_view(snaps):
    """總覽「漲停前 10 檔」：今天名單、昨天名單今天表現、近 20 日統計（隔日開盤、開→收、再漲停比例）。"""
    if len(snaps) < 3:
        return None
    all_lu, n = limit_ups(snaps, len(snaps) - 1, top=None)
    today = all_lu[:10]
    nxt = []
    for i in range(max(0, len(snaps) - 21), len(snaps) - 1):
        lst, _ = limit_ups(snaps, i)
        Q = snaps[i + 1]["quotes"]
        res = []
        for x in lst:
            q = Q.get(x["c"]) or {}
            if q.get("open") and q.get("close"):
                res.append({"c": x["c"], "n": x["n"], "gap": round((q["open"] / x["close"] - 1) * 100, 2),
                            "oc": round((q["close"] / q["open"] - 1) * 100, 2), "chg": round((q["close"] / x["close"] - 1) * 100, 2),
                            "hi": round((q["high"] / q["open"] - 1) * 100, 2)})
        nxt.append({"d": snaps[i + 1]["date"], "from": snaps[i]["date"], "rows": res})
    flat = [r for d in nxt for r in d["rows"]]
    avg = lambda k: round(sum(r[k] for r in flat) / len(flat), 2) if flat else None
    stats = {"days": len(nxt), "n": len(flat), "gap": avg("gap"), "oc": avg("oc"), "chg": avg("chg"), "hi": avg("hi"),
             "again": round(sum(r["chg"] >= 9.4 for r in flat) / len(flat) * 100) if flat else None,
             "ocWin": round(sum(r["oc"] > 0 for r in flat) / len(flat) * 100) if flat else None}
    return {"date": snaps[-1]["date"], "total": n, "top": today, "all": all_lu, "prev": nxt[-1] if nxt else None, "stats": stats}


def sector_flow(snaps, sectors, inst=None, look=20, min_n=3):
    """產業資金流向：各族群成交值占全市場比重，今天 vs 前 look 日平均（占比上升＝資金流入）。
    另算族群漲跌（成交值加權：今日、近 5 日、近 20 日）、漲跌家數、成交值前 3 名、近 look 日占比走勢；
    inst：族群法人買賣超（overview 的 sectors_out，用來附上外資＋投信近 5 日）。"""
    stock = lambda c: len(c) == 4 and c.isdigit() and not c.startswith("00")
    win = snaps[-(look + 1):]
    if len(win) < 6:
        return None
    vals, tot = [], []
    for sn in win:
        v = {}
        for c, q in sn["quotes"].items():
            g = sectors.get(c)
            if g and stock(c) and q.get("value"):
                v[g] = v.get(g, 0.0) + q["value"]
        vals.append(v); tot.append(sum(v.values()) or 1.0)
    last, ago = win[-1]["quotes"], lambda k: win[max(0, len(win) - 1 - k)]["quotes"]
    out = []
    for g in vals[-1]:
        members = [c for c, q in last.items() if sectors.get(c) == g and stock(c) and q.get("close") and q.get("value")]
        if len(members) < min_n:
            continue
        shares = [round(v.get(g, 0.0) / t * 100, 2) for v, t in zip(vals, tot)]
        prev = shares[:-1]
        base = sum(prev) / len(prev)
        def wchg(k):
            num = den = 0.0
            for c in members:
                p0 = (ago(k).get(c) or {}).get("close") if k > 1 else last[c].get("prev_close")
                if p0:
                    num += last[c]["value"] * (last[c]["close"] / p0 - 1) * 100; den += last[c]["value"]
            return round(num / den, 2) if den else None
        chg1 = [(last[c]["close"] / last[c]["prev_close"] - 1) * 100 for c in members if last[c].get("prev_close")]
        top = sorted(members, key=lambda c: -last[c]["value"])[:3]
        out.append({"s": g, "n": len(members), "val": round(vals[-1][g] / 1e8, 1), "share": shares[-1],
                    "base": round(base, 2), "d": round(shares[-1] - base, 2), "r": round(shares[-1] / base, 2) if base else None,
                    "share5": round(sum(shares[-5:]) / len(shares[-5:]), 2), "chg1": wchg(1), "chg5": wchg(5), "chg20": wchg(len(win) - 1),
                    "up": sum(x > 0 for x in chg1), "dn": sum(x < 0 for x in chg1),
                    "lu": sum(x >= 9.4 for x in chg1), "hist": shares,
                    "top": [[c, last[c].get("name", c), round((last[c]["close"] / last[c]["prev_close"] - 1) * 100, 2) if last[c].get("prev_close") else None,
                             round(last[c]["value"] / 1e8, 1)] for c in top],
                    "f5": ((inst or {}).get(g) or {}).get("f5")})
    # 輪替分數（2026-12-24）：相對強弱以全市場成交值加權漲幅為基準
    mkt = (sum(x["val"] * (x["chg1"] or 0) for x in out) / sum(x["val"] for x in out)) if out else 0.0
    for x in out:
        x["rs"] = round((x["chg1"] or 0) - mkt, 2)
        x["rot"], x["rotOn"] = rotation.rotation_score(
            x["chg1"], mkt, x["r"], x["d"], x["up"], x["dn"], x["lu"], x["f5"], x["val"])
    out.sort(key=lambda x: -x["d"])
    return {"date": win[-1]["date"], "look": len(win) - 1, "total": round(tot[-1] / 1e8),
            "mktChg": round(mkt, 2), "rows": out}


def build_overview(snaps, sectors, ext, dmap):
    """總覽頁：大盤（data/overview.json）＋由快照算的市場寬度、族群資金；法人頁的買賣超排行。"""
    raw = overview.load()
    idx = {mk: [[d] + v for d, v in sorted((raw.get("idx") or {}).get(mk, {}).items())] for mk in ("TWSE", "TPEX")}
    ins = {mk: [dict(v, dt=d) for d, v in sorted((raw.get("insti") or {}).get(mk, {}).items())][-5:] for mk in ("TWSE", "TPEX")}
    stock = lambda c: len(c) == 4 and c.isdigit() and not c.startswith("00")  # 只算普通股（排除 ETF、權證）
    # 市場寬度：每天站在月線（20MA）上的股票比例
    closes = {}
    for i, s in enumerate(snaps):
        for c, q in s["quotes"].items():
            if stock(c) and q.get("close"):
                closes.setdefault(c, {})[i] = q["close"]
    breadth = []
    for i in range(19, len(snaps)):
        up = n = 0
        for ser in closes.values():
            w = [ser.get(j) for j in range(i - 19, i + 1)]
            if None in w:
                continue
            n += 1
            up += w[-1] > sum(w) / 20
        if n:
            breadth.append([snaps[i]["date"], round(up / n * 100, 1)])
    breadth = breadth[-60:]
    # 族群：今日漲跌（成交值加權）、漲跌家數、外資＋投信買賣超金額（今日與近 5 日）
    last = snaps[-1]
    inst_days = [s.get("inst") or {} for s in snaps[-5:] if s.get("inst")]
    sec = {}
    for c, q in last["quotes"].items():
        name = sectors.get(c)
        if not (stock(c) and name and q.get("prev_close") and q.get("close")):
            continue
        g = sec.setdefault(name, {"n": 0, "up": 0, "dn": 0, "w": 0.0, "wc": 0.0, "f1": 0.0, "f5": 0.0})
        chg = (q["close"] / q["prev_close"] - 1) * 100
        g["n"] += 1; g["up"] += chg > 0; g["dn"] += chg < 0
        g["w"] += q["value"]; g["wc"] += q["value"] * chg
        for k, day in enumerate(inst_days):
            r = day.get(c)
            if r:
                amt = (r.get("foreign", 0) + r.get("trust", 0)) * q["close"] / 1e8
                g["f5"] += amt
                if k == len(inst_days) - 1:
                    g["f1"] += amt
    sectors_out = sorted(({"s": k, "n": g["n"], "up": g["up"], "dn": g["dn"], "chg": round(g["wc"] / g["w"], 2) if g["w"] else 0,
                           "val": round(g["w"] / 1e8, 1), "f1": round(g["f1"], 1), "f5": round(g["f5"], 1)}
                          for k, g in sec.items() if g["n"] >= 3), key=lambda x: -x["f5"])
    sec_flow = sector_flow(snaps, sectors, {x["s"]: x for x in sectors_out})
    try:
        chip = chips.build(snaps, sectors)
    except Exception:  # noqa: BLE001  籌碼追蹤失敗不影響其他
        chip = None
    try:
        night = overnight.build(snaps, sectors=sectors, ext=ext.get("stocks"))
    except Exception:  # noqa: BLE001  隔日沖名單失敗不影響其他
        night = None
    # 法人頁：最新一日個股三大法人買賣超前 10（張；金額用當天收盤價估）
    ir = raw.get("instRank") or {}
    rank = None
    if ir.get("rows"):
        px = next((s["quotes"] for s in reversed(snaps) if s["date"] == ir["date"]), last["quotes"])
        rows = []
        for c, (name, mk, f, i, d) in ir["rows"].items():
            close = (px.get(c) or last["quotes"].get(c) or {}).get("close")
            rows.append((c, name, mk, close, {"f": f, "i": i, "d": d, "t": f + i + d}))
        rank = {"date": ir["date"]}
        for k in "fidt":
            srt = sorted((r for r in rows if r[4][k]), key=lambda r: -r[4][k])
            fmt = lambda r: [r[0], r[1], r[2], r[4][k], round(r[4][k] * r[3] / 1e5, 2) if r[3] else None]
            rank[k] = {"buy": [fmt(r) for r in srt[:10] if r[4][k] > 0], "sell": [fmt(r) for r in srt[::-1][:10] if r[4][k] < 0]}
    # 漲跌家數（含漲停／跌停）與盤後排行（普通股）
    cnt, rk = {}, []
    for c, q in last["quotes"].items():
        if not (stock(c) and q.get("prev_close") and q.get("close")):
            continue
        chg = (q["close"] / q["prev_close"] - 1) * 100
        k = cnt.setdefault(q.get("market") or "", [0, 0, 0, 0, 0])  # 漲、跌、平、漲停、跌停
        k[0 if chg > 0 else 1 if chg < 0 else 2] += 1
        k[3] += chg >= 9.4
        k[4] += chg <= -9.4
        rk.append([c, q.get("name", c), round(q["close"], 2), round(chg, 2), round(q["value"] / 1e8, 2)])
    liquid = [r for r in rk if r[4] >= 0.3]  # 漲跌幅排行只看成交 3000 萬以上
    ranking = {"date": last["date"], "val": sorted(rk, key=lambda r: -r[4])[:5],
               "up": sorted(liquid, key=lambda r: -r[3])[:5], "dn": sorted(liquid, key=lambda r: r[3])[:5]}
    # 除權息預告：附收盤價、現金殖利率、成交值（排序用）
    exr = []
    for x in raw.get("exr") or []:
        q = last["quotes"].get(x["code"]) or {}
        cl = q.get("close")
        exr.append(dict(x, close=cl, y=round(x["cash"] / cl * 100, 2) if x.get("cash") and cl else None,
                        val=round((q.get("value") or 0) / 1e8, 2)))
    return {"idx": idx, "insti": ins, "margin": raw.get("margin"), "fut": raw.get("fut"), "breadth": breadth, "sectors": sectors_out, "instRank": rank,
            "cnt": cnt, "rank": ranking, "exr": exr, "lu": limit_up_view(snaps), "mgHist": sorted((raw.get("mgHist") or {}).items()),
            "oi": sorted((raw.get("oi") or {}).items()), "pcr": sorted((raw.get("pcr") or {}).items()),
            "secDays": len(inst_days), "secFlow": sec_flow, "chip": chip, "overnight": night, "tdcc": ext.get("asof", {}).get("tdcc"), "tdccPrev": ext.get("asof", {}).get("tdccPrev")}
