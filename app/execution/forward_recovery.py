from app.execution.trading_config import CONFIG

import json

import pandas as pd

from decimal import Decimal as D

from app.execution.forward_portfolio import portfolio_transaction
from app.execution.freshness import (
    utc_timestamp,
    validate_execution_snapshot
)

MAX_HOLD_MINUTES = CONFIG.max_hold_minutes


def latch_exit_trigger(
    position_id, book, instrument,
    path=None, now=None
):

    with portfolio_transaction(path) as conn:

        current = utc_timestamp(
            now if now is not None
            else pd.Timestamp.now(tz="UTC")
        )

        position = conn.execute("""
            SELECT * FROM positions WHERE id=?
        """, (position_id,)).fetchone()

        if position is None:
            raise ValueError("Unknown position")

        if position["status"] != "OPEN":
            raise ValueError("Position is not open")

        if position["symbol"] != book.symbol:
            raise ValueError("Position and book mismatch")

        if position["symbol"] != instrument.symbol:
            raise ValueError("Position and instrument mismatch")

        if D(position["contract_value"]) != instrument.contract_value:
            raise ValueError("Contract specification changed")

        entry = utc_timestamp(position["entry_time"])

        freshness = validate_execution_snapshot(
            book, entry, current
        )

        if (
            utc_timestamp(book.observed_at) <= entry
            or utc_timestamp(book.exchange_time) <= entry
        ):
            raise ValueError("Exit snapshot must follow entry")

        existing = conn.execute("""
            SELECT payload
            FROM execution_events
            WHERE position_id=?
              AND event_type='EXIT_TRIGGERED'
            ORDER BY id
            LIMIT 1
        """, (position_id,)).fetchone()

        if existing:
            return json.loads(existing["payload"])["reason"]

        bid = D(str(book.bid))

        duration = (
            current - entry
        ).total_seconds() / 60

        if bid <= D(position["stop_loss"]):
            reason = "STOP_LOSS"

        elif bid >= D(position["take_profit"]):
            reason = "TAKE_PROFIT"

        elif utc_timestamp(book.observed_at) >= (
            entry + pd.Timedelta(minutes=MAX_HOLD_MINUTES)
        ):
            reason = "TIME_EXIT"

        else:
            return None

        payload = json.dumps({
            "execution": "PAPER",
            "reason": reason,
            "trigger_bid": str(bid),
            "triggered_at": current.isoformat(),
            "freshness": freshness,
            "orderbook": book.to_dict()
        }, default=str, allow_nan=False)

        conn.execute("""
            INSERT INTO execution_events (
                created_at,
                event_type,
                signal_id,
                position_id,
                symbol,
                payload
            )
            VALUES (?, 'EXIT_TRIGGERED', ?, ?, ?, ?)
        """, (
            current.isoformat(),
            position["signal_id"],
            position_id,
            position["symbol"],
            payload
        ))

        return reason
