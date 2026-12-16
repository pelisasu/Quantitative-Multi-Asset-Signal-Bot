"""Broker position handling uses practice responses, never a live account."""
import pytest
import requests
from execution.broker_adapter import OandaPracticeAdapter


@pytest.mark.parametrize("long_units,short_units,expected", [("0", "-2", "shortUnits"), ("2", "0", "longUnits")])
def test_close_uses_actual_position_side(monkeypatch, long_units, short_units, expected):
    monkeypatch.setenv("USE_DEMO_ONLY", "true")
    monkeypatch.setenv("OANDA_ENV", "practice")
    monkeypatch.setenv("OANDA_ACCOUNT_ID", "practice-test")
    monkeypatch.setenv("OANDA_ACCESS_TOKEN", "test-only")
    class Response:
        def raise_for_status(self): pass
        def json(self): return {"position": {"long": {"units": long_units}, "short": {"units": short_units}}}
    sent = []
    monkeypatch.setattr(requests, "get", lambda *a, **k: Response())
    monkeypatch.setattr(requests, "put", lambda *a, **k: sent.append(k["json"]) or Response())
    OandaPracticeAdapter().close_position(None)
    assert sent == [{expected: "ALL"}]


def test_close_rejects_ambiguous_position(monkeypatch):
    monkeypatch.setenv("USE_DEMO_ONLY", "true")
    monkeypatch.setenv("OANDA_ACCOUNT_ID", "practice-test")
    monkeypatch.setenv("OANDA_ACCESS_TOKEN", "test-only")
    class Response:
        def raise_for_status(self): pass
        def json(self): return {"position": {"long": {"units": "2"}, "short": {"units": "-2"}}}
    monkeypatch.setattr(requests, "get", lambda *a, **k: Response())
    with pytest.raises(RuntimeError, match="dua arah"):
        OandaPracticeAdapter().close_position(None)
