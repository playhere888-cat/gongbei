"""分行情檢討（2026-12-20）：行情定義門檻、逐筆拆分、PF 與缺指數資料處理。"""
import json

from dt import paper


def test_regime_thresholds():
    assert paper.regime_of(0.5) == "上漲"
    assert paper.regime_of(3.8) == "上漲"
    assert paper.regime_of(-0.5) == "下跌"
    assert paper.regime_of(-2.5) == "下跌"
    assert paper.regime_of(0.44) == "震盪"
    assert paper.regime_of(0.0) == "震盪"
    assert paper.regime_of(None) is None


def test_taiex_changes(tmp_path):
    f = tmp_path / "taiex.json"
    f.write_text(json.dumps([["2026-12-16", 100.0], ["2026-12-17", 103.8],
                             ["2026-12-18", 104.26]]))
    ch = paper.taiex_changes(str(f))
    assert ch == {"2026-12-17": 3.8, "2026-12-18": 0.44}
    assert paper.taiex_changes(str(tmp_path / "missing.json")) == {}


def test_by_regime_aggregation():
    trades = [
        {"date": "2026-12-17", "kind": "做多候選", "net": 1000},
        {"date": "2026-12-17", "kind": "做多候選", "net": -500},
        {"date": "2026-12-18", "kind": "竭盡缺口做空", "net": 300},
        {"date": "2026-12-15", "kind": "做多候選", "net": -200},
        {"date": "2026-12-21", "kind": "做多候選", "net": 100},  # 無指數資料
    ]
    changes = {"2026-12-17": 3.8, "2026-12-18": 0.44, "2026-12-15": -2.5}
    out = {g["label"]: g for g in paper.by_regime(trades, changes)}
    assert out["上漲"]["n"] == 2 and out["上漲"]["winRate"] == 50
    assert out["上漲"]["net"] == 500 and out["上漲"]["pf"] == 2.0
    assert out["上漲"]["days"] == [{"date": "2026-12-17", "chg": 3.8}]
    assert out["震盪"]["net"] == 300 and out["震盪"]["pf"] is None  # 無虧損 PF 不硬算
    assert out["下跌"]["net"] == -200 and out["下跌"]["pf"] == 0.0
    assert out["無指數資料"]["n"] == 1
    assert sum(g["n"] for g in out.values()) == len(trades)
    assert sum(g["net"] for g in out.values()) == sum(t["net"] for t in trades)
