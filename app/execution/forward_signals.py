import json
import re

import pandas as pd

from app.execution.freshness import utc_timestamp
from app.execution.instruments import positive_decimal
from app.execution.forward_portfolio import portfolio_transaction

SIGNAL_TTL_SECONDS = 600
SUPPORTED_STRATEGIES = {"BANK-001", "BANK-002"}


def _register_signal(conn, signal, now=None):

    strategy = signal["strategy"]
    symbol = signal["symbol"]

    if strategy not in SUPPORTED_STRATEGIES:
        raise ValueError("Unsupported strategy")

    if not re.fullmatch(r"[A-Z0-9]+-USDT", symbol):
        raise ValueError("Invalid symbol")

    if signal.get("execution") != "PAPER":
        raise ValueError("Paper execution required")

    if signal.get("direction") != "LONG":
        raise ValueError("Unsupported direction")

    if signal.get("status") != "QUALIFIED":
        raise ValueError("Signal is not qualified")

    decision = utc_timestamp(signal["decision_time"])

    trade = signal["trade"]

    stop = positive_decimal(trade["stop_loss"])
    target = positive_decimal(trade["take_profit"])
    price = positive_decimal(signal["price"])

    if not stop < price < target:
        raise ValueError("Invalid signal structure")

    expires = decision + pd.Timedelta(
        seconds=SIGNAL_TTL_SECONDS
    )

    payload = json.dumps(
        signal, default=str, allow_nan=False
    )


    current = utc_timestamp(
        now if now is not None
        else pd.Timestamp.now(tz="UTC")
    )

    if decision > current:
        raise ValueError("Future signal")

    existing = conn.execute("""
        SELECT id, status
        FROM signals
        WHERE strategy=?
          AND symbol=?
          AND decision_time=?
    """, (
        strategy,
        symbol,
        decision.isoformat()
    )).fetchone()

    if existing:

        return {
            "signal_id": existing["id"],
            "status": existing["status"],
            "duplicate": True,
            "execution": "PAPER"
        }

    status = (
        "EXPIRED"
        if current >= expires
        else "PENDING"
    )

    reason = (
        "SIGNAL_TOO_OLD"
        if status == "EXPIRED"
        else None
    )

    signal_id = conn.execute("""
        INSERT INTO signals (
            strategy, symbol, decision_time,
            recorded_at, expires_at,
            stop_loss, take_profit,
            status, reason, payload
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        strategy,
        symbol,
        decision.isoformat(),
        current.isoformat(),
        expires.isoformat(),
        str(stop),
        str(target),
        status,
        reason,
        payload
    )).lastrowid

    conn.execute("""
        INSERT INTO execution_events (
            created_at, event_type,
            signal_id, symbol, payload
        )
        VALUES (?, ?, ?, ?, ?)
    """, (
        current.isoformat(),
        "SIGNAL_" + status,
        signal_id,
        symbol,
        payload
    ))

    return {
        "signal_id": signal_id,
        "symbol": symbol,
        "status": status,
        "duplicate": False,
        "recorded_at": current.isoformat(),
        "expires_at": expires.isoformat(),
        "execution": "PAPER"
    }



def register_signal(signal, path=None, now=None):

    with portfolio_transaction(path) as conn:
        return _register_signal(conn, signal, now)


def register_signal_batch(signals, path=None, now=None):

    with portfolio_transaction(path) as conn:

        current = utc_timestamp(
            now if now is not None
            else pd.Timestamp.now(tz="UTC")
        )

        return [
            _register_signal(conn, signal, current)
            for signal in signals
        ]


def expire_pending_signals(path=None, now=None):

    expired = []

    with portfolio_transaction(path) as conn:

        current = utc_timestamp(
            now if now is not None
            else pd.Timestamp.now(tz="UTC")
        )

        rows = conn.execute("""
            SELECT id, symbol, expires_at
            FROM signals
            WHERE status='PENDING'
        """).fetchall()

        for row in rows:

            if current < utc_timestamp(row["expires_at"]):
                continue

            conn.execute("""
                UPDATE signals
                SET status='EXPIRED',
                    reason='SIGNAL_TOO_OLD'
                WHERE id=? AND status='PENDING'
            """, (row["id"],))

            conn.execute("""
                INSERT INTO execution_events (
                    created_at, event_type,
                    signal_id, symbol, payload
                )
                VALUES (?, 'SIGNAL_EXPIRED', ?, ?, ?)
            """, (
                current.isoformat(),
                row["id"],
                row["symbol"],
                json.dumps({
                    "reason": "SIGNAL_TOO_OLD"
                })
            ))

            expired.append(row["id"])

    return expired
