import json
from contextlib import nullcontext

import pandas as pd

from app.execution.forward_portfolio import (
    portfolio_transaction,
    portfolio_status
)
from app.execution.forward_signals import (
    register_signal_batch,
    expire_pending_signals
)
from app.execution.forward_entry import (
    execute_entry,
    EntryAuthorizationRevoked
)
from app.execution.forward_exit import execute_exit
from app.execution.orderbook import fetch_orderbook
from app.execution.instruments import fetch_instruments

STRATEGY = "BANK-001"


def read_queue(path=None):

    with portfolio_transaction(path) as conn:

        positions = [
            dict(row) for row in conn.execute("""
                SELECT id, symbol, strategy
                FROM positions
                WHERE status='OPEN'
                ORDER BY id
            """).fetchall()
        ]

        signals = [
            dict(row) for row in conn.execute("""
                SELECT id, symbol, strategy
                FROM signals
                WHERE status='PENDING'
                  AND strategy=?
                ORDER BY decision_time, id
            """, (STRATEGY,)).fetchall()
        ]

    return positions, signals


def record_failure(
    event_type, row, exc, path=None
):

    timestamp = pd.Timestamp.now(
        tz="UTC"
    ).isoformat()

    payload = json.dumps({
        "execution": "PAPER",
        "error_type": type(exc).__name__,
        "error": str(exc),
        "retryable": True
    })

    signal_id = (
        row["id"]
        if event_type == "ENTRY_ATTEMPT_FAILED"
        else None
    )

    position_id = (
        row["id"]
        if event_type == "EXIT_ATTEMPT_FAILED"
        else None
    )

    with portfolio_transaction(path) as conn:

        conn.execute("""
            INSERT INTO execution_events (
                created_at,
                event_type,
                signal_id,
                position_id,
                symbol,
                payload
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            timestamp,
            event_type,
            signal_id,
            position_id,
            row["symbol"],
            payload
        ))


def ingest_discovery(payload, path=None, now=None):

    if payload.get("execution") != "PAPER":
        raise ValueError("Paper discovery required")

    if payload.get("strategy") != STRATEGY:
        raise ValueError("Unsupported discovery strategy")

    if payload.get("errors"):
        raise RuntimeError("Discovery contains errors")

    if payload.get("markets_evaluated", 0) <= 0:
        raise RuntimeError("No markets evaluated")

    qualified = [
        row for row in payload["results"]
        if row["status"] == "QUALIFIED"
    ]

    if any(
        row.get("strategy") != STRATEGY
        or row.get("execution") != "PAPER"
        for row in qualified
    ):
        raise ValueError("Invalid discovery signal")

    return register_signal_batch(qualified, path, now)


def execution_cycle(
    path=None,
    entries_allowed=False,
    book_loader=None,
    instrument_loader=None,
    now=None
):

    book_loader = book_loader or fetch_orderbook
    instrument_loader = (
        instrument_loader or fetch_instruments
    )

    def entry_permitted():
        return bool(
            entries_allowed()
            if callable(entries_allowed)
            else entries_allowed
        )

    summary = {
        "execution": "PAPER",
        "opened": [],
        "closed": [],
        "expired": [],
        "errors": [],
        "entries_allowed": False
    }

    positions, _ = read_queue(path)

    # Existing positions always receive priority.

    for row in positions:

        try:

            instrument = instrument_loader(
                [row["symbol"]]
            )[row["symbol"]]

            book = book_loader(row["symbol"])

            result = execute_exit(
                row["id"],
                book,
                instrument,
                path,
                now
            )

            if result["status"] == "CLOSED":
                summary["closed"].append(result)

        except Exception as exc:

            record_failure(
                "EXIT_ATTEMPT_FAILED",
                row, exc, path
            )

            summary["errors"].append({
                "phase": "EXIT",
                "symbol": row["symbol"],
                "error": str(exc)
            })

    summary["expired"] = expire_pending_signals(
        path, now
    )

    if summary["errors"] or not entry_permitted():

        summary["portfolio"] = portfolio_status(
            path, now
        )

        return summary

    _, pending = read_queue(path)

    for row in pending:

        if not entry_permitted():
            break

        state = portfolio_status(path, now)

        if not state["entries_allowed"]:
            break

        if row["symbol"] in state["open_symbols"]:
            continue

        try:

            instrument = instrument_loader(
                [row["symbol"]]
            )[row["symbol"]]

            book = book_loader(row["symbol"])

            if not entry_permitted():
                break

            transaction_lock = getattr(
                entries_allowed,
                "transaction_lock",
                None
            )

            with (
                transaction_lock
                if transaction_lock is not None
                else nullcontext()
            ):

                if not entry_permitted():
                    break

                result = execute_entry(
                    row["id"],
                    book,
                    instrument,
                    path,
                    now,
                    authorization=entry_permitted
                )

            summary["opened"].append(result)

        except EntryAuthorizationRevoked:
            break

        except Exception as exc:

            record_failure(
                "ENTRY_ATTEMPT_FAILED",
                row, exc, path
            )

            summary["errors"].append({
                "phase": "ENTRY",
                "symbol": row["symbol"],
                "error": str(exc)
            })

            break

    summary["portfolio"] = portfolio_status(
        path, now
    )

    summary["entries_allowed"] = (
        entry_permitted()
        and not summary["errors"]
        and summary["portfolio"]["entries_allowed"]
    )

    return summary
