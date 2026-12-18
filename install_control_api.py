from pathlib import Path

api = Path("app/execution/forward_api.py")
tests = Path("tests/test_control_api.py")

assert not tests.exists()

source = api.read_text()

assert '@router.get("/control")' not in source
assert '@router.post("/control")' not in source

addition = '''

# Local paper automation controls

import hmac

from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel

from app.execution.automation_control import (
    get_control,
    change_control
)


class ControlCommand(BaseModel):
    action: Literal[
        "resume",
        "pause",
        "lock",
        "unlock"
    ]


def authorize_control(request: Request):

    if (
        request.client is None
        or request.client.host not in {
            "127.0.0.1",
            "::1"
        }
    ):
        raise HTTPException(
            status_code=403,
            detail="Local access required"
        )

    if request.headers.get("origin") not in {
        "http://localhost:5173",
        "http://127.0.0.1:5173"
    }:
        raise HTTPException(
            status_code=403,
            detail="Invalid control origin"
        )

    expected = os.environ.get(
        "LIMITLESS_CONTROL_TOKEN", ""
    )

    supplied = request.headers.get(
        "X-Control-Token", ""
    )

    if (
        len(expected) < 32
        or not hmac.compare_digest(
            supplied.encode(),
            expected.encode()
        )
    ):
        raise HTTPException(
            status_code=401,
            detail="Control authentication required"
        )


@router.get("/control")
def automation_status():

    try:
        return envelope(control=get_control())

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Automation state unavailable"
        )


@router.post("/control")
def automation_command(
    command: ControlCommand,
    request: Request
):

    authorize_control(request)

    try:
        result = change_control(command.action)

    except ValueError:
        raise HTTPException(
            status_code=409,
            detail="Invalid automation transition"
        )

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Automation control unavailable"
        )

    return envelope(control=result)
'''

test_source = '''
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
'''

updates = {
    api: source + addition,
    tests: test_source.lstrip()
}

for path, content in updates.items():
    compile(content, str(path), "exec")

for path, content in updates.items():
    path.write_text(content)
    print("INSTALLED:", path)

print("Automation Control API installation complete.")
