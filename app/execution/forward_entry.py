import json

import pandas as pd

from dataclasses import asdict
from decimal import Decimal

from app.execution.forward_portfolio import (
    portfolio_transaction,
    account_snapshot
)
from app.execution.forward_risk import plan_long
from app.execution.freshness import (
    utc_timestamp,
    validate_execution_snapshot
)


class EntryAuthorizationRevoked(RuntimeError):
    pass


def execute_entry(
    signal_id,
    book,
    instrument,
    path=None,
    now=None,
    authorization=None,
    enabled_strategies=("BANK-001",)
):

    from app.execution.forward_signals import SUPPORTED_STRATEGIES

    enabled_strategies = frozenset(enabled_strategies)

    if not enabled_strategies <= SUPPORTED_STRATEGIES:
        raise ValueError("Unsupported execution strategy")

    def require_authorization():
        if authorization is not None and not authorization():
            raise EntryAuthorizationRevoked(
                "Entry authorization revoked"
            )

    def clock():
        return utc_timestamp(
            now if now is not None
            else pd.Timestamp.now(tz="UTC")
        )

    with portfolio_transaction(path) as conn:

        from app.execution.automation_control import (
            control_snapshot
        )

        if not control_snapshot(conn)["entries_enabled"]:
            raise EntryAuthorizationRevoked(
                "Automation paused or locked"
            )


        require_authorization()

        current = clock()

        signal = conn.execute("""
            SELECT * FROM signals WHERE id=?
        """, (signal_id,)).fetchone()

        if signal is None:
            raise ValueError("Unknown signal")

        if signal["strategy"] not in enabled_strategies:
            raise ValueError("Strategy not enabled for this account")

        if signal["status"] != "PENDING":
            raise ValueError("Signal is not pending")

        if signal["symbol"] != book.symbol:
            raise ValueError("Signal and book mismatch")

        if signal["symbol"] != instrument.symbol:
            raise ValueError("Signal and instrument mismatch")

        recorded = utc_timestamp(signal["recorded_at"])
        decision = utc_timestamp(signal["decision_time"])
        expires = utc_timestamp(signal["expires_at"])

        if not decision <= recorded <= current:
            raise ValueError("Invalid signal chronology")

        if current >= expires:
            raise ValueError("Signal expired")

        validate_execution_snapshot(
            book, recorded, current
        )

        state = account_snapshot(conn, current)

        if not state["entries_allowed"]:
            raise ValueError("Portfolio entries disabled")

        if signal["symbol"] in state["open_symbols"]:
            raise ValueError("Symbol already has an open position")

        plan = plan_long(
            book=book,
            instrument=instrument,
            stop_loss=signal["stop_loss"],
            take_profit=signal["take_profit"],
            balance=state["balance"],
            available_capital=state["available_capital"],
            open_risk=state["open_risk"],
            daily_realized_pnl=state["daily_realized_pnl"],
            initial_capital=state["initial_capital"],
            open_positions=state["open_positions"]
        )

        if plan["entry_cost"] > state["available_capital"]:
            raise RuntimeError("Capital reservation violation")

        if plan["estimated_loss"] > state["next_trade_risk_budget"]:
            raise RuntimeError("Risk reservation violation")

        current = clock()

        if current >= expires:
            raise ValueError("Signal expired during planning")

        freshness = validate_execution_snapshot(
            book, recorded, current
        )

        if current.date().isoformat() != state["utc_date"]:
            raise ValueError("UTC accounting day changed")

        payload = json.dumps({
            "execution": "PAPER",
            "model": "FORWARD_ORDERBOOK_PAPER",
            "plan": plan,
            "freshness": freshness,
            "orderbook": book.to_dict(),
            "instrument": asdict(instrument)
        }, default=str, allow_nan=False)

        require_authorization()

        position_id = conn.execute("""
            INSERT INTO positions (
                signal_id,
                strategy,
                symbol,
                direction,
                contracts,
                base_quantity,
                contract_value,
                entry_price,
                entry_notional,
                entry_fee,
                entry_cost,
                stop_loss,
                take_profit,
                reserved_risk,
                entry_time,
                exchange_time,
                observed_at,
                status,
                entry_payload
            )
            VALUES (
                ?, ?, ?, 'LONG',
                ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?,
                'OPEN', ?
            )
        """, (
            signal_id,
            signal["strategy"],
            signal["symbol"],
            str(plan["contracts"]),
            str(plan["base_quantity"]),
            str(instrument.contract_value),
            str(plan["entry_price"]),
            str(plan["entry_notional"]),
            str(plan["entry_fee"]),
            str(plan["entry_cost"]),
            str(plan["stop_loss"]),
            str(plan["take_profit"]),
            str(plan["estimated_loss"]),
            current.isoformat(),
            freshness["exchange_time"],
            freshness["observed_at"],
            payload
        )).lastrowid

        updated = conn.execute("""
            UPDATE signals
            SET status='FILLED', reason=NULL
            WHERE id=? AND status='PENDING'
        """, (signal_id,))

        if updated.rowcount != 1:
            raise RuntimeError("Signal transition failed")

        conn.execute("""
            INSERT INTO execution_events (
                created_at,
                event_type,
                signal_id,
                position_id,
                symbol,
                payload
            )
            VALUES (?, 'POSITION_OPENED', ?, ?, ?, ?)
        """, (
            current.isoformat(),
            signal_id,
            position_id,
            signal["symbol"],
            payload
        ))

        after = account_snapshot(conn, current)

        if after["available_capital"] < Decimal("0"):
            raise RuntimeError("Negative available capital")

        require_authorization()

        return {
            "execution": "PAPER",
            "status": "OPEN",
            "position_id": position_id,
            "signal_id": signal_id,
            "symbol": signal["symbol"],
            "entry_time": current.isoformat(),
            "plan": plan,
            "portfolio": after
        }
