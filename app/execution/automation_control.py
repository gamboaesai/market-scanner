import json
from contextlib import closing
from datetime import datetime, timezone

from app.execution.forward_database import connect

TRANSITIONS = {
    "RUNNING": {
        "pause": "PAUSED",
        "lock": "LOCKED",
        "resume": "RUNNING"
    },
    "PAUSED": {
        "pause": "PAUSED",
        "lock": "LOCKED",
        "resume": "RUNNING"
    },
    "LOCKED": {
        "lock": "LOCKED",
        "unlock": "PAUSED"
    }
}


def control_snapshot(conn):
    row = conn.execute("""
        SELECT state, updated_at, revision
        FROM automation_control WHERE id=1
    """).fetchone()

    if row is None or row["state"] not in TRANSITIONS:
        raise RuntimeError("Invalid automation state")

    return {
        **dict(row),
        "entries_enabled": row["state"] == "RUNNING",
        "execution": "PAPER"
    }


def get_control(path=None):
    with closing(connect(path)) as conn:
        return control_snapshot(conn)


def automation_enabled(path=None):
    try:
        return get_control(path)["entries_enabled"]
    except Exception:
        return False


def change_control(action, path=None):
    with closing(connect(path)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")

            current = control_snapshot(conn)
            target = TRANSITIONS[current["state"]].get(action)

            if target is None:
                raise ValueError("Invalid automation transition")

            if target == current["state"]:
                return current

            now = datetime.now(timezone.utc).isoformat()

            conn.execute("""
                UPDATE automation_control
                SET state=?, updated_at=?, revision=revision+1
                WHERE id=1
            """, (target, now))

            conn.execute("""
                INSERT INTO execution_events
                (created_at, event_type, payload)
                VALUES (?, 'AUTOMATION_CONTROL_CHANGED', ?)
            """, (
                now,
                json.dumps({
                    "execution": "PAPER",
                    "previous": current["state"],
                    "state": target,
                    "action": action
                })
            ))

            return control_snapshot(conn)
