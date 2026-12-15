import json

from dt import outlook, overview


def test_parse_txo_month_letters():
    q = [{"SymbolID": "TXO36800L6-O", "CLastPrice": "270.000", "CRefPrice": "100"},      # 2026/12 買權
         {"SymbolID": "TXO36800X6-O", "CLastPrice": "0.000", "CBidPrice1": "390", "CAskPrice1": "410"},   # 同月賣權：沒成交用中價
         {"SymbolID": "TXO37000A7-O", "CLastPrice": "0.000", "CRefPrice": "500"},          # 2027/01 買權：參考價
         {"SymbolID": "TX436800L6-O", "CLastPrice": "50"},                                 # 週選：不收
         {"SymbolID": "TXO-Q", "CLastPrice": "36102"}]
    rows = {r["sym"]: r for r in outlook.parse_txo(q)}
    assert set(rows) == {"TXO36800L6-O", "TXO36800X6-O", "TXO37000A7-O"}
    assert rows["TXO36800L6-O"]["cp"] == "C" and rows["TXO36800L6-O"]["exp"] == "2026-12" and rows["TXO36800L6-O"]["strike"] == 36800
    assert rows["TXO36800X6-O"]["cp"] == "P" and rows["TXO36800X6-O"]["price"] == 400
    assert rows["TXO37000A7-O"]["exp"] == "2027-01" and rows["TXO37000A7-O"]["price"] == 500


def test_taifex_no_retry_on_no_data(monkeypatch):
    calls = []

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"RtCode": "2", "RtMsg": "查無資料"}).encode()

    monkeypatch.setattr(overview.urllib.request, "urlopen", lambda *a, **k: calls.append(1) or R())
    monkeypatch.setattr(overview.time, "sleep", lambda s: None)

    class St:
        def warn(self, *a):
            pass
    try:
        overview._taifex(St(), "getQuoteList", {}, {"retries": 2})
        raise AssertionError("應該丟例外")
    except LookupError:
        pass
    assert len(calls) == 1
