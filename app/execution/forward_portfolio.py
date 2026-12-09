import json

from contextlib import contextmanager
from decimal import Decimal

import pandas as pd

from app.execution.forward_database import connect
from app.execution.forward_risk import (
    RISK_PER_TRADE,
    MAX_PORTFOLIO_RISK,
    DAILY_LOSS_LIMIT,
    MAX_POSITIONS
)

D = Decimal


def decimal_value(value):

    number = D(str(value))

    if not number.is_finite():
        raise ValueError("Non-finite accounting value")

    return number


@contextmanager
def portfolio_transaction(path=None):

    conn = connect(path)

    try:

        conn.execute("BEGIN IMMEDIATE")

        yield conn

        conn.commit()

    except BaseException:

        conn.rollback()
        raise

    finally:

        conn.close()


def account_snapshot(conn, now=None):

    if not conn.in_transaction:
        raise RuntimeError("Active transaction required")

    current = pd.Timestamp(
        now if now is not None
        else pd.Timestamp.now(tz="UTC")
    )

    if pd.isna(current) or current.tzinfo is None:
        raise ValueError("Invalid accounting timestamp")

    current = current.tz_convert("UTC")
    today = current.date().isoformat()

    account = conn.execute("""
        SELECT * FROM account WHERE id=1
    """).fetchone()

    if account is None:
        raise RuntimeError("Missing paper account")

    initial = decimal_value(account["initial_capital"])
    balance = decimal_value(account["balance"])
    realized = decimal_value(account["realized_pnl"])

    if initial <= 0:
        raise RuntimeError("Invalid initial capital")

    if balance != initial + realized:
        raise RuntimeError("Account reconciliation failed")

    positions = conn.execute("""
        SELECT symbol, entry_cost, reserved_risk
        FROM positions
        WHERE status='OPEN'
    """).fetchall()

    allocated = D("0")
    reserved = D("0")

    for position in positions:

        cost = decimal_value(position["entry_cost"])
        risk = decimal_value(position["reserved_risk"])

        if cost <= 0 or risk <= 0:
            raise RuntimeError("Invalid position accounting")

        allocated += cost
        reserved += risk

    available = balance - allocated

    daily = conn.execute("""
        SELECT realized_pnl, halted, halt_reason
        FROM daily_risk
        WHERE utc_date=?
    """, (today,)).fetchone()

    daily_pnl = (
        decimal_value(daily["realized_pnl"])
        if daily else D("0")
    )

    daily_limit = initial * DAILY_LOSS_LIMIT

    halted = bool(daily["halted"]) if daily else False

    daily_remaining = max(
        D("0"),
        daily_limit + min(daily_pnl, D("0")) - reserved
    )

    portfolio_remaining = max(
        D("0"),
        balance * MAX_PORTFOLIO_RISK - reserved
    )

    trade_budget = max(
        D("0"),
        min(
            balance * RISK_PER_TRADE,
            portfolio_remaining,
            daily_remaining
        )
    )

    capacity = max(0, MAX_POSITIONS - len(positions))

    entries_allowed = (
        not halted
        and available > 0
        and trade_budget > 0
        and capacity > 0
    )

    return {
        "execution": "PAPER",
        "timestamp": current.isoformat(),
        "utc_date": today,
        "initial_capital": initial,
        "balance": balance,
        "realized_pnl": realized,
        "allocated_capital": allocated,
        "available_capital": available,
        "open_risk": reserved,
        "open_positions": len(positions),
        "open_symbols": [
            row["symbol"] for row in positions
        ],
        "remaining_positions": capacity,
        "daily_realized_pnl": daily_pnl,
        "daily_loss_limit": daily_limit,
        "daily_risk_remaining": daily_remaining,
        "portfolio_risk_remaining": portfolio_remaining,
        "next_trade_risk_budget": (
            trade_budget if entries_allowed else D("0")
        ),
        "daily_halted": halted,
        "entries_allowed": entries_allowed
    }


def portfolio_status(path=None, now=None):

    conn = connect(path)

    try:

        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")

        return account_snapshot(conn, now)

    finally:

        conn.close()


if __name__ == "__main__":

    print(json.dumps(
        portfolio_status(),
        indent=2,
        default=str
    ))
