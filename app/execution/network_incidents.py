"""Persistent paper execution connectivity incidents."""

import json
import socket
import ssl

from datetime import datetime, timezone

import httpx


def classify_network_error(exc):
    seen = set()
    fallback = None

    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))

        if isinstance(exc, socket.gaierror):
            return "DNS"

        if isinstance(exc, ssl.SSLError):
            return "SSL"

        if isinstance(exc, (
            TimeoutError,
            httpx.TimeoutException
        )):
            fallback = "TIMEOUT"

        elif isinstance(exc, (
            ConnectionError,
            httpx.TransportError
        )):
            if fallback is None:
                fallback = "CONNECTION"

        exc = exc.__cause__ or exc.__context__

    return fallback


def timestamp(now=None):
    value = now or datetime.now(timezone.utc)

    if value.tzinfo is None:
        raise ValueError("UTC-aware timestamp required")

    return value.astimezone(timezone.utc)


def active_incident(conn, position_id):
    return conn.execute("""
        SELECT id, created_at, payload, symbol
        FROM execution_events
        WHERE position_id=?
          AND event_type='NETWORK_INCIDENT_STARTED'
          AND NOT EXISTS (
              SELECT 1
              FROM execution_events AS recovered
              WHERE recovered.position_id=?
                AND recovered.event_type=
                    'NETWORK_INCIDENT_RECOVERED'
                AND recovered.id > execution_events.id
          )
        ORDER BY id DESC
        LIMIT 1
    """, (position_id, position_id)).fetchone()


def start_incident(conn, row, exc, now=None):
    category = classify_network_error(exc)

    if category is None:
        return None

    existing = active_incident(conn, row["id"])

    if existing:
        return existing["id"]

    current = timestamp(now)

    payload = {
        "execution": "PAPER",
        "category": category,
        "error_type": type(exc).__name__,
        "detected_at": current.isoformat()
    }

    result = conn.execute("""
        INSERT INTO execution_events (
            created_at,
            event_type,
            position_id,
            symbol,
            payload
        )
        VALUES (
            ?, 'NETWORK_INCIDENT_STARTED',
            ?, ?, ?
        )
    """, (
        current.isoformat(),
        row["id"],
        row["symbol"],
        json.dumps(payload)
    ))

    return result.lastrowid


def recover_incident(conn, position_id, result, now=None):
    incident = active_incident(conn, position_id)

    if incident is None:
        return None

    current = timestamp(now)

    started = datetime.fromisoformat(
        incident["created_at"]
    )

    duration = (current - started).total_seconds()

    clock_anomaly = duration < 0

    if clock_anomaly:
        duration = None

    payload = {
        "execution": "PAPER",
        "incident_id": incident["id"],
        "started_at": started.isoformat(),
        "recovered_at": current.isoformat(),
        "duration_seconds": duration,
        "clock_anomaly": clock_anomaly,
        "position_status": result["status"],
        "exit_reason": result.get("exit_reason"),
        "exit_price": result.get("exit_price"),
        "realized_pnl": result.get("realized_pnl")
    }

    conn.execute("""
        INSERT INTO execution_events (
            created_at,
            event_type,
            position_id,
            symbol,
            payload
        )
        VALUES (
            ?, 'NETWORK_INCIDENT_RECOVERED',
            ?, ?, ?
        )
    """, (
        current.isoformat(),
        position_id,
        incident["symbol"],
        json.dumps(payload, default=str)
    ))

    return payload
