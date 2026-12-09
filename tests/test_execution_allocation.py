from decimal import Decimal
from dataclasses import replace

import pandas as pd
import pytest

from app.execution.instruments import validate_instrument
from app.execution.orderbook import validate_book
from app.execution.allocation import allocate_entry
from app.execution.fills import simulate_fill


D = Decimal
NOW = pd.Timestamp("2026-12-08T21:00:00Z")


@pytest.fixture
def instrument():

    return validate_instrument({
        "instId": "TEST-USDT",
        "baseCurrency": "TEST",
        "quoteCurrency": "USDT",
        "settleCurrency": "USDT",
        "contractValue": "1",
        "minSize": "1",
        "lotSize": "1",
        "tickSize": "1",
        "maxMarketSize": "100",
        "instType": "SWAP",
        "contractType": "linear",
        "state": "live"
    })


@pytest.fixture
def book():

    return validate_book(
        "TEST-USDT",
        {
            "asks": [
                ["100", "2"],
                ["101", "3"],
                ["102", "5"]
            ],
            "bids": [
                ["99", "10"]
            ],
            "ts": str(int(NOW.timestamp() * 1000))
        },
        NOW,
        150
    )


@pytest.mark.parametrize("budget", [
    "101", "200", "201", "300",
    "500", "750", "1000", "2000"
])
def test_capital_preservation(
    book, instrument, budget
):

    result = allocate_entry(
        book, instrument, budget
    )

    assert result["total_cost"] <= D(budget)
    assert result["unused_capital"] >= 0
    assert result["contracts"] > 0
    assert result["execution"] == "PAPER"


@pytest.mark.parametrize("budget", [
    "101", "201", "305", "505", "1000"
])
def test_maximum_affordable_quantity(
    book, instrument, budget
):

    result = allocate_entry(
        book, instrument, budget
    )

    next_quantity = (
        result["contracts"] + instrument.lot_size
    )

    if next_quantity <= D("10"):

        next_fill = simulate_fill(
            book, instrument, next_quantity
        )

        assert (
            next_fill.notional + next_fill.fee
            > D(budget)
        )


def test_fees_reduce_quantity(book, instrument):

    with_fees = allocate_entry(
        book, instrument, "200"
    )

    without_fees = allocate_entry(
        book, instrument, "200", fee_rate="0"
    )

    assert with_fees["contracts"] == D("1")
    assert without_fees["contracts"] == D("2")


def test_depth_prevents_budget_overrun(
    book, instrument
):

    result = allocate_entry(
        book, instrument, "500", fee_rate="0"
    )

    assert result["contracts"] == D("4")
    assert result["total_cost"] == D("402")


def test_liquidity_ceiling(book, instrument):

    result = allocate_entry(
        book, instrument, "100000"
    )

    assert result["contracts"] == D("10")


def test_exchange_maximum(book, instrument):

    limited = replace(
        instrument, max_market_size=D("3")
    )

    result = allocate_entry(
        book, limited, "100000"
    )

    assert result["contracts"] == D("3")


def test_fractional_contract_lots(
    book, instrument
):

    fractional = replace(
        instrument,
        min_size=D("0.1"),
        lot_size=D("0.1")
    )

    result = allocate_entry(
        book, fractional, "150"
    )

    assert result["contracts"] == D("1.4")
    assert result["total_cost"] <= D("150")


def test_exact_budget_boundary(
    book, instrument
):

    result = allocate_entry(
        book, instrument, "100.06"
    )

    assert result["contracts"] == D("1")
    assert result["unused_capital"] == 0


@pytest.mark.parametrize("budget", [
    "0", "-1", "NaN", "Infinity"
])
def test_invalid_capital(
    book, instrument, budget
):

    with pytest.raises(ValueError):

        allocate_entry(
            book, instrument, budget
        )


def test_insufficient_capital(book, instrument):

    with pytest.raises(
        ValueError, match="Insufficient"
    ):

        allocate_entry(
            book, instrument, "50"
        )


@pytest.mark.parametrize("fee", [
    "-1", "1", "NaN", "Infinity"
])
def test_invalid_fee(book, instrument, fee):

    with pytest.raises(ValueError):

        allocate_entry(
            book,
            instrument,
            "1000",
            fee_rate=fee
        )


def test_symbol_mismatch(book, instrument):

    wrong = replace(
        instrument, symbol="OTHER-USDT"
    )

    with pytest.raises(
        ValueError, match="mismatch"
    ):

        allocate_entry(
            book, wrong, "1000"
        )


def test_book_not_mutated(book, instrument):

    original = book.to_dict()

    allocate_entry(
        book, instrument, "1000"
    )

    assert book.to_dict() == original
