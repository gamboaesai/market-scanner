from fastapi.testclient import TestClient

from app.main import app
from app.execution import forward_analytics
from app.execution.forward_database import initialize_database


def test_analytics_endpoint(tmp_path, monkeypatch):

    path = tmp_path / "analytics.db"
    initialize_database(path)

    original = forward_analytics.strategy_analytics

    monkeypatch.setattr(
        forward_analytics,
        "strategy_analytics",
        lambda: original(path)
    )

    client = TestClient(app)

    response = client.get("/api/execution/v2/analytics")

    assert response.status_code == 200

    data = response.json()

    assert data["execution"] == "PAPER"
    assert data["execution_version"] == "0.2.0"
    assert data["model"] == "FORWARD_ORDERBOOK_PAPER"

    analytics = data["analytics"]

    assert analytics["validated_profitability"] is False
    assert analytics["summary"]["trades"] == 0
    assert analytics["by_symbol"] == []
    assert analytics["by_strategy"] == []
    assert analytics["by_exit_reason"] == []
    assert analytics["signals"]["total"] == 0
    assert analytics["execution_errors"] == []


def test_analytics_openapi_registration():

    paths = app.openapi()["paths"]

    assert "/api/execution/v2/analytics" in paths
    assert "get" in paths["/api/execution/v2/analytics"]
