import sqlite3
import pytest

from app.execution.forward_database import (
    connect, initialize_database,
    database_status, utc_now
)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "test.db"
    initialize_database(path)
    return path


def insert_signal(conn):
    return conn.execute("""
        INSERT INTO signals (
            strategy, symbol, decision_time,
            recorded_at, expires_at, stop_loss,
            take_profit, status, payload
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        "BANK-001", "BANK-USDT",
        "2026-12-08T23:00:00+00:00",
        utc_now(),
        "2026-12-09T00:00:00+00:00",
        "0.010", "0.014", "PENDING", "{}"
    )).lastrowid


def test_initial_balance(db):
    account = database_status(db)["account"]
    assert account["balance"] == "1000"
    assert account["initial_capital"] == "1000"
    assert account["realized_pnl"] == "0"


def test_integrity(db):
    status = database_status(db)
    assert status["integrity"] == "ok"
    assert status["foreign_key_violations"] == 0


def test_metadata(db):
    metadata = database_status(db)["metadata"]
    assert metadata["execution_version"] == "0.2.0"
    assert metadata["execution_mode"] == "PAPER"
    assert metadata["execution_model"] == "FORWARD_ORDERBOOK_PAPER"


def test_empty_database(db):
    assert all(
        v == 0
        for v in database_status(db)["records"].values()
    )


def test_balance_persistence(db):
    conn = connect(db)
    try:
        conn.execute("""
            UPDATE account
            SET balance='975.123456789',
                realized_pnl='-24.876543211'
            WHERE id=1
        """)
        conn.commit()
    finally:
        conn.close()

    initialize_database(db)
    account = database_status(db)["account"]
    assert account["balance"] == "975.123456789"
    assert account["realized_pnl"] == "-24.876543211"


def test_signal_persistence(db):
    conn = connect(db)
    try:
        insert_signal(conn)
        conn.commit()
    finally:
        conn.close()

    initialize_database(db)
    assert database_status(db)["records"]["signals"] == 1


def test_duplicate_signal(db):
    conn = connect(db)
    try:
        insert_signal(conn)
        with pytest.raises(sqlite3.IntegrityError):
            insert_signal(conn)
        conn.commit()
    finally:
        conn.close()

    assert database_status(db)["records"]["signals"] == 1


def test_invalid_status(db):
    conn = connect(db)
    try:
        signal_id = insert_signal(conn)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "UPDATE signals SET status='INVALID' WHERE id=?",
                (signal_id,)
            )
    finally:
        conn.close()


def test_foreign_keys(db):
    conn = connect(db)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("""
                INSERT INTO execution_events
                (created_at, event_type, signal_id, payload)
                VALUES (?, 'TEST', 999999, '{}')
            """, (utc_now(),))
    finally:
        conn.close()


def test_single_account(db):
    conn = connect(db)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("""
                INSERT INTO account
                (id, initial_capital, balance,
                 realized_pnl, created_at, updated_at)
                VALUES (2, '1000', '1000', '0', ?, ?)
            """, (utc_now(), utc_now()))
    finally:
        conn.close()


def test_rollback(db):
    conn = connect(db)
    try:
        conn.execute("BEGIN IMMEDIATE")
        insert_signal(conn)
        conn.execute(
            "UPDATE account SET balance='500' WHERE id=1"
        )
        conn.rollback()
    finally:
        conn.close()

    status = database_status(db)
    assert status["account"]["balance"] == "1000"
    assert status["records"]["signals"] == 0


def test_wal(db):
    conn = connect(db)
    try:
        assert conn.execute(
            "PRAGMA journal_mode"
        ).fetchone()[0] == "wal"

        assert conn.execute(
            "PRAGMA foreign_keys"
        ).fetchone()[0] == 1
    finally:
        conn.close()


def test_incompatible_version(db):
    conn = connect(db)
    try:
        conn.execute("""
            UPDATE metadata SET value='99.0.0'
            WHERE key='execution_version'
        """)
        conn.commit()
    finally:
        conn.close()

    with pytest.raises(RuntimeError, match="Incompatible"):
        initialize_database(db)


def test_database_isolation(tmp_path):
    first = tmp_path / "first.db"
    second = tmp_path / "second.db"

    initialize_database(first)
    initialize_database(second)

    conn = connect(first)
    try:
        insert_signal(conn)
        conn.commit()
    finally:
        conn.close()

    assert database_status(first)["records"]["signals"] == 1
    assert database_status(second)["records"]["signals"] == 0


def test_invalid_daily_halt(db):
    conn = connect(db)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("""
                INSERT INTO daily_risk
                (utc_date, realized_pnl, halted, updated_at)
                VALUES ('2026-12-08', '0', 2, ?)
            """, (utc_now(),))
    finally:
        conn.close()
