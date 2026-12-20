from datetime import datetime
from types import SimpleNamespace

import run as R
from dt.debug import TZ


def test_next_trading_day():
    cfg = {"skip_dates": ["2026-12-14"]}
    assert R.next_trading_day("2026-12-10", cfg) == "2026-12-11"
    assert R.next_trading_day("2026-12-11", cfg) == "2026-12-15"   # 跳過週末與休市


def test_notified_marker(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert R.notified_date() is None
    R.mark_notified("2026-12-11")
    assert R.notified_date() == "2026-12-11"


def test_screen_next_skips_when_snapshot_stale(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from datetime import datetime

    from dt.debug import TZ
    monkeypatch.setattr(R.store, "dates", lambda: ["2026-12-09"])
    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 10, 21, 40, tzinfo=TZ)
    monkeypatch.setattr(R, "datetime", FakeDT)
    called = []
    monkeypatch.setattr(R.screen, "run_screen", lambda *a, **k: called.append(1))
    args = SimpleNamespace(date=None, next=True, no_notify=True, skip_if_done=False)
    assert R.cmd_screen({"skip_dates": []}, args) == 0
    assert not called                       # 12/10 收盤快照還沒存 → 不會拿 12/09 去選 12/10


def test_afternoon_uses_exchange_by_market_case(tmp_path, monkeypatch):
    """快照的 market 是大寫 TWSE/TPEX：上市要用 tse_ 查 MIS，存回去也要大寫。"""
    from dt import live, store
    monkeypatch.chdir(tmp_path)
    prev = {"date": "2026-12-10", "quotes": {"2330": {"market": "TWSE"}, "6488": {"market": "TPEX"}}}
    monkeypatch.setattr(R.S, "get_trading_date", lambda run, cfg: "2026-12-11")
    _fix_now(monkeypatch, datetime(2026, 12, 11, 15, 0, tzinfo=TZ))
    monkeypatch.setattr(store, "load", lambda d: None)
    monkeypatch.setattr(store, "latest_before", lambda d: prev)
    asked, saved = [], []

    class FakeMis:
        def fetch(self, ex):
            asked.extend(ex)
            return None, [{"c": "2330" if i == 0 else str(9000 + i), "n": "台積電", "ex": "tse", "z": "2010", "y": "2110",
                           "o": "2050", "h": "2060", "l": "2000", "v": "50000"} for i in range(900)]
    monkeypatch.setattr(live, "Mis", FakeMis)
    monkeypatch.setattr(store, "save", lambda snap, keep: saved.append(snap))
    monkeypatch.setattr(R, "cmd_screen", lambda cfg, args: 0)
    R.cmd_afternoon({}, None)
    assert "tse_2330.tw" in asked and "otc_6488.tw" in asked
    assert saved and saved[0]["quotes"]["2330"]["market"] == "TWSE"


def _fix_now(monkeypatch, t):
    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return t
    monkeypatch.setattr(R, "datetime", FakeDT)


def _afternoon(monkeypatch, now, msg_d):
    from dt import live, store
    monkeypatch.setattr(R.S, "get_trading_date", lambda run, cfg: "2026-12-14")
    _fix_now(monkeypatch, now)
    monkeypatch.setattr(store, "load", lambda d: None)
    monkeypatch.setattr(store, "latest_before", lambda d: {"date": "2026-12-14", "quotes": {"2330": {"market": "TWSE"}}})

    class FakeMis:
        def fetch(self, ex):
            return None, [{"c": str(1000 + i), "d": msg_d, "z": "10", "y": "10", "o": "10", "h": "10", "l": "10", "v": "5"}
                          for i in range(900)]
    monkeypatch.setattr(live, "Mis", FakeMis)
    saved = []
    monkeypatch.setattr(store, "save", lambda snap, keep: saved.append(snap))
    monkeypatch.setattr(R, "cmd_screen", lambda cfg, args: 0)
    monkeypatch.setattr(R.time if hasattr(R, "time") else __import__("time"), "sleep", lambda s: None)
    R.cmd_afternoon({"skip_dates": []}, None)
    return saved


def test_afternoon_right_after_close_uses_today(tmp_path, monkeypatch):
    """盤中監控 13:3x 觸發時月統計還停在昨天：改用今天，只收今天日期的 MIS 報價。"""
    monkeypatch.chdir(tmp_path)
    saved = _afternoon(monkeypatch, datetime(2026, 12, 15, 13, 36, tzinfo=TZ), "20261215")
    assert saved and saved[0]["date"] == "2026-12-15"


def test_afternoon_holiday_mis_still_old_skips(tmp_path, monkeypatch):
    """休市日（颱風假）MIS 還是前一天的資料 → 不存今天的暫定快照。"""
    monkeypatch.chdir(tmp_path)
    assert not _afternoon(monkeypatch, datetime(2026, 12, 15, 13, 36, tzinfo=TZ), "20261214")


def test_config_skips_known_holidays():
    """2026-12-20：12/25 行憲紀念日、1/1 元旦休市；沒列會在休市日早上推播候選、隔週一 06:05 選錯日期。"""
    cfg = R.load_cfg()
    assert R.next_trading_day("2026-12-24", cfg) == "2026-12-28"
    assert R.next_trading_day("2026-12-31", cfg) == "2027-01-04"
    assert R.next_trading_day("2026-12-18", cfg) == "2026-12-21"   # 週一首日不受影響
