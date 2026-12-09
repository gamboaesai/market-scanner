import pandas as pd
import pytest
import httpx

from app.execution.quotes import (
    validate_quote,
    fetch_quotes
)

NOW = pd.Timestamp("2026-12-08T21:00:00Z")


def ticker(age=2, **changes):

    row = {
        "instId": "TEST-USDT",
        "bidPrice": "99.9",
        "askPrice": "100.1",
        "bidSize": "500",
        "askSize": "400",
        "last": "100",
        "ts": str(int(
            (NOW - pd.Timedelta(seconds=age))
            .timestamp() * 1000
        ))
    }

    row.update(changes)

    return row


def test_valid_quote():

    quote = validate_quote(ticker(), NOW, 250)

    assert quote.symbol == "TEST-USDT"
    assert quote.bid == 99.9
    assert quote.ask == 100.1
    assert quote.age_seconds == pytest.approx(2)
    assert quote.spread_pct == pytest.approx(0.2)
    assert quote.spread_bps == pytest.approx(20)


@pytest.mark.parametrize("age", [0, 15, -2])
def test_valid_timestamp_boundaries(age):
    validate_quote(ticker(age=age), NOW, 250)


@pytest.mark.parametrize("age", [15.1, 30, 60, -2.1])
def test_invalid_timestamp(age):

    with pytest.raises(ValueError, match="quote age"):
        validate_quote(ticker(age=age), NOW, 250)


@pytest.mark.parametrize("latency", [
    -1, 5001, float("nan"), float("inf")
])
def test_invalid_latency(latency):

    with pytest.raises(ValueError):
        validate_quote(ticker(), NOW, latency)


@pytest.mark.parametrize("field,value", [
    ("bidPrice", "0"),
    ("askPrice", "-1"),
    ("last", "nan"),
    ("bidSize", "inf"),
    ("askSize", "0")
])
def test_invalid_market_values(field, value):

    with pytest.raises(ValueError):
        validate_quote(
            ticker(**{field: value}),
            NOW,
            250
        )


def test_crossed_quote():

    with pytest.raises(ValueError, match="Crossed"):
        validate_quote(
            ticker(bidPrice="101"),
            NOW,
            250
        )


def test_naive_timestamp():

    with pytest.raises(ValueError):
        validate_quote(
            ticker(),
            NOW.tz_localize(None),
            250
        )


def test_missing_quote():

    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={"code": "0", "data": []}
        )
    )

    with httpx.Client(transport=transport) as client:

        with pytest.raises(ValueError, match="Missing quotes"):
            fetch_quotes(["TEST-USDT"], client=client)


def test_empty_request():
    assert fetch_quotes([]) == {}


def test_duplicate_quote(monkeypatch):

    monkeypatch.setattr(
        pd.Timestamp,
        "now",
        classmethod(lambda cls, tz=None: NOW)
    )

    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={
                "code": "0",
                "data": [ticker(), ticker()]
            }
        )
    )

    with httpx.Client(transport=transport) as client:

        with pytest.raises(ValueError, match="Duplicate quote"):
            fetch_quotes(["TEST-USDT"], client=client)


def test_api_failure():

    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={"code": "1", "msg": "API unavailable"}
        )
    )

    with httpx.Client(transport=transport) as client:

        with pytest.raises(RuntimeError):
            fetch_quotes(["TEST-USDT"], client=client)
