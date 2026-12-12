from app.execution.trading_config import CONFIG

import json

from app.execution.network_incidents import recover_incident

import pandas as pd

from dataclasses import asdict
from decimal import Decimal as D

from app.execution.forward_portfolio import (
    portfolio_transaction,
    account_snapshot
)
from app.execution.forward_risk import (
    FEE_RATE,
    DAILY_LOSS_LIMIT
)
from app.execution.fills import simulate_fill
from app.execution.freshness import (
    utc_timestamp,
    validate_execution_snapshot
)

MAX_HOLD_MINUTES = CONFIG.max_hold_minutes


from app.execution.forward_recovery import latch_exit_trigger


def execute_exit(
    position_id,
    book,
    instrument,
    path=None,
    now=None
):

    latch_exit_trigger(
        position_id, book, instrument, path, now
    )

    def clock():
        return utc_timestamp(
            now if now is not None
            else pd.Timestamp.now(tz="UTC")
        )

    with portfolio_transaction(path) as conn:

        current = clock()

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

        entry_time = utc_timestamp(position["entry_time"])

        validate_execution_snapshot(
            book, entry_time, current
        )

        bid = D(str(book.bid))
        stop = D(position["stop_loss"])
        target = D(position["take_profit"])

        duration = (
            current - entry_time
        ).total_seconds() / 60

        trigger = conn.execute(
            """
            SELECT payload FROM execution_events
            WHERE position_id=?
              AND event_type='EXIT_TRIGGERED'
            ORDER BY id LIMIT 1
            """,
            (position_id,)
        ).fetchone()

        if not trigger:
            recover_incident(
                conn,
                position_id,
                {"status": "OPEN"},
                current
            )

            return {
                "execution": "PAPER",
                "status": "OPEN",
                "position_id": position_id,
                "reason": "NO_EXIT_TRIGGER",
                "duration_minutes": duration
            }

        trigger_payload = json.loads(trigger["payload"])
        reason = trigger_payload["reason"]

        state = account_snapshot(conn, current)

        fill = simulate_fill(
            book,
            instrument,
            D(position["contracts"]),
            side="SELL",
            fee_rate=FEE_RATE
        )

        if fill.base_quantity != D(position["base_quantity"]):
            raise RuntimeError("Exit quantity mismatch")

        proceeds = fill.notional - fill.fee

        pnl = proceeds - D(position["entry_cost"])

        balance = state["balance"] + pnl
        realized = state["realized_pnl"] + pnl

        current = clock()

        freshness = validate_execution_snapshot(
            book, entry_time, current
        )

        if current.date().isoformat() != state["utc_date"]:
            raise ValueError("UTC accounting day changed")

        daily_pnl = state["daily_realized_pnl"] + pnl

        daily_limit = (
            state["initial_capital"] * DAILY_LOSS_LIMIT
        )

        halted = (
            state["daily_halted"]
            or daily_pnl <= -daily_limit
        )

        daily = conn.execute("""
            SELECT halt_reason FROM daily_risk
            WHERE utc_date=?
        """, (state["utc_date"],)).fetchone()

        halt_reason = (
            daily["halt_reason"]
            if daily and daily["halt_reason"]
            else "DAILY_LOSS_LIMIT"
            if halted
            else None
        )

        payload = json.dumps({
            "execution": "PAPER",
            "model": "FORWARD_ORDERBOOK_PAPER",
            "reason": reason,
            "trigger_bid": trigger_payload["trigger_bid"],
            "execution_bid": bid,
            "trigger": trigger_payload,
            "fill": fill.to_dict(),
            "freshness": freshness,
            "orderbook": book.to_dict(),
            "instrument": asdict(instrument),
            "entry_cost": position["entry_cost"],
            "net_proceeds": proceeds,
            "realized_pnl": pnl,
            "duration_minutes": (
                current - entry_time
            ).total_seconds() / 60
        }, default=str, allow_nan=False)

        updated = conn.execute("""
            UPDATE positions
            SET status='CLOSED',
                exit_time=?,
                exit_price=?,
                exit_fee=?,
                realized_pnl=?,
                exit_reason=?,
                exit_payload=?
            WHERE id=? AND status='OPEN'
        """, (
            current.isoformat(),
            str(fill.average_price),
            str(fill.fee),
            str(pnl),
            reason,
            payload,
            position_id
        ))

        if updated.rowcount != 1:
            raise RuntimeError("Position transition failed")

        conn.execute("""
            UPDATE account
            SET balance=?,
                realized_pnl=?,
                updated_at=?
            WHERE id=1
        """, (
            str(balance),
            str(realized),
            current.isoformat()
        ))

        conn.execute("""
            INSERT INTO daily_risk (
                utc_date,
                realized_pnl,
                halted,
                halt_reason,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(utc_date) DO UPDATE SET
                realized_pnl=excluded.realized_pnl,
                halted=excluded.halted,
                halt_reason=excluded.halt_reason,
                updated_at=excluded.updated_at
        """, (
            state["utc_date"],
            str(daily_pnl),
            int(halted),
            halt_reason,
            current.isoformat()
        ))

        conn.execute("""
            INSERT INTO execution_events (
                created_at,
                event_type,
                signal_id,
                position_id,
                symbol,
                payload
            )
            VALUES (?, 'POSITION_CLOSED', ?, ?, ?, ?)
        """, (
            current.isoformat(),
            position["signal_id"],
            position_id,
            position["symbol"],
            payload
        ))

        if halted and not state["daily_halted"]:

            conn.execute("""
                INSERT INTO execution_events (
                    created_at,
                    event_type,
                    position_id,
                    symbol,
                    payload
                )
                VALUES (?, 'DAILY_RISK_HALTED', ?, ?, ?)
            """, (
                current.isoformat(),
                position_id,
                position["symbol"],
                json.dumps({
                    "daily_realized_pnl": str(daily_pnl),
                    "daily_loss_limit": str(daily_limit),
                    "reason": halt_reason
                })
            ))

        recover_incident(
            conn,
            position_id,
            {
                "status": "CLOSED",
                "exit_reason": reason,
                "exit_price": fill.average_price,
                "realized_pnl": pnl
            },
            current
        )

        after = account_snapshot(conn, current)

        return {
            "execution": "PAPER",
            "status": "CLOSED",
            "position_id": position_id,
            "symbol": position["symbol"],
            "exit_reason": reason,
            "exit_time": current.isoformat(),
            "exit_price": fill.average_price,
            "exit_fee": fill.fee,
            "realized_pnl": pnl,
            "portfolio": after
        }
