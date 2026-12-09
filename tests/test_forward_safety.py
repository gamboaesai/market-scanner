import json
from dataclasses import replace

import pytest

from test_forward_exit import (
    db, instrument, position,
    make_book, NOW, ENTRY
)

from test_forward_cycle import (
    register, instruments_for
)

from app.execution.forward_cycle import execution_cycle
from app.execution.forward_exit import execute_exit
from app.execution.forward_database import connect


def test_exit_snapshot_equal_to_entry(
    db, position, instrument
):

    with pytest.raises(
        ValueError,
        match="Exit snapshot must follow entry"
    ):
        execute_exit(
            position["position_id"],
            make_book("98", ENTRY),
            instrument, db, ENTRY
        )


def test_time_exit_requires_post_deadline_quote(
    db, position, instrument
):

    result = execute_exit(
        position["position_id"],
        make_book("101", "2026-12-08T23:45:02Z"),
        instrument, db,
        "2026-12-08T23:45:03Z"
    )

    assert result["status"] == "OPEN"


def test_time_exit_at_deadline(
    db, position, instrument
):

    deadline = "2026-12-08T23:45:03Z"

    result = execute_exit(
        position["position_id"],
        make_book("101", deadline),
        instrument, db, deadline
    )

    assert result["status"] == "CLOSED"
    assert result["exit_reason"] == "TIME_EXIT"


def test_original_trigger_preserved(
    db, position, instrument
):

    with pytest.raises(ValueError, match="liquidity"):

        execute_exit(
            position["position_id"],
            make_book("98", depth=0.01),
            instrument, db, NOW
        )

    result = execute_exit(
        position["position_id"],
        make_book("101"),
        instrument, db, NOW
    )

    assert result["exit_reason"] == "STOP_LOSS"

    conn = connect(db)

    try:
        row = conn.execute("""
            SELECT exit_payload
            FROM positions
            WHERE id=?
        """, (position["position_id"],)).fetchone()

        payload = json.loads(row["exit_payload"])

        assert float(payload["trigger_bid"]) == 98
        assert float(payload["execution_bid"]) == 101
        assert payload["trigger"]["reason"] == "STOP_LOSS"

    finally:
        conn.close()


def test_dynamic_gate_initially_disabled(
    db, instrument
):

    register(db)

    result = execution_cycle(
        path=db,
        entries_allowed=lambda: False,
        instrument_loader=instruments_for(instrument),
        book_loader=lambda symbol: make_book("99.99"),
        now=NOW
    )

    assert result["opened"] == []
    assert result["entries_allowed"] is False


def test_gate_changes_during_book_fetch(
    db, instrument
):

    register(db)

    state = {"allowed": True}

    def loader(symbol):

        state["allowed"] = False

        return make_book("99.99", symbol=symbol)

    result = execution_cycle(
        path=db,
        entries_allowed=lambda: state["allowed"],
        instrument_loader=instruments_for(instrument),
        book_loader=loader,
        now=NOW
    )

    assert result["opened"] == []
    assert result["entries_allowed"] is False
    assert result["portfolio"]["open_positions"] == 0


def test_dynamic_gate_allows_healthy_entry(
    db, instrument
):

    register(db)

    result = execution_cycle(
        path=db,
        entries_allowed=lambda: True,
        instrument_loader=instruments_for(instrument),
        book_loader=lambda symbol: make_book(
            "99.99", symbol=symbol
        ),
        now=NOW
    )

    assert len(result["opened"]) == 1
    assert result["errors"] == []


def test_exit_remains_active_when_gate_disabled(
    db, position, instrument
):

    result = execution_cycle(
        path=db,
        entries_allowed=lambda: False,
        instrument_loader=instruments_for(instrument),
        book_loader=lambda symbol: make_book(
            "98", symbol=symbol
        ),
        now=NOW
    )

    assert len(result["closed"]) == 1
    assert result["opened"] == []
    assert result["entries_allowed"] is False


def test_exit_requires_persistent_event(
    db, position, instrument
):

    result = execute_exit(
        position["position_id"],
        make_book("106"),
        instrument, db, NOW
    )

    assert result["status"] == "CLOSED"

    conn = connect(db)

    try:
        events = conn.execute("""
            SELECT event_type
            FROM execution_events
            WHERE position_id=?
            ORDER BY id
        """, (position["position_id"],)).fetchall()

        types = [row["event_type"] for row in events]

        assert types.index("EXIT_TRIGGERED") < (
            types.index("POSITION_CLOSED")
        )

    finally:
        conn.close()
