from decimal import Decimal

import pandas as pd
import pytest

from app.execution.orderbook import validate_book
from app.execution.instruments import validate_instrument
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
        "contractValue": "10",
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
                ["99", "2"],
                ["98", "3"],
                ["97", "5"]
            ],
            "ts": str(int(NOW.timestamp() * 1000))
        },
        NOW,
        150
    )


def test_single_level_buy(book, instrument):

    fill = simulate_fill(book, instrument, "2")

    assert fill.contracts == D("2")
    assert fill.base_quantity == D("20")
    assert fill.average_price == D("100")
    assert fill.notional == D("2000")
    assert fill.levels_used == 1
    assert fill.slippage_bps == 0
    assert fill.fee == D("1.2")


def test_multiple_level_buy(book, instrument):

    fill = simulate_fill(book, instrument, "5")

    assert fill.average_price == D("100.6")
    assert fill.notional == D("5030")
    assert fill.levels_used == 2
    assert fill.worst_price == D("101")
    assert fill.slippage_bps == D("60")


def test_multiple_level_sell(book, instrument):

    fill = simulate_fill(
        book, instrument, "5", "SELL"
    )

    assert fill.average_price == D("98.4")
    assert fill.notional == D("4920")
    assert fill.levels_used == 2
    assert fill.worst_price == D("98")
    assert float(fill.slippage_bps) == pytest.approx(
        60.6060606
    )


def test_partial_level_consumption(book, instrument):

    fill = simulate_fill(book, instrument, "3")

    assert fill.notional == D("3010")
    assert fill.levels_used == 2


def test_exact_available_depth(book, instrument):

    fill = simulate_fill(book, instrument, "10")

    assert fill.contracts == D("10")
    assert fill.levels_used == 3


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_insufficient_liquidity(book, instrument, side):

    with pytest.raises(
        ValueError,
        match="Insufficient displayed liquidity"
    ):
        simulate_fill(
            book, instrument, "11", side
        )


@pytest.mark.parametrize("quantity", [
    "0", "-1", "1.5", "101", "NaN", "Infinity"
])
def test_invalid_contract_quantity(
    book, instrument, quantity
):

    with pytest.raises(ValueError):
        simulate_fill(
            book, instrument, quantity
        )


@pytest.mark.parametrize("fee", [
    "-0.01", "1", "NaN", "Infinity"
])
def test_invalid_fee(book, instrument, fee):

    with pytest.raises(ValueError):
        simulate_fill(
            book,
            instrument,
            "2",
            fee_rate=fee
        )


def test_zero_fee(book, instrument):

    fill = simulate_fill(
        book, instrument, "2", fee_rate="0"
    )

    assert fill.fee == 0


def test_invalid_side(book, instrument):

    with pytest.raises(ValueError):
        simulate_fill(
            book, instrument, "2", "INVALID"
        )


def test_symbol_mismatch(book, instrument):

    from dataclasses import replace

    wrong = replace(
        instrument, symbol="OTHER-USDT"
    )

    with pytest.raises(ValueError, match="mismatch"):
        simulate_fill(book, wrong, "2")


def test_roundtrip_cost(book, instrument):

    buy = simulate_fill(
        book, instrument, "5", "BUY"
    )

    sell = simulate_fill(
        book, instrument, "5", "SELL"
    )

    cost = (
        buy.notional - sell.notional
        + buy.fee + sell.fee
    )

    assert cost == D("115.970")


def test_serialization(book, instrument):

    fill = simulate_fill(book, instrument, "2")

    result = fill.to_dict()

    assert result["contracts"] == "2"
    assert result["notional"] == "2000.0"
    assert result["side"] == "BUY"
    assert result["observed_at"] == book.observed_at


def test_book_not_mutated(book, instrument):

    original = book.to_dict()

    simulate_fill(book, instrument, "5")

    assert book.to_dict() == original


def test_reference_budget_can_overrun(
    book, instrument
):

    budget = D("5000")

    contracts = instrument.contracts_from_base(
        budget / D(str(book.ask))
    )

    fill = simulate_fill(
        book, instrument, contracts
    )

    assert fill.notional > budget
