import copy

import httpx
import pandas as pd
import pytest

from app.execution.orderbook import (
    validate_book,
    validate_levels,
    fetch_orderbook
)


NOW = pd.Timestamp("2026-12-08T21:00:00Z")


def snapshot(age=0.2):

    return {
        "bids": [
            ["99.9", "300"],
            ["99.8", "200"]
        ],
        "asks": [
            ["100.1", "100"],
            ["100.2", "100"]
        ],
        "ts": str(int(
            (NOW - pd.Timedelta(seconds=age))
            .timestamp() * 1000
        ))
    }


def test_valid_orderbook():

    book = validate_book(
        "TEST-USDT", snapshot(), NOW, 150
    )

    assert book.symbol == "TEST-USDT"
    assert book.bid == 99.9
    assert book.ask == 100.1
    assert book.midpoint == pytest.approx(100)
    assert book.spread_pct == pytest.approx(0.2)
    assert book.spread_bps == pytest.approx(20)
    assert book.bid_depth == 500
    assert book.ask_depth == 200
    assert book.imbalance == pytest.approx(3 / 7)
    assert book.age_seconds == pytest.approx(0.2)


@pytest.mark.parametrize("age", [0, 3, -2])
def test_valid_age_boundaries(age):

    validate_book(
        "TEST-USDT", snapshot(age), NOW, 150
    )


@pytest.mark.parametrize("age", [3.1, 15, 60, -2.1])
def test_invalid_book_age(age):

    with pytest.raises(ValueError, match="book age"):

        validate_book(
            "TEST-USDT", snapshot(age), NOW, 150
        )


@pytest.mark.parametrize("latency", [
    -1, 5001, float("nan"), float("inf")
])
def test_invalid_latency(latency):

    with pytest.raises(ValueError):

        validate_book(
            "TEST-USDT", snapshot(), NOW, latency
        )


@pytest.mark.parametrize("rows", [
    [],
    [["100"]],
    [["0", "10"]],
    [["100", "0"]],
    [["100", "-1"]],
    [["nan", "10"]],
    [["100", "inf"]],
    [["100", "10"], ["100", "20"]]
])
def test_invalid_levels(rows):

    with pytest.raises(ValueError):
        validate_levels(rows, "bid")


@pytest.mark.parametrize("side,rows", [
    ("bid", [["99", "10"], ["100", "20"]]),
    ("ask", [["101", "10"], ["100", "20"]])
])
def test_unsorted_levels(side, rows):

    with pytest.raises(ValueError, match="Unsorted"):
        validate_levels(rows, side)


@pytest.mark.parametrize("bid", ["100.1", "101"])
def test_locked_or_crossed_book(bid):

    row = snapshot()

    row["bids"][0][0] = bid

    with pytest.raises(ValueError, match="crossed"):

        validate_book(
            "TEST-USDT", row, NOW, 150
        )


def test_naive_timestamp():

    with pytest.raises(ValueError):

        validate_book(
            "TEST-USDT",
            snapshot(),
            NOW.tz_localize(None),
            150
        )


def test_snapshot_not_mutated():

    row = snapshot()
    original = copy.deepcopy(row)

    validate_book(
        "TEST-USDT", row, NOW, 150
    )

    assert row == original


def test_serialization():

    book = validate_book(
        "TEST-USDT", snapshot(), NOW, 150
    )

    result = book.to_dict()

    assert result["best_bid"] == 99.9
    assert result["best_ask"] == 100.1
    assert result["bid_depth_raw"] == 500
    assert result["ask_depth_raw"] == 200


def test_fetch_orderbook(monkeypatch):

    monkeypatch.setattr(
        pd.Timestamp,
        "now",
        classmethod(lambda cls, tz=None: NOW)
    )

    def handler(request):

        assert request.url.path.endswith("/market/books")
        assert request.url.params["instId"] == "TEST-USDT"
        assert request.url.params["size"] == "5"

        return httpx.Response(
            200,
            json={
                "code": "0",
                "data": [snapshot()]
            }
        )

    transport = httpx.MockTransport(handler)

    with httpx.Client(transport=transport) as client:

        book = fetch_orderbook(
            "TEST-USDT", client=client
        )

        assert book.bid == 99.9


def test_api_failure():

    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={"code": "1", "msg": "Unavailable"}
        )
    )

    with httpx.Client(transport=transport) as client:

        with pytest.raises(RuntimeError):

            fetch_orderbook(
                "TEST-USDT", client=client
            )


@pytest.mark.parametrize("data", [[], {}, [1, 2]])
def test_unexpected_response(data):

    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={"code": "0", "data": data}
        )
    )

    with httpx.Client(transport=transport) as client:

        with pytest.raises(ValueError):

            fetch_orderbook(
                "TEST-USDT", client=client
            )


@pytest.mark.parametrize("size", [0, 6])
def test_invalid_depth(size):

    with httpx.Client() as client:

        with pytest.raises(ValueError):

            fetch_orderbook(
                "TEST-USDT",
                size=size,
                client=client
            )
