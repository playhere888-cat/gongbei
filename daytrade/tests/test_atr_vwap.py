"""VWAP 確認層＋ATR 建議停損/部位（2026-12-20，顯示觀察不計分）。"""
from dt import live, screen


def _bar(close, hi=None, lo=None):
    return {"close": close, "high": hi if hi is not None else close + 1,
            "low": lo if lo is not None else close - 1}


def test_atr14_needs_15_bars():
    assert screen.atr14([_bar(100)] * 14) is None
    # 每根 H-L=2、跳空 0 → TR 恆 2
    assert screen.atr14([_bar(100)] * 15) == 2.0


def test_atr14_counts_gaps():
    bars = [_bar(100)] * 14 + [_bar(110, hi=111, lo=109)]  # 跳空：TR=max(2,11,9)=11
    atr = screen.atr14(bars)
    assert abs(atr - (2 * 13 + 11) / 14) < 1e-9


def test_atr_plan_long_short():
    p = screen.atr_plan(100.0, 2.0, "long")
    assert p["atr14"] == 2.0 and p["atrStop"] == 98.0
    assert p["atrShares"] == 5000 and p["atrNotionalWan"] == 50.0  # 風險1萬÷2元
    s = screen.atr_plan(100.0, 2.0, "short")
    assert s["atrStop"] == 102.0 and s["atrShares"] == 5000
    assert screen.atr_plan(100.0, None) == {}


def test_vwap_written_to_quotes():
    lc = live.live_cfg({})
    mon = live.Monitor({"AAA": {"name": "A", "side": "long", "entry": 200.0, "stop": 190.0,
                                "target": 220.0, "ex": "tse", "avgVal": 2e8}}, lc)
    from datetime import datetime
    ts = datetime(2026, 12, 21, 9, 10, tzinfo=live.TZ).timestamp()
    q = live.parse_msg({"c": "AAA", "n": "A", "z": "102", "v": "1000", "y": "100",
                        "o": "101", "h": "102", "l": "100", "b": "", "g": "", "a": "", "f": ""})
    mon.feed(q, ts)
    assert mon.quotes["AAA"]["vwap"] == 101.0   # 首筆以開盤價估前面的量
    q2 = live.parse_msg({"c": "AAA", "n": "A", "z": "103", "v": "2000", "y": "100",
                         "o": "101", "h": "103", "l": "100", "b": "", "g": "", "a": "", "f": ""})
    mon.feed(q2, ts + 60)
    assert mon.quotes["AAA"]["vwap"] == 102.0   # (1000*101 + 1000*103)/2000
    mon.feed_quote(q2)                          # 只更新報價時不洗掉 vwap
    assert mon.quotes["AAA"]["vwap"] == 102.0
