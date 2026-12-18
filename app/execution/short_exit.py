"""
BANK-003 short exit simulation.

Pure calculation module.
No database mutation or live order submission.
"""

from decimal import Decimal as D

import pandas as pd

from app.execution.fills import simulate_fill
from app.execution.instruments import positive_decimal
from app.execution.freshness import (
    utc_timestamp,
    validate_execution_snapshot
)
from app.execution.forward_risk import FEE_RATE
from app.execution.trading_config import CONFIG


def evaluate_short_exit(
    position, book, instrument, now=None
):
    if position["direction"] != "SHORT":
        raise ValueError("Expected short position")

    if position["status"] != "OPEN":
        raise ValueError("Position is not open")

    if not (
        position["symbol"]
        == book.symbol
        == instrument.symbol
    ):
        raise ValueError("Instrument mismatch")

    if D(position["contract_value"]) != instrument.contract_value:
        raise ValueError("Contract specification changed")

    current = utc_timestamp(
        now if now is not None
        else pd.Timestamp.now(tz="UTC")
    )

    entry = utc_timestamp(position["entry_time"])

    freshness = validate_execution_snapshot(
        book, entry, current
    )

    if (
        utc_timestamp(book.observed_at) <= entry
        or utc_timestamp(book.exchange_time) <= entry
    ):
        raise ValueError("Exit snapshot must follow entry")

    ask = positive_decimal(book.ask)
    stop = positive_decimal(position["stop_loss"])
    target = positive_decimal(position["take_profit"])

    if target >= stop:
        raise ValueError("Invalid short exit structure")

    duration = (
        current - entry
    ).total_seconds() / 60

    reason = position.get("latched_exit_reason")

    if reason is not None:
        if reason not in (
            "STOP_LOSS", "TAKE_PROFIT", "TIME_EXIT"
        ):
            raise ValueError("Invalid latched exit reason")

    elif ask >= stop:
        reason = "STOP_LOSS"

    elif ask <= target:
        reason = "TAKE_PROFIT"

    elif utc_timestamp(book.observed_at) >= (
        entry + pd.Timedelta(
            minutes=CONFIG.max_hold_minutes
        )
    ):
        reason = "TIME_EXIT"

    else:
        return {
            "execution": "PAPER",
            "direction": "SHORT",
            "status": "OPEN",
            "reason": "NO_EXIT_TRIGGER",
            "duration_minutes": duration
        }

    fill = simulate_fill(
        book,
        instrument,
        position["contracts"],
        side="BUY",
        fee_rate=FEE_RATE
    )

    if fill.base_quantity != D(position["base_quantity"]):
        raise RuntimeError("Exit quantity mismatch")

    entry_notional = positive_decimal(
        position["entry_notional"]
    )

    entry_fee = D(position["entry_fee"])

    if not entry_fee.is_finite() or entry_fee < 0:
        raise ValueError("Invalid entry fee")

    exit_cost = fill.notional + fill.fee

    pnl = (
        entry_notional
        - entry_fee
        - exit_cost
    )

    risk = positive_decimal(
        position["reserved_risk"]
    )

    return {
        "execution": "PAPER",
        "strategy": "BANK-003",
        "direction": "SHORT",
        "status": "CLOSED",
        "simulation_only": True,
        "exit_reason": reason,
        "exit_time": current.isoformat(),
        "execution_ask": ask,
        "exit_price": fill.average_price,
        "exit_notional": fill.notional,
        "exit_fee": fill.fee,
        "exit_cost": exit_cost,
        "realized_pnl": pnl,
        "reserved_risk": risk,
        "realized_r": pnl / risk,
        "risk_overrun": max(D("0"), -pnl - risk),
        "duration_minutes": duration,
        "freshness": freshness,
        "fill": fill.to_dict()
    }
