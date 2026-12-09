import json
from dataclasses import replace
from decimal import Decimal as D
from concurrent.futures import ThreadPoolExecutor

import pytest
import pandas as pd

from app.execution.forward_database import (
    initialize_database, database_status, connect
)
from app.execution.forward_signals import register_signal
from app.execution.forward_entry import execute_entry
from app.execution.forward_exit import execute_exit
from app.execution.forward_portfolio import (
    portfolio_status, portfolio_transaction
)
from app.execution.orderbook import OrderBook
from app.execution.instruments import Instrument

ENTRY = "2026-12-08T23:00:03Z"
NOW = "2026-12-08T23:05:00Z"


def make_book(bid, now=NOW, depth=1000,
              symbol="BANK-USDT"):

    bid = D(str(bid))
    timestamp = pd.Timestamp(now).isoformat()

    return OrderBook(
        symbol=symbol,
        bids=(
            (float(bid), depth),
            (float(bid-D("0.01")), depth)
        ),
        asks=((float(bid+D("0.01")), 1000),),
        exchange_time=timestamp,
        observed_at=timestamp,
        latency_ms=100,
        age_seconds=0
    )


@pytest.fixture
def instrument():
    return Instrument(
        symbol="BANK-USDT",
        base_currency="BANK",
        quote_currency="USDT",
        contract_value=D("1"),
        min_size=D("0.01"),
        lot_size=D("0.01"),
        tick_size=D("0.01"),
        max_market_size=D("10000")
    )


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "exit.db"
    initialize_database(path)
    return path


def open_position(db, instrument):

    signal = {
        "strategy": "BANK-001",
        "symbol": instrument.symbol,
        "direction": "LONG",
        "execution": "PAPER",
        "status": "QUALIFIED",
        "decision_time": "2026-12-08T23:00:00Z",
        "price": "100",
        "trade": {
            "stop_loss": "98",
            "take_profit": "106"
        }
    }

    registered = register_signal(
        signal, db, "2026-12-08T23:00:01Z"
    )

    return execute_entry(
        registered["signal_id"],
        make_book(
            "99.99",
            "2026-12-08T23:00:02Z",
            symbol=instrument.symbol
        ),
        instrument, db, ENTRY
    )


@pytest.fixture
def position(db, instrument):
    return open_position(db, instrument)


def close(db, position, instrument, bid, now=NOW):

    return execute_exit(
        position["position_id"],
        make_book(bid, now, symbol=instrument.symbol),
        instrument, db, now
    )


def test_take_profit(db, position, instrument):

    result = close(db, position, instrument, "106")

    assert result["status"] == "CLOSED"
    assert result["exit_reason"] == "TAKE_PROFIT"
    assert result["realized_pnl"] > 0


def test_stop_loss(db, position, instrument):

    result = close(db, position, instrument, "98")

    assert result["status"] == "CLOSED"
    assert result["exit_reason"] == "STOP_LOSS"
    assert result["realized_pnl"] < 0


def test_no_exit_trigger(db, position, instrument):

    result = close(db, position, instrument, "101")

    assert result["status"] == "OPEN"
    assert result["reason"] == "NO_EXIT_TRIGGER"


def test_time_exit(db, position, instrument):

    result = close(
        db, position, instrument, "101",
        "2026-12-08T23:45:03Z"
    )

    assert result["exit_reason"] == "TIME_EXIT"


def test_before_time_limit(db, position, instrument):

    result = close(
        db, position, instrument, "101",
        "2026-12-08T23:45:02Z"
    )

    assert result["status"] == "OPEN"


def test_stop_priority_over_time(db, position, instrument):

    result = close(
        db, position, instrument, "97",
        "2026-12-08T23:46:00Z"
    )

    assert result["exit_reason"] == "STOP_LOSS"


def test_gap_below_stop(db, position, instrument):

    result = close(db, position, instrument, "90")

    assert result["exit_price"] == D("90")
    assert result["realized_pnl"] < -D("5")


def test_exact_pnl(db, position, instrument):

    result = close(db, position, instrument, "106")

    quantity = position["plan"]["base_quantity"]
    notional = quantity * D("106")
    fee = notional * D("0.0006")

    expected = (
        notional - fee
        - position["plan"]["entry_cost"]
    )

    assert result["realized_pnl"] == expected
    assert result["exit_fee"] == fee


def test_balance_reconciliation(db, position, instrument):

    result = close(db, position, instrument, "106")

    state = portfolio_status(db, NOW)

    assert state["balance"] == (
        D("1000") + result["realized_pnl"]
    )

    assert state["realized_pnl"] == result["realized_pnl"]


def test_capital_release(db, position, instrument):

    close(db, position, instrument, "106")

    state = portfolio_status(db, NOW)

    assert state["allocated_capital"] == 0
    assert state["open_risk"] == 0
    assert state["open_positions"] == 0
    assert state["available_capital"] == state["balance"]


def test_daily_pnl(db, position, instrument):

    result = close(db, position, instrument, "98")

    assert result["portfolio"]["daily_realized_pnl"] == (
        result["realized_pnl"]
    )


def test_daily_circuit_breaker(db, position, instrument):

    result = close(db, position, instrument, "80")

    state = result["portfolio"]

    assert state["daily_realized_pnl"] <= -D("20")
    assert state["daily_halted"] is True
    assert state["entries_allowed"] is False


def test_halt_event(db, position, instrument):

    close(db, position, instrument, "80")

    conn = connect(db)
    try:
        count = conn.execute("""
            SELECT COUNT(*) FROM execution_events
            WHERE event_type='DAILY_RISK_HALTED'
        """).fetchone()[0]

        assert count == 1
    finally:
        conn.close()


def test_halt_remains_latched(db, position, instrument):

    with portfolio_transaction(db) as conn:
        conn.execute("""
            INSERT INTO daily_risk (
                utc_date, realized_pnl,
                halted, halt_reason, updated_at
            )
            VALUES (
                '2026-12-08', '-20', 1,
                'DAILY_LOSS_LIMIT', ?
            )
        """, (NOW,))

    result = close(db, position, instrument, "110")

    assert result["portfolio"]["daily_realized_pnl"] > -D("20")
    assert result["portfolio"]["daily_halted"] is True
    assert result["portfolio"]["entries_allowed"] is False


def test_halt_resets_next_utc_day(db, position, instrument):

    close(db, position, instrument, "80")

    state = portfolio_status(
        db, "2026-12-09T00:00:01Z"
    )

    assert state["daily_halted"] is False
    assert state["daily_realized_pnl"] == 0
    assert state["entries_allowed"] is True


def test_duplicate_exit(db, position, instrument):

    close(db, position, instrument, "106")

    with pytest.raises(ValueError, match="not open"):
        close(db, position, instrument, "106")


def test_unknown_position(db, instrument):

    with pytest.raises(ValueError, match="Unknown"):
        execute_exit(
            999999, make_book("106"),
            instrument, db, NOW
        )


def test_book_mismatch(db, position, instrument):

    with pytest.raises(ValueError, match="book mismatch"):
        execute_exit(
            position["position_id"],
            make_book("106", symbol="BTC-USDT"),
            instrument, db, NOW
        )


def test_instrument_mismatch(db, position, instrument):

    with pytest.raises(ValueError, match="instrument mismatch"):
        execute_exit(
            position["position_id"],
            make_book("106"),
            replace(instrument, symbol="BTC-USDT"),
            db, NOW
        )


def test_contract_change(db, position, instrument):

    with pytest.raises(ValueError, match="specification changed"):
        execute_exit(
            position["position_id"],
            make_book("106"),
            replace(instrument, contract_value=D("2")),
            db, NOW
        )


def test_stale_exit_snapshot(db, position, instrument):

    with pytest.raises(ValueError, match="Expired"):
        execute_exit(
            position["position_id"],
            make_book("106"),
            instrument, db,
            "2026-12-08T23:05:10Z"
        )


def test_snapshot_predates_entry(db, position, instrument):

    with pytest.raises(ValueError, match="predates"):
        execute_exit(
            position["position_id"],
            make_book("106", "2026-12-08T23:00:02Z"),
            instrument, db, ENTRY
        )


def test_insufficient_liquidity(db, position, instrument):

    with pytest.raises(ValueError, match="liquidity"):
        execute_exit(
            position["position_id"],
            make_book("98", depth=0.01),
            instrument, db, NOW
        )

    state = portfolio_status(db, NOW)

    assert state["open_positions"] == 1
    assert state["balance"] == D("1000")


def test_multi_level_exit(db, position, instrument):

    book = make_book("98")

    book = replace(
        book,
        bids=((98.0, 0.5), (97.5, 1000))
    )

    result = execute_exit(
        position["position_id"],
        book, instrument, db, NOW
    )

    assert D("97.5") < result["exit_price"] < D("98")


def test_exit_audit_payload(db, position, instrument):

    close(db, position, instrument, "106")

    conn = connect(db)
    try:
        row = conn.execute("""
            SELECT exit_payload FROM positions
        """).fetchone()

        payload = json.loads(row["exit_payload"])

        assert payload["execution"] == "PAPER"
        assert payload["reason"] == "TAKE_PROFIT"
        assert payload["freshness"]["status"] == "VALID"
        assert payload["fill"]["side"] == "SELL"
    finally:
        conn.close()


def test_concurrent_exit(db, position, instrument):

    def attempt(_):
        try:
            close(db, position, instrument, "106")
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))

    assert sum(results) == 1

    conn = connect(db)
    try:
        count = conn.execute("""
            SELECT COUNT(*) FROM execution_events
            WHERE event_type='POSITION_CLOSED'
        """).fetchone()[0]

        assert count == 1
    finally:
        conn.close()


def test_atomic_exit_rollback(
    db, position, instrument, monkeypatch
):

    import app.execution.forward_exit as module

    original = module.account_snapshot
    calls = 0

    def injected_failure(conn, now):
        nonlocal calls
        calls += 1

        if calls == 2:
            raise RuntimeError("Injected failure")

        return original(conn, now)

    monkeypatch.setattr(
        module, "account_snapshot", injected_failure
    )

    with pytest.raises(RuntimeError, match="Injected"):
        close(db, position, instrument, "106")

    state = portfolio_status(db, NOW)

    assert state["balance"] == D("1000")
    assert state["realized_pnl"] == 0
    assert state["open_positions"] == 1
    assert database_status(db)["records"]["daily_risk"] == 0


def test_database_integrity(db, position, instrument):

    close(db, position, instrument, "106")

    status = database_status(db)

    assert status["integrity"] == "ok"
    assert status["foreign_key_violations"] == 0
