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


@pytest.mark.parametrize("root,expected", [
    (socket.gaierror("DNS failure"), "DNS"),
    (ssl.SSLError("TLS failure"), "SSL"),
    (TimeoutError("Request timeout"), "TIMEOUT"),
    (ConnectionError("Offline"), "CONNECTION"),
])
def test_wrapped_network_error(root, expected):
    import httpx

    wrapped = httpx.ConnectError("Connection failed")
    wrapped.__cause__ = root

    assert classify_network_error(wrapped) == expected


def test_nested_network_error():
    import httpx

    root = socket.gaierror("DNS failure")

    middle = ConnectionError("Transport failed")
    middle.__cause__ = root

    outer = httpx.ConnectError("Request failed")
    outer.__cause__ = middle

    assert classify_network_error(outer) == "DNS"


def test_network_error_context():
    import httpx

    wrapped = httpx.ConnectError("Connection failed")
    wrapped.__context__ = ssl.SSLError("TLS failure")

    assert classify_network_error(wrapped) == "SSL"


def test_circular_exception_chain():
    error = ConnectionError("Connection failed")
    error.__cause__ = error

    assert classify_network_error(error) == "CONNECTION"


def test_clock_rollback_recovery(conn):
    incident_id = start_incident(
        conn, ROW, TimeoutError(), NOW
    )

    result = recover_incident(
        conn, 1,
        {"status": "CLOSED"},
        NOW - timedelta(seconds=30)
    )

    assert result["incident_id"] == incident_id
    assert result["duration_seconds"] is None
    assert result["clock_anomaly"] is True
    assert result["position_status"] == "CLOSED"
    assert active_incident(conn, 1) is None


def test_normal_recovery_clock(conn):
    start_incident(conn, ROW, TimeoutError(), NOW)

    result = recover_incident(
        conn, 1,
        {"status": "OPEN"},
        NOW + timedelta(seconds=30)
    )

    assert result["duration_seconds"] == 30
    assert result["clock_anomaly"] is False


@pytest.mark.parametrize("root,expected", [
    (socket.gaierror("DNS failure"), "DNS"),
    (ssl.SSLError("TLS failure"), "SSL"),
    (TimeoutError("Request timeout"), "TIMEOUT"),
    (ConnectionError("Offline"), "CONNECTION"),
])
def test_wrapped_network_error(root, expected):
    import httpx

    wrapped = httpx.ConnectError("Connection failed")
    wrapped.__cause__ = root

    assert classify_network_error(wrapped) == expected


def test_nested_network_error():
    import httpx

    root = socket.gaierror("DNS failure")

    middle = ConnectionError("Transport failed")
    middle.__cause__ = root

    outer = httpx.ConnectError("Request failed")
    outer.__cause__ = middle

    assert classify_network_error(outer) == "DNS"


def test_network_error_context():
    import httpx

    wrapped = httpx.ConnectError("Connection failed")
    wrapped.__context__ = ssl.SSLError("TLS failure")

    assert classify_network_error(wrapped) == "SSL"


def test_circular_exception_chain():
    error = ConnectionError("Connection failed")
    error.__cause__ = error

    assert classify_network_error(error) == "CONNECTION"


def test_clock_rollback_recovery(conn):
    incident_id = start_incident(
        conn, ROW, TimeoutError(), NOW
    )

    result = recover_incident(
        conn, 1,
        {"status": "CLOSED"},
        NOW - timedelta(seconds=30)
    )

    assert result["incident_id"] == incident_id
    assert result["duration_seconds"] is None
    assert result["clock_anomaly"] is True
    assert result["position_status"] == "CLOSED"
    assert active_incident(conn, 1) is None


def test_normal_recovery_clock(conn):
    start_incident(conn, ROW, TimeoutError(), NOW)

    result = recover_incident(
        conn, 1,
        {"status": "OPEN"},
        NOW + timedelta(seconds=30)
    )

    assert result["duration_seconds"] == 30
    assert result["clock_anomaly"] is False
