import json
import socket
import sqlite3
import ssl

from datetime import datetime, timezone, timedelta

import pytest

from app.execution.network_incidents import (
    classify_network_error,
    start_incident,
    recover_incident,
    active_incident
)


@pytest.fixture
def conn():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row

    db.execute("""
        CREATE TABLE execution_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            event_type TEXT NOT NULL,
            position_id INTEGER,
            symbol TEXT,
            payload TEXT NOT NULL
        )
    """)

    yield db
    db.close()


ROW = {"id": 1, "symbol": "BANK-USDT"}

NOW = datetime(
    2026, 12, 12, 12, 0,
    tzinfo=timezone.utc
)


@pytest.mark.parametrize("error,expected", [
    (socket.gaierror("DNS"), "DNS"),
    (ssl.SSLError("SSL"), "SSL"),
    (TimeoutError("Timeout"), "TIMEOUT"),
    (ConnectionError("Offline"), "CONNECTION"),
    (ValueError("Invalid data"), None),
])
def test_error_classification(error, expected):
    assert classify_network_error(error) == expected


def test_incident_created(conn):
    incident_id = start_incident(
        conn, ROW, TimeoutError(), NOW
    )

    assert incident_id is not None
    assert active_incident(conn, 1)["id"] == incident_id


def test_duplicate_prevention(conn):
    first = start_incident(
        conn, ROW, TimeoutError(), NOW
    )

    second = start_incident(
        conn, ROW, ConnectionError(),
        NOW + timedelta(seconds=30)
    )

    assert first == second

    count = conn.execute(
        "SELECT COUNT(*) FROM execution_events"
    ).fetchone()[0]

    assert count == 1


def test_recovery_duration(conn):
    start_incident(conn, ROW, TimeoutError(), NOW)

    result = recover_incident(
        conn, 1,
        {"status": "OPEN"},
        NOW + timedelta(seconds=90)
    )

    assert result["duration_seconds"] == 90
    assert result["position_status"] == "OPEN"
    assert active_incident(conn, 1) is None


def test_duplicate_recovery(conn):
    start_incident(conn, ROW, TimeoutError(), NOW)

    recover_incident(
        conn, 1, {"status": "OPEN"}, NOW
    )

    assert recover_incident(
        conn, 1, {"status": "OPEN"}, NOW
    ) is None


def test_second_incident(conn):
    first = start_incident(
        conn, ROW, TimeoutError(), NOW
    )

    recover_incident(
        conn, 1, {"status": "OPEN"}, NOW
    )

    second = start_incident(
        conn, ROW, TimeoutError(),
        NOW + timedelta(seconds=60)
    )

    assert second != first


def test_non_network_error(conn):
    assert start_incident(
        conn, ROW, ValueError("Invalid book"), NOW
    ) is None


def test_position_isolation(conn):
    start_incident(conn, ROW, TimeoutError(), NOW)

    assert active_incident(conn, 2) is None


def test_closed_position_outcome(conn):
    start_incident(conn, ROW, TimeoutError(), NOW)

    result = recover_incident(
        conn, 1,
        {
            "status": "CLOSED",
            "exit_reason": "TIME_EXIT",
            "exit_price": "0.95",
            "realized_pnl": "-0.50"
        },
        NOW + timedelta(minutes=5)
    )

    assert result["duration_seconds"] == 300
    assert result["realized_pnl"] == "-0.50"
    assert result["exit_reason"] == "TIME_EXIT"
