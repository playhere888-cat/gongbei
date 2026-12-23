from datetime import datetime

import selfcheck as S

TZ = S.TZ
CFG = {"skip_dates": ["2026-12-25", "2027-01-01"]}


def t(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=TZ)


def run(created, status="completed", conclusion="success", rid=1):
    return {"id": rid, "event": "schedule", "status": status, "conclusion": conclusion,
            "created": t(created), "url": f"https://github.com/x/y/actions/runs/{rid}"}


def levels(P):
    return [lv for lv, _ in P]


def test_calendar():
    assert not S.is_trading_day("2026-12-25", CFG)
    assert not S.is_trading_day("2026-12-26", CFG)
    assert S.next_trading_day("2026-12-24", CFG) == "2026-12-28"
    assert S.next_trading_day("2026-12-31", CFG) == "2027-01-04"
    assert S.prev_trading_day("2026-12-21", CFG) == "2026-12-18"
    assert S.slot_for(t("2026-12-21 09:30"), "47 5 * * 1-5") == "afternoon"   # 依排程，不受延遲影響
    assert S.slot_for(t("2026-12-21 20:10")) == "evening"


def test_morning_ok():
    state = {"picks": {"tradeDate": "2026-12-21"}, "notified": {"date": "2026-12-21"}}
    runs = {"dt.yml": [run("2026-12-21 06:44"), run("2026-12-21 08:12")],
            "live.yml": [run("2026-12-21 08:30", status="in_progress", conclusion=None)], "night.yml": []}
    P, A = S.evaluate("morning", t("2026-12-21 08:55"), CFG, state, runs)
    assert P == [] and A == []


def test_morning_missing_dispatches_after_0850():
    state = {"picks": {"tradeDate": "2026-12-18"}, "notified": {"date": "2026-12-18"}}
    runs = {"dt.yml": [], "live.yml": [], "night.yml": []}
    P, A = S.evaluate("morning", t("2026-12-21 08:47"), CFG, state, runs)
    assert "❌" in levels(P) and A == []                       # 08:50 前只告警
    P, A = S.evaluate("morning", t("2026-12-21 09:05"), CFG, state, runs)
    assert [w for w, _, _ in A] == ["dt.yml", "live.yml"]
    assert any("沒有觸發" in m for _, m in P)


def test_morning_no_dispatch_while_screen_queued():
    state = {"picks": {"tradeDate": "2026-12-18"}, "notified": {"date": "2026-12-21"}}
    runs = {"dt.yml": [run("2026-12-21 08:20", status="queued", conclusion=None)],
            "live.yml": [run("2026-12-21 08:30", status="in_progress", conclusion=None)], "night.yml": []}
    P, A = S.evaluate("morning", t("2026-12-21 09:05"), CFG, state, runs)
    assert A == [] and any("排隊" in m for _, m in P)


def test_failures_listed_once_per_window():
    state = {"picks": {"tradeDate": "2026-12-21"}, "notified": {"date": "2026-12-21"}}
    runs = {"dt.yml": [run("2026-12-21 06:44", conclusion="failure", rid=7), run("2026-12-21 08:12")],
            "live.yml": [run("2026-12-21 08:30", status="in_progress", conclusion=None)],
            "night.yml": [run("2026-12-18 15:50", conclusion="cancelled", rid=9)]}   # 上週五下午，早上視窗之前
    P, _ = S.evaluate("morning", t("2026-12-21 08:55"), CFG, state, runs)
    assert len(P) == 1 and "runs/7" in P[0][1]
    P, _ = S.evaluate("afternoon", t("2026-12-21 13:50"), CFG, {}, runs)
    assert not any("runs/7" in m for _, m in P)               # 下午不重報早上的失敗


def _afternoon_state(**kw):
    s = {"debug_live": {"started": "2026-12-21T08:30:00+08:00", "summary": "✅5 ⚠️1 ❌0", "steps": []},
         "events": {"date": "2026-12-21", "quotes": {"2330": {}}, "index": {"twse": {"t": "13:33:00"}}},
         "snapshot": {"date": "2026-12-21", "meta": {"provisional": True}}, "flow": True}
    s.update(kw)
    return s


def test_afternoon_ok_and_problems():
    runs = {"dt.yml": [run("2026-12-21 13:36")], "live.yml": [run("2026-12-21 08:30")], "night.yml": []}
    P, _ = S.evaluate("afternoon", t("2026-12-21 13:50"), CFG, _afternoon_state(), runs)
    assert P == []
    bad = _afternoon_state(debug_live={"started": "2026-12-21T08:30:00+08:00", "summary": "✅4 ⚠️1 ❌1",
                                       "steps": [{"name": "mis_probe", "status": "error"}]},
                           events={"date": "2026-12-21", "quotes": {"1": {}}, "index": {"twse": {"t": "12:10:00"}}},
                           snapshot=None, flow=False)
    P, _ = S.evaluate("afternoon", t("2026-12-21 13:50"), CFG, bad, runs)
    msgs = " ".join(m for _, m in P)
    assert "mis_probe" in msgs and "12:10" in msgs and "暫定快照沒有產生" in msgs and "flow" in msgs


def test_evening():
    good = {"picks": {"tradeDate": "2026-12-22"}, "snapshot": {"date": "2026-12-21", "meta": {}},
            "events": {"quotes": {"2330": {}}}}
    runs = {"dt.yml": [run("2026-12-21 17:25")], "live.yml": [], "night.yml": [run("2026-12-21 15:50", "in_progress", None)]}
    P, _ = S.evaluate("evening", t("2026-12-21 19:50"), CFG, good, runs)
    assert P == []
    # 週四 12/24：隔天 12/25 休市，下一交易日是 12/28
    good["picks"]["tradeDate"] = "2026-12-25"
    good["snapshot"] = {"date": "2026-12-24", "meta": {"provisional": True}}
    runs = {"dt.yml": [], "live.yml": [], "night.yml": []}
    P, _ = S.evaluate("evening", t("2026-12-24 19:50"), CFG, good, runs)
    msgs = " ".join(m for _, m in P)
    assert "2026-12-28" in msgs and "暫定版" in msgs and "夜盤" in msgs and "盤後更新都沒有成功" in msgs


def test_holiday_skips(monkeypatch, capsys):
    monkeypatch.setattr(S, "fetch_runs", lambda *a: (_ for _ in ()).throw(AssertionError("不該查")))
    assert S.main(["--now", "2026-12-25T08:47"]) == 0
    assert "休市" in capsys.readouterr().out


def test_cancelled_runs_not_reported():
    # concurrency 被新 run 取代（live dt-live 輪替）是正常，不進自檢告警；真失敗仍報
    state = {"picks": {"tradeDate": "2026-12-21"}, "notified": {"date": "2026-12-21"}}
    runs = {"dt.yml": [run("2026-12-21 06:44")],
            "live.yml": [run("2026-12-21 08:30", status="in_progress", conclusion=None),
                         run("2026-12-21 08:59", conclusion="cancelled", rid=11),
                         run("2026-12-21 10:22", conclusion="cancelled", rid=12)],
            "night.yml": []}
    P, _ = S.evaluate("morning", t("2026-12-21 08:55"), CFG, state, runs)
    assert P == []
