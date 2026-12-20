import json

from dt import live, overnight


def _doc():
    return {"date": "2026-12-18", "rows": [
        {"c": "2464", "n": "盟立", "k": "lu", "side": "long", "exit": "ro", "close": 198.5},
        {"c": "1111", "n": "測空", "k": "weak", "side": "short", "exit": "ro", "close": 50.0},
        {"c": "2222", "n": "翻紅", "k": "rev", "side": "long", "exit": "rc", "close": 30.0}]}


def test_overnight_exit_open_and_close():
    q = {"2464": {"o": 203.0, "p": 205.0}, "2222": {"o": 29.0, "p": 31.5}}
    t = overnight_exit = live.overnight_exit_text(_doc(), q, "ro")
    assert "開盤出場" in t and "賣出 2464 盟立 昨收 198.5 → 開 203（+2.27%）" in t
    assert "回補 1111 測空 昨收 50（沒抓到報價" in t and "2222" not in overnight_exit
    c = live.overnight_exit_text(_doc(), q, "rc")
    assert "收盤出場" in c and "賣出 2222 翻紅 昨收 30 → 現 31.5（+5.00%）" in c
    assert live.overnight_exit_text({"date": "2026-12-18", "rows": []}, q) is None


def test_prev_overnight(tmp_path, monkeypatch):
    monkeypatch.setattr(overnight, "DIR", str(tmp_path))
    for d in ("2026-12-17", "2026-12-18", "2026-12-21"):
        (tmp_path / f"{d}.json").write_text(json.dumps({**_doc(), "date": d}), encoding="utf-8")
    assert live.prev_overnight("2026-12-21")["date"] == "2026-12-18"
    assert live.prev_overnight("2026-12-01") is None


def test_daytrade_exit():
    T = {"3260": {"name": "威剛", "side": "long", "entry": 291.0, "stop": 280.0, "target": 301.5},
         "3131": {"name": "弘塑", "side": "long", "entry": 1215.0, "stop": 1170.0, "target": 1260.0},
         "6285": {"name": "啟碁", "side": "short", "entry": 205.0, "stop": 211.0, "target": 199.0},
         "8271": {"name": "宇瞻", "side": "long", "entry": 142.5, "stop": 137.0, "target": 148.0}}
    mon = live.Monitor(T, live.live_cfg({}))
    mon.sent |= {("entry", "3260"), ("entry", "3131"), ("tgt", "3131"), ("trailx", "3131"), ("entry", "6285"),
                 ("entry", "8271"), ("tgt", "8271")}
    mon.quotes.update({"3260": {"p": 296.0}, "6285": {"p": 200.0}})
    t = live.daytrade_exit_text(mon)
    assert "買 3260 威剛 進 291 → 現 296.0（+1.72%）" in t and "空 6285 啟碁 進 205 → 現 200.0（+2.50%）" in t
    assert "3131" not in t and "8271 宇瞻" in t and "（剩半）" in t and "回補" in t
    assert live.daytrade_exit_text(live.Monitor({}, live.live_cfg({}))) is None
