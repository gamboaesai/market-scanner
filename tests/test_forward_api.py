import json
from datetime import datetime, timezone, timedelta
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from test_forward_exit import (
    db, instrument, position, make_book, NOW
)

from app.execution import forward_api as api
from app.execution.forward_database import connect
from app.execution.forward_exit import execute_exit


@pytest.fixture
def client(db, tmp_path, monkeypatch):
    monkeypatch.setattr(
        api, "connect", lambda: connect(db)
    )
    monkeypatch.setattr(
        api, "STATE", tmp_path / "health.json"
    )
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


def get(client, endpoint):
    response = client.get(
        f"/api/execution/v2/{endpoint}"
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize("endpoint", [
    "portfolio", "positions", "signals",
    "events", "performance", "status"
])
def test_api_identity(client, endpoint):
    payload = get(client, endpoint)
    assert payload["execution"] == "PAPER"
    assert payload["execution_version"] == "0.2.0"
    assert payload["model"] == "FORWARD_ORDERBOOK_PAPER"


def test_initial_portfolio(client):
    state = get(client, "portfolio")["portfolio"]
    assert Decimal(state["balance"]) == 1000
    assert Decimal(state["available_capital"]) == 1000
    assert state["open_positions"] == 0


@pytest.mark.parametrize("endpoint", [
    "positions", "signals", "events"
])
def test_empty_records(client, endpoint):
    assert get(client, endpoint)[endpoint] == []


def test_empty_performance(client):
    payload = get(client, "performance")
    metrics = payload["performance"]

    assert metrics["closed_trades"] == 0
    assert metrics["win_rate"] is None
    assert metrics["profit_factor"] is None
    assert metrics["expectancy"] is None
    assert metrics["validated_profitability"] is False
    assert payload["equity_curve"] == []


def test_open_position(client, position):
    rows = get(client, "positions")["positions"]
    assert len(rows) == 1
    assert rows[0]["status"] == "OPEN"
    assert rows[0]["strategy"] == "BANK-001"


def test_open_position_accounting(client, position):
    state = get(client, "portfolio")["portfolio"]
    assert state["open_positions"] == 1
    assert Decimal(state["allocated_capital"]) > 0
    assert Decimal(state["open_risk"]) > 0


def test_filled_signal(client, position):
    rows = get(client, "signals")["signals"]
    assert len(rows) == 1
    assert rows[0]["status"] == "FILLED"


def test_execution_event_payload(client, position):
    rows = get(client, "events")["events"]
    assert rows[0]["event_type"] == "POSITION_OPENED"
    assert isinstance(rows[0]["payload"], dict)


def test_profitable_trade(
    client, db, position, instrument
):
    result = execute_exit(
        position["position_id"],
        make_book("106"),
        instrument, db, NOW
    )

    payload = get(client, "performance")
    metrics = payload["performance"]

    assert metrics["closed_trades"] == 1
    assert metrics["wins"] == 1
    assert metrics["losses"] == 0
    assert metrics["win_rate"] == 100
    assert metrics["profit_factor"] is None

    assert Decimal(metrics["realized_pnl"]) == (
        result["realized_pnl"]
    )

    assert len(payload["equity_curve"]) == 1


def test_losing_trade(
    client, db, position, instrument
):
    execute_exit(
        position["position_id"],
        make_book("98"),
        instrument, db, NOW
    )

    metrics = get(client, "performance")["performance"]

    assert metrics["closed_trades"] == 1
    assert metrics["losses"] == 1
    assert metrics["win_rate"] == 0
    assert Decimal(metrics["profit_factor"]) == 0
    assert Decimal(metrics["realized_pnl"]) < 0
    assert Decimal(metrics["max_realized_drawdown"]) > 0


@pytest.mark.parametrize("endpoint", [
    "positions", "signals", "events"
])
@pytest.mark.parametrize("limit", [0, 501, -1])
def test_invalid_limits(client, endpoint, limit):
    response = client.get(
        f"/api/execution/v2/{endpoint}?limit={limit}"
    )
    assert response.status_code == 422


def test_event_limit(client, position):
    rows = get(client, "events?limit=1")["events"]
    assert len(rows) == 1


def test_api_read_only(client):
    response = client.post(
        "/api/execution/v2/portfolio"
    )
    assert response.status_code == 405


def health(
    status="IDLE",
    age=0,
    allowed=True,
    execution="PAPER"
):
    api.STATE.write_text(json.dumps({
        "execution": execution,
        "paper_account": api.ACTIVE_ACCOUNT,
        "database": api.DB.name,
        "model": "FORWARD_ORDERBOOK_PAPER",
        "pid": 12345,
        "execution_version": "0.2.0",
        "status": status,
        "entries_allowed": allowed,
        "updated_at": (
            datetime.now(timezone.utc)
            - timedelta(seconds=age)
        ).isoformat()
    }))


def test_worker_not_started(client):
    state = get(client, "status")
    assert state["status"] == "NOT_STARTED"
    assert state["operational"] is False
    assert state["entries_allowed"] is False


def test_healthy_worker(client, monkeypatch):

    monkeypatch.setattr(
        api, "worker_process_alive", lambda pid: True
    )

    monkeypatch.setattr(
        api, "worker_lock_held", lambda: True
    )

    health()
    state = get(client, "status")
    assert state["operational"] is True
    assert state["entries_allowed"] is True


def test_stale_worker(client):
    health(age=120)
    state = get(client, "status")
    assert state["status"] == "STALE"
    assert state["operational"] is False
    assert state["entries_allowed"] is False


def test_future_worker_timestamp(client):
    health(age=-120)
    state = get(client, "status")
    assert state["status"] == "STALE"
    assert state["entries_allowed"] is False


@pytest.mark.parametrize("status", [
    "STOPPED", "STOPPING", "DEGRADED", "STARTING"
])
def test_nonoperational_worker(client, status):
    health(status=status)
    state = get(client, "status")
    assert state["operational"] is False
    assert state["entries_allowed"] is False


def test_corrupt_worker_health(client):
    api.STATE.write_text("invalid json")
    state = get(client, "status")
    assert state["status"] == "UNKNOWN"
    assert state["entries_allowed"] is False


def test_nonpaper_worker_rejected(client):
    health(execution="LIVE")
    state = get(client, "status")
    assert state["status"] == "UNKNOWN"
    assert state["entries_allowed"] is False


@pytest.mark.parametrize("alive,locked", [
    (False, False),
    (False, True),
    (True, False)
])
def test_worker_offline(client, monkeypatch, alive, locked):

    health()

    monkeypatch.setattr(
        api, "worker_process_alive", lambda pid: alive
    )

    monkeypatch.setattr(
        api, "worker_lock_held", lambda: locked
    )

    state = get(client, "status")

    assert state["status"] == "OFFLINE"
    assert state["operational"] is False
    assert state["entries_allowed"] is False


@pytest.mark.parametrize("pid", [
    None, 0, -1, True, "12345"
])
def test_invalid_worker_pid(pid):
    assert api.worker_process_alive(pid) is False


def test_missing_worker_lock(tmp_path, monkeypatch):

    monkeypatch.setattr(
        api, "LOCK", tmp_path / "missing.lock"
    )

    assert api.worker_lock_held() is False


def test_unlocked_worker_file(tmp_path, monkeypatch):

    lock = tmp_path / "worker.lock"
    lock.touch()

    monkeypatch.setattr(api, "LOCK", lock)

    assert api.worker_lock_held() is False


def test_locked_worker_file(tmp_path, monkeypatch):

    import fcntl

    lock = tmp_path / "worker.lock"

    monkeypatch.setattr(api, "LOCK", lock)

    with lock.open("a") as handle:

        fcntl.flock(
            handle, fcntl.LOCK_EX | fcntl.LOCK_NB
        )

        assert api.worker_lock_held() is True


def test_invalid_worker_model(client):

    health()

    payload = json.loads(api.STATE.read_text())
    payload["model"] = "UNKNOWN"
    api.STATE.write_text(json.dumps(payload))

    state = get(client, "status")

    assert state["status"] == "UNKNOWN"
    assert state["entries_allowed"] is False


@pytest.mark.parametrize("field,value", [
    ("paper_account", "wrong-account"),
    ("database", "wrong.db"),
    ("paper_account", None),
    ("database", None)
])
def test_worker_account_mismatch(client, field, value):
    health()

    payload = json.loads(api.STATE.read_text())

    if value is None:
        payload.pop(field)
    else:
        payload[field] = value

    api.STATE.write_text(json.dumps(payload))

    state = get(client, "status")

    assert state["status"] == "ACCOUNT_MISMATCH"
    assert state["operational"] is False
    assert state["entries_allowed"] is False
