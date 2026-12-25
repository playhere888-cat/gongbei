"""模擬交易帳戶：虛擬資金 NT$100 萬，照公杯會候選訊號紙上交易（每筆固定風險 1%、含成本），
用每日檢討的實際結果結算，累積權益曲線。驗證訊號用，不是真錢。

口徑（2026-12-23 修正，歷史全部重算）：
- 單日總曝險上限＝當日開始權益 100%：優先序隔日沖（依成交值排序）先、盤中訊號
  （竭盡缺口＋依觸發時間先到先得）次、做多/做空候選最後，超額整筆截斷不計
  （skippedTrades 揭露；2026-12-23 使用者定優先序，原候選先）。同檔同日只進一筆，後到截斷。先前無上限曾達權益 6.7 倍灌水。
- 成本：候選依實際股數重算手續費（0.1425%×0.6 折、低消 20 元）＋當沖稅 0.15%＋滑價來回 0.1%
  ＋做空借券費假設 0.08%；盤中訊號 ret 已扣 0.35% 再扣滑價 0.1%；隔日沖成本 0.571%
  （稅 0.3＋手續費約 0.171＋滑價 0.1），歷史列依 doc costPct 補扣差額。
- 盤中/隔日沖停損上限 -3% 保留，封頂救回金額另計 floorSaved 揭露（與訊號績效原始口徑差）。

口徑（2026-12-24 B 核心模式績效可信化，歷史全部重算，往自動交易門檻用）：
- 漲停/跌停成交率假設 50%：隔日沖強勢漲停（收盤漲停排隊買）與跌停放空名目減半，
  不再假設漲停必成交全額；其餘隔日沖照常。
- 停損滑價：候選停損出場再扣名目 0.2%；盤中/隔日沖封頂由 -3% 改 -3.2%（含滑價）。
- maxDD 改逐筆權益路徑（每筆結算後），不再只看每日收盤點。
- 舊口徑雙軌對照：oldEquity/oldRetPct 為同批交易以舊假設（全額成交、-3% 封頂、無停損滑價）重算。"""
import glob
import json
import os

from . import overnight
from .marks import quality_score, quality_tier

CAPITAL = 1_000_000


FLOW_LABEL = {"flow": "大單打入", "pick": "盤中選股", "streak": "大單連買/連賣"}

# 分行情檢討（2026-12-20 新增，顯示/檢討用，不計分、不影響選股）：
# 以交易當日加權指數漲跌分行情。門檻 ±0.5%：與盤中做空趨勢濾網（大盤漲逾 +0.5% 不做空）
# 同一標準，且 0.5% 以下多屬盤中雜訊、方向意義低，歸震盪避免把雜訊日誤判成趨勢日。
REGIME_UP_PCT = 0.5
REGIME_LABELS = ("上漲", "震盪", "下跌")


def regime_of(chg_pct):
    if chg_pct is None:
        return None
    if chg_pct >= REGIME_UP_PCT:
        return "上漲"
    if chg_pct <= -REGIME_UP_PCT:
        return "下跌"
    return "震盪"


def taiex_changes(path="data/taiex_hist.json"):
    """data/taiex_hist.json（證交所 FMTQIK 收盤）→ {日期: 當日漲跌 %}。"""
    try:
        rows = json.load(open(path))
    except Exception:
        return {}
    out, prev = {}, None
    for date, close in sorted(rows):
        if prev:
            out[date] = round((close / prev - 1) * 100, 2)
        prev = close
    return out


def _agg(ts):
    gross_win = sum(t["net"] for t in ts if t["net"] > 0)
    gross_loss = -sum(t["net"] for t in ts if t["net"] < 0)
    wins = sum(1 for t in ts if t["net"] > 0)
    return {"n": len(ts), "win": wins,
            "winRate": round(wins / len(ts) * 100) if ts else None,
            "net": sum(t["net"] for t in ts),
            "pf": round(gross_win / gross_loss, 2) if gross_loss else None}


def by_regime(trades, changes):
    """逐筆交易依交易日大盤行情拆分；指數資料缺該日時歸「無指數資料」不硬分。"""
    groups = {}
    for t in trades:
        label = regime_of(changes.get(t["date"])) or "無指數資料"
        groups.setdefault(label, []).append(t)
    out = []
    for label in list(REGIME_LABELS) + ["無指數資料"]:
        ts = groups.get(label) or []
        if not ts and label == "無指數資料":
            continue
        days = sorted({t["date"] for t in ts})
        kinds = {}
        for t in ts:
            kinds.setdefault(t["kind"], []).append(t)
        out.append({"label": label, **_agg(ts),
                    "days": [{"date": d, "chg": changes.get(d)} for d in days],
                    "byKind": {k: _agg(v) for k, v in sorted(kinds.items())}})
    return out


EXPOSURE_CAP_PCT = 100   # 單日總名目曝險上限＝當日開始權益 100%
SLIP_PCT = 0.1           # 滑價來回 0.1%（盤中訊號 ret 另扣；候選/隔日沖已含在各自成本）
ON_COST_PCT = 0.571      # 隔日沖成本：稅 0.3＋手續費約 0.171＋滑價 0.1
FEE_RATE, FEE_DISCOUNT, TAX_RATE, MIN_FEE, BORROW_RATE = 0.001425, 0.6, 0.0015, 20, 0.0008
LIMIT_FILL = 0.5         # 漲停/跌停排隊成交率假設（2026-12-24，名目減半）
STOP_SLIP_PCT = 0.2      # 候選停損出場滑價（名目 %）
FLOOR_PCT = -3.2         # 盤中/隔日沖封頂含滑價（舊 -3.0）
# 分倉驗證（2026-12-24 使用者拍板）：每策略獨立曝險額度（當日權益 %），總封頂 100%。
# 隔日沖原佔 69/80 筆擠掉其他策略，降至 50% 保留候選/缺口/盤中訊號驗證額度。
BUCKETS = {"overnight": ("隔日沖", 50), "longs": ("做多候選", 15), "shorts": ("做空候選", 15),
           "gapShorts": ("竭盡缺口做空", 15), "flow": ("盤中訊號", 5)}
# 分倉再分配（2026-12-24 1-4 調整）：盤中訊號紙上淨利為負 PF 0.47，15%→5%；
# 做空/缺口各 10%→15%，總封頂維持 100%。
FLOW_CUTOFF = "11:00"    # 盤中訊號時段閘門：11:00 後只記錄結算不佔紙上曝險（11 時後 PF 0.51/0）
RISK_PCT = 0.75          # 單筆風險 0.75%（0.5–1% 區間中值，候選股數依此）
DAILY_STOP_PCT = -1.5    # 單日虧損達當日權益 -1.5% 停手（紙上閘門）
LOSE_STREAK_STOP = 2     # 連虧 2 筆當日停手
SHORT_HEADWIND_PCT = 1.0 # 做空逆風影子：指數當日漲幅 ≥+1% 的做空候選只記錄對照不寫死
RR_SHADOW = 1.2          # 做多 rr<1.2 影子對照門檻
# 做多尾巴減半倉（2026-12-25 使用者直接套）：斐波高檔 2 筆 PF 0.16、乖離>15% 3 筆 PF 0.21，
# 一筆跳空穿停損 -7.74% 吃掉大半獲利；高檔/高乖離紙上股數減半，不改選股與進出場。
TAIL_MA_DEV = 15.0

def bucket_of(kind):
    """交易類別（顯示名稱）→ 策略 key。"""
    return {"做多候選": "longs", "做空候選": "shorts", "竭盡缺口做空": "gapShorts"}.get(
        kind, "overnight" if kind.startswith("隔日沖") else "flow")


def tail_half_reason(pk):
    """做多尾巴減半原因（無則 None）：斐波高檔或 MA20 乖離>15%。"""
    pk = pk or {}
    why = []
    if pk.get("fibZone") == "高檔":
        why.append("斐波高檔")
    if pk.get("ma20Dev") is not None and pk["ma20Dev"] > TAIL_MA_DEV:
        why.append(f"MA20乖離{pk['ma20Dev']:+.1f}%")
    return "＋".join(why) or None


def _ev_notional(e, day_start, solo=False):
    """盤中訊號／隔日沖每筆名目（做空減半），不超過 10 萬／5 萬，也要放得進自己的分倉額度：
    - 盤中訊號：額度的 2/3（空 1/3）。2026-12-25 修：12/24 額度由 15% 降到 5%（約 5 萬）後每筆仍是 10 萬，做多一筆都進不來；
      比例沿用原本 15 萬額度配 10 萬／5 萬。
    - 隔日沖：權益的 10%（空 5%），權益低於 100 萬時才不會少進一筆。
    - 獨立帳戶（solo）：沒有 5% 分倉，盤中訊號也用權益的 10%（空 5%），即縮額度前的每筆金額。"""
    short = e.get("side") == "short"
    share = 0.1 if solo or e["type"] == "on" else BUCKETS["flow"][1] / 100 * 2 / 3
    return min(50_000 if short else 100_000, int(day_start * share / (2 if short else 1)))


def _cand_net(t, shares, short, stop_slip=True):
    """候選依實際股數重算淨損益（修正舊版 net×股數/1000 把低消 20 元等比例放大的誤差）。"""
    en, ex = t.get("entry"), t.get("exit")
    if not en or ex is None or not shares:
        return round((t.get("net") or 0) * shares / 1000)
    buy, sell = (ex * shares, en * shares) if short else (en * shares, ex * shares)
    fee = lambda amt: max(MIN_FEE, round(amt * FEE_RATE * FEE_DISCOUNT)) if amt else 0
    cost = fee(buy) + fee(sell) + round(sell * TAX_RATE) + round((buy + sell) / 2 * SLIP_PCT / 100)
    if short:
        cost += round(sell * BORROW_RATE)
    if stop_slip and t.get("result") in ("stop", "both"):
        cost += round(en * shares * STOP_SLIP_PCT / 100)
    return round(sell - buy) - cost


# 口徑變更紀錄（顯示在模擬帳戶頁）。數字是當時的值：以前用程式填，每天重算後舊紀錄的數字也跟著變（2026-12-25 改成固定文字）
NOTES = [{"date": d, "text": t} for d, t in (
    ("2026-12-17", "模擬帳戶建立：做多候選＋竭盡缺口做空，每筆固定風險 1%"),
    ("2026-12-18", "加入當沖訊號（盤中選股/大單打入/大單連買連賣）、隔日沖四類與做空候選；當沖停損上限 -3%、做空倉位減半"),
    ("2026-12-20", "新增分行情檢討（大盤當日漲跌 ±0.5% 分上漲/震盪/下跌），僅顯示不計分"),
    ("2026-12-23", "口徑修正：單日總曝險上限＝當日權益 100%、隔日沖成本 0.4%→0.571%、滑價來回 0.1%、做空借券費假設 0.08%；歷史重算（舊口徑 +53.07%、202 筆不再採用）"),
    ("2026-12-23", "候選離場改保本＋移動停損（使用者拍板）：漲幅達目標距離 70% 停損移進場價、達標後自最高點回落目標距離 50% 出場；竭盡缺口維持收盤出"),
    ("2026-12-24", "漲停/跌停成交率假設 50%、候選停損滑價 0.2%、封頂 -3%→-3.2%、最大回落改逐筆；自動交易門檻：單策略 n≥20 且 PF>1.5"),
    ("2026-12-24", "分倉＋風控閘門（使用者拍板）：隔日沖 50%、做多/做空/缺口各 15%、盤中訊號 5%（11:00 前），單筆風險 0.75%、單日 -1.5% 或連虧 2 筆停手"),
    ("2026-12-24", "影子帳本＋漏斗：被曝險上限與風控擋下的照原進出場另外結算對照；額度依風報比/量比/成交值排序"),
    ("2026-12-25", "修正：盤中訊號額度降到 5% 後每筆仍用 10 萬，做多訊號一筆都進不了帳；改成依額度縮小每筆金額，歷史重算"),
    ("2026-12-25", "隔日沖只算買得到的（使用者拍板）：收漲停／跌停的股票，盤中 12:00 後有買得到（放空是賣得到）的紀錄才進帳，其餘另列對照；12/22 前沒留紀錄，一律不進帳，歷史重算"),
    ("2026-12-25", "做空候選每天最多 5 檔改 2 檔（使用者拍板），12/28 選股起生效；以前的紀錄不重算"),
    ("2026-12-25", "各策略分開計算（使用者要求）：每個策略各自一個 100 萬帳戶從頭重算，不再互相搶額度或觸發停手；原本的共用帳戶保留當對照，數字不變"),
)]


def _simulate(reviews, flow_by_date, picks_by_date, idx_changes, only=None):
    """逐日紙上交易。only=None：五個策略共用一個帳戶（分倉額度）；
    only=策略 key：這個策略自己一個帳戶，額度就是整個帳戶，同檔去重與停手規則也只看自己的交易（2026-12-25）。"""
    cap_pct = {k: (EXPOSURE_CAP_PCT if only else pct) for k, (_, pct) in BUCKETS.items()}
    equity = CAPITAL
    curve, trades = [], []
    skipped = 0            # 曝險上限截斷筆數
    gated_skipped = 0      # 風控閘門（單日-1.5%/連虧2）擋下筆數
    shadow = []            # 逆風/rr/品質/投信 影子對照（候選逐筆）
    time_gated = 0         # 盤中訊號 11:00 後時段閘門擋下筆數（只記錄不佔曝險）
    late_flow = []         # 時段閘門擋下的盤中訊號影子結算
    ledger = {"actual": [], "truncated": [], "gated": []}  # 影子帳本三組（2026-12-24）
    floor_saved = 0        # 封頂救回金額（原始 ret 低於 FLOOR_PCT 的部分）
    old_net_total = 0      # 舊口徑雙軌：同批交易舊假設淨損益合計
    for date in sorted(set(reviews) | set(flow_by_date)):
        cap = equity * EXPOSURE_CAP_PCT / 100   # 當日開始權益 100%
        day_start = equity
        used, day_net = 0, 0
        bucket_used = {k: 0 for k in BUCKETS}
        lose_streak = 0
        gated = False
        seen = set()   # 同檔同日只進一筆（優先序高者保留，2026-12-23）
        d = reviews.get(date) or {}
        evs = flow_by_date.get(date, [])
        if only:   # 獨立帳戶：這天只看得到自己這個策略的交易
            d = {only: d.get(only)} if only in ("longs", "shorts", "gapShorts") else {}
            evs = [e for e in evs if only == ("overnight" if e["type"] == "on" else "flow")]
        # 分倉後佇列依實際時序：盤中（缺口/訊號/候選）先、隔日沖收盤進場最後；
        # 各倉額度保留，不再互相擠掉（2026-12-24 取代隔日沖優先序）
        def _rr(t):
            return (abs(t["target"] - t["entry"]) / abs(t["entry"] - t["stop"])
                    if t.get("target") and t.get("stop") and t.get("entry") != t["stop"] else 0)
        # 額度依機會品質分配（2026-12-24 使用者拍板）：候選依風報比、盤中訊號依量比排序，
        # 不再先到先得；分倉額度保留盤中候選、總曝險維持 100% 不加槓桿
        queue = [("cand", "gapShorts", t) for t in sorted(d.get("gapShorts") or [], key=lambda t: -_rr(t))]
        queue += [("ev", e) for e in sorted([e for e in evs if e["type"] != "on"],
                                             key=lambda e: -(e.get("ratio") or 0))]
        for kind in ("longs", "shorts"):
            queue += [("cand", kind, t) for t in sorted(d.get(kind) or [], key=lambda t: -_rr(t))]
        queue += [("ev", e) for e in sorted([e for e in evs if e["type"] == "on"], key=lambda e: -e.get("_val", 0))]
        for item in queue:
            if item[0] == "cand":
                _, kind, t = item
                if t.get("result") in ("skip", None) or t.get("net") is None:
                    continue
                rr0 = (abs(t["target"] - t["entry"]) / abs(t["entry"] - t["stop"])
                       if t.get("target") and t.get("stop") and t["entry"] != t["stop"] else None)
                _pk = picks_by_date.get(date, {}).get(t["symbol"], {}) if kind == "longs" else {}
                shadow.append({"date": date, "kind": kind, "code": t["symbol"],
                               "net": t.get("netPct") or 0, "rr": rr0, "idxChg": idx_changes.get(date),
                               "qualityTier": _pk.get("qualityTier") or (quality_tier(quality_score(
                                   _pk.get("volumeRatio"), _pk.get("fibZone"), _pk.get("ma20Dev")))
                                   if _pk else None),
                               "tags": _pk.get("tags") or []})
                dist = abs(t["entry"] - t["stop"]) if t.get("stop") else t["entry"] * 0.03
                shares = int(day_start * RISK_PCT / 100 / dist) if dist else 0
                shares = min(shares, int(day_start * 0.25 / t["entry"]),
                             int(day_start * cap_pct[kind] / 100 / t["entry"]))
                tail = tail_half_reason(_pk) if kind == "longs" else None
                if tail:
                    shares //= 2
                notional = shares * t["entry"]
                hypo = {"date": date, "code": t["symbol"], "kind": kind,
                        "net": _cand_net(t, shares, short=kind != "longs"),
                        "pct": round(_cand_net(t, shares, short=kind != "longs") / notional * 100, 2) if notional else 0}
                if t["symbol"] in seen:
                    skipped += 1; ledger["truncated"].append(hypo); continue
                if gated:
                    gated_skipped += 1; ledger["gated"].append(hypo); continue
                bcap = day_start * cap_pct[kind] / 100
                if used + notional > cap or bucket_used[kind] + notional > bcap:
                    skipped += 1; ledger["truncated"].append(hypo); continue
                used += notional
                bucket_used[kind] += notional
                seen.add(t["symbol"])
                net = _cand_net(t, shares, short=kind != "longs")
                old_net_total += _cand_net(t, shares, short=kind != "longs", stop_slip=False)
                day_net += net
                lose_streak = lose_streak + 1 if net < 0 else 0
                if day_net <= day_start * DAILY_STOP_PCT / 100 or lose_streak >= LOSE_STREAK_STOP:
                    gated = True
                ledger["actual"].append(hypo)
                trades.append({"date": date, "code": t["symbol"], "name": t.get("name", ""),
                               "kind": {"longs": "做多候選", "shorts": "做空候選"}.get(kind, "竭盡缺口做空"),
                               "result": t["result"], "net": net,
                               "pct": round(net / notional * 100, 2) if notional else t.get("netPct"),
                               "shares": shares, "entry": t.get("entry"), "exit": t.get("exit"),
                               "whyIn": "候選觸發進場價" + (f"（⚠️ 尾巴減半倉：{tail}）" if tail else ""),
                               "tailHalf": tail,
                               "whyOut": {"target": "停利", "stop": "停損", "both": "停損", "close": "收盤出場",
                                          "breakeven": "保本出場（達目標70%後回進場價）",
                                          "trail": "移動停損（達標後回落目標距離50%）"}.get(t["result"], t["result"])})
            else:
                e = item[1]
                orig_notional = _ev_notional(e, day_start, solo=bool(only))
                notional = round(orig_notional * e.get("_fill", 1.0))
                bucket = "overnight" if e["type"] == "on" else "flow"
                hypo = {"date": date, "code": e.get("code", ""), "kind": bucket,
                        "net": round(notional * max(e["_ret"], FLOOR_PCT) / 100),
                        "pct": round(max(e["_ret"], FLOOR_PCT), 2)}
                if e["type"] != "on" and (e.get("t") or "")[:5] >= FLOW_CUTOFF:
                    time_gated += 1; late_flow.append({"net": hypo["pct"]}); continue
                if e.get("code") and e["code"] in seen:
                    skipped += 1; ledger["truncated"].append(hypo); continue
                if gated and (e["type"] != "on" or day_net <= day_start * DAILY_STOP_PCT / 100):
                    gated_skipped += 1; ledger["gated"].append(hypo); continue
                bcap = day_start * cap_pct[bucket] / 100
                if used + orig_notional > cap or bucket_used[bucket] + orig_notional > bcap:
                    skipped += 1; ledger["truncated"].append(hypo); continue
                used += orig_notional
                bucket_used[bucket] += orig_notional
                if e.get("code"):
                    seen.add(e["code"])
                ret = e["_ret"]
                if ret < FLOOR_PCT:
                    floor_saved += round(notional * (FLOOR_PCT - ret) / 100)
                net = round(notional * max(ret, FLOOR_PCT) / 100)  # 封頂含滑價
                old_net_total += round(orig_notional * max(ret, -3.0) / 100)
                day_net += net
                if e["type"] != "on":  # 隔日沖收盤同時進場，結果隔日才知，不擋同批
                    lose_streak = lose_streak + 1 if net < 0 else 0
                    if day_net <= day_start * DAILY_STOP_PCT / 100 or lose_streak >= LOSE_STREAK_STOP:
                        gated = True
                ledger["actual"].append(hypo)
                trades.append({"date": date, "code": e.get("code", ""), "name": e.get("name", ""),
                               "kind": e.get("_label") or FLOW_LABEL[e["type"]] + ("多" if e.get("side") == "long" else "空"),
                               "result": "win" if net > 0 else "loss", "net": net, "pct": round(max(ret, FLOOR_PCT), 2),
                               "whyIn": e.get("_whyIn", ""), "whyOut": e.get("_whyOut") or ("封頂 -3.2%（含滑價）" if ret < FLOOR_PCT else "收盤出場"),
                               "shares": int(notional / e["z"]) if e.get("z") else 0, "entry": e.get("z"), "exit": e.get("close")})
        equity += day_net
        curve.append({"date": date, "equity": equity, "net": day_net, "exposure": round(used), "cap": round(cap)})
    trades.sort(key=lambda t: t["date"])
    # maxDD 逐筆：每筆結算後權益路徑（2026-12-24，不再只看每日點）
    peak, max_dd, run_eq = CAPITAL, 0.0, CAPITAL
    for t in trades:
        run_eq += t["net"]
        peak = max(peak, run_eq)
        max_dd = min(max_dd, (run_eq - peak) / peak * 100)
    return {"equity": equity, "curve": curve, "trades": trades, "ledger": ledger, "shadow": shadow, "late_flow": late_flow,
            "skipped": skipped, "gated": gated_skipped, "time_gated": time_gated, "floor_saved": floor_saved,
            "old_net": old_net_total, "max_dd": round(max_dd, 2)}


MIN_TRADES = 20   # 筆數不到這個數字，勝率、報酬還不能拿來比較（同自動交易門檻）


def solo_accounts(reviews, flow_by_date, picks_by_date, idx_changes, shared_trades):
    """每個策略各自一個 NT$100 萬帳戶，從頭重算（2026-12-25 使用者要求）。
    成本、滑價、買得到才算、11:00 閘門、單筆風險、單日與連虧停手都跟共用帳戶同一套，只是不再跟別的策略搶額度。"""
    out = []
    for key, (label, _) in BUCKETS.items():
        sim = _simulate(reviews, flow_by_date, picks_by_date, idx_changes, only=key)
        ts = sim["trades"]
        kinds = {}
        for t in ts:
            kinds.setdefault(t["kind"], []).append(t)
        out.append({"key": key, "label": label, **_agg(ts), "equity": sim["equity"],
                    "retPct": round((sim["equity"] / CAPITAL - 1) * 100, 2), "maxDD": sim["max_dd"],
                    "avgPct": round(sum(t["pct"] or 0 for t in ts) / len(ts), 2) if ts else None,
                    "days": len({t["date"] for t in ts}), "first": ts[0]["date"] if ts else None,
                    "enough": len(ts) >= MIN_TRADES,
                    "sharedN": sum(1 for t in shared_trades if bucket_of(t["kind"]) == key),
                    "skipped": sim["skipped"], "gated": sim["gated"],
                    "curve": [{"date": c["date"], "equity": c["equity"]} for c in sim["curve"]],
                    "byKind": [{"kind": k, **_agg(v)} for k, v in kinds.items()],
                    "list": [{k: t.get(k) for k in ("date", "code", "name", "kind", "net", "pct", "entry", "exit", "whyIn", "whyOut")} for t in ts]})
    # 名次看報酬；筆數不夠的排在後面，免得一兩筆就排第一
    out.sort(key=lambda r: (not r["enough"], -r["retPct"]))
    return out


def build(reviews_dir="data/reviews", flow_dir="data/flow",
          overnight_dir="data/overnight", taiex_path="data/taiex_hist.json"):
    picks_by_date = {}     # picks 封存（量比/斐波/乖離/標籤）供品質與投信影子回連
    _picks_dir = os.path.join(os.path.dirname(os.path.normpath(reviews_dir)), "picks")
    for f in sorted(glob.glob(os.path.join(_picks_dir, "*.json"))):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        picks_by_date[os.path.basename(f)[:-5]] = {pk.get("symbol"): pk for pk in d.get("picks") or []}
    funnel = {"total": 0, "triggered": 0, "miss": 0, "gap": 0, "openskip": 0, "nodata": 0, "other": 0}
    second_entry = []      # 第二進場影子：被開盤濾網/跳空擋掉者若照做的 whatIf 結算
    idx_changes = taiex_changes(taiex_path)
    # 盤中訊號（大單打入/盤中選股/大單連買連賣）：名目見 _ev_notional，ret 已扣 0.35% 成本、再扣滑價
    flow_by_date = {}
    for f in sorted(glob.glob(os.path.join(flow_dir, "*.json"))):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        date = os.path.basename(f)[:-5]
        for e in d.get("events") or []:
            if e.get("ret") is not None and e.get("type") in FLOW_LABEL:
                e = dict(e)
                e["_ret"] = round(e["ret"] - SLIP_PCT, 2)
                e["_whyIn"] = (e.get("t", "")[:5] + " 觸發" + (("・量比 " + str(e["ratio"])) if e.get("ratio") else "")).strip("・ ")
                flow_by_date.setdefault(date, []).append(e)
    # 隔日沖：依建議出場報酬結算（強勢漲停/急跌翻紅/跌停放空/弱勢放空），做空減半；依成交值排序供曝險截斷
    on_blocked = []   # 收在漲跌停、沒有買得到紀錄的隔日沖：不進帳，只列對照（2026-12-25）
    on_rows = []   # 封板品質影子：隔日沖逐筆（sealQ/成交值/結算%）
    on_label = {"lu": "隔日沖・強勢漲停", "rev": "隔日沖・急跌翻紅", "ld": "隔日沖・跌停放空", "weak": "隔日沖・弱勢放空"}
    on_exit = {"lu": "ro", "rev": "rc", "ld": "ro", "weak": "ro"}
    for f in sorted(glob.glob(os.path.join(overnight_dir, "*.json"))):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        date = os.path.basename(f)[:-5]
        extra = round(ON_COST_PCT - (d.get("costPct") or 0.4), 3)   # 歷史列只扣 0.4%，補扣到新口徑
        entries = overnight.load_entries(date, flow_dir)
        for x in d.get("rows") or []:
            ret = x.get(on_exit.get(x.get("k"), "ro"))
            if ret is None:
                continue
            on_rows.append({"date": date, "code": x.get("c"), "k": x.get("k"),
                            "sealQ": x.get("sealQ"), "sealTier": x.get("sealTier"),
                            "val": x.get("val") or 0,
                            "net": round(ret - extra - ((0.08 - (d.get("borrowPct") or 0)) if x.get("side") == "short" else 0), 2)})
            ok = overnight.buyable(x, entries)
            if not ok:
                on_blocked.append({"net": on_rows[-1]["net"], "locked": ok is False})
                continue
            flow_by_date.setdefault(date, []).append(
                {"type": "on", "side": x.get("side"), "ret": ret, "_ret": round(ret - extra - ((0.08 - (d.get("borrowPct") or 0)) if x.get("side") == "short" else 0), 2),
                 "code": x.get("c"), "name": x.get("n"), "z": x.get("close"), "_val": x.get("val") or 0,
                 "_label": on_label.get(x.get("k"), "隔日沖"),
                 "_fill": LIMIT_FILL if x.get("k") in ("lu", "ld") else 1.0,
                 # 出場價顯示實際隔日開/收盤價：ret 已扣成本，反推時先加回 costPct（2026-12-23）
                 "close": round(x["close"] * (1 + ((ret + (d.get("costPct") or 0.4)) / 100 if x.get("side") != "short" else -(ret + (d.get("costPct") or 0.4)) / 100)), 2) if x.get("close") else None,
                 "_whyIn": "收盤進場（" + on_label.get(x.get("k"), "隔日沖") + "）",
                 "_whyOut": "隔日收盤出" if on_exit.get(x.get("k")) == "rc" else "隔日開盤出"})
    reviews = {}
    for f in sorted(glob.glob(os.path.join(reviews_dir, "*.json"))):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        if d.get("date"):
            reviews[d["date"]] = d
    for _d, _r in reviews.items():
        for t in _r.get("longs") or []:
            funnel["total"] += 1
            res = t.get("result")
            if res in ("target", "stop", "both", "close", "breakeven", "trail"):
                funnel["triggered"] += 1
            elif res in funnel:
                funnel[res] += 1
            else:
                funnel["other"] += 1
            wi = t.get("whatIf") or {}
            if res in ("gap", "openskip") and wi.get("netPct") is not None:
                second_entry.append({"date": _d, "code": t.get("symbol"), "reason": res,
                                     "pct": wi["netPct"], "net": round(100000 * wi["netPct"] / 100)})
    sim = _simulate(reviews, flow_by_date, picks_by_date, idx_changes)
    equity, curve, trades, ledger, shadow, late_flow = (sim[k] for k in ("equity", "curve", "trades", "ledger", "shadow", "late_flow"))
    wins = sum(1 for t in trades if t["net"] > 0)
    # 各策略一表（自動交易門檻：n>=20 且 PF>1.5）
    by_kind = {}
    for t in trades:
        by_kind.setdefault(t["kind"], []).append(t)
    kind_rows = []
    for kind, ts in by_kind.items():
        a = _agg(ts)
        pk, dd, cum = 0, 0, 0
        for t in ts:
            cum += t["net"]; pk = max(pk, cum); dd = min(dd, cum - pk)
        kind_rows.append({"kind": kind, **a,
                          "avgPct": round(sum(t["pct"] for t in ts if t.get("pct") is not None) /
                                          max(1, sum(1 for t in ts if t.get("pct") is not None)), 2),
                          "maxDD": round(dd / CAPITAL * 100, 2),
                          "autoReady": bool(a["n"] >= 20 and (a["pf"] or 0) > 1.5)})
    kind_rows.sort(key=lambda r: -r["net"])
    by_day = {}
    for t in trades:
        dd = by_day.setdefault(t["date"], {})
        k = dd.setdefault(t["kind"], {"n": 0, "net": 0, "win": 0})
        k["n"] += 1; k["net"] += t["net"]; k["win"] += 1 if t["net"] > 0 else 0
    trades_by_day = {}
    for t in trades:
        trades_by_day.setdefault(t["date"], []).append(
            {"code": t["code"], "name": t["name"], "kind": t["kind"], "net": t["net"], "pct": t["pct"],
             "entry": t.get("entry"), "exit": t.get("exit"), "result": t.get("result"),
             "whyIn": t.get("whyIn", ""), "whyOut": t.get("whyOut", "")})
    def _shadow_agg(rows):
        return {"n": len(rows), "avgPct": round(sum(r["net"] for r in rows) / len(rows), 2) if rows else None,
                "winRate": round(sum(1 for r in rows if r["net"] > 0) / len(rows) * 100) if rows else None}
    shadow_out = {
        "shortHeadwind": _shadow_agg([r for r in shadow if r["kind"] == "shorts"
                                      and (r["idxChg"] or -99) >= SHORT_HEADWIND_PCT]),
        "shortNormal": _shadow_agg([r for r in shadow if r["kind"] == "shorts"
                                    and (r["idxChg"] or -99) < SHORT_HEADWIND_PCT]),
        "longLowRr": _shadow_agg([r for r in shadow if r["kind"] == "longs"
                                  and r["rr"] is not None and r["rr"] < RR_SHADOW]),
        "longHighRr": _shadow_agg([r for r in shadow if r["kind"] == "longs"
                                   and r["rr"] is not None and r["rr"] >= RR_SHADOW]),
        "qualityHigh": _shadow_agg([r for r in shadow if r.get("qualityTier") == "高"]),
        "qualityMid": _shadow_agg([r for r in shadow if r.get("qualityTier") == "中"]),
        "qualityLow": _shadow_agg([r for r in shadow if r.get("qualityTier") == "低"]),
        "trustBuy": _shadow_agg([r for r in shadow if "投信買超" in (r.get("tags") or [])]),
        "trustNone": _shadow_agg([r for r in shadow if r["kind"] == "longs" and "投信買超" not in (r.get("tags") or [])]),
        "prevLu": _shadow_agg([r for r in shadow if "昨日漲停" in (r.get("tags") or [])]),
        "lateFlow": _shadow_agg(late_flow),
        "onLocked": _shadow_agg([r for r in on_blocked if r["locked"]]),
        "onUnknown": _shadow_agg([r for r in on_blocked if not r["locked"]])}
    # 封板品質影子對照（2026-12-24）：高/低品質組＋每日依品質分取前5 vs 依成交值取前5（假設績效，不改進場）
    def _top5(key):
        by = {}
        for r in on_rows:
            if r.get(key) is not None:
                by.setdefault(r["date"], []).append(r)
        picked = [r for rows in by.values() for r in sorted(rows, key=lambda x: -x[key])[:5]]
        return _shadow_agg(picked)
    shadow_out.update({
        "sealHigh": _shadow_agg([r for r in on_rows if r.get("sealTier") == "高"]),
        "sealMid": _shadow_agg([r for r in on_rows if r.get("sealTier") == "中"]),
        "sealLow": _shadow_agg([r for r in on_rows if r.get("sealTier") == "低"]),
        "sealTop5": _top5("sealQ"), "valTop5": _top5("val")})
    try:   # 影子研究前4項（Day-type/ORB/VWAP回踩/盤中RS）：只統計不改選股推播
        from . import research as _research, store as _store
        shadow_out["research"] = _research.build(snaps=_store.load_last(30), idx_changes=idx_changes)
    except Exception:  # noqa: BLE001
        shadow_out["research"] = None
    bucket_rows = []
    for key, (label, pct) in BUCKETS.items():
        ts = [t for t in trades if bucket_of(t["kind"]) == key]
        bucket_rows.append({"key": key, "label": label, "capPct": pct, **_agg(ts)})
    def _led(rows):
        a = _agg(rows)
        a["avgPct"] = round(sum(r["pct"] for r in rows) / len(rows), 2) if rows else None
        return a
    return {"ledger": {k: _led(v) for k, v in ledger.items()},
            "funnel": {**funnel, "triggerRate": round(funnel["triggered"] / funnel["total"] * 100) if funnel["total"] else None},
            "secondEntry": _led(second_entry),
            "buckets": bucket_rows, "shadow": shadow_out, "gatedSkipped": sim["gated"], "timeGated": sim["time_gated"],
            "accounts": solo_accounts(reviews, flow_by_date, picks_by_date, idx_changes, trades), "minTrades": MIN_TRADES,
            "tradesByDay": trades_by_day, "byDay": by_day,
            "byRegime": by_regime(trades, taiex_changes(taiex_path)),
            "notes": NOTES, "capital": CAPITAL, "equity": equity, "pnl": equity - CAPITAL,
            "retPct": round((equity - CAPITAL) / CAPITAL * 100, 2),
            "trades": len(trades), "winRate": round(wins / len(trades) * 100) if trades else None,
            "maxDD": sim["max_dd"], "curve": curve, "recent": trades[-10:][::-1],
            "exposureCapPct": EXPOSURE_CAP_PCT, "skippedTrades": sim["skipped"], "floorSaved": sim["floor_saved"],
            "byKind": kind_rows, "oldEquity": CAPITAL + sim["old_net"],
            "oldRetPct": round(sim["old_net"] / CAPITAL * 100, 2)}
