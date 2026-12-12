import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.execution import forward_api

from app.execution.forward_database import (
    initialize_database
)

from app.execution.automation_control import (
    get_control,
    change_control
)

TOKEN = "test-control-token-" + "a" * 40

HEADERS = {
    "Origin": "http://localhost:5173",
    "X-Control-Token": TOKEN
}


@pytest.fixture
def client(tmp_path, monkeypatch):

    database = tmp_path / "execution.db"

    initialize_database(database)

    monkeypatch.setenv(
        "LIMITLESS_CONTROL_TOKEN", TOKEN
    )

    monkeypatch.setattr(
        forward_api,
        "get_control",
        lambda: get_control(database)
    )

    monkeypatch.setattr(
        forward_api,
        "change_control",
        lambda action: change_control(
            action, database
        )
    )

    monkeypatch.setattr(
        forward_api, "STATE", tmp_path / "health.json"
    )

    monkeypatch.setattr(
        forward_api, "worker_process_alive", lambda pid: True
    )

    monkeypatch.setattr(
        forward_api, "worker_lock_held", lambda: True
    )

    from datetime import datetime, timezone
    import json

    forward_api.STATE.write_text(json.dumps({
        "execution": "PAPER",
        "execution_version": "0.2.0",
        "model": "FORWARD_ORDERBOOK_PAPER",
        "paper_account": forward_api.ACTIVE_ACCOUNT,
        "database": forward_api.DB.name,
        "status": "IDLE",
        "pid": 12345,
        "entries_allowed": False,
        "updated_at": datetime.now(timezone.utc).isoformat()
    }))

    app = FastAPI()
    app.include_router(forward_api.router)

    with TestClient(
        app,
        client=("127.0.0.1", 50000)
    ) as test_client:
        yield test_client


URL = "/api/execution/v2/control"


def command(client, action, headers=HEADERS):
    return client.post(
        URL,
        json={"action": action},
        headers=headers
    )


def test_read_control(client):
    response = client.get(URL)

    assert response.status_code == 200
    assert response.json()["execution"] == "PAPER"
    assert response.json()["control"]["state"] == "RUNNING"


def test_pause(client):
    response = command(client, "pause")

    assert response.status_code == 200
    assert response.json()["control"]["state"] == "PAUSED"


def test_resume(client):
    command(client, "pause")
    response = command(client, "resume")

    assert response.json()["control"]["state"] == "RUNNING"


def test_lock(client):
    response = command(client, "lock")

    assert response.json()["control"]["state"] == "LOCKED"


def test_locked_resume_rejected(client):
    command(client, "lock")

    assert command(
        client, "resume"
    ).status_code == 409


def test_unlock_remains_paused(client):
    command(client, "lock")
    response = command(client, "unlock")

    assert response.json()["control"]["state"] == "PAUSED"


def test_invalid_action(client):
    assert command(
        client, "live"
    ).status_code == 422


def test_missing_token(client):
    response = command(
        client,
        "pause",
        {"Origin": "http://localhost:5173"}
    )

    assert response.status_code == 401


def test_wrong_token(client):
    response = command(
        client,
        "pause",
        {
            **HEADERS,
            "X-Control-Token": "incorrect"
        }
    )

    assert response.status_code == 401


def test_invalid_origin(client):
    response = command(
        client,
        "pause",
        {
            **HEADERS,
            "Origin": "https://example.com"
        }
    )

    assert response.status_code == 403


def test_missing_configuration(client, monkeypatch):
    monkeypatch.delenv(
        "LIMITLESS_CONTROL_TOKEN",
        raising=False
    )

    assert command(
        client, "pause"
    ).status_code == 401


def test_unauthorized_state_unchanged(client):
    command(
        client,
        "lock",
        {
            **HEADERS,
            "X-Control-Token": "invalid"
        }
    )

    response = client.get(URL)

    assert response.json()["control"]["state"] == "RUNNING"


def test_remote_client_rejected():
    app = FastAPI()
    app.include_router(forward_api.router)

    with TestClient(
        app,
        client=("192.0.2.10", 50000)
    ) as remote:

        assert command(
            remote, "pause"
        ).status_code == 403


@pytest.mark.parametrize("field,value", [
    ("paper_account", "wrong-account"),
    ("database", "wrong.db"),
    ("paper_account", None),
    ("database", None),
    ("status", "DEGRADED"),
    ("status", "STOPPED"),
    ("updated_at", "2000-01-01T00:00:00+00:00")
])
def test_resume_unsafe_worker_rejected(client, field, value):
    import json

    command(client, "pause")

    payload = json.loads(forward_api.STATE.read_text())

    if value is None:
        payload.pop(field)
    else:
        payload[field] = value

    forward_api.STATE.write_text(json.dumps(payload))

    response = command(client, "resume")

    assert response.status_code == 409
    assert client.get(URL).json()["control"]["state"] == "PAUSED"


def test_resume_missing_health_rejected(client):
    command(client, "pause")
    forward_api.STATE.unlink()

    assert command(client, "resume").status_code == 409
    assert client.get(URL).json()["control"]["state"] == "PAUSED"


def test_resume_dead_worker_rejected(client, monkeypatch):
    command(client, "pause")

    monkeypatch.setattr(
        forward_api, "worker_process_alive", lambda pid: False
    )

    assert command(client, "resume").status_code == 409
    assert client.get(URL).json()["control"]["state"] == "PAUSED"


def test_lock_available_during_account_mismatch(client):
    import json

    payload = json.loads(forward_api.STATE.read_text())
    payload["paper_account"] = "wrong-account"
    forward_api.STATE.write_text(json.dumps(payload))

    response = command(client, "lock")

    assert response.status_code == 200
    assert response.json()["control"]["state"] == "LOCKED"
