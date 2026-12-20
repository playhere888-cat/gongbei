import socket
import urllib.error

import pytest

from dt.live import Mis


class FakeResp:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.body


class FakeOp:
    def __init__(self, errors):
        self.errors, self.calls = list(errors), 0

    def open(self, req, timeout=15):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return FakeResp(b'{"msgArray":[{"c":"2330"}]}')


def mk(errors):
    waits = []
    m = Mis(sleep=waits.append)
    m.ready = True
    m.op = FakeOp(errors)
    return m, waits


def dns():
    return urllib.error.URLError(socket.gaierror(-5, "No address associated with hostname"))


def test_dns_error_retried_then_ok():
    m, waits = mk([dns()])
    _, arr = m.fetch(["tse_2330.tw"])
    assert arr == [{"c": "2330"}]
    assert m.op.calls == 2 and waits == [1.5]
    assert m.retry_ok == 1 and m.retry_kinds == {"dns": 1}


def test_gives_up_after_retries():
    m, waits = mk([dns(), dns(), dns(), dns()])
    with pytest.raises(urllib.error.URLError):
        m.fetch(["tse_2330.tw"])
    assert m.op.calls == 3 and waits == [1.5, 3.0]
    assert m.retry_ok == 0


def test_http_error_not_retried():
    m, waits = mk([urllib.error.HTTPError("u", 503, "x", {}, None)])
    with pytest.raises(RuntimeError):
        m.fetch(["tse_2330.tw"])
    assert m.op.calls == 1 and waits == []


def test_timeout_kind():
    m, _ = mk([TimeoutError("timed out")])
    m.fetch(["tse_2330.tw"])
    assert m.retry_kinds == {"timeout": 1}


def test_norm_ticks_minute_60_and_dupes():
    from dt.sources import norm_ticks
    raw = [["2359", 0, 0, 0, "100", "5"], ["0000", 0, 0, 0, "101", "3"], ["0459", 0, 0, 0, "102", "1"],
           ["0460", 0, 0, 0, "103", "2"], ["0500", 0, 0, 0, "104", "4"], ["bad", 0, 0, 0, "1", "1"]]
    assert norm_ticks(raw) == [["2359", 100.0, 5], ["0000", 101.0, 3], ["0459", 102.0, 1], ["0500", 104.0, 4]]
