import pandas as pd
import pytest

from contextlib import closing
from app.execution import journal, monitor
from app.execution.portfolio import (
    initialize_portfolio,
    portfolio_status
)


@pytest.fixture
def position(tmp_path, monkeypatch):
    monkeypatch.setattr(
        journal, "DB", tmp_path / "test_execution.db"
    )

    initialize_portfolio()

    with closing(journal.connect()) as conn, conn:
        conn.execute("""
            INSERT INTO paper_trades (
                signal_id, symbol, direction,
                entry_time, entry, stop_loss,
                take_profit, quantity, notional,
                risk_usdt, entry_fee, status
            )
            VALUES (
                1, 'TEST-USDT', 'LONG',
                '2026-12-08T08:50:00+00:00',
                100, 95, 115, 0.9, 90,
                5, 0.054, 'OPEN'
            )
        """)

        return dict(conn.execute(
            "SELECT * FROM paper_trades"
        ).fetchone())


def candle():
    return {
        "timestamp": pd.Timestamp(
            "2026-12-08T08:50:00Z"
        )
    }


def test_profitable_exit(position):
    monitor.close_position(
        position, candle(), 115, "PROFIT TARGET"
    )

    status = portfolio_status()

    assert status["balance"] > 1000
    assert status["closed_trades"] == 1
    assert status["open_positions"] == 0
    assert status["allocated_capital"] == 0


def test_stop_loss_exit(position):
    monitor.close_position(
        position, candle(), 95, "STOP LOSS"
    )

    status = portfolio_status()

    assert status["balance"] < 1000
    assert status["realized_pnl"] < 0
    assert status["open_positions"] == 0


def test_duplicate_exit_prevention(position):
    monitor.close_position(
        position, candle(), 115, "PROFIT TARGET"
    )

    balance = portfolio_status()["balance"]

    result = monitor.close_position(
        position, candle(), 115, "PROFIT TARGET"
    )

    assert result == "ALREADY CLOSED"
    assert portfolio_status()["balance"] == balance


def test_pnl_accounting(position):
    monitor.close_position(
        position, candle(), 115, "PROFIT TARGET"
    )

    exit_price = 115 * (1 - monitor.SLIPPAGE)

    expected = (
        (exit_price - 100) * 0.9
        - 0.054
        - exit_price * 0.9 * monitor.FEE
    )

    status = portfolio_status()

    assert status["realized_pnl"] == pytest.approx(expected)
    assert status["balance"] == pytest.approx(1000 + expected)
    assert status["net_pnl"] == pytest.approx(expected)


@pytest.mark.parametrize(
    "opening,high,low,close,expected",
    [
        (100, 116, 99, 110, "PROFIT TARGET"),
        (100, 103, 94, 96, "STOP LOSS"),
        (100, 116, 94, 105, "STOP LOSS"),
        (92, 94, 90, 93, "GAP STOP"),
        (117, 120, 116, 118, "PROFIT TARGET"),
        (100, 104, 98, 102, "OPEN"),
    ]
)
def test_candle_exit(
    position, monkeypatch,
    opening, high, low, close, expected
):
    entry = pd.Timestamp(position["entry_time"])

    df = pd.DataFrame({
        "timestamp": pd.date_range(
            end=entry, periods=60, freq="5min"
        ),
        "open": 100.0,
        "high": 101.0,
        "low": 99.0,
        "close": 100.0,
        "volume": 1000.0
    })

    df.loc[df.index[-1], [
        "open", "high", "low", "close"
    ]] = [opening, high, low, close]

    monkeypatch.setattr(
        monitor, "fetch_candles",
        lambda *args: df.copy()
    )

    fixed_now = entry + pd.Timedelta(minutes=5)

    monkeypatch.setattr(
        pd.Timestamp, "now",
        classmethod(lambda cls, tz=None: fixed_now)
    )

    result = monitor.monitor_position(position)

    assert result.startswith(expected)

    status = portfolio_status()

    if expected == "OPEN":
        assert status["open_positions"] == 1
    else:
        assert status["closed_trades"] == 1
        assert status["open_positions"] == 0


def test_maximum_holding_time(position, monkeypatch):
    entry = pd.Timestamp(position["entry_time"])

    df = pd.DataFrame({
        "timestamp": pd.date_range(
            start=entry - pd.Timedelta(minutes=295),
            periods=68,
            freq="5min"
        ),
        "open": 100.0,
        "high": 104.0,
        "low": 98.0,
        "close": 102.0,
        "volume": 1000.0
    })

    fixed_now = entry + pd.Timedelta(minutes=45)

    monkeypatch.setattr(
        pd.Timestamp, "now",
        classmethod(lambda cls, tz=None: fixed_now)
    )

    monkeypatch.setattr(
        monitor, "fetch_candles",
        lambda *args: df.copy()
    )

    result = monitor.monitor_position(position)

    assert result.startswith("TIME EXIT")
    assert portfolio_status()["closed_trades"] == 1

    with closing(journal.connect()) as conn:
        trade = conn.execute(
            "SELECT * FROM paper_trades"
        ).fetchone()

    assert pd.Timestamp(trade["exit_time"]) == fixed_now


def test_stale_position_data(position, monkeypatch):
    entry = pd.Timestamp(position["entry_time"])

    df = pd.DataFrame({
        "timestamp": pd.date_range(
            end=entry, periods=60, freq="5min"
        ),
        "open": 100.0,
        "high": 101.0,
        "low": 99.0,
        "close": 100.0,
        "volume": 1000.0
    })

    fixed_now = entry + pd.Timedelta(minutes=15)

    monkeypatch.setattr(
        pd.Timestamp, "now",
        classmethod(lambda cls, tz=None: fixed_now)
    )

    monkeypatch.setattr(
        monitor, "fetch_candles",
        lambda *args: df.copy()
    )

    assert monitor.monitor_position(position) == (
        "STALE POSITION DATA"
    )

    errors = monitor.monitor_positions()

    assert len(errors) == 1
    assert errors[0]["error"] == "STALE POSITION DATA"
    assert portfolio_status()["open_positions"] == 1
