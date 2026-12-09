import json
import fcntl
import time

import pytest

from test_forward_cycle import signal_row, discovery

from app.execution import forward_worker as worker
from app.execution.forward_database import initialize_database
from app.execution.forward_cycle import read_queue


@pytest.fixture(autouse=True)
def isolated_worker(tmp_path, monkeypatch):

    worker.STOP.clear()

    monkeypatch.setattr(
        worker, "LOCK", tmp_path / "worker.lock"
    )

    monkeypatch.setattr(
        worker, "STATE", tmp_path / "health.json"
    )

    yield

    worker.STOP.clear()


@pytest.fixture
def db(tmp_path):

    path = tmp_path / "worker.db"
    initialize_database(path)

    return path


def test_initial_discovery_unhealthy():

    state = worker.DiscoveryState()

    assert state.healthy() is False


def test_healthy_discovery():

    state = worker.DiscoveryState()

    state.update(
        discovery_status="HEALTHY",
        last_discovery_monotonic=time.monotonic()
    )

    assert state.healthy() is True


def test_stale_discovery():

    state = worker.DiscoveryState()

    state.update(
        discovery_status="HEALTHY",
        last_discovery_monotonic=(
            time.monotonic()
            - worker.DISCOVERY_MAX_AGE - 1
        )
    )

    assert state.healthy() is False


def test_future_discovery_timestamp():

    state = worker.DiscoveryState()

    state.update(
        discovery_status="HEALTHY",
        last_discovery_monotonic=time.monotonic() + 60
    )

    assert state.healthy() is False


@pytest.mark.parametrize("status", [
    "STARTING", "SCANNING", "DEGRADED", "STOPPED"
])
def test_unhealthy_discovery_states(status):

    state = worker.DiscoveryState()

    state.update(
        discovery_status=status,
        last_discovery_monotonic=time.monotonic()
    )

    assert state.healthy() is False


def test_snapshot_isolation():

    state = worker.DiscoveryState()
    snapshot = state.snapshot()

    snapshot["discovery_status"] = "HEALTHY"

    assert state.snapshot()["discovery_status"] == "STARTING"


def test_health_file_created():

    result = worker.write_health({
        "status": "IDLE"
    })

    saved = json.loads(worker.STATE.read_text())

    assert saved == result
    assert saved["execution"] == "PAPER"
    assert saved["execution_version"] == "0.2.0"
    assert saved["model"] == "FORWARD_ORDERBOOK_PAPER"
    assert saved["pid"] > 0
    assert "updated_at" in saved


def test_health_atomic_replacement():

    worker.write_health({"status": "STARTING"})
    worker.write_health({"status": "IDLE"})

    saved = json.loads(worker.STATE.read_text())

    assert saved["status"] == "IDLE"

    assert not list(
        worker.STATE.parent.glob(".forward-health-*")
    )


def test_invalid_health_preserves_previous():

    worker.write_health({"status": "IDLE"})

    with pytest.raises(ValueError):

        worker.write_health({
            "status": "INVALID",
            "value": float("nan")
        })

    saved = json.loads(worker.STATE.read_text())

    assert saved["status"] == "IDLE"


def test_successful_discovery(db):

    state = worker.DiscoveryState()

    row = signal_row()

    from datetime import datetime, timezone

    row["decision_time"] = datetime.now(
        timezone.utc
    ).isoformat()

    result = worker.discovery_once(
        state,
        path=db,
        scanner=lambda limit: discovery([row])
    )

    assert result is True
    assert state.healthy() is True
    assert state.snapshot()["discovery_completed"] == 1
    assert len(read_queue(db)[1]) == 1


def test_discovery_failure(db):

    state = worker.DiscoveryState()

    def scanner(limit):
        raise RuntimeError("Network unavailable")

    result = worker.discovery_once(
        state, path=db, scanner=scanner
    )

    assert result is False
    assert state.healthy() is False
    assert state.snapshot()["discovery_failed"] == 1
    assert state.snapshot()["last_discovery_error"] == (
        "Network unavailable"
    )


def test_discovery_recovery(db):

    state = worker.DiscoveryState()

    def scanner(limit):
        raise RuntimeError("Temporary failure")

    worker.discovery_once(
        state, path=db, scanner=scanner
    )

    result = worker.discovery_once(
        state,
        path=db,
        scanner=lambda limit: discovery([
            signal_row(status="WATCHING")
        ])
    )

    assert result is True
    assert state.healthy() is True
    assert state.snapshot()["discovery_failed"] == 1
    assert state.snapshot()["discovery_completed"] == 1
    assert state.snapshot()["last_discovery_error"] is None


def test_discovery_partial_failure(db):

    state = worker.DiscoveryState()

    payload = discovery([signal_row()])

    payload["errors"] = [{
        "symbol": "BANK-USDT",
        "error": "Missing candles"
    }]

    result = worker.discovery_once(
        state,
        path=db,
        scanner=lambda limit: payload
    )

    assert result is False
    assert read_queue(db)[1] == []


def test_shutdown_prevents_discovery_ingestion(db):

    state = worker.DiscoveryState()

    def scanner(limit):

        worker.STOP.set()

        return discovery([signal_row()])

    result = worker.discovery_once(
        state, path=db, scanner=scanner
    )

    assert result is False
    assert read_queue(db)[1] == []
    assert state.snapshot()["discovery_status"] == "STOPPED"


def test_shutdown_signal():

    worker.shutdown()

    assert worker.STOP.is_set()


def test_single_instance_lock(db):

    with worker.LOCK.open("a") as lock:

        fcntl.flock(
            lock,
            fcntl.LOCK_EX | fcntl.LOCK_NB
        )

        with pytest.raises(
            SystemExit,
            match="already running"
        ):

            worker.run(path=db, once=True)


def test_once_mode_disables_entries(db, monkeypatch):

    calls = []

    def cycle(path=None, entries_allowed=False):

        calls.append(entries_allowed)

        return {
            "opened": [],
            "closed": [],
            "errors": [],
            "entries_allowed": False,
            "portfolio": {
                "balance": 1000,
                "open_positions": 0,
                "realized_pnl": 0
            }
        }

    monkeypatch.setattr(
        worker, "execution_cycle", cycle
    )

    worker.run(path=db, once=True)

    assert calls == [False]

    health = json.loads(worker.STATE.read_text())

    assert health["status"] == "STOPPED"
    assert health["completed_cycles"] == 1
    assert health["failed_cycles"] == 0
    assert health["entries_allowed"] is False


def test_failed_cycle_health(db, monkeypatch):

    def cycle(**kwargs):
        raise RuntimeError("Execution unavailable")

    monkeypatch.setattr(
        worker, "execution_cycle", cycle
    )

    with pytest.raises(
        RuntimeError,
        match="Execution unavailable"
    ):

        worker.run(path=db, once=True)

    health = json.loads(worker.STATE.read_text())

    assert health["status"] == "STOPPED"
    assert health["failed_cycles"] == 1
    assert health["consecutive_failures"] == 1
    assert health["entries_allowed"] is False
    assert health["last_error"] == "Execution unavailable"


def test_lock_released_after_shutdown(db):

    worker.run(path=db, once=True)

    with worker.LOCK.open("a") as lock:

        fcntl.flock(
            lock,
            fcntl.LOCK_EX | fcntl.LOCK_NB
        )

        fcntl.flock(lock, fcntl.LOCK_UN)
