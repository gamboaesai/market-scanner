from pathlib import Path

control = Path("app/execution/automation_control.py")
database = Path("app/execution/forward_database.py")
entry = Path("app/execution/forward_entry.py")
tests = Path("tests/test_automation_control.py")

assert not control.exists()
assert not tests.exists()

control_source = '''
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
'''

database_source = database.read_text()

marker = "        CREATE TABLE IF NOT EXISTS daily_risk ("

assert database_source.count(marker) == 1

database_source = database_source.replace(
    marker,
    '''
        CREATE TABLE IF NOT EXISTS automation_control (
            id INTEGER PRIMARY KEY CHECK(id=1),
            state TEXT NOT NULL CHECK(
                state IN ('RUNNING', 'PAUSED', 'LOCKED')
            ),
            updated_at TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 0
        );

''' + marker,
    1
)

marker = "        conn.commit()"

assert database_source.count(marker) == 1

database_source = database_source.replace(
    marker,
    '''
        conn.execute("""
            INSERT OR IGNORE INTO automation_control
            (id, state, updated_at, revision)
            VALUES (1, 'RUNNING', ?, 0)
        """, (now,))

''' + marker,
    1
)

entry_source = entry.read_text()

marker = "    with portfolio_transaction(path) as conn:"

assert entry_source.count(marker) == 1

entry_source = entry_source.replace(
    marker,
    marker + '''

        from app.execution.automation_control import (
            control_snapshot
        )

        if not control_snapshot(conn)["entries_enabled"]:
            raise EntryAuthorizationRevoked(
                "Automation paused or locked"
            )
''',
    1
)

test_source = '''
import pytest

from app.execution.forward_database import initialize_database
from app.execution.automation_control import (
    get_control,
    change_control,
    automation_enabled
)


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "execution.db"
    initialize_database(path)
    return path


def test_initial_state(database):
    assert get_control(database)["state"] == "RUNNING"


def test_pause(database):
    change_control("pause", database)
    assert not automation_enabled(database)


def test_resume(database):
    change_control("pause", database)
    change_control("resume", database)
    assert automation_enabled(database)


def test_lock(database):
    change_control("lock", database)
    assert get_control(database)["state"] == "LOCKED"
    assert not automation_enabled(database)


def test_locked_cannot_resume(database):
    change_control("lock", database)
    with pytest.raises(ValueError):
        change_control("resume", database)


def test_unlock(database):
    change_control("lock", database)
    change_control("unlock", database)
    assert get_control(database)["state"] == "PAUSED"
    assert not automation_enabled(database)


def test_persistence(database):
    change_control("lock", database)
    initialize_database(database)
    assert get_control(database)["state"] == "LOCKED"


def test_invalid_action(database):
    with pytest.raises(ValueError):
        change_control("invalid", database)


def test_revision(database):
    initial = get_control(database)["revision"]
    change_control("pause", database)
    assert get_control(database)["revision"] == initial + 1


def test_idempotent_pause(database):
    first = change_control("pause", database)
    second = change_control("pause", database)
    assert first == second


def test_fail_closed(tmp_path):
    assert not automation_enabled(tmp_path / "missing.db")
'''

updates = {
    control: control_source,
    tests: test_source,
    database: database_source,
    entry: entry_source
}

for path, source in updates.items():
    compile(source, str(path), "exec")

for path, source in updates.items():
    path.write_text(source.lstrip())
    print("INSTALLED:", path)

print("Automation control installation complete.")
