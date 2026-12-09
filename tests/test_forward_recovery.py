import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from test_forward_exit import (
    db, instrument, position,
    make_book, NOW
)

from app.execution.forward_database import connect
from app.execution.forward_exit import execute_exit
from app.execution.forward_recovery import latch_exit_trigger
from app.execution.forward_portfolio import portfolio_status

LATER = "2026-12-08T23:05:05Z"


def events(db, position_id):

    conn = connect(db)

    try:
        return [
            dict(row) for row in conn.execute("""
                SELECT * FROM execution_events
                WHERE position_id=?
                  AND event_type='EXIT_TRIGGERED'
                ORDER BY id
            """, (position_id,)).fetchall()
        ]
    finally:
        conn.close()


def test_stop_trigger_persisted(db, position, instrument):

    pid = position["position_id"]

    reason = latch_exit_trigger(
        pid, make_book("98"),
        instrument, db, NOW
    )

    assert reason == "STOP_LOSS"
    assert len(events(db, pid)) == 1


def test_target_trigger_persisted(db, position, instrument):

    pid = position["position_id"]

    reason = latch_exit_trigger(
        pid, make_book("106"),
        instrument, db, NOW
    )

    assert reason == "TAKE_PROFIT"
    assert len(events(db, pid)) == 1


def test_time_trigger_persisted(db, position, instrument):

    pid = position["position_id"]
    now = "2026-12-08T23:45:03Z"

    reason = latch_exit_trigger(
        pid, make_book("101", now),
        instrument, db, now
    )

    assert reason == "TIME_EXIT"


def test_no_trigger(db, position, instrument):

    pid = position["position_id"]

    assert latch_exit_trigger(
        pid, make_book("101"),
        instrument, db, NOW
    ) is None

    assert events(db, pid) == []


def test_trigger_idempotency(db, position, instrument):

    pid = position["position_id"]

    for _ in range(3):

        assert latch_exit_trigger(
            pid, make_book("98"),
            instrument, db, NOW
        ) == "STOP_LOSS"

    assert len(events(db, pid)) == 1


def test_failed_fill_preserves_trigger(db, position, instrument):

    pid = position["position_id"]

    with pytest.raises(ValueError, match="liquidity"):

        execute_exit(
            pid, make_book("98", depth=0.01),
            instrument, db, NOW
        )

    assert len(events(db, pid)) == 1

    payload = json.loads(events(db, pid)[0]["payload"])

    assert payload["reason"] == "STOP_LOSS"
    assert portfolio_status(db, NOW)["open_positions"] == 1


def test_recovery_after_price_rebounds(db, position, instrument):

    pid = position["position_id"]

    with pytest.raises(ValueError, match="liquidity"):

        execute_exit(
            pid, make_book("98", depth=0.01),
            instrument, db, NOW
        )

    result = execute_exit(
        pid, make_book("101", LATER),
        instrument, db, LATER
    )

    assert result["status"] == "CLOSED"
    assert result["exit_reason"] == "STOP_LOSS"
    assert result["exit_price"] == 101
    assert len(events(db, pid)) == 1


def test_original_trigger_preserved(db, position, instrument):

    pid = position["position_id"]

    latch_exit_trigger(
        pid, make_book("98"),
        instrument, db, NOW
    )

    result = execute_exit(
        pid, make_book("107", LATER),
        instrument, db, LATER
    )

    assert result["exit_reason"] == "STOP_LOSS"


def test_target_recovery_after_reversal(db, position, instrument):

    pid = position["position_id"]

    with pytest.raises(ValueError, match="liquidity"):

        execute_exit(
            pid, make_book("106", depth=0.01),
            instrument, db, NOW
        )

    result = execute_exit(
        pid, make_book("102", LATER),
        instrument, db, LATER
    )

    assert result["status"] == "CLOSED"
    assert result["exit_reason"] == "TAKE_PROFIT"
    assert result["exit_price"] == 102


def test_stale_snapshot_cannot_trigger(db, position, instrument):

    pid = position["position_id"]

    with pytest.raises(ValueError, match="Expired"):

        latch_exit_trigger(
            pid, make_book("98"),
            instrument, db, LATER
        )

    assert events(db, pid) == []


def test_stale_retry_preserves_trigger(db, position, instrument):

    pid = position["position_id"]

    latch_exit_trigger(
        pid, make_book("98"),
        instrument, db, NOW
    )

    with pytest.raises(ValueError, match="Expired"):

        execute_exit(
            pid, make_book("101"),
            instrument, db, LATER
        )

    assert len(events(db, pid)) == 1
    assert portfolio_status(db, LATER)["open_positions"] == 1


def test_database_reconnection(db, position, instrument):

    pid = position["position_id"]

    latch_exit_trigger(
        pid, make_book("98"),
        instrument, db, NOW
    )

    conn = connect(db)
    conn.close()

    result = execute_exit(
        pid, make_book("101", LATER),
        instrument, db, LATER
    )

    assert result["status"] == "CLOSED"
    assert result["exit_reason"] == "STOP_LOSS"


def test_concurrent_trigger_registration(db, position, instrument):

    pid = position["position_id"]

    def trigger(_):

        return latch_exit_trigger(
            pid, make_book("98"),
            instrument, db, NOW
        )

    with ThreadPoolExecutor(max_workers=4) as pool:

        results = list(pool.map(trigger, range(4)))

    assert results == ["STOP_LOSS"] * 4
    assert len(events(db, pid)) == 1


def test_trigger_audit_payload(db, position, instrument):

    pid = position["position_id"]

    latch_exit_trigger(
        pid, make_book("98"),
        instrument, db, NOW
    )

    payload = json.loads(events(db, pid)[0]["payload"])

    assert payload["execution"] == "PAPER"
    assert payload["reason"] == "STOP_LOSS"
    assert payload["trigger_bid"] == "98.0"
    assert payload["freshness"]["status"] == "VALID"
    assert "orderbook" in payload
    assert "triggered_at" in payload


def test_closed_position_cannot_retrigger(db, position, instrument):

    pid = position["position_id"]

    execute_exit(
        pid, make_book("106"),
        instrument, db, NOW
    )

    with pytest.raises(ValueError, match="not open"):

        latch_exit_trigger(
            pid, make_book("98", LATER),
            instrument, db, LATER
        )

    assert len(events(db, pid)) == 1
