import json
from dataclasses import replace

import pytest

from test_forward_exit import (
    db, instrument, position,
    make_book, NOW, open_position
)

from app.execution.forward_database import connect
from app.execution.forward_cycle import (
    execution_cycle,
    ingest_discovery,
    read_queue
)
from app.execution.forward_signals import register_signal
from app.execution.forward_entry import execute_entry
from app.execution.forward_portfolio import portfolio_status


def signal_row(
    symbol="BANK-USDT",
    strategy="BANK-001",
    status="QUALIFIED"
):

    return {
        "strategy": strategy,
        "symbol": symbol,
        "execution": "PAPER",
        "direction": "LONG",
        "status": status,
        "decision_time": "2026-12-08T23:04:00Z",
        "price": "100",
        "trade": {
            "stop_loss": "98",
            "take_profit": "106"
        }
    }


def discovery(rows):

    return {
        "strategy": "BANK-001",
        "execution": "PAPER",
        "markets_evaluated": len(rows),
        "errors": [],
        "results": rows
    }


def register(db, **kwargs):

    return register_signal(
        signal_row(**kwargs),
        db,
        "2026-12-08T23:04:01Z"
    )


def instruments_for(instrument):

    def load(symbols):

        return {
            symbol: replace(instrument, symbol=symbol)
            for symbol in symbols
        }

    return load


def cycle(
    db, instrument,
    allowed=True,
    loader=None,
    now=NOW
):

    return execution_cycle(
        path=db,
        entries_allowed=allowed,
        book_loader=loader or (
            lambda symbol: make_book(
                "99.99", now, symbol=symbol
            )
        ),
        instrument_loader=instruments_for(instrument),
        now=now
    )


def failure_events(db, event_type):

    conn = connect(db)

    try:
        return [
            dict(row) for row in conn.execute("""
                SELECT * FROM execution_events
                WHERE event_type=?
            """, (event_type,)).fetchall()
        ]
    finally:
        conn.close()


def test_empty_cycle(db, instrument):

    result = cycle(db, instrument)

    assert result["opened"] == []
    assert result["closed"] == []
    assert result["errors"] == []


def test_discovery_ingestion(db):

    result = ingest_discovery(
        discovery([signal_row()]), db, NOW
    )

    assert len(result) == 1
    assert result[0]["status"] == "PENDING"


def test_discovery_deduplication(db):

    payload = discovery([signal_row()])

    ingest_discovery(payload, db, NOW)

    result = ingest_discovery(payload, db, NOW)

    assert result[0]["duplicate"] is True


def test_unqualified_signal_ignored(db):

    result = ingest_discovery(
        discovery([signal_row(status="WATCHING")]),
        db, NOW
    )

    assert result == []


@pytest.mark.parametrize("field,value", [
    ("execution", "LIVE"),
    ("strategy", "BANK-002"),
    ("markets_evaluated", 0),
    ("errors", [{"error": "Network failure"}])
])
def test_invalid_discovery(db, field, value):

    payload = discovery([signal_row()])
    payload[field] = value

    with pytest.raises((ValueError, RuntimeError)):
        ingest_discovery(payload, db, NOW)

    assert read_queue(db)[1] == []


def test_candidate_discovery_rejected(db):

    payload = discovery([
        signal_row(strategy="BANK-002")
    ])

    with pytest.raises(ValueError):
        ingest_discovery(payload, db, NOW)


def test_candidate_excluded_from_queue(db):

    register(db, strategy="BANK-002")

    assert read_queue(db)[1] == []


def test_direct_candidate_entry_blocked(db, instrument):

    registered = register(db, strategy="BANK-002")

    with pytest.raises(ValueError, match="Strategy not enabled"):

        execute_entry(
            registered["signal_id"],
            make_book("99.99"),
            instrument, db, NOW
        )


def test_entries_disabled_by_default(db, instrument):

    register(db)

    result = cycle(db, instrument, allowed=False)

    assert result["opened"] == []
    assert result["entries_allowed"] is False


def test_qualified_signal_executed(db, instrument):

    register(db)

    result = cycle(db, instrument)

    assert len(result["opened"]) == 1
    assert result["errors"] == []
    assert result["portfolio"]["open_positions"] == 1


def test_duplicate_cycle_no_duplicate_trade(db, instrument):

    register(db)

    cycle(db, instrument)

    result = cycle(db, instrument)

    assert result["opened"] == []
    assert result["portfolio"]["open_positions"] == 1


def test_position_monitored_when_entries_disabled(
    db, position, instrument
):

    result = cycle(
        db, instrument,
        allowed=False,
        loader=lambda symbol: make_book(
            "98", symbol=symbol
        )
    )

    assert len(result["closed"]) == 1
    assert result["closed"][0]["exit_reason"] == "STOP_LOSS"


def test_exit_priority(db, position, instrument):

    register(db, symbol="ETH-USDT")

    calls = []

    def loader(symbol):

        calls.append(symbol)

        return make_book(
            "106" if symbol == "BANK-USDT" else "99.99",
            symbol=symbol
        )

    result = cycle(db, instrument, loader=loader)

    assert calls == ["BANK-USDT", "ETH-USDT"]
    assert len(result["closed"]) == 1
    assert len(result["opened"]) == 1


def test_monitor_failure_blocks_entries(
    db, position, instrument
):

    register(db, symbol="ETH-USDT")

    calls = []

    def loader(symbol):

        calls.append(symbol)
        raise RuntimeError("Market data unavailable")

    result = cycle(db, instrument, loader=loader)

    assert calls == ["BANK-USDT"]
    assert result["opened"] == []
    assert result["entries_allowed"] is False
    assert result["errors"][0]["phase"] == "EXIT"


def test_exit_failure_persisted(db, position, instrument):

    def loader(symbol):
        raise RuntimeError("Connection timeout")

    cycle(db, instrument, loader=loader)

    rows = failure_events(db, "EXIT_ATTEMPT_FAILED")

    assert len(rows) == 1
    assert rows[0]["position_id"] == position["position_id"]

    payload = json.loads(rows[0]["payload"])

    assert payload["error"] == "Connection timeout"
    assert payload["execution"] == "PAPER"


def test_entry_failure_persisted(db, instrument):

    registered = register(db)

    def loader(symbol):
        raise RuntimeError("Connection timeout")

    result = cycle(db, instrument, loader=loader)

    rows = failure_events(db, "ENTRY_ATTEMPT_FAILED")

    assert len(rows) == 1
    assert rows[0]["signal_id"] == registered["signal_id"]
    assert result["entries_allowed"] is False


def test_entry_retry(db, instrument):

    register(db)

    def loader(symbol):
        raise RuntimeError("Temporary failure")

    cycle(db, instrument, loader=loader)

    result = cycle(db, instrument)

    assert len(result["opened"]) == 1


def test_exit_retry(db, position, instrument):

    result = cycle(
        db, instrument,
        loader=lambda symbol: make_book(
            "98", depth=0.01, symbol=symbol
        )
    )

    assert len(result["errors"]) == 1

    result = cycle(
        db, instrument,
        allowed=False,
        loader=lambda symbol: make_book(
            "101", symbol=symbol
        )
    )

    assert len(result["closed"]) == 1
    assert result["closed"][0]["exit_reason"] == "STOP_LOSS"


def test_expired_signal_not_executed(db, instrument):

    registered = register(db)

    result = cycle(
        db, instrument,
        now="2026-12-08T23:14:00Z"
    )

    assert registered["signal_id"] in result["expired"]
    assert result["opened"] == []


def test_position_capacity(db, instrument):

    for symbol in [
        "BANK-USDT", "ETH-USDT", "BTC-USDT"
    ]:
        register(db, symbol=symbol)

    result = cycle(db, instrument)

    assert len(result["opened"]) == 2
    assert result["portfolio"]["open_positions"] == 2
    assert result["entries_allowed"] is False


def test_daily_halt_blocks_entries(db, position, instrument):

    register(db, symbol="ETH-USDT")

    result = cycle(
        db, instrument,
        loader=lambda symbol: make_book(
            "80", symbol=symbol
        )
    )

    assert len(result["closed"]) == 1
    assert result["opened"] == []
    assert result["portfolio"]["daily_halted"] is True


def test_account_reconciles_after_cycle(
    db, position, instrument
):

    result = cycle(
        db, instrument,
        loader=lambda symbol: make_book(
            "106", symbol=symbol
        )
    )

    state = portfolio_status(db, NOW)

    assert state["balance"] == (
        state["initial_capital"]
        + result["closed"][0]["realized_pnl"]
    )

    assert state["allocated_capital"] == 0
    assert state["open_risk"] == 0


def network_failure(symbol):
    raise TimeoutError("Simulated network outage")


def test_network_incident_persisted(
    db, position, instrument
):
    result = cycle(
        db, instrument,
        loader=network_failure
    )

    assert result["entries_allowed"] is False
    assert result["closed"] == []

    rows = failure_events(
        db, "NETWORK_INCIDENT_STARTED"
    )

    assert len(rows) == 1
    assert rows[0]["position_id"] == position["position_id"]

    payload = json.loads(rows[0]["payload"])

    assert payload["category"] == "TIMEOUT"


def test_repeated_network_failure_no_duplicates(
    db, position, instrument
):
    for _ in range(3):
        cycle(
            db, instrument,
            loader=network_failure
        )

    assert len(failure_events(
        db, "NETWORK_INCIDENT_STARTED"
    )) == 1

    assert len(failure_events(
        db, "EXIT_ATTEMPT_FAILED"
    )) == 3


def test_network_recovery_position_remains_open(
    db, position, instrument
):
    cycle(
        db, instrument,
        loader=network_failure
    )

    result = cycle(
        db, instrument,
        allowed=False,
        loader=lambda symbol: make_book(
            "101", symbol=symbol
        )
    )

    assert result["errors"] == []
    assert result["closed"] == []

    rows = failure_events(
        db, "NETWORK_INCIDENT_RECOVERED"
    )

    assert len(rows) == 1

    payload = json.loads(rows[0]["payload"])

    assert payload["position_status"] == "OPEN"


def test_network_recovery_closes_position(
    db, position, instrument
):
    cycle(
        db, instrument,
        loader=network_failure
    )

    result = cycle(
        db, instrument,
        allowed=False,
        loader=lambda symbol: make_book(
            "98", symbol=symbol
        )
    )

    assert len(result["closed"]) == 1

    rows = failure_events(
        db, "NETWORK_INCIDENT_RECOVERED"
    )

    assert len(rows) == 1

    payload = json.loads(rows[0]["payload"])

    assert payload["position_status"] == "CLOSED"
    assert payload["exit_reason"] == "STOP_LOSS"

    assert payload["realized_pnl"] == str(
        result["closed"][0]["realized_pnl"]
    )

    state = portfolio_status(db, NOW)

    assert state["open_positions"] == 0

    assert state["balance"] == (
        state["initial_capital"]
        + result["closed"][0]["realized_pnl"]
    )


def test_non_network_failure_not_incident(
    db, position, instrument
):
    def invalid_book(symbol):
        raise ValueError("Invalid market data")

    cycle(
        db, instrument,
        loader=invalid_book
    )

    assert len(failure_events(
        db, "NETWORK_INCIDENT_STARTED"
    )) == 0

    assert len(failure_events(
        db, "EXIT_ATTEMPT_FAILED"
    )) == 1


def test_incident_recovery_not_duplicated(
    db, position, instrument
):
    cycle(
        db, instrument,
        loader=network_failure
    )

    for _ in range(3):
        cycle(
            db, instrument,
            allowed=False,
            loader=lambda symbol: make_book(
                "101", symbol=symbol
            )
        )

    assert len(failure_events(
        db, "NETWORK_INCIDENT_RECOVERED"
    )) == 1
