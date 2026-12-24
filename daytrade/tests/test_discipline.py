"""紀律下單：不對不進、該停要停（含保本）、到目標出一半＋移動停利。"""
from dt import live

LC = live.live_cfg({})


def q(z, v, o=100.0, y=100.0):
    return {"code": "AAA", "name": "A", "z": z, "y": y, "o": o, "h": max(z, o), "l": min(z, o), "v": v, "est": False}


def mon(side="long"):
    T = {"AAA": ({"name": "A", "side": "long", "entry": 102.0, "stop": 100.0, "target": 106.0, "ex": "tse"} if side == "long" else
                 {"name": "A", "side": "short", "entry": 98.0, "stop": 100.0, "target": 94.0, "ex": "tse"})}
    return live.Monitor(T, LC)


def test_no_entry_below_vwap_then_confirm():
    m = mon()
    m.feed(q(101, 10), 0)
    m.state["AAA"]["pv"], m.state["AAA"]["vv"] = 104 * 1000, 1000   # 早盤大量在 104 成交 → 均價線約 104
    out = m.feed(q(102.2, 1001), 20)       # 回到進場價上方但在均價線下：不進
    assert any("⏸️" in x and "均價線" in x and "不進" in x for x in out), out
    assert ("entry", "AAA") not in m.sent
    assert m.feed(q(102.3, 1002), 30) == []          # 「不進」只通知一次
    m.feed(q(103.9, 3000), 40)                       # 仍離進場價 >1%：不追
    assert ("entry", "AAA") not in m.sent
    m.state["AAA"]["pv"], m.state["AAA"]["vv"] = 101.5 * 3000, 3000   # 均價線降到 101.5
    out = m.feed(q(102.5, 3010), 50)
    assert any("進場確認" in x for x in out), out


def test_no_entry_on_black_candle():
    m = mon()
    out = m.feed(q(102.1, 10, o=103.0, y=101.0), 0)  # 開 103 > 進場價 → 跳空不追
    assert any("依規則不追" in x for x in out)
    m2 = mon()
    m2.feed(q(101, 10, o=101.0), 0)
    m2.state["AAA"]["pv"], m2.state["AAA"]["vv"] = 100 * 10, 10
    m2.feed(q(102.4, 20, o=101.0), 10)
    assert ("entry", "AAA") in m2.sent


def entered():
    m = mon()
    m.feed(q(101, 10), 0)
    out = m.feed(q(102, 20), 10)
    assert any("進場確認" in x for x in out), out
    return m


def test_stop_loss():
    m = entered()
    out = m.feed(q(100, 30), 20)
    assert any("🛑" in x and "立即出場" in x for x in out)
    assert m.feed(q(99, 40), 30) == [] or not any("🛑" in x for x in m.feed(q(99, 50), 40))


def test_breakeven_exit():
    m = entered()
    out = m.feed(q(104, 30), 20)           # 目標一半（104）未達保本 70%（104.8）：不保本（2026-12-24 對齊結算）
    assert not any("保本" in x for x in out), out
    out = m.feed(q(104.9, 35), 25)
    assert any("保本" in x and "70%" in x for x in out), out
    out = m.feed(q(102, 40), 30)
    assert any("🔒" in x and "保本出場" in x for x in out), out


def test_target_half_then_trailing_stop_rises():
    m = entered()
    out = m.feed(q(106, 30), 20)
    assert any("先出一半" in x and "104" in x for x in out), out     # 停利線 106 − 0.5×4 = 104
    assert not any("🏁" in x for x in m.feed(q(108, 40), 30))       # 新高 108 → 停利線升到 106
    assert m.state["AAA"]["trail"] == 106
    assert not any("🏁" in x for x in m.feed(q(107, 50), 40))       # 回落不下修
    out = m.feed(q(105.9, 60), 50)
    assert any("🏁" in x and "+3.82%" in x for x in out), out
    assert ("trailx", "AAA") in m.sent
    assert live.daytrade_exit_text(m) is None


def test_short_trailing():
    m = mon("short")
    m.feed(q(99, 10, o=99.0), 0)
    out = m.feed(q(98, 20, o=99.0), 10)
    assert any("做空進場確認" in x for x in out), out
    assert any("先出一半" in x for x in m.feed(q(94, 30, o=99.0), 20))
    m.feed(q(92, 40, o=99.0), 30)                                    # 新低 92 → 停利線 94
    out = m.feed(q(94.1, 50, o=99.0), 40)
    assert any("🏁" in x and "回補" in x for x in out), out


def test_near_entry_alert_with_plan():
    m = mon()
    out = m.feed(q(101.7, 10), 0)          # 距進場 102 約 0.29% ≤0.5% 預警
    assert any("👀" in x and "接近做多進場價" in x and "停損 100" in x and "目標 106" in x and "rr 2.00" in x for x in out), out
