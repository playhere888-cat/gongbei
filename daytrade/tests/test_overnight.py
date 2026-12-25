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
    assert r["ro"] == round((113 / 110 - 1) * 100 - overnight.COST, 2) and r["rc"] == round((109 / 110 - 1) * 100 - overnight.COST, 2)
    from dt import signals
    assert [x["kind"] for x in signals.collect() if x["kind"].startswith("on_")] == ["on_lu_x"]   # 沒有買得到的紀錄：不算進 on_lu
    os.makedirs("data/flow")
    with open("data/flow/2026-12-01.json", "w", encoding="utf-8") as fh:
        json.dump({"events": [], "onEntry": [{"code": "1111", "side": "long", "z": 109.0}]}, fh)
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


def _live(es, nq, vix, vixchg=0.0):
    return {"ES=F": {"name": "S&P 期貨", "price": 6900, "prev": 6900, "chg": es},
            "NQ=F": {"name": "那斯達克期貨", "price": 23000, "prev": 23000, "chg": nq},
            "^VIX": {"name": "VIX", "price": vix, "prev": vix, "chg": vixchg}}


def test_risk_light():
    r = overnight.risk_light(_live(-1.0, -0.5, 20))
    assert r["long"] == "red" and r["short"] == "green" and "做多隔日沖減半或不做" in r["advice"]
    assert overnight.risk_light(_live(0.1, 0.2, 18))["long"] == "green"
    assert overnight.risk_light(_live(0.1, 0.2, 26, 12))["long"] == "red"            # VIX 高又急升
    assert overnight.risk_light(_live(0.1, 0.2, 18), {"^SPX": {"chg5": -5}})["long"] == "yellow"
    assert overnight.risk_light(_live(1.0, 0.9, 16))["short"] == "red"              # 美股強：不放空
    assert overnight.risk_light({})["long"] is None


def test_hedge_plan():
    doc = {"date": "2026-12-16", "rows": [{"side": "long"}, {"side": "long"}, {"side": "short"}]}
    fut = {"last": 36000.0, "rate": -0.3}
    p = overnight.hedge_plan(doc, fut, _live(-0.7, -0.4, 22), capital=1_000_000)
    assert p["need"] and p["side"] == "放空" and p["lots"] == 3 and "3 口微台指" in p["text"]
    p = overnight.hedge_plan(doc, {"last": 36000.0, "rate": 0.2}, _live(0.3, 0.1, 18))
    assert not p["need"] and "不需避險" in p["text"]
    p = overnight.hedge_plan({"date": "d", "rows": [{"side": "short"}]}, {"last": 36000.0, "rate": 0.8}, {})
    assert p["need"] and p["side"] == "買進"
    assert overnight.hedge_plan({"rows": []}, fut, {}) is None
    assert overnight.hedge_plan(doc, None, {})["need"] is False                       # 都抓不到：不亂發


def test_hedge_setup_time(tmp_path, monkeypatch):
    from datetime import datetime

    from dt import live
    from dt.debug import TZ
    monkeypatch.chdir(tmp_path)
    os.makedirs(overnight.DIR)
    with open(os.path.join(overnight.DIR, "2026-12-16.json"), "w", encoding="utf-8") as f:
        json.dump({"date": "2026-12-16", "rows": [{"side": "long"}]}, f)
    mon = live.Monitor({}, live.live_cfg({}))
    at, doc = live._hedge_setup({}, datetime(2026, 12, 16, 21, 0, tzinfo=TZ), "2026-12-16", mon)
    assert at.strftime("%H:%M") == "22:40" and doc["date"] == "2026-12-16"           # 冬令：紐約 09:40＝台北 22:40
    with open(os.path.join(overnight.DIR, "2026-07-16.json"), "w", encoding="utf-8") as f:
        json.dump({"date": "2026-07-16", "rows": [{"side": "long"}]}, f)
    at, _ = live._hedge_setup({}, datetime(2026, 7, 16, 21, 0, tzinfo=TZ), "2026-07-16", mon)
    assert at.strftime("%H:%M") == "21:40"                                           # 夏令
    mon.hedge = {"date": "2026-12-16"}
    assert live._hedge_setup({}, datetime(2026, 12, 16, 21, 0, tzinfo=TZ), "2026-12-16", mon) == (None, None)
    assert live._hedge_setup({"overnight": {"hedge": False}}, datetime(2026, 12, 16, 21, 0, tzinfo=TZ), "2026-12-16",
                             live.Monitor({}, live.live_cfg({}))) == (None, None)


def test_notify_overnight_flow(tmp_path, monkeypatch):
    from datetime import datetime

    import run as R
    from dt.debug import TZ
    monkeypatch.chdir(tmp_path)
    os.makedirs(overnight.DIR)
    with open(os.path.join(overnight.DIR, "2026-12-16.json"), "w", encoding="utf-8") as f:
        json.dump({"date": "2026-12-16", "regime": "空頭趨勢", "m3": -2.0,
                   "rows": [{"c": "1111", "n": "甲", "k": "lu", "side": "long", "close": 110.0, "chg": 10.0, "val": 3.0}]}, f)

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 16, 13, 55, tzinfo=TZ)
    monkeypatch.setattr(R, "datetime", FakeDT)
    monkeypatch.setattr(overnight, "fetch_us_live", lambda cfg=None: _live(-1.0, -0.6, 24))
    monkeypatch.setattr(R.web, "build_web", lambda run, cfg: None)
    sent = []
    monkeypatch.setattr(R.output, "send_discord", lambda run, text, category=None: sent.append(text) or True)
    R.notify_overnight({}, "2026-12-16")
    with open(os.path.join(overnight.DIR, "2026-12-16.json"), encoding="utf-8") as f:
        doc = json.load(f)
    assert doc["frozen"] and doc["risk"]["long"] == "red"
    assert sent and "隔夜風險：做多 🔴" in sent[0]
    R.notify_overnight({}, "2026-12-16")                                               # 同一天不重發
    assert len(sent) == 1


def test_buyable():
    lu = {"c": "1", "k": "lu", "side": "long", "close": 110.0}
    ld = {"c": "1", "k": "ld", "side": "short", "close": 90.0}
    e = lambda **kv: {"1": {"code": "1", "side": "long", "z": 110.0, **kv}}
    assert overnight.buyable({"c": "1", "k": "rev"}, None) is True          # 沒收在漲跌停：不需要證據
    assert overnight.buyable(lu, None) is None and overnight.buyable(lu, {}) is False
    assert overnight.buyable(lu, e(book=True)) is True
    assert overnight.buyable(lu, e()) is None                               # 已在漲停價、沒有委賣資料：無法確認
    assert overnight.buyable(lu, e(z=109.5)) is True                        # 當時成交價還沒到漲停
    assert overnight.buyable(ld, e()) is False                              # 方向不同不算
    assert overnight.buyable(ld, e(side="short", z=90.5)) is True
    assert overnight.buyable(ld, e(side="short", z=90.0)) is None
