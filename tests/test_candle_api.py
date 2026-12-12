import pandas as pd
import pytest

from app import candle_api


@pytest.fixture
def simulated_exchange(monkeypatch):
    monkeypatch.setattr(candle_api, "CACHE", candle_api.OrderedDict())

    calls = []
    clock = [100.0]

    def fake_fetch(symbol, timeframe, limit, *, after=None):
        calls.append((symbol, timeframe, limit, after))

        timestamp = 3000000 if after is None else after - 300000

        return pd.DataFrame([{
            "timestamp": pd.to_datetime(
                timestamp, unit="ms", utc=True
            ),
            "open": 1.00,
            "high": 1.20,
            "low": 0.90,
            "close": 1.10,
            "volume": 100.0,
        }])

    monkeypatch.setattr(
        candle_api, "fetch_candles", fake_fetch
    )

    monkeypatch.setattr(
        candle_api.time, "monotonic", lambda: clock[0]
    )

    return calls, clock


def test_repeated_request_uses_cache(simulated_exchange):
    calls, clock = simulated_exchange

    first = candle_api.get_market_candles(
        "BANK-USDT", "5m", 100
    )

    second = candle_api.get_market_candles(
        "BANK-USDT", "5m", 100
    )

    assert first["cached"] is False
    assert second["cached"] is True
    assert first["candles"] == second["candles"]
    assert len(calls) == 1


def test_historical_cursor_isolation(simulated_exchange):
    calls, clock = simulated_exchange

    first = candle_api.get_market_candles(
        "BANK-USDT", "5m", 100, after=2000000
    )

    second = candle_api.get_market_candles(
        "BANK-USDT", "5m", 100, after=1000000
    )

    assert first["candles"] != second["candles"]
    assert len(calls) == 2
    assert len(candle_api.CACHE) == 2


def test_recent_and_historical_isolation(simulated_exchange):
    calls, clock = simulated_exchange

    recent = candle_api.get_market_candles(
        "BANK-USDT", "5m", 100
    )

    historical = candle_api.get_market_candles(
        "BANK-USDT", "5m", 100, after=2000000
    )

    assert recent["candles"] != historical["candles"]
    assert len(calls) == 2
    assert len(candle_api.CACHE) == 2


def test_cache_expiration(simulated_exchange):
    calls, clock = simulated_exchange

    candle_api.get_market_candles(
        "BANK-USDT", "5m", 100
    )

    clock[0] += candle_api.CACHE_TTL + 1

    refreshed = candle_api.get_market_candles(
        "BANK-USDT", "5m", 100
    )

    assert refreshed["cached"] is False
    assert len(calls) == 2
