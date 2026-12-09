import pytest

from test_forward_exit import db
from test_forward_cycle import signal_row, discovery

from app.execution.forward_cycle import ingest_discovery
from app.execution.forward_database import connect

NOW = "2026-12-08T23:04:01Z"


def counts(db):
    conn = connect(db)

    try:
        return tuple(
            conn.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]
            for table in ("signals", "execution_events")
        )
    finally:
        conn.close()


def test_valid_batch_commits_all(db):
    rows = [
        signal_row(symbol="BANK-USDT"),
        signal_row(symbol="BTC-USDT")
    ]

    results = ingest_discovery(
        discovery(rows), db, NOW
    )

    assert len(results) == 2
    assert counts(db) == (2, 2)


def test_invalid_batch_rolls_back_all(db):
    first = signal_row(symbol="BANK-USDT")
    second = signal_row(symbol="BTC-USDT")

    second["trade"]["stop_loss"] = 200

    with pytest.raises(ValueError):
        ingest_discovery(
            discovery([first, second]), db, NOW
        )

    assert counts(db) == (0, 0)


def test_duplicate_batch_is_idempotent(db):
    rows = [
        signal_row(symbol="BANK-USDT"),
        signal_row(symbol="BTC-USDT")
    ]

    payload = discovery(rows)

    ingest_discovery(payload, db, NOW)
    results = ingest_discovery(payload, db, NOW)

    assert all(row["duplicate"] for row in results)
    assert counts(db) == (2, 2)


def test_failed_batch_preserves_existing_records(db):
    existing = signal_row(symbol="BANK-USDT")

    ingest_discovery(
        discovery([existing]), db, NOW
    )

    valid = signal_row(symbol="ETH-USDT")
    invalid = signal_row(symbol="BTC-USDT")
    invalid["trade"]["stop_loss"] = 200

    with pytest.raises(ValueError):
        ingest_discovery(
            discovery([valid, invalid]), db, NOW
        )

    assert counts(db) == (1, 1)


def test_batch_uses_consistent_recording_time(db):
    rows = [
        signal_row(symbol="BANK-USDT"),
        signal_row(symbol="BTC-USDT")
    ]

    results = ingest_discovery(
        discovery(rows), db, NOW
    )

    assert len({
        row["recorded_at"] for row in results
    }) == 1


def test_empty_qualified_batch(db):
    rows = [
        signal_row(status="WATCHING")
    ]

    results = ingest_discovery(
        discovery(rows), db, NOW
    )

    assert results == []
    assert counts(db) == (0, 0)
