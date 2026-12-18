from decimal import Decimal
from dataclasses import replace

import pandas as pd
import pytest

from app.execution.instruments import validate_instrument
from app.execution.orderbook import validate_book
from app.execution.fills import simulate_fill
from app.execution.short_risk import plan_short

D = Decimal
NOW = pd.Timestamp("2026-12-13T21:00:00Z")


@pytest.fixture
def instrument():
    return validate_instrument({
        "instId": "TEST-USDT",
        "baseCurrency": "TEST",
        "quoteCurrency": "USDT",
        "settleCurrency": "USDT",
        "contractValue": "1",
        "minSize": "0.01",
        "lotSize": "0.01",
        "tickSize": "0.01",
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
                ["100.10", "10"]
            ],
            "bids": [
                ["99.90", "0.10"],
                ["99.80", "0.20"],
                ["99.70", "0.50"]
            ],
            "ts": str(int(NOW.timestamp() * 1000))
        },
        NOW,
        150
    )


def plan(book, instrument, **changes):
    parameters = {
        "stop_loss": "102",
        "take_profit": "92"
    }

    parameters.update(changes)

    return plan_short(
        book, instrument, **parameters
    )


def test_standard_short(book, instrument):
    result = plan(book, instrument)

    assert result["direction"] == "SHORT"
    assert result["strategy"] == "BANK-003"
    assert result["execution"] == "PAPER"
    assert result["execution_ready"] is False
    assert result["risk_budget"] == D("0.5")
    assert result["estimated_loss"] <= D("0.5")
    assert result["risk_pct"] <= D("0.5")
    assert result["net_reward_risk"] >= D("2")
    assert result["reserved_capital"] <= D("100")


def test_sell_side_execution(book, instrument):
    result = plan(book, instrument)

    fill = simulate_fill(
        book,
        instrument,
        result["contracts"],
        side="SELL"
    )

    assert result["entry_price"] == fill.average_price
    assert result["entry_notional"] == fill.notional
    assert result["entry_fee"] == fill.fee


def test_exact_pnl(book, instrument):
    result = plan(book, instrument)

    quantity = result["base_quantity"]
    entry = result["entry_notional"]
    fee = result["entry_fee"]

    stop_cost = quantity * result["modeled_stop_fill"]
    target_cost = quantity * result["modeled_target_fill"]

    loss = stop_cost * D("1.0006") - entry + fee
    profit = entry - fee - target_cost * D("1.0006")

    assert result["estimated_loss"] == loss
    assert result["estimated_profit"] == profit
    assert result["net_reward_risk"] == profit / loss


def test_adverse_exit_rounding(book, instrument):
    result = plan(book, instrument)

    assert result["modeled_stop_fill"] == D("102.06")
    assert result["modeled_target_fill"] == D("92.05")


def test_portfolio_risk(book, instrument):
    result = plan(
        book, instrument,
        open_risk="0.8",
        open_positions=1
    )

    assert result["risk_budget"] == D("0.2")
    assert result["portfolio_risk_after"] <= D("1")


def test_daily_risk(book, instrument):
    result = plan(
        book, instrument,
        daily_realized_pnl="-1.7",
        open_risk="0.1",
        open_positions=1
    )

    assert result["risk_budget"] == D("0.2")
    assert result["daily_risk_remaining"] >= 0


def test_capital_limit(book, instrument):
    result = plan(
        book, instrument,
        available_capital="5"
    )

    assert result["reserved_capital"] <= D("5")


def test_contract_alignment(book, instrument):
    result = plan(book, instrument)

    assert result["contracts"] % instrument.lot_size == 0


def test_book_not_mutated(book, instrument):
    original = book.to_dict()

    plan(book, instrument)

    assert book.to_dict() == original


@pytest.mark.parametrize("changes", [
    {"daily_realized_pnl": "-2"},
    {"open_risk": "1"},
    {"open_positions": 2},
    {"open_positions": -1},
    {"open_positions": True},
    {"open_risk": "-1"},
    {"open_risk": "NaN"},
    {"available_capital": "101"},
    {"available_capital": "0.01"},
    {"stop_loss": "99"},
    {"take_profit": "101"},
    {"take_profit": "99"},
    {"stop_loss": "NaN"},
    {"take_profit": "0"},
])
def test_rejected_setups(book, instrument, changes):
    with pytest.raises(ValueError):
        plan(book, instrument, **changes)


def test_symbol_mismatch(book, instrument):
    wrong = replace(instrument, symbol="OTHER-USDT")

    with pytest.raises(ValueError):
        plan(book, wrong)


def test_insufficient_depth(book, instrument):
    shallow = replace(book, bids=((99.90, 0.001),))

    with pytest.raises(ValueError):
        plan(shallow, instrument)


@pytest.mark.parametrize("capital", ["5", "10", "100"])
@pytest.mark.parametrize("reserved", ["0", "0.8"])
def test_binary_search_against_exhaustive(
    book, instrument, capital, reserved
):
    result = plan(
        book, instrument,
        available_capital=capital,
        open_risk=reserved
    )

    valid = []

    for i in range(1, 81):
        contracts = D(i) * instrument.lot_size

        fill = simulate_fill(
            book, instrument, contracts, side="SELL"
        )

        stop = fill.base_quantity * D("102.06")
        target = fill.base_quantity * D("92.05")

        loss = (
            stop * D("1.0006")
            - fill.notional + fill.fee
        )

        profit = (
            fill.notional - fill.fee
            - target * D("1.0006")
        )

        if (
            loss > 0
            and loss <= min(
                D("0.5"),
                D("1") - D(reserved)
            )
            and profit / loss >= D("2")
            and fill.notional + fill.fee <= D(capital)
        ):
            valid.append(contracts)

    assert valid
    assert result["contracts"] == max(valid)
