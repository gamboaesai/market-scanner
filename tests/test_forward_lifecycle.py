from decimal import Decimal

from test_forward_exit import db, instrument, make_book
from test_forward_cycle import signal_row, discovery

from app.execution.forward_cycle import (
    ingest_discovery,
    execution_cycle
)
from app.execution.forward_portfolio import portfolio_status
from app.execution.forward_database import connect

ENTRY = "2026-12-08T23:05:00Z"
EXIT = "2026-12-08T23:06:00Z"


def test_complete_trade_lifecycle(db, instrument):

    # 1. Register a qualified trading opportunity.
    signals = ingest_discovery(
        discovery([signal_row()]),
        db,
        "2026-12-08T23:04:01Z"
    )

    assert len(signals) == 1
    assert signals[0]["status"] == "PENDING"

    # 2. Open a simulated position.
    entry = execution_cycle(
        path=db,
        entries_allowed=True,
        book_loader=lambda symbol: make_book(
            "99.99", now=ENTRY, symbol=symbol
        ),
        instrument_loader=lambda symbols: {
            symbol: instrument for symbol in symbols
        },
        now=ENTRY
    )

    assert entry["errors"] == []
    assert len(entry["opened"]) == 1

    state = portfolio_status(db, ENTRY)

    assert state["open_positions"] == 1
    assert state["allocated_capital"] > 0
    assert state["open_risk"] > 0
    assert state["open_risk"] <= Decimal("5")

    print("\n=== POSITION OPENED ===")
    print(f"Reserved capital: {state['allocated_capital']}")
    print(f"Reserved risk: {state['open_risk']}")

    # 3. Simulate price reaching the profit target.
    exit_result = execution_cycle(
        path=db,
        entries_allowed=False,
        book_loader=lambda symbol: make_book(
            "106", now=EXIT, symbol=symbol
        ),
        instrument_loader=lambda symbols: {
            symbol: instrument for symbol in symbols
        },
        now=EXIT
    )

    assert exit_result["errors"] == []
    assert len(exit_result["closed"]) == 1

    # 4. Reconcile the account.
    final = portfolio_status(db, EXIT)

    assert final["open_positions"] == 0
    assert final["allocated_capital"] == 0
    assert final["open_risk"] == 0
    assert final["realized_pnl"] > 0

    assert final["balance"] == (
        final["initial_capital"]
        + final["realized_pnl"]
    )

    # 5. Verify the permanent audit trail.
    conn = connect(db)

    try:
        signal = conn.execute(
            "SELECT status FROM signals"
        ).fetchone()

        position = conn.execute(
            "SELECT status, exit_reason FROM positions"
        ).fetchone()

        events = [
            row["event_type"]
            for row in conn.execute(
                "SELECT event_type FROM execution_events ORDER BY id"
            )
        ]

        assert signal["status"] == "FILLED"
        assert position["status"] == "CLOSED"
        assert position["exit_reason"] == "TAKE_PROFIT"

        assert events == [
            "SIGNAL_PENDING",
            "POSITION_OPENED",
            "EXIT_TRIGGERED",
            "POSITION_CLOSED"
        ]

        assert conn.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0] == "ok"

        assert conn.execute(
            "PRAGMA foreign_key_check"
        ).fetchall() == []

    finally:
        conn.close()

    print("\n=== POSITION CLOSED ===")
    print(f"Starting balance: {final['initial_capital']}")
    print(f"Realized profit: {final['realized_pnl']}")
    print(f"Ending balance: {final['balance']}")
    print(f"Open positions: {final['open_positions']}")
    print("Database integrity: OK")

    print("\n=== AUDIT TRAIL ===")
    for event in events:
        print(event)
