from decimal import Decimal
from dataclasses import replace

import pandas as pd
import pytest

from app.execution.instruments import validate_instrument
from app.execution.orderbook import validate_book
from app.execution.forward_risk import plan_long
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
        "minSize": "0.1",
        "lotSize": "0.1",
        "tickSize": "0.01",
        "maxMarketSize": "1000",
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
                ["100.10", "10"],
                ["100.20", "20"]
            ],
            "bids": [
                ["99.90", "10"],
                ["99.80", "20"]
            ],
            "ts": str(int(NOW.timestamp() * 1000))
        },
        NOW,
        150
    )


def plan(book, instrument, **changes):

    parameters = {
        "stop_loss": "98",
        "take_profit": "106"
    }

    parameters.update(changes)

    return plan_long(
        book, instrument, **parameters
    )


def test_standard_risk_plan(book, instrument):

    result = plan(book, instrument)

    assert result["estimated_loss"] <= D("5")
    assert result["risk_pct"] <= D("0.5")
    assert result["net_reward_risk"] >= D("2")
    assert result["entry_cost"] <= D("1000")
    assert result["execution"] == "PAPER"


def test_maximum_risk_quantity(book, instrument):

    result = plan(book, instrument)

    next_contracts = (
        result["contracts"] + instrument.lot_size
    )

    fill = simulate_fill(
        book, instrument, next_contracts
    )

    stop_notional = (
        fill.base_quantity
        * result["modeled_stop_fill"]
    )

    loss = (
        fill.notional + fill.fee
        - stop_notional
        + stop_notional * D("0.0006")
    )

    assert loss > result["risk_budget"]


def test_portfolio_risk_reservation(book, instrument):

    result = plan(
        book,
        instrument,
        open_risk="8",
        open_positions=1
    )

    assert result["risk_budget"] == D("2")
    assert result["portfolio_risk_after"] <= D("10")


def test_daily_loss_reservation(book, instrument):

    result = plan(
        book,
        instrument,
        daily_realized_pnl="-17",
        open_risk="1",
        open_positions=1
    )

    assert result["risk_budget"] == D("2")
    assert result["daily_risk_remaining"] >= 0


def test_daily_profit_does_not_expand_limit(
    book, instrument
):

    result = plan(
        book,
        instrument,
        daily_realized_pnl="100"
    )

    assert result["risk_budget"] == D("5")

    assert (
        result["daily_risk_remaining"]
        == D("20") - result["estimated_loss"]
    )


@pytest.mark.parametrize("pnl", ["-20", "-25", "-100"])
def test_daily_loss_limit(book, instrument, pnl):

    with pytest.raises(ValueError, match="Risk budget"):

        plan(
            book,
            instrument,
            daily_realized_pnl=pnl
        )


@pytest.mark.parametrize("reserved", ["10", "11", "20"])
def test_portfolio_limit(book, instrument, reserved):

    with pytest.raises(ValueError, match="Risk budget"):

        plan(
            book,
            instrument,
            open_risk=reserved,
            open_positions=1
        )


@pytest.mark.parametrize("count", [2, 3, 10])
def test_position_capacity(book, instrument, count):

    with pytest.raises(ValueError, match="capacity"):

        plan(
            book,
            instrument,
            open_positions=count
        )


@pytest.mark.parametrize("count", [-1, 1.5, True])
def test_invalid_position_count(book, instrument, count):

    with pytest.raises(ValueError):

        plan(
            book,
            instrument,
            open_positions=count
        )


def test_capital_restriction(book, instrument):

    result = plan(
        book,
        instrument,
        available_capital="50"
    )

    assert result["entry_cost"] <= D("50")


def test_capital_exceeds_balance(book, instrument):

    with pytest.raises(ValueError):

        plan(
            book,
            instrument,
            available_capital="1001"
        )


def test_insufficient_capital(book, instrument):

    with pytest.raises(ValueError):

        plan(
            book,
            instrument,
            available_capital="1"
        )


def test_insufficient_reward_risk(book, instrument):

    with pytest.raises(ValueError):

        plan(
            book,
            instrument,
            take_profit="101"
        )


@pytest.mark.parametrize("stop", [
    "0", "-1", "99.90", "100", "101", "NaN"
])
def test_invalid_stop(book, instrument, stop):

    with pytest.raises(ValueError):

        plan(
            book,
            instrument,
            stop_loss=stop
        )


@pytest.mark.parametrize("target", [
    "0", "-1", "99", "100", "NaN"
])
def test_invalid_target(book, instrument, target):

    with pytest.raises(ValueError):

        plan(
            book,
            instrument,
            take_profit=target
        )


@pytest.mark.parametrize("reserved", [
    "-1", "NaN", "Infinity"
])
def test_invalid_reserved_risk(
    book, instrument, reserved
):

    with pytest.raises(ValueError):

        plan(
            book,
            instrument,
            open_risk=reserved
        )


def test_balance_adjusts_risk_budget(book, instrument):

    result = plan(
        book,
        instrument,
        balance="500",
        available_capital="500"
    )

    assert result["risk_budget"] == D("2.5")
    assert result["estimated_loss"] <= D("2.5")


def test_contract_increment(book, instrument):

    result = plan(book, instrument)

    assert (
        result["contracts"] % instrument.lot_size
        == 0
    )


def test_exit_tick_alignment(book, instrument):

    result = plan(book, instrument)

    assert (
        result["modeled_stop_fill"]
        % instrument.tick_size == 0
    )

    assert (
        result["modeled_target_fill"]
        % instrument.tick_size == 0
    )


def test_symbol_mismatch(book, instrument):

    wrong = replace(
        instrument,
        symbol="OTHER-USDT"
    )

    with pytest.raises(ValueError):

        plan(book, wrong)


def test_book_not_mutated(book, instrument):

    original = book.to_dict()

    plan(book, instrument)

    assert book.to_dict() == original
