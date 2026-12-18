"""Transactional notification event reservation."""

import hashlib
import json
from datetime import datetime, timezone
from contextlib import closing

from app.notifications.database import (
    connect,
    CHANNELS,
)


def utc_now():
    return datetime.now(timezone.utc)


def event_key(channel, event_type, symbol, source_id):
    identity = json.dumps(
        [channel, event_type, symbol, source_id],
        separators=(",", ":"),
    )
    return hashlib.sha256(
        identity.encode("utf-8")
    ).hexdigest()


def reserve_event(
    channel,
    event_type,
    symbol,
    source_id,
    payload,
):
    if channel not in CHANNELS:
        raise ValueError("Unknown channel")

    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("Stable source ID required")

    key = event_key(
        channel, event_type, symbol, source_id
    )

    payload_json = json.dumps(
        payload,
        sort_keys=True,
        allow_nan=False,
    )

    with closing(connect()) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")

            now = utc_now()

            control = conn.execute(
                """
                SELECT enabled, cooldown_seconds
                FROM publishing_controls
                WHERE channel = ?
                """,
                (channel,),
            ).fetchone()

            if not control or not control["enabled"]:
                return "DISABLED", None

            existing = conn.execute(
                """
                SELECT id FROM notification_events
                WHERE event_key = ?
                """,
                (key,),
            ).fetchone()

            if existing:
                return "DUPLICATE", existing["id"]

            previous = conn.execute(
                """
                SELECT created_at
                FROM notification_events
                WHERE channel = ?
                AND status != 'suppressed'
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (channel,),
            ).fetchone()

            if previous:
                last = datetime.fromisoformat(
                    previous["created_at"]
                )

                elapsed = (
                    now - last
                ).total_seconds()

                if elapsed < 0:
                    return "CLOCK_ANOMALY", None

                if elapsed < control["cooldown_seconds"]:
                    return "COOLDOWN", None

            cursor = conn.execute(
                """
                INSERT INTO notification_events (
                    event_key,
                    channel,
                    event_type,
                    symbol,
                    payload_json,
                    status,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    key,
                    channel,
                    event_type,
                    symbol,
                    payload_json,
                    now.isoformat(),
                ),
            )

            return "RESERVED", cursor.lastrowid
