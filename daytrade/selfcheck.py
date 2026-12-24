"""排程自檢（2026-12-21）：取代 Claude 的「當沖系統排程健康檢查」，由 GitHub Actions 自己跑。

平日 08:47／13:47／19:47（台北）各檢查一次；正常不推播，有問題才推 Discord 📋盤前盤後（DISCORD_WEBHOOK_REPORT，沒設備援 DISCORD_WEBHOOK_URL=⚡當沖，名稱「系統自檢」）。
休市日（週末、config.json 的 skip_dates）直接跳過。只用標準函式庫，不必安裝套件。

早上：今天候選（picks.json tradeDate）、今天是否已推播（notified.json）、盤中監控（live.yml）是否啟動；
      08:50 後候選仍不是今天、且沒有選股在排隊，自動補跑 screen；盤中監控沒啟動自動補跑 live。
下午：盤中監控是否跑完成功、debug-live 是否今天且沒有 ❌、即時檔（live_events）是否今天且有報價、
      指數是否到收盤、13:40 暫定快照、大單打入收盤結算（data/flow/今天.json）。
晚上：16:40／17:10 盤後更新是否成功、快照是否今天且為正式版、是否已選好下一交易日候選、夜盤監控是否啟動、
      日盤資料是否還在（live_events quotes 不為空）。
每次：上一個檢查時段以來 dt／live／night 失敗的 run（cancelled 是 concurrency 取代，不報）。
"""
import argparse
import gzip
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(HERE, "docs")
DATA = os.path.join(HERE, "data")
WORKFLOWS = {"dt.yml": "盤前／盤後更新", "live.yml": "盤中監控", "night.yml": "夜盤監控"}
SCHEDULE_SLOT = {"47 0 * * 1-5": "morning", "47 5 * * 1-5": "afternoon", "47 11 * * 1-5": "evening"}
SLOT_NAME = {"morning": "早上", "afternoon": "下午", "evening": "晚上"}
OK_RUNNING = ("queued", "in_progress", "waiting", "requested", "pending")


# ---------- 讀檔 ----------
def load_json(path):
    try:
        if path.endswith(".gz"):
            with gzip.open(path, "rt", encoding="utf-8") as f:
                return json.load(f)
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def load_snapshot(d):
    return load_json(os.path.join(DATA, "snapshots", f"{d}.json.gz")) or load_json(os.path.join(DATA, "snapshots", f"{d}.json"))


def read_state(today):
    """把要檢查的檔案讀成一個 dict（測試可直接餵假資料）。"""
    return {
        "picks": load_json(os.path.join(DOCS, "picks.json")),
        "notified": load_json(os.path.join(DATA, "notified.json")),
        "debug_live": load_json(os.path.join(DOCS, "debug-live.json")),
        "events": load_json(os.path.join(DOCS, "data", "live_events.json")),
        "snapshot": load_snapshot(today),
        "flow": os.path.exists(os.path.join(DATA, "flow", f"{today}.json")),
    }


# ---------- 日期 ----------
def is_trading_day(d, cfg):
    x = datetime.strptime(d, "%Y-%m-%d").date()
    return x.weekday() < 5 and d not in cfg.get("skip_dates", [])


def next_trading_day(d, cfg):
    x = datetime.strptime(d, "%Y-%m-%d").date()
    while True:
        x += timedelta(days=1)
        if x.weekday() < 5 and x.isoformat() not in cfg.get("skip_dates", []):
            return x.isoformat()


def prev_trading_day(d, cfg):
    x = datetime.strptime(d, "%Y-%m-%d").date()
    while True:
        x -= timedelta(days=1)
        if x.weekday() < 5 and x.isoformat() not in cfg.get("skip_dates", []):
            return x.isoformat()


def at(d, hm):
    """台北時間 d（YYYY-MM-DD）的 hm（"HH:MM"）。"""
    return datetime.strptime(f"{d} {hm}", "%Y-%m-%d %H:%M").replace(tzinfo=TZ)


def slot_for(now, schedule=""):
    if schedule in SCHEDULE_SLOT:
        return SCHEDULE_SLOT[schedule]
    h = now.hour
    return "morning" if h < 12 else ("afternoon" if h < 17 else "evening")


def window_start(slot, today, cfg):
    """失敗 run 要列的起點：上一個檢查時段（避免同一個失敗每次都重報）。"""
    if slot == "morning":
        return at(prev_trading_day(today, cfg), "19:30")
    return at(today, "08:30" if slot == "afternoon" else "13:30")


# ---------- GitHub run ----------
def parse_ts(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(TZ) if s else None


def fetch_runs(repo, token, since):
    """各 workflow 自 since 起的 run（新到舊）。"""
    out = {}
    q = urllib.parse.quote(f">={since.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}")
    for wf in WORKFLOWS:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/actions/workflows/{wf}/runs?per_page=100&created={q}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                     "User-Agent": "daytrade-selfcheck"})
        with urllib.request.urlopen(req, timeout=30) as r:
            runs = json.load(r).get("workflow_runs", [])
        out[wf] = [{"id": x["id"], "event": x.get("event"), "status": x.get("status"),
                    "conclusion": x.get("conclusion"), "created": parse_ts(x.get("created_at")),
                    "url": x.get("html_url", "")} for x in runs]
    return out


def dispatch(repo, token, wf, inputs=None):
    body = json.dumps({"ref": "main", **({"inputs": inputs} if inputs else {})}).encode()
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/actions/workflows/{wf}/dispatches", data=body,
                                 method="POST", headers={"Authorization": f"Bearer {token}",
                                                         "Accept": "application/vnd.github+json",
                                                         "User-Agent": "daytrade-selfcheck"})
    urllib.request.urlopen(req, timeout=30)


def _since(runs, t):
    return [r for r in runs if r["created"] and r["created"] >= t]


def _good(r):
    return r["status"] in OK_RUNNING or (r["status"] == "completed" and r["conclusion"] == "success")


def _hm(r):
    return r["created"].strftime("%m/%d %H:%M")


def _date_of(iso):
    return (iso or "")[:10]


def _summary_fails(dbg):
    """debug-*.json 的 summary「✅2 ⚠️1 ❌0」→ ❌ 數與失敗步驟名稱。"""
    s = (dbg or {}).get("summary") or ""
    n = 0
    if "❌" in s:
        try:
            n = int(s.split("❌", 1)[1].split()[0])
        except (ValueError, IndexError):
            n = 0
    names = [st.get("name") for st in (dbg or {}).get("steps", []) if st.get("status") in ("fail", "error", "❌")]
    return n, names


# ---------- 檢查 ----------
def evaluate(slot, now, cfg, state, runs):
    """回傳 (problems, actions)。problems：[(等級, 訊息)]，等級 ❌ 或 ⚠️；actions：要自動補跑的 [(workflow, inputs, 說明)]。"""
    today = now.strftime("%Y-%m-%d")
    P, A = [], []
    picks_d = (state.get("picks") or {}).get("tradeDate")
    dt_runs, live_runs, night_runs = runs.get("dt.yml", []), runs.get("live.yml", []), runs.get("night.yml", [])
    dt_busy = any(r["status"] in OK_RUNNING for r in dt_runs)

    if slot == "morning":
        live_today = [r for r in _since(live_runs, at(today, "00:00"))]
        if picks_d != today:
            P.append(("❌", f"今天候選還沒產生（picks.json tradeDate={picks_d}）"))
            if now >= at(today, "08:50") and not dt_busy:
                A.append(("dt.yml", {"command": "screen"}, "補跑選股 screen"))
            elif dt_busy:
                P.append(("⚠️", "選股還在排隊或執行中，先不補跑"))
        notified_d = (state.get("notified") or {}).get("date")
        if notified_d != today:
            P.append(("⚠️", f"今天候選還沒推播（notified.json date={notified_d}）"))
        if not _since(dt_runs, at(today, "05:30")):
            P.append(("❌", "06:05／07:35 盤前更新都沒有觸發"))
        if not any(_good(r) for r in live_today):
            P.append(("❌", "盤中監控（live）今天沒有啟動"))
            if now >= at(today, "08:50"):
                A.append(("live.yml", None, "補跑盤中監控 live"))

    elif slot == "afternoon":
        live_today = _since(live_runs, at(today, "00:00"))
        if not live_today:
            P.append(("❌", "盤中監控（live）今天沒有啟動"))
        elif not any(r["status"] == "completed" and r["conclusion"] == "success" for r in live_today):
            if any(r["status"] in OK_RUNNING for r in live_today):
                P.append(("⚠️", "盤中監控（live）收盤後還沒結束"))
            else:
                P.append(("❌", "盤中監控（live）今天沒有成功的 run"))
        dbg = state.get("debug_live") or {}
        if _date_of(dbg.get("started")) != today:
            P.append(("❌", f"盤中監控報告（debug-live）不是今天的（{_date_of(dbg.get('started')) or '沒有'}）"))
        else:
            n, names = _summary_fails(dbg)
            if n:
                P.append(("⚠️", f"盤中監控報告有 {n} 項失敗：{'、'.join(filter(None, names)) or dbg.get('summary')}"))
        ev = state.get("events") or {}
        if ev.get("date") != today or not ev.get("quotes"):
            P.append(("❌", f"即時檔（live_events）沒有今天的報價（date={ev.get('date')}，報價 {len(ev.get('quotes') or {})} 檔）"))
        else:
            t = ((ev.get("index") or {}).get("twse") or {}).get("t") or ""
            if t and t < "13:30":
                P.append(("⚠️", f"加權指數停在 {t}，沒到 13:30 收盤"))
        snap = state.get("snapshot")
        if not snap or snap.get("date") != today:
            if dt_busy:
                P.append(("⚠️", "13:40 暫定快照還在跑，晚上再確認"))
            else:
                P.append(("❌", "13:40 暫定快照沒有產生"))
        if not state.get("flow"):
            P.append(("⚠️", f"大單打入收盤結算沒有產生（data/flow/{today}.json）"))

    elif slot == "evening":
        ok_eve = [r for r in _since(dt_runs, at(today, "16:00")) if r["status"] == "completed" and r["conclusion"] == "success"]
        if not ok_eve:
            if any(r["status"] in OK_RUNNING for r in _since(dt_runs, at(today, "16:00"))):
                P.append(("⚠️", "16:40／17:10 盤後更新還在跑，還沒有完成的"))
            else:
                P.append(("❌", "16:40／17:10 盤後更新都沒有成功"))
        snap = state.get("snapshot")
        if not snap or snap.get("date") != today:
            P.append(("❌", "今天的收盤快照沒有產生"))
        elif (snap.get("meta") or {}).get("provisional"):
            P.append(("⚠️", "今天的快照還是 13:40 暫定版，正式版沒覆蓋（21:40 會再試）"))
        nxt = next_trading_day(today, cfg)
        if picks_d != nxt:
            P.append(("❌", f"還沒選好下一交易日（{nxt}）候選（picks.json tradeDate={picks_d}）"))
        if not any(_good(r) for r in _since(night_runs, at(today, "14:30"))):
            P.append(("❌", "夜盤監控（night）今天沒有啟動"))
        ev = state.get("events") or {}
        if not ev.get("quotes"):
            P.append(("⚠️", "即時檔的日盤報價是空的（夜盤可能把日盤資料蓋掉）"))

    start = window_start(slot, today, cfg)
    for wf, rs in runs.items():
        for r in _since(rs, start):
            # cancelled 多為 concurrency 被新 run 取代（live dt-live 正常輪替），不報；只報真失敗
            if r["status"] == "completed" and r["conclusion"] in ("failure", "timed_out", "startup_failure"):
                P.append(("❌", f"{WORKFLOWS.get(wf, wf)} {_hm(r)} 的 run 失敗：{r['url']}"))
    return P, A


def format_alert(slot, now, problems, actions_done):
    L = [f"🩺 系統自檢（{SLOT_NAME[slot]} {now.strftime('%m/%d %H:%M')}）發現 {len(problems)} 個問題"]
    L += [f"{lv} {msg}" for lv, msg in problems]
    if actions_done:
        L.append("已自動處理：" + "、".join(actions_done))
    return "\n".join(L)


def post_discord(text, url):
    for i in range(0, len(text), 1900):
        data = json.dumps({"content": text[i:i + 1900], "username": "📋盤前盤後"}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json",
                                                              "User-Agent": "daytrade-selfcheck"})
        urllib.request.urlopen(req, timeout=20)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--slot", default="auto", choices=["auto", "morning", "afternoon", "evening"])
    p.add_argument("--dry-run", action="store_true", help="只印結果，不推播、不補跑")
    p.add_argument("--now", help="測試用：台北時間 YYYY-MM-DDTHH:MM")
    a = p.parse_args(argv)
    now = datetime.strptime(a.now, "%Y-%m-%dT%H:%M").replace(tzinfo=TZ) if a.now else datetime.now(TZ)
    today = now.strftime("%Y-%m-%d")
    cfg = load_json(os.path.join(HERE, "config.json")) or {}
    if not is_trading_day(today, cfg):
        print(f"{today} 休市，不檢查")
        return 0
    slot = a.slot if a.slot != "auto" else slot_for(now, os.environ.get("SCHEDULE", ""))
    repo, token = os.environ.get("GITHUB_REPOSITORY", ""), os.environ.get("GH_TOKEN", "")
    runs = fetch_runs(repo, token, window_start(slot, today, cfg) - timedelta(hours=12))
    problems, actions = evaluate(slot, now, cfg, read_state(today), runs)
    done = []
    for wf, inputs, label in actions:
        if a.dry_run:
            done.append(f"（試跑，未執行）{label}")
            continue
        try:
            dispatch(repo, token, wf, inputs)
            done.append(label)
        except Exception as ex:  # noqa: BLE001
            problems.append(("❌", f"{label} 失敗：{str(ex)[:120]}"))
    text = format_alert(slot, now, problems, done) if problems else f"✅ 系統自檢（{SLOT_NAME[slot]}）全部正常"
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text.replace("\n", "  \n") + "\n")
    if not problems or a.dry_run:
        return 0
    url = os.environ.get("DISCORD_WEBHOOK_REPORT") or os.environ.get("DISCORD_WEBHOOK_URL", "")
    if not url:
        print("::error::沒有設定 DISCORD_WEBHOOK_REPORT / DISCORD_WEBHOOK_URL，告警推不出去")
        return 1
    try:
        prefix = "" if os.environ.get("DISCORD_WEBHOOK_REPORT") else "【📋盤前盤後】 "   # 專屬頻道不加標籤，備援⚡才加
        post_discord(prefix + text, url)
    except Exception as ex:  # noqa: BLE001
        print(f"::error::Discord 推播失敗：{type(ex).__name__}")   # 不印網址（webhook 網址就是密鑰）
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
