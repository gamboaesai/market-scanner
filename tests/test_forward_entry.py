import json
from dataclasses import replace
from decimal import Decimal as D
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.execution.forward_database import (
    initialize_database, database_status, connect
)
from app.execution.forward_signals import register_signal
from app.execution.forward_entry import execute_entry
from app.execution.forward_portfolio import (
    portfolio_status, portfolio_transaction
)
from app.execution.orderbook import OrderBook
from app.execution.instruments import Instrument

RECORDED = "2026-12-08T23:00:01Z"
OBSERVED = "2026-12-08T23:00:02Z"
NOW = "2026-12-08T23:00:03Z"


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "entry.db"
    initialize_database(path)
    return path


@pytest.fixture
def book():
    return OrderBook(
        symbol="BANK-USDT",
        bids=((99.99, 1000), (99.98, 1000)),
        asks=((100.01, 1000), (100.02, 1000)),
        exchange_time=OBSERVED,
        observed_at=OBSERVED,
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


def add_signal(db, symbol="BANK-USDT",
               strategy="BANK-001",
               stop="98", target="106"):

    return register_signal({
        "strategy": strategy,
        "symbol": symbol,
        "direction": "LONG",
        "execution": "PAPER",
        "status": "QUALIFIED",
        "decision_time": "2026-12-08T23:00:00Z",
        "price": "100",
        "trade": {
            "stop_loss": stop,
            "take_profit": target
        }
    }, db, RECORDED)["signal_id"]


@pytest.fixture
def signal_id(db):
    return add_signal(db)


def enter(db, signal_id, book, instrument):
    return execute_entry(
        signal_id, book, instrument, db, NOW
    )


def test_successful_entry(db, signal_id, book, instrument):

    result = enter(db, signal_id, book, instrument)

    assert result["status"] == "OPEN"
    assert result["execution"] == "PAPER"
    assert result["position_id"] > 0
    assert result["plan"]["contracts"] > 0


def test_risk_budget(db, signal_id, book, instrument):

    result = enter(db, signal_id, book, instrument)

    assert D("0") < result["plan"]["estimated_loss"] <= D("5")
    assert result["plan"]["net_reward_risk"] >= D("2")


def test_capital_reservation(db, signal_id, book, instrument):

    result = enter(db, signal_id, book, instrument)
    state = portfolio_status(db, NOW)

    assert state["balance"] == D("1000")
    assert state["allocated_capital"] == result["plan"]["entry_cost"]
    assert state["available_capital"] == (
        D("1000") - result["plan"]["entry_cost"]
    )


def test_signal_transition(db, signal_id, book, instrument):

    enter(db, signal_id, book, instrument)

    conn = connect(db)
    try:
        row = conn.execute(
            "SELECT status FROM signals WHERE id=?",
            (signal_id,)
        ).fetchone()

        assert row["status"] == "FILLED"
    finally:
        conn.close()


def test_execution_event(db, signal_id, book, instrument):

    result = enter(db, signal_id, book, instrument)

    conn = connect(db)
    try:
        row = conn.execute("""
            SELECT * FROM execution_events
            WHERE event_type='POSITION_OPENED'
        """).fetchone()

        assert row["position_id"] == result["position_id"]
        assert row["signal_id"] == signal_id
    finally:
        conn.close()


def test_audit_payload(db, signal_id, book, instrument):

    enter(db, signal_id, book, instrument)

    conn = connect(db)
    try:
        row = conn.execute(
            "SELECT entry_payload FROM positions"
        ).fetchone()

        payload = json.loads(row["entry_payload"])

        assert payload["execution"] == "PAPER"
        assert payload["model"] == "FORWARD_ORDERBOOK_PAPER"
        assert payload["freshness"]["status"] == "VALID"
        assert "orderbook" in payload
        assert "instrument" in payload
        assert "plan" in payload
    finally:
        conn.close()


def test_duplicate_execution(db, signal_id, book, instrument):

    enter(db, signal_id, book, instrument)

    with pytest.raises(ValueError, match="not pending"):
        enter(db, signal_id, book, instrument)

    assert database_status(db)["records"]["positions"] == 1


def test_unknown_signal(db, book, instrument):

    with pytest.raises(ValueError, match="Unknown"):
        enter(db, 999999, book, instrument)


def test_book_mismatch(db, signal_id, book, instrument):

    with pytest.raises(ValueError, match="book mismatch"):
        enter(
            db, signal_id,
            replace(book, symbol="BTC-USDT"),
            instrument
        )


def test_instrument_mismatch(db, signal_id, book, instrument):

    with pytest.raises(ValueError, match="instrument mismatch"):
        enter(
            db, signal_id, book,
            replace(instrument, symbol="BTC-USDT")
        )


def test_expired_signal(db, signal_id, book, instrument):

    with pytest.raises(ValueError, match="expired"):
        execute_entry(
            signal_id, book, instrument, db,
            "2026-12-08T23:10:00Z"
        )


def test_stale_snapshot(db, signal_id, book, instrument):

    with pytest.raises(ValueError, match="Expired"):
        execute_entry(
            signal_id, book, instrument, db,
            "2026-12-08T23:00:10Z"
        )


def test_snapshot_predates_signal(db, signal_id, book, instrument):

    old = "2026-12-08T23:00:00Z"

    with pytest.raises(ValueError, match="predates"):
        enter(
            db, signal_id,
            replace(book, observed_at=old, exchange_time=old),
            instrument
        )


def test_future_observation(db, signal_id, book, instrument):

    with pytest.raises(ValueError, match="future"):
        enter(
            db, signal_id,
            replace(
                book,
                observed_at="2026-12-08T23:00:04Z"
            ),
            instrument
        )


def test_daily_halt(db, signal_id, book, instrument):

    with portfolio_transaction(db) as conn:
        conn.execute("""
            INSERT INTO daily_risk (
                utc_date, realized_pnl,
                halted, updated_at
            )
            VALUES ('2026-12-08', '-20', 1, ?)
        """, (NOW,))

    with pytest.raises(ValueError, match="disabled"):
        enter(db, signal_id, book, instrument)


def test_duplicate_open_symbol(db, signal_id, book, instrument):

    enter(db, signal_id, book, instrument)

    with portfolio_transaction(db) as conn:
        conn.execute(
            "UPDATE signals SET decision_time=? WHERE id=?",
            ("2026-12-08T22:59:59Z", signal_id)
        )

    second = add_signal(db)

    with pytest.raises(ValueError, match="already"):
        enter(db, second, book, instrument)


def test_insufficient_reward_risk(db, book, instrument):

    signal_id = add_signal(db, target="101")

    with pytest.raises(ValueError):
        enter(db, signal_id, book, instrument)

    assert database_status(db)["records"]["positions"] == 0


def test_invalid_market_structure(db, book, instrument):

    signal_id = add_signal(db, stop="99.995")

    with pytest.raises(ValueError, match="structure"):
        enter(db, signal_id, book, instrument)


def test_failed_entry_preserves_account(db, signal_id, book, instrument):

    with pytest.raises(ValueError):
        enter(
            db, signal_id,
            replace(book, symbol="INVALID-USDT"),
            instrument
        )

    state = portfolio_status(db, NOW)

    assert state["balance"] == D("1000")
    assert state["available_capital"] == D("1000")
    assert state["open_positions"] == 0
    assert state["open_risk"] == 0


def test_concurrent_duplicate_entry(db, signal_id, book, instrument):

    def attempt(_):
        try:
            enter(db, signal_id, book, instrument)
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))

    assert sum(results) == 1
    assert database_status(db)["records"]["positions"] == 1


def test_atomic_entry_rollback(
    db, signal_id, book, instrument, monkeypatch
):

    import app.execution.forward_entry as module

    original = module.account_snapshot
    calls = 0

    def fail_after_insert(conn, now):
        nonlocal calls
        calls += 1

        if calls == 2:
            raise RuntimeError("Injected failure")

        return original(conn, now)

    monkeypatch.setattr(
        module, "account_snapshot", fail_after_insert
    )

    with pytest.raises(RuntimeError, match="Injected"):
        enter(db, signal_id, book, instrument)

    status = database_status(db)

    assert status["records"]["positions"] == 0
    assert status["records"]["execution_events"] == 1

    conn = connect(db)
    try:
        row = conn.execute(
            "SELECT status FROM signals WHERE id=?",
            (signal_id,)
        ).fetchone()

        assert row["status"] == "PENDING"
    finally:
        conn.close()


def test_database_integrity_after_entry(
    db, signal_id, book, instrument
):

    enter(db, signal_id, book, instrument)

    status = database_status(db)

    assert status["integrity"] == "ok"
    assert status["foreign_key_violations"] == 0
