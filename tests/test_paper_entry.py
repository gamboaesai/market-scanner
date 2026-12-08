import pandas as pd
import pytest

from contextlib import closing
from app.execution import journal, paper
from app.execution.portfolio import (
    initialize_portfolio,
    portfolio_status
)


@pytest.fixture
def signal(tmp_path, monkeypatch):
    monkeypatch.setattr(
        journal, "DB", tmp_path / "entry_test.db"
    )

    initialize_portfolio()

    with closing(journal.connect()) as conn, conn:
        conn.execute("""
            INSERT INTO signals (
                strategy, symbol, decision_time,
                recorded_at, direction, entry,
                stop_loss, take_profit, quantity,
                risk_usdt, net_rr, relative_volume,
                status, payload
            )
            VALUES (
                'BANK-001', 'TEST-USDT',
                '2026-12-08T08:45:00+00:00',
                '2026-12-08T08:46:00+00:00',
                'LONG', 100, 95, 115, 1,
                5, 2.8, 3, 'RECORDED', '{}'
            )
        """)

        return dict(conn.execute(
            "SELECT * FROM signals"
        ).fetchone())


def mock_market(monkeypatch, opening, now):
    df = pd.DataFrame({
        "timestamp": [
            pd.Timestamp("2026-12-08T08:50:00Z")
        ],
        "open": [float(opening)]
    })

    fixed_now = pd.Timestamp(now)

    monkeypatch.setattr(
        pd.Timestamp, "now",
        classmethod(lambda cls, tz=None: fixed_now)
    )

    monkeypatch.setattr(
        paper, "fetch_candles",
        lambda *args: df.copy()
    )


def test_valid_entry(signal, monkeypatch):
    mock_market(
        monkeypatch, 100,
        "2026-12-08T08:55:00Z"
    )

    result = paper.execute_signal(signal)

    assert result.startswith("PAPER FILLED")

    status = portfolio_status()

    assert status["open_positions"] == 1
    assert status["open_risk"] <= 5.000001
    assert status["available_capital"] > 0


def test_duplicate_entry(signal, monkeypatch):
    mock_market(
        monkeypatch, 100,
        "2026-12-08T08:55:00Z"
    )

    paper.execute_signal(signal)

    result = paper.execute_signal(signal)

    assert result == "ALREADY PROCESSED"
    assert portfolio_status()["open_positions"] == 1


def test_incomplete_candle(signal, monkeypatch):
    mock_market(
        monkeypatch, 100,
        "2026-12-08T08:53:00Z"
    )

    result = paper.execute_signal(signal)

    assert result == "WAITING FOR ENTRY CANDLE"
    assert portfolio_status()["open_positions"] == 0


def test_insufficient_reward(signal, monkeypatch):
    mock_market(
        monkeypatch, 110,
        "2026-12-08T08:55:00Z"
    )

    result = paper.execute_signal(signal)

    assert result == "INSUFFICIENT REWARD"
    assert portfolio_status()["open_positions"] == 0


def test_invalid_entry(signal, monkeypatch):
    mock_market(
        monkeypatch, 94,
        "2026-12-08T08:55:00Z"
    )

    result = paper.execute_signal(signal)

    assert result == "REJECTED ENTRY"
    assert portfolio_status()["open_positions"] == 0


def test_expired_signal(signal, monkeypatch):
    signal["recorded_at"] = (
        "2026-12-08T09:01:00+00:00"
    )

    mock_market(
        monkeypatch, 100,
        "2026-12-08T09:10:00Z"
    )

    result = paper.execute_signal(signal)

    assert result == "EXPIRED"
    assert portfolio_status()["open_positions"] == 0


def test_stale_historical_entry(signal, monkeypatch):
    mock_market(
        monkeypatch, 100,
        "2026-12-08T09:20:00Z"
    )

    result = paper.execute_signal(signal)

    assert result == "STALE ENTRY"
    assert portfolio_status()["open_positions"] == 0


def test_processed_signal_immutable(signal, monkeypatch):
    mock_market(
        monkeypatch, 100,
        "2026-12-08T08:55:00Z"
    )

    assert paper.execute_signal(signal).startswith(
        "PAPER FILLED"
    )

    mock_market(
        monkeypatch, 94,
        "2026-12-08T09:20:00Z"
    )

    assert paper.execute_signal(signal) == "ALREADY PROCESSED"

    with closing(journal.connect()) as conn:
        status = conn.execute(
            "SELECT status FROM signals WHERE id = ?",
            (signal["id"],)
        ).fetchone()["status"]

    assert status == "FILLED"


def seed_position(symbol, risk, notional):
    with closing(journal.connect()) as conn, conn:
        conn.execute("""
            INSERT INTO paper_trades (
                signal_id, symbol, direction,
                entry_time, entry, stop_loss,
                take_profit, quantity, notional,
                risk_usdt, entry_fee, status
            )
            VALUES (
                ?, ?, 'LONG',
                '2026-12-08T08:45:00+00:00',
                100, 95, 115, ?, ?, ?, ?, 'OPEN'
            )
        """, (
            100 + conn.execute(
                "SELECT COUNT(*) FROM paper_trades"
            ).fetchone()[0],
            symbol,
            notional / 100,
            notional,
            risk,
            notional * paper.FEE
        ))


def test_portfolio_position_limit(signal, monkeypatch):
    seed_position("FIRST-USDT", 2, 100)
    seed_position("SECOND-USDT", 2, 100)

    mock_market(
        monkeypatch, 100,
        "2026-12-08T08:55:00Z"
    )

    assert paper.execute_signal(signal) == "POSITION LIMIT"
    assert portfolio_status()["open_positions"] == 2


def test_portfolio_risk_limit(signal, monkeypatch):
    seed_position("FIRST-USDT", 7, 100)

    mock_market(
        monkeypatch, 100,
        "2026-12-08T08:55:00Z"
    )

    assert paper.execute_signal(signal) == "PORTFOLIO RISK LIMIT"
    assert portfolio_status()["open_positions"] == 1


def test_duplicate_market_position(signal, monkeypatch):
    seed_position(signal["symbol"], 2, 100)

    mock_market(
        monkeypatch, 100,
        "2026-12-08T08:55:00Z"
    )

    assert paper.execute_signal(signal) == "DUPLICATE POSITION"
    assert portfolio_status()["open_positions"] == 1


def test_insufficient_available_capital(signal, monkeypatch):
    seed_position("FIRST-USDT", 2, 990)

    mock_market(
        monkeypatch, 100,
        "2026-12-08T08:55:00Z"
    )

    assert paper.execute_signal(signal) == "INSUFFICIENT CAPITAL"
    assert portfolio_status()["open_positions"] == 1


def test_chronological_conflict(signal, monkeypatch):
    seed_position("FIRST-USDT", 2, 100)

    with closing(journal.connect()) as conn, conn:
        conn.execute("""
            UPDATE paper_trades
            SET entry_time = ?
        """, ("2026-12-08T08:55:00+00:00",))

    mock_market(
        monkeypatch, 100,
        "2026-12-08T08:55:00Z"
    )

    assert paper.execute_signal(signal) == "CHRONOLOGY CONFLICT"
    assert portfolio_status()["open_positions"] == 1


@pytest.mark.parametrize("pnl,blocked", [
    (-19.99, False),
    (-20.00, True),
    (-25.00, True),
    (10.00, False)
])
def test_daily_loss_enforcement(signal, monkeypatch, pnl, blocked):
    from app.execution import circuit_breaker
    from datetime import datetime, timezone

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(
                2026, 12, 8, 8, 55,
                tzinfo=timezone.utc
            )

    monkeypatch.setattr(
        circuit_breaker, "datetime", FixedClock
    )

    seed_position("PREVIOUS-USDT", 5, 100)

    with closing(journal.connect()) as conn, conn:
        conn.execute("""
            UPDATE paper_trades
            SET status = 'CLOSED',
                exit_time = ?,
                pnl = ?,
                exit_reason = 'TEST'
        """, (
            "2026-12-08T08:50:00+00:00",
            pnl
        ))

        conn.execute("""
            UPDATE paper_account
            SET balance = initial_capital + ?,
                realized_pnl = ?
            WHERE id = 1
        """, (pnl, pnl))

    mock_market(
        monkeypatch, 100,
        "2026-12-08T08:55:00Z"
    )

    result = paper.execute_signal(signal)

    with closing(journal.connect()) as conn:
        status = conn.execute(
            "SELECT status FROM signals WHERE id = ?",
            (signal["id"],)
        ).fetchone()["status"]

    if blocked:
        assert result == "DAILY LOSS LIMIT"
        assert status == "REJECTED_DAILY_LOSS"
        assert portfolio_status()["open_positions"] == 0
    else:
        assert result.startswith("PAPER FILLED")
        assert status == "FILLED"
        assert portfolio_status()["open_positions"] == 1
