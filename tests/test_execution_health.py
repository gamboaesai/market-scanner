import json
import pytest

from datetime import datetime, timezone, timedelta
from app.execution import health


@pytest.fixture
def state_file(tmp_path, monkeypatch):
    path = tmp_path / "execution_status.json"
    monkeypatch.setattr(health, "STATE", path)
    return path


def test_missing_heartbeat(state_file):
    result = health.execution_health()
    assert result["status"] == "UNKNOWN"
    assert not result["heartbeat_fresh"]


def test_fresh_heartbeat(state_file):
    health.write_health({
        "status": "MONITORING",
        "completed_cycles": 5
    })

    result = health.execution_health()

    assert result["status"] == "MONITORING"
    assert result["heartbeat_fresh"]
    assert result["completed_cycles"] == 5


def test_stale_heartbeat(state_file):
    health.write_health({"status": "MONITORING"})

    state = json.loads(state_file.read_text())

    state["updated_at"] = (
        datetime.now(timezone.utc)
        - timedelta(minutes=10)
    ).isoformat()

    state_file.write_text(json.dumps(state))

    result = health.execution_health()

    assert result["status"] == "UNRESPONSIVE"
    assert not result["heartbeat_fresh"]


def test_stopped_worker(state_file):
    health.write_health({"status": "STOPPED"})

    assert health.execution_health()["status"] == "STOPPED"


def test_corrupted_heartbeat(state_file):
    state_file.write_text("invalid json")

    assert health.execution_health()["status"] == "UNKNOWN"


def test_atomic_replacement(state_file):
    health.write_health({"completed_cycles": 1})
    health.write_health({"completed_cycles": 2})

    assert health.execution_health()["completed_cycles"] == 2


def test_paper_mode_enforced(state_file):
    health.write_health({"execution": "LIVE"})

    assert health.execution_health()["execution"] == "PAPER"


def test_future_heartbeat(state_file):
    health.write_health({"status": "MONITORING"})

    state = json.loads(state_file.read_text())

    state["updated_at"] = (
        datetime.now(timezone.utc)
        + timedelta(minutes=10)
    ).isoformat()

    state_file.write_text(json.dumps(state))

    assert not health.execution_health()["heartbeat_fresh"]
