import httpx
import pandas as pd
import pytest

from app import candles


def make_candle(timestamp, confirm="1"):
    return [
        str(timestamp),
        "1.00",
        "1.20",
        "0.90",
        "1.10",
        "100",
        "100",
        "110",
        confirm,
    ]


def mock_exchange(monkeypatch, rows, code="0"):
    requests = []

    def fake_get(url, *, params, timeout):
        requests.append(dict(params))

        return httpx.Response(
            200,
            json={
                "code": code,
                "msg": "success" if code == "0" else "Exchange error",
                "data": rows,
            },
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(candles.httpx, "get", fake_get)
    return requests


def test_recent_request(monkeypatch):
    requests = mock_exchange(
        monkeypatch, [make_candle(1000000)]
    )

    result = candles.fetch_candles("BANK-USDT", "5m", 100)

    assert len(result) == 1
    assert requests[0] == {
        "instId": "BANK-USDT",
        "bar": "5m",
        "limit": 100,
    }


def test_historical_request(monkeypatch):
    requests = mock_exchange(
        monkeypatch, [make_candle(1000000)]
    )

    candles.fetch_candles(
        "BANK-USDT", "5m", 100, after=1300000
    )

    assert requests[0]["after"] == 1300000


def test_excludes_unfinished_candles(monkeypatch):
    mock_exchange(monkeypatch, [
        make_candle(1000000),
        make_candle(1300000, confirm="0"),
    ])

    result = candles.fetch_candles("BANK-USDT")

    assert len(result) == 1


def test_chronological_sorting(monkeypatch):
    mock_exchange(monkeypatch, [
        make_candle(1300000),
        make_candle(1000000),
    ])

    result = candles.fetch_candles("BANK-USDT")

    assert result["timestamp"].is_monotonic_increasing
    assert result.iloc[0]["timestamp"] == pd.to_datetime(
        1000000, unit="ms", utc=True
    )


def test_empty_history(monkeypatch):
    mock_exchange(monkeypatch, [])

    result = candles.fetch_candles(
        "BANK-USDT", after=1000000
    )

    assert result.empty


def test_exchange_error(monkeypatch):
    mock_exchange(monkeypatch, [], code="1")

    with pytest.raises(RuntimeError, match="Exchange error"):
        candles.fetch_candles("BANK-USDT")
