import json
import sqlite3

from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

STATE = DATA / "worker_status.json"
DATABASE = DATA / "market_history.db"

SCAN_INTERVAL = 300
STALE_THRESHOLD = 600


def age_seconds(timestamp):
    if not timestamp:
        return None

    parsed = datetime.fromisoformat(timestamp)

    return max(
        0,
        (datetime.now(timezone.utc) - parsed).total_seconds()
    )


def database_statistics():
    if not DATABASE.exists():
        return {}

    with sqlite3.connect(
        f"file:{DATABASE}?mode=ro",
        uri=True,
        timeout=5
    ) as connection:

        row = connection.execute("""
            SELECT
                COUNT(*),
                COUNT(DISTINCT symbol),
                COUNT(DISTINCT timestamp),
                MIN(timestamp),
                MAX(timestamp)
            FROM snapshots
        """).fetchone()

    return {
        "total_snapshots": row[0],
        "unique_markets": row[1],
        "historical_cycles": row[2],
        "first_snapshot": row[3],
        "latest_snapshot": row[4]
    }


def scanner_status():
    if not STATE.exists():
        return {
            "status": "UNKNOWN",
            "freshness": "UNAVAILABLE"
        }

    state = json.loads(STATE.read_text())

    status = state.get("status", "UNKNOWN")

    heartbeat_age = age_seconds(
        state.get("updated_at")
    )

    data_age = age_seconds(
        state.get("last_success")
    )

    next_scan = None

    if status == "IDLE":
        duration = state.get("duration_seconds", 0)

        next_scan = max(
            0,
            SCAN_INTERVAL - duration - heartbeat_age
        )

    elif status == "RETRYING":
        next_scan = max(
            0,
            state.get("retry_seconds", 0) - heartbeat_age
        )

    elif status == "SCANNING":
        next_scan = 0

    if heartbeat_age > STALE_THRESHOLD:
        status = "UNRESPONSIVE"
        next_scan = None

    freshness = (
        "FRESH"
        if data_age is not None and data_age < STALE_THRESHOLD
        else "STALE"
    )

    return {
        **state,
        "status": status,
        "freshness": freshness,
        "scan_interval_seconds": SCAN_INTERVAL,
        "heartbeat_age_seconds": round(heartbeat_age, 2),
        "data_age_seconds": (
            round(data_age, 2)
            if data_age is not None else None
        ),
        "next_scan_seconds": (
            round(next_scan, 2)
            if next_scan is not None else None
        ),
        "database": database_statistics()
    }
