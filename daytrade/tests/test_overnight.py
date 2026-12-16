import json
import os

from dt import overnight


def _q(o, h, l, c, pc, v):
    return {"name": "x", "open": o, "high": h, "low": l, "close": c, "prev_close": pc, "volume": v * 1000, "value": c * v * 1000}


def _snaps(last, nxt=None, n=26, base=None):
    """n 天平穩的歷史＋最後一天 last（{code: quote}）＋隔天 nxt。大盤（0050 以外的 9999）每天跌一點，做出空頭。"""
    out = []
    for i in range(n):
        q = {c: _q(100, 101, 99, 100, 100, 2000) for c in last}
        px = 100 * 0.985 ** i
        q["9999"] = {**_q(px, px, px, px, px / 0.985, 1e6), "change": px - px / 0.985}
        out.append({"date": f"2026-11-{i + 1:02d}" if i < 30 else f"2026-12-{i - 29:02d}", "quotes": q})
    for q in last.values():
        q["change"] = q["close"] - q["prev_close"]
    out.append({"date": "2026-12-01", "quotes": {**last, "9999": out[-1]["quotes"]["9999"]}})
    if nxt:
        out.append({"date": "2026-12-02", "quotes": nxt})
    return out


def test_features_and_kinds():
    s = _snaps({"1111": _q(101, 110, 99, 110, 100, 2500),       # 漲停、曾打開、長紅、量 1.25 倍
                "2222": _q(101, 110, 99, 110, 100, 9000),       # 漲停但爆量 → 不列
                "3333": _q(92, 96, 91, 95.5, 100, 2500)})       # 跌 4.5% 不到 5% → 不列
    i = len(s) - 1
    f = overnight.features(s, i, "1111")
    assert f["red"] and f["drop"] and round(f["vr5"], 2) == 1.25
    assert overnight.kind_of(f) == "lu"
    assert overnight.kind_of(overnight.features(s, i, "2222")) is None
    assert overnight.kind_of(overnight.features(s, i, "3333")) is None
    f = overnight.features(s, i, "1111")
    assert "長紅K" in overnight.candle_text(f) and "5日均量 1.2 倍" in overnight.candle_text(f)


def test_rev_and_shorts():
    f = {"chg": -6, "pos": 0.8, "body": 0.7, "red": True, "ush": 0.05, "lsh": 0.0, "gap": -8, "vr5": 1.2, "vy": 1.1, "drop": True, "pop": False}
    assert overnight.kind_of(f) == "rev"
    assert overnight.kind_of({**f, "vr5": 2.5}) is None                       # 爆量
    ld = {"chg": -9.9, "pos": 0.0, "body": 0.8, "red": False, "ush": 0.1, "lsh": 0.0, "gap": -1, "vr5": 1.0, "vy": 1.0, "drop": False, "pop": True}
    assert overnight.kind_of(ld) == "ld"
    assert overnight.kind_of({**ld, "gap": -5}) is None                       # 開盤大跳空
    weak = {**ld, "chg": -8, "pos": 0.05, "ush": 0.05, "pop": False}
    assert overnight.kind_of(weak) == "weak"
    assert overnight.kind_of({**weak, "ush": 0.3}) is None                    # 上影太長


def test_record_settle(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    last = {"1111": _q(101, 110, 99, 110, 100, 2500)}
    s = _snaps(last)
    d = overnight.record(s)
    assert [r["k"] for r in d["rows"]] == ["lu"]
    path = os.path.join("data", "overnight", "2026-12-01.json")
    with open(path, encoding="utf-8") as fh:
        assert not json.load(fh).get("settled")
    s2 = s + [{"date": "2026-12-02", "quotes": {"1111": _q(113, 115, 108, 109, 110, 3000)}}]
    overnight.record(s2)
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    assert doc["settled"] == "2026-12-02"
    r = doc["rows"][0]
    assert r["ro"] == round((113 / 110 - 1) * 100 - 0.4, 2) and r["rc"] == round((109 / 110 - 1) * 100 - 0.4, 2)
    from dt import signals
    rows = signals.collect()
    assert any(x["kind"] == "on_lu" and x["ret"] == r["ro"] for x in rows)


def test_notify_text_and_exit():
    assert overnight.notify_text({"rows": []}) is None
    doc = {"date": "2026-12-15", "regime": "空頭趨勢", "m3": -9.3,
           "rows": [{"c": "1111", "n": "甲", "k": "lu", "close": 110.0, "chg": 10.0, "val": 3.2},
                    {"c": "2222", "n": "乙", "k": "rev", "close": 50.0, "chg": -6.0, "val": 1.5}]}
    t = overnight.notify_text(doc)
    assert "現股買進→隔日開盤出" in t and "現股買進→隔日收盤出" in t and "14:00～14:30" in t
    assert overnight.EXIT["rev"] == "rc"


def test_freeze_keeps_pushed_list(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    s = _snaps({"1111": _q(101, 110, 99, 110, 100, 2500)})
    overnight.record(s)
    assert overnight.freeze("2026-12-01")
    s[-1]["quotes"]["1111"] = _q(101, 110, 99, 105, 100, 2500)   # 晚上正式資料不同：不再是漲停
    doc = overnight.record(s)
    assert doc["frozen"] and [r["k"] for r in doc["rows"]] == ["lu"]
