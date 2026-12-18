from pathlib import Path

cycle = Path("app/execution/forward_cycle.py")
tests = Path("tests/test_worker_controls.py")

assert not tests.exists()

source = cycle.read_text()

marker = 'STRATEGY = "BANK-001"'

assert source.count(marker) == 1

source = source.replace(
    marker,
    '''
from app.execution.automation_control import (
    automation_enabled
)

''' + marker,
    1
)

old = '''
    def entry_permitted():
        return bool(
            entries_allowed()
            if callable(entries_allowed)
            else entries_allowed
        )
'''

new = '''
    def entry_permitted():
        return (
            automation_enabled(path)
            and external_permission()
        )

    def external_permission():
        return bool(
            entries_allowed()
            if callable(entries_allowed)
            else entries_allowed
        )
'''

assert source.count(old) == 1
source = source.replace(old, new, 1)

# The entry transaction already checks the persistent
# control state using its own database connection.
# Avoid opening another connection inside that transaction.

old = "authorization=entry_permitted,"
new = "authorization=external_permission,"

assert source.count(old) == 1
source = source.replace(old, new, 1)

test_source = '''
import pytest

from app.execution.forward_database import (
    initialize_database
)

from app.execution.automation_control import (
    change_control,
    get_control
)

from app.execution.forward_cycle import execution_cycle


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "execution.db"
    initialize_database(path)
    return path


def unexpected_loader(*args, **kwargs):
    raise AssertionError("Unexpected market data request")


def run_cycle(database, allowed=True):
    return execution_cycle(
        path=database,
        entries_allowed=allowed,
        book_loader=unexpected_loader,
        instrument_loader=unexpected_loader
    )


def test_running_permission(database):
    result = run_cycle(database)
    assert result["entries_allowed"] is True


def test_paused_permission(database):
    change_control("pause", database)
    result = run_cycle(database)

    assert result["entries_allowed"] is False
    assert result["opened"] == []
    assert result["errors"] == []


def test_locked_permission(database):
    change_control("lock", database)
    result = run_cycle(database)

    assert result["entries_allowed"] is False
    assert result["opened"] == []


def test_resume_permission(database):
    change_control("pause", database)
    change_control("resume", database)

    assert run_cycle(database)["entries_allowed"]


def test_external_permission_still_required(database):
    assert get_control(database)["state"] == "RUNNING"

    result = run_cycle(database, allowed=False)

    assert result["entries_allowed"] is False


def test_unlock_does_not_resume(database):
    change_control("lock", database)
    change_control("unlock", database)

    assert run_cycle(database)["entries_allowed"] is False


def test_callable_permission(database):
    result = run_cycle(database, allowed=lambda: False)

    assert result["entries_allowed"] is False


def test_locked_state_survives_initialization(database):
    change_control("lock", database)
    initialize_database(database)

    assert run_cycle(database)["entries_allowed"] is False
'''

updates = {
    cycle: source,
    tests: test_source
}

for path, content in updates.items():
    compile(content, str(path), "exec")

for path, content in updates.items():
    path.write_text(content.lstrip())
    print("INSTALLED:", path)

print("Worker control integration complete.")
