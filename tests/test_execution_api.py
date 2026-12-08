import sqlite3
import pytest

from fastapi.testclient import TestClient

from app.main import app
from app.execution import journal, api
from app.execution.portfolio import initialize_portfolio


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(
        journal, "DB", tmp_path / "api_test.db"
    )

    initialize_portfolio()

    with TestClient(app) as test_client:
        yield test_client


def test_performance_endpoint(client):
    response = client.get(
        "/api/execution/performance"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["execution"] == "PAPER"
    assert data["account"]["balance"] == 1000
    assert data["metrics"]["total_trades"] == 0
    assert data["metrics"]["win_rate_pct"] is None


def test_portfolio_endpoint(client):
    response = client.get(
        "/api/execution/portfolio"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["execution"] == "PAPER"
    assert data["available_capital"] == 1000
    assert data["allocated_capital"] == 0
    assert data["open_positions"] == 0
    assert data["open_risk"] == 0


def test_trade_history_endpoint(client):
    response = client.get(
        "/api/execution/trades"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["execution"] == "PAPER"
    assert data["open_positions"] == []
    assert data["closed_trades"] == []


def test_database_failure(client, monkeypatch):
    def unavailable():
        raise sqlite3.OperationalError(
            "Simulated database failure"
        )

    monkeypatch.setattr(
        api, "performance_report", unavailable
    )

    response = client.get(
        "/api/execution/performance"
    )

    assert response.status_code == 503


@pytest.mark.parametrize("endpoint", [
    "/api/execution/performance",
    "/api/execution/portfolio",
    "/api/execution/trades"
])
def test_read_only_endpoints(client, endpoint):
    response = client.post(endpoint, json={})

    assert response.status_code == 405
