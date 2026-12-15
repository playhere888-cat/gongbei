from dt import chips


def _snap(d, quotes, inst):
    return {"date": d, "quotes": {c: {"name": c, "close": cl, "prev_close": pc, "volume": v * 1000, "value": 2e8, "low": cl * 0.98,
                                      "high": cl * 1.02} for c, (cl, pc, v) in quotes.items()},
            "inst": {c: {"foreign": f * 1000, "trust": t * 1000} for c, (f, t) in inst.items()}}


def _hist(n, f_hist, t_hist, f, t, chg=1.0):
    snaps = [_snap(f"2026-12-{i + 1:02d}", {"1111": (100.0, 100.0, 10000)}, {"1111": (f_hist, t_hist)}) for i in range(n)]
    snaps.append(_snap("2026-12-20", {"1111": (100.0 + chg, 100.0, 10000)}, {"1111": (f, t)}))
    return snaps


def test_kinds():
    k = lambda s: [r["kind"] for r in chips.classify(s, len(s) - 1)]
    assert k(_hist(6, 0, 0, 500, 400)) == ["both"]                 # 外資 5%＋投信 4%
    assert k(_hist(6, 100, 0, 100, 400)) == ["trust_turn"]          # 投信前 5 日沒買、今買 4%
    assert k(_hist(6, -10, 50, -10, 300)) == ["trust_run"]          # 投信連買
    assert k(_hist(6, -200, 0, 900, 0)) == ["foreign_turn"]
    assert k(_hist(6, 0, 0, 1100, 0, chg=-2)) == ["div"]
    assert k(_hist(6, 0, 0, -500, -400)) == ["both_sell"]
    assert k(_hist(6, 0, 50, 0, -300)) == ["trust_out"]
    assert k(_hist(6, 0, 0, 10, 10)) == []                          # 量太小
    r = chips.classify(_hist(6, -10, 50, -10, 300), 6)[0]
    assert r["tDays"] == 7 and r["fDays"] == -7 and r["amt"] > 0


def test_build_prev_and_stats():
    snaps = _hist(6, 0, 0, 500, 400) + [_snap("2026-12-21", {"1111": (103.0, 101.0, 10000)}, {"1111": (100, 100)})]
    snaps[6]["quotes"]["1111"]["prev_close"] = 100.0
    b = chips.build(snaps)
    assert b["date"] == "2026-12-21"
    assert b["prev"]["rows"][0]["kind"] == "both" and b["prev"]["rows"][0]["cont"] and b["prev"]["hit"] == 100
    assert b["stats"]["both"]["n"] == 1 and b["stats"]["both"]["d1"] == 1.98
    assert "base" in b["stats"]
    assert chips.advice({"kind": "both", "lo": 98.0, "hi": 102.0})
