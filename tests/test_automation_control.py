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
