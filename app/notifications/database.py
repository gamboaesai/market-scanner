"""Persistent notification infrastructure."""

import sqlite3
from pathlib import Path
from contextlib import closing

DB_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "notifications"
    / "notifications.db"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS notification_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_key TEXT NOT NULL UNIQUE,
    channel TEXT NOT NULL,
    event_type TEXT NOT NULL,
    symbol TEXT,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN (
            'pending', 'sending', 'delivered',
            'failed', 'uncertain', 'suppressed'
        )),
    created_at TEXT NOT NULL,
    attempted_at TEXT,
    delivered_at TEXT,
    error_code TEXT
);

CREATE INDEX IF NOT EXISTS idx_notification_channel
ON notification_events(channel, created_at);

CREATE TABLE IF NOT EXISTS publishing_controls (
    channel TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 0
        CHECK (enabled IN (0, 1)),
    cooldown_seconds INTEGER NOT NULL DEFAULT 300
        CHECK (cooldown_seconds >= 0)
);
"""

CHANNELS = (
    "market-radar",
    "volume-alerts",
    "strategy-signals",
    "derivatives-watch",
)


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def initialize():
    with closing(connect()) as conn:
        with conn:
            conn.executescript(SCHEMA)

            conn.executemany(
                """
                INSERT OR IGNORE INTO publishing_controls
                (channel, enabled, cooldown_seconds)
                VALUES (?, 0, 300)
                """,
                [(channel,) for channel in CHANNELS]
            )


def main():
    initialize()

    with closing(connect()) as conn:
        integrity = conn.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        print("Database integrity:", integrity)

        rows = conn.execute(
            """
            SELECT channel, enabled, cooldown_seconds
            FROM publishing_controls
            ORDER BY channel
            """
        ).fetchall()

        for row in rows:
            status = (
                "ENABLED" if row["enabled"]
                else "DISABLED"
            )

            print(
                f'{row["channel"]}: {status} | '
                f'Cooldown: {row["cooldown_seconds"]}s'
            )

        count = conn.execute(
            "SELECT COUNT(*) FROM notification_events"
        ).fetchone()[0]

        print("Recorded events:", count)


if __name__ == "__main__":
    main()
