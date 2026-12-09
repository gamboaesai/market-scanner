from decimal import Decimal as D
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.execution.forward_database import (
    connect, initialize_database
)
from app.execution.forward_portfolio import (
    portfolio_status,
    portfolio_transaction,
    account_snapshot,
    decimal_value
)

NOW = "2026-12-08T23:30:00+00:00"
TODAY = "2026-12-08"


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "portfolio.db"
    initialize_database(path)
    return path


def add_position(conn, symbol="BANK-USDT",
                 cost="250", risk="5"):

    signal_id = conn.execute("""
        INSERT INTO signals (
            strategy, symbol, decision_time,
            recorded_at, expires_at,
            stop_loss, take_profit, status, payload
        )
        VALUES (
            'BANK-001', ?, ?, ?, ?,
            '90', '130', 'FILLED', '{}'
        )
    """, (symbol, NOW, NOW, NOW)).lastrowid

    conn.execute("""
        INSERT INTO positions (
            signal_id, strategy, symbol, direction,
            contracts, base_quantity, contract_value,
            entry_price, entry_notional, entry_fee,
            entry_cost, stop_loss, take_profit,
            reserved_risk, entry_time, exchange_time,
            observed_at, status, entry_payload
        )
        VALUES (
            ?, 'BANK-001', ?, 'LONG',
            '1', '1', '1',
            '100', '100', '0.06',
            ?, '90', '130',
            ?, ?, ?, ?, 'OPEN', '{}'
        )
    """, (
        signal_id, symbol, cost, risk,
        NOW, NOW, NOW
    ))


def set_daily(conn, pnl="0", halted=0):

    conn.execute("""
        INSERT INTO daily_risk (
            utc_date, realized_pnl,
            halted, updated_at
        )
        VALUES (?, ?, ?, ?)
    """, (TODAY, pnl, halted, NOW))


def test_initial_account(db):

    state = portfolio_status(db, NOW)

    assert state["balance"] == D("1000")
    assert state["available_capital"] == D("1000")
    assert state["allocated_capital"] == 0
    assert state["open_risk"] == 0
    assert state["entries_allowed"] is True


def test_initial_risk_limits(db):

    state = portfolio_status(db, NOW)

    assert state["next_trade_risk_budget"] == D("5")
    assert state["portfolio_risk_remaining"] == D("10")
    assert state["daily_risk_remaining"] == D("20")
    assert state["remaining_positions"] == 2


def test_capital_reservation(db):

    with portfolio_transaction(db) as conn:
        add_position(conn)

    state = portfolio_status(db, NOW)

    assert state["allocated_capital"] == D("250")
    assert state["available_capital"] == D("750")
    assert state["open_risk"] == D("5")
    assert state["open_positions"] == 1
    assert state["open_symbols"] == ["BANK-USDT"]


def test_position_capacity(db):

    with portfolio_transaction(db) as conn:
        add_position(conn)
        add_position(conn, "BTC-USDT")

    state = portfolio_status(db, NOW)

    assert state["remaining_positions"] == 0
    assert state["entries_allowed"] is False
    assert state["next_trade_risk_budget"] == 0


def test_portfolio_risk_reservation(db):

    with portfolio_transaction(db) as conn:
        add_position(conn, risk="8")

    state = portfolio_status(db, NOW)

    assert state["portfolio_risk_remaining"] == D("2")
    assert state["next_trade_risk_budget"] == D("2")


def test_exhausted_portfolio_risk(db):

    with portfolio_transaction(db) as conn:
        add_position(conn, risk="10")

    assert portfolio_status(
        db, NOW
    )["entries_allowed"] is False


def test_exhausted_capital(db):

    with portfolio_transaction(db) as conn:
        add_position(conn, cost="1000")

    state = portfolio_status(db, NOW)

    assert state["available_capital"] == 0
    assert state["entries_allowed"] is False


@pytest.mark.parametrize("pnl", ["-20", "-25", "-100"])
def test_daily_loss_threshold(db, pnl):

    with portfolio_transaction(db) as conn:
        set_daily(conn, pnl)

    state = portfolio_status(db, NOW)

    assert state["daily_risk_remaining"] == 0
    assert state["entries_allowed"] is False


def test_daily_risk_reservation(db):

    with portfolio_transaction(db) as conn:
        set_daily(conn, "-17")
        add_position(conn, risk="1")

    state = portfolio_status(db, NOW)

    assert state["daily_risk_remaining"] == D("2")
    assert state["next_trade_risk_budget"] == D("2")


def test_daily_profit_does_not_expand_limit(db):

    with portfolio_transaction(db) as conn:
        set_daily(conn, "50")

    state = portfolio_status(db, NOW)

    assert state["daily_risk_remaining"] == D("20")


def test_daily_halt(db):

    with portfolio_transaction(db) as conn:
        set_daily(conn, "0", 1)

    state = portfolio_status(db, NOW)

    assert state["daily_halted"] is True
    assert state["entries_allowed"] is False
    assert state["next_trade_risk_budget"] == 0


def test_utc_day_rollover(db):

    with portfolio_transaction(db) as conn:
        set_daily(conn, "-20", 1)

    state = portfolio_status(
        db, "2026-12-09T00:00:01+00:00"
    )

    assert state["daily_realized_pnl"] == 0
    assert state["daily_halted"] is False
    assert state["entries_allowed"] is True


def test_balance_reconciliation(db):

    with portfolio_transaction(db) as conn:
        conn.execute("""
            UPDATE account SET balance='999'
            WHERE id=1
        """)

    with pytest.raises(
        RuntimeError, match="reconciliation"
    ):
        portfolio_status(db, NOW)


def test_reduced_balance_risk(db):

    with portfolio_transaction(db) as conn:
        conn.execute("""
            UPDATE account
            SET balance='500', realized_pnl='-500'
            WHERE id=1
        """)

    state = portfolio_status(db, NOW)

    assert state["next_trade_risk_budget"] == D("2.5")


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_invalid_decimal(value):

    with pytest.raises(ValueError):
        decimal_value(value)


@pytest.mark.parametrize("cost,risk", [
    ("0", "5"),
    ("-1", "5"),
    ("250", "0"),
    ("250", "-1")
])
def test_invalid_position_accounting(db, cost, risk):

    with portfolio_transaction(db) as conn:
        add_position(conn, cost=cost, risk=risk)

    with pytest.raises(RuntimeError):
        portfolio_status(db, NOW)


def test_transaction_required(db):

    conn = connect(db)

    try:
        with pytest.raises(
            RuntimeError, match="transaction"
        ):
            account_snapshot(conn, NOW)
    finally:
        conn.close()


def test_atomic_rollback(db):

    with pytest.raises(RuntimeError):

        with portfolio_transaction(db) as conn:
            add_position(conn)
            raise RuntimeError("Simulated failure")

    state = portfolio_status(db, NOW)

    assert state["open_positions"] == 0
    assert state["available_capital"] == D("1000")


def test_concurrent_capital_reservation(db):

    def reserve(symbol):

        with portfolio_transaction(db) as conn:

            state = account_snapshot(conn, NOW)

            if state["available_capital"] < D("750"):
                return False

            add_position(
                conn, symbol,
                cost="750", risk="5"
            )

            return True

    with ThreadPoolExecutor(max_workers=2) as pool:

        results = list(pool.map(
            reserve,
            ["BANK-USDT", "BTC-USDT"]
        ))

    assert sum(results) == 1

    state = portfolio_status(db, NOW)

    assert state["open_positions"] == 1
    assert state["available_capital"] == D("250")


def test_decimal_precision(db):

    with portfolio_transaction(db) as conn:
        add_position(
            conn,
            cost="123.123456789",
            risk="1.123456789"
        )

    state = portfolio_status(db, NOW)

    assert state["available_capital"] == D("876.876543211")
    assert state["open_risk"] == D("1.123456789")
