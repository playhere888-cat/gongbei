"""上市櫃成交值門檻分開（2026-12-25）：上櫃＝上市一半，其餘條件不動。"""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dt import overnight, screen, swing
from dt.marks import mkt_min

CFG = json.load(open(os.path.join(os.path.dirname(__file__), "..", "config.json"), encoding="utf-8"))


def q(code, close, high, low, vol, val, prev, mk="TWSE"):
    return {"code": code, "name": code, "market": mk, "open": close, "high": high, "low": low,
            "close": close, "volume": vol, "value": val, "change": round(close - prev, 2), "prev_close": prev}


def test_helper():
    assert mkt_min(2e8, "TWSE") == 2e8
    assert mkt_min(2e8, "TPEX") == 1e8
    assert mkt_min(2e8, "TPEX", 5e7) == 5e7
    assert mkt_min(2e8, None) == 2e8          # 缺市場視同上市（嚴）


def test_long_short_tpex_half():
    hist = [q("1234", 100, 102, 98, 1_000_000, 1e8, 100) for _ in range(5)]
    # 做多：上市門檻 2 億、上櫃 1 億 → 成交 1.5 億上櫃過、上市不過
    y = q("1234", 105, 106, 101, 4_000_000, 1.5e8, 100, mk="TPEX")
    chk = {c["name"]: c for c in screen.evaluate(CFG, y, hist, [])["checks"]}
    assert chk["成交金額"]["ok"] and chk["成交金額"]["need"] == ">=100000000"
    y2 = q("1234", 105, 106, 101, 4_000_000, 1.5e8, 100, mk="TWSE")
    assert not {c["name"]: c for c in screen.evaluate(CFG, y2, hist, [])["checks"]}["成交金額"]["ok"]
    # 做空：上市 1 億、上櫃 0.5 億 → 成交 0.7 億上櫃過、上市不過
    s = q("1234", 95, 99, 94, 4_000_000, 0.7e8, 100, mk="TPEX")
    assert {c["name"]: c for c in screen.evaluate_short(CFG, s, hist, [])["checks"]}["成交金額"]["ok"]
    s2 = q("1234", 95, 99, 94, 4_000_000, 0.7e8, 100, mk="TWSE")
    assert not {c["name"]: c for c in screen.evaluate_short(CFG, s2, hist, [])["checks"]}["成交金額"]["ok"]


def test_swing_tpex_half():
    def snaps(mk, value):
        return [{"date": f"2026-12-{10 + i:02d}",
                 "quotes": {"1234": {"name": "測試", "market": mk, "close": c, "value": value}}}
                for i, c in enumerate((100, 120, 80))]
    ext = {"1234": {"eps": 6.0, "pe": 10.0, "revYoY": 30.0, "revCumYoY": 30.0}}
    assert swing.build(snaps("TPEX", 0.6e8), ext, {})["n"] == 1   # 上櫃門檻 0.5 億
    assert swing.build(snaps("TWSE", 0.6e8), ext, {})["n"] == 0   # 上市門檻 1 億
    assert swing.build(snaps("TPEX", 0.4e8), ext, {})["n"] == 0


def test_overnight_and_gap_tpex_half():
    # 隔日沖強勢漲停：成交 0.7 億上櫃過（門檻 0.5 億）、上市不過（1 億）
    def snaps(mk):
        out = []
        for i in range(25):
            last = i == 24
            out.append({"date": f"2026-11-{i + 1:02d}", "quotes": {"1234": {
                "name": "測試", "market": mk, "open": 104 if last else 100, "high": 110 if last else 101,
                "low": 100 if last else 99, "close": 110 if last else 100, "volume": 1_000_000,
                "value": 0.7e8 if last else 1e8, "prev_close": 100}}})
        return out
    assert [r["c"] for r in overnight.scan(snaps("TPEX"), 24)["rows"]] == ["1234"]
    assert overnight.scan(snaps("TWSE"), 24)["rows"] == []
    # 缺口空候選池：20 日均成交 1.5 億上櫃過（門檻 1 億）、上市不過（2 億）；昨收漲停
    def gsnaps(mk):
        out = []
        for i in range(21):
            last = i == 20
            out.append({"date": f"2026-11-{i + 1:02d}", "quotes": {"1234": q(
                "1234", 110 if last else 100, 110 if last else 101, 100 if last else 99,
                1_000_000, 1.5e8, 100, mk=mk)}})
        return out
    assert [u["symbol"] for u in screen.gap_universe(CFG, gsnaps("TPEX"))["universe"]] == ["1234"]
    assert screen.gap_universe(CFG, gsnaps("TWSE"))["universe"] == []
