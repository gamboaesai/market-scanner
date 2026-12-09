import pytest

from concurrent.futures import ThreadPoolExecutor

from app.execution.forward_database import (
    initialize_database, database_status, connect
)
from app.execution.forward_signals import (
    register_signal, expire_pending_signals
)

NOW = "2026-12-08T23:00:01Z"


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "signals.db"
    initialize_database(path)
    return path


@pytest.fixture
def signal():
    return {
        "strategy": "BANK-001",
        "symbol": "BANK-USDT",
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


def test_register_signal(db, signal):
    result = register_signal(signal, db, NOW)

    assert result["status"] == "PENDING"
    assert result["duplicate"] is False
    assert result["execution"] == "PAPER"
    assert database_status(db)["records"]["signals"] == 1


def test_duplicate_signal(db, signal):
    first = register_signal(signal, db, NOW)
    second = register_signal(signal, db, NOW)

    assert first["signal_id"] == second["signal_id"]
    assert second["duplicate"] is True
    assert database_status(db)["records"]["signals"] == 1
    assert database_status(db)["records"]["execution_events"] == 1


def test_duplicate_does_not_extend_expiration(db, signal):
    first = register_signal(signal, db, NOW)

    register_signal(
        signal, db, "2026-12-08T23:09:59Z"
    )

    conn = connect(db)
    try:
        row = conn.execute(
            "SELECT expires_at FROM signals WHERE id=?",
            (first["signal_id"],)
        ).fetchone()

        assert row["expires_at"] == first["expires_at"]
    finally:
        conn.close()


@pytest.mark.parametrize("now", [
    "2026-12-08T23:10:00Z",
    "2026-12-08T23:11:00Z",
    "2026-12-09T00:00:00Z"
])
def test_old_signal(db, signal, now):
    result = register_signal(signal, db, now)

    assert result["status"] == "EXPIRED"


def test_future_signal(db, signal):
    with pytest.raises(ValueError, match="Future"):
        register_signal(
            signal, db, "2026-12-08T22:59:59Z"
        )


def test_pending_expiration(db, signal):
    result = register_signal(signal, db, NOW)

    expired = expire_pending_signals(
        db, "2026-12-08T23:10:00Z"
    )

    assert expired == [result["signal_id"]]
    assert database_status(db)["records"]["execution_events"] == 2


def test_unexpired_signal(db, signal):
    register_signal(signal, db, NOW)

    assert expire_pending_signals(
        db, "2026-12-08T23:09:59Z"
    ) == []


def test_expiration_idempotency(db, signal):
    register_signal(signal, db, NOW)

    expire_pending_signals(
        db, "2026-12-08T23:11:00Z"
    )

    assert expire_pending_signals(
        db, "2026-12-08T23:12:00Z"
    ) == []

    assert database_status(db)["records"]["execution_events"] == 2


@pytest.mark.parametrize("field,value", [
    ("strategy", "UNKNOWN"),
    ("symbol", "BANK"),
    ("symbol", "bank-usdt"),
    ("direction", "SHORT"),
    ("execution", "LIVE"),
    ("status", "WATCHING"),
    ("status", "REJECTED_RISK"),
    ("decision_time", "NaT"),
    ("decision_time", "2026-12-08T23:00:00")
])
def test_invalid_signal(db, signal, field, value):
    signal[field] = value

    with pytest.raises(ValueError):
        register_signal(signal, db, NOW)

    assert database_status(db)["records"]["signals"] == 0


@pytest.mark.parametrize("stop,target", [
    ("0", "106"),
    ("101", "106"),
    ("98", "99"),
    ("100", "106"),
    ("98", "100"),
    ("NaN", "106")
])
def test_invalid_structure(db, signal, stop, target):
    signal["trade"]["stop_loss"] = stop
    signal["trade"]["take_profit"] = target

    with pytest.raises(ValueError):
        register_signal(signal, db, NOW)


def test_timezone_normalization(db, signal):
    first = register_signal(signal, db, NOW)

    signal["decision_time"] = (
        "2026-12-08T15:00:00-08:00"
    )

    second = register_signal(signal, db, NOW)

    assert first["signal_id"] == second["signal_id"]
    assert second["duplicate"] is True


def test_concurrent_registration(db, signal):

    def submit(_):
        return register_signal(signal, db, NOW)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(submit, range(4)))

    assert len({
        result["signal_id"] for result in results
    }) == 1

    assert sum(
        not result["duplicate"] for result in results
    ) == 1

    assert database_status(db)["records"]["signals"] == 1


def test_separate_strategy_identity(db, signal):
    first = register_signal(signal, db, NOW)

    signal["strategy"] = "BANK-002"

    second = register_signal(signal, db, NOW)

    assert first["signal_id"] != second["signal_id"]


def test_expired_signal_cannot_be_revived(db, signal):
    first = register_signal(
        signal, db, "2026-12-08T23:11:00Z"
    )

    second = register_signal(
        signal, db, "2026-12-08T23:12:00Z"
    )

    assert first["signal_id"] == second["signal_id"]
    assert second["status"] == "EXPIRED"
    assert second["duplicate"] is True
