import time

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import candle_api


client = TestClient(app)


@pytest.fixture
def simulated_api(monkeypatch):
    calls = []

    def fake_get(symbol, timeframe, limit, *, after=None):
        calls.append((symbol, timeframe, limit, after))

        return {
            "symbol": symbol,
            "timeframe": timeframe,
            "count": 0,
            "candles": [],
        }

    monkeypatch.setattr(
        candle_api, "get_market_candles", fake_get
    )

    return calls


def test_recent_endpoint(simulated_api):
    response = client.get(
        "/api/candles",
        params={"symbol": "BANK-USDT"}
    )

    assert response.status_code == 200
    assert simulated_api == [
        ("BANK-USDT", "5m", 100, None)
    ]


def test_historical_endpoint(simulated_api):
    cursor = 1796907300000

    response = client.get(
        "/api/candles",
        params={
            "symbol": "BANK-USDT",
            "timeframe": "5m",
            "limit": 100,
            "after": cursor,
        }
    )

    assert response.status_code == 200
    assert simulated_api == [
        ("BANK-USDT", "5m", 100, cursor)
    ]


@pytest.mark.parametrize("cursor", [-1, 0])
def test_invalid_cursor(simulated_api, cursor):
    response = client.get(
        "/api/candles",
        params={"after": cursor}
    )

    assert response.status_code == 400
    assert simulated_api == []


def test_future_cursor(simulated_api):
    future = int(time.time() * 1000) + 86400000

    response = client.get(
        "/api/candles",
        params={"after": future}
    )

    assert response.status_code == 400
    assert simulated_api == []


def test_nonnumeric_cursor(simulated_api):
    response = client.get(
        "/api/candles",
        params={"after": "invalid"}
    )

    assert response.status_code == 422
    assert simulated_api == []


def test_limit_preserved(simulated_api):
    response = client.get(
        "/api/candles",
        params={"limit": 101}
    )

    assert response.status_code == 400
    assert simulated_api == []


def test_exchange_failure(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("Simulated exchange failure")

    monkeypatch.setattr(
        candle_api, "get_market_candles", fail
    )

    response = client.get("/api/candles")

    assert response.status_code == 502
