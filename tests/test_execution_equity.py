import pytest
import pandas as pd

from contextlib import closing
from fastapi.testclient import TestClient

from app.main import app
from app.execution import journal
from app.execution.equity import equity_report
from app.execution.portfolio import initialize_portfolio
from app.execution.valuation import (
    initialize_valuations,
    save_valuation
)


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.setattr(
        journal, "DB", tmp_path / "equity_test.db"
    )

    initialize_portfolio()
    initialize_valuations()


def add_position():
    now = pd.Timestamp.now(tz="UTC")

    with closing(journal.connect()) as conn, conn:
        cursor = conn.execute("""
            INSERT INTO paper_trades (
                signal_id, symbol, direction,
                entry_time, entry, stop_loss,
                take_profit, quantity, notional,
                risk_usdt, entry_fee, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            1, "TEST-USDT", "LONG",
            (now - pd.Timedelta(minutes=15)).isoformat(),
            100, 95, 115, 1, 100,
            5, 0.06, "OPEN"
        ))

        position = dict(conn.execute("""
            SELECT * FROM paper_trades WHERE id = ?
        """, (cursor.lastrowid,)).fetchone())

    return position


def mark_position(position, age_minutes=2, price=105):
    candle = {
        "timestamp": (
            pd.Timestamp.now(tz="UTC")
            - pd.Timedelta(minutes=age_minutes + 5)
        ),
        "close": price
    }

    return save_valuation(position, candle)


def test_empty_portfolio(database):
    result = equity_report()

    assert result["estimated_equity"] == 1000
    assert result["unrealized_pnl"] == 0
    assert result["open_positions"] == 0


def test_missing_valuation(database):
    add_position()

    result = equity_report()

    assert result["estimated_equity"] is None
    assert result["unrealized_pnl"] is None
    assert result["valuation_status"] == "INCOMPLETE"


def test_fresh_valuation(database):
    position = add_position()
    mark = mark_position(position)

    result = equity_report()

    assert result["valuation_status"] == "FRESH"
    assert result["fresh_positions"] == 1

    assert result["estimated_equity"] == pytest.approx(
        1000 + mark["unrealized_pnl"]
    )


def test_stale_valuation(database):
    position = add_position()
    mark_position(position, age_minutes=10)

    result = equity_report()

    assert result["estimated_equity"] is None
    assert result["positions"][0]["valuation_status"] == "STALE"


def test_future_valuation(database):
    position = add_position()
    mark_position(position, age_minutes=-2)

    result = equity_report()

    assert result["estimated_equity"] is None


def test_position_timer(database):
    position = add_position()
    mark_position(position)

    result = equity_report()["positions"][0]

    assert result["holding_minutes"] == pytest.approx(
        15, abs=0.1
    )

    assert result["remaining_minutes"] == pytest.approx(
        30, abs=0.1
    )


def test_stop_target_distance(database):
    position = add_position()
    mark_position(position, price=105)

    result = equity_report()["positions"][0]

    assert result["distance_to_stop_pct"] == pytest.approx(
        10 / 105 * 100
    )

    assert result["distance_to_target_pct"] == pytest.approx(
        10 / 105 * 100
    )


def test_older_valuation_cannot_overwrite(database):
    position = add_position()

    mark_position(position, age_minutes=2, price=105)
    mark_position(position, age_minutes=4, price=101)

    result = equity_report()["positions"][0]

    assert result["market_price"] == 105


def test_closed_position_excluded(database):
    position = add_position()
    mark_position(position)

    with closing(journal.connect()) as conn, conn:
        conn.execute("""
            UPDATE paper_trades
            SET status = 'CLOSED'
            WHERE id = ?
        """, (position["id"],))

    result = equity_report()

    assert result["open_positions"] == 0
    assert result["unrealized_pnl"] == 0


def test_equity_endpoint(database):
    with TestClient(app) as client:
        response = client.get("/api/execution/equity")

        assert response.status_code == 200
        assert response.json()["execution"] == "PAPER"


def test_equity_read_only(database):
    with TestClient(app) as client:
        response = client.post("/api/execution/equity")

        assert response.status_code == 405
