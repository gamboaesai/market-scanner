import pytest

from test_forward_exit import (
    db, instrument, position, make_book, NOW
)

from test_forward_cycle import register, cycle

from app.execution.automation_control import (
    change_control
)

from app.execution.forward_entry import (
    execute_entry,
    EntryAuthorizationRevoked
)

from app.execution.forward_portfolio import (
    portfolio_status
)


@pytest.mark.parametrize("action", ["pause", "lock"])
def test_control_blocks_new_entries(
    db, instrument, action
):
    register(db)

    change_control(action, db)

    result = cycle(db, instrument)

    assert result["opened"] == []
    assert result["entries_allowed"] is False
    assert result["errors"] == []


@pytest.mark.parametrize("action", ["pause", "lock"])
def test_existing_positions_still_close(
    db, position, instrument, action
):
    register(db, symbol="ETH-USDT")

    change_control(action, db)

    calls = []

    def loader(symbol):
        calls.append(symbol)
        return make_book("98", symbol=symbol)

    result = cycle(
        db, instrument, loader=loader
    )

    assert calls == ["BANK-USDT"]
    assert len(result["closed"]) == 1
    assert result["closed"][0]["exit_reason"] == "STOP_LOSS"
    assert result["opened"] == []
    assert result["errors"] == []
    assert result["portfolio"]["open_positions"] == 0


@pytest.mark.parametrize("action", ["pause", "lock"])
def test_direct_entry_cannot_bypass_control(
    db, instrument, action
):
    signal = register(db)

    change_control(action, db)

    with pytest.raises(EntryAuthorizationRevoked):
        execute_entry(
            signal["signal_id"],
            make_book("99.99"),
            instrument,
            db,
            NOW,
            authorization=lambda: True
        )

    state = portfolio_status(db, NOW)

    assert state["open_positions"] == 0
    assert state["allocated_capital"] == 0


def test_pause_during_market_data_request(
    db, instrument
):
    register(db)

    def loader(symbol):
        change_control("pause", db)
        return make_book("99.99", symbol=symbol)

    result = cycle(
        db, instrument, loader=loader
    )

    assert result["opened"] == []
    assert result["entries_allowed"] is False


def test_resume_restores_entry_permission(
    db, instrument
):
    register(db)

    change_control("pause", db)

    assert cycle(db, instrument)["opened"] == []

    change_control("resume", db)

    result = cycle(db, instrument)

    assert len(result["opened"]) == 1


def test_resume_cannot_bypass_external_permission(
    db, instrument
):
    register(db)

    change_control("pause", db)
    change_control("resume", db)

    result = cycle(
        db, instrument, allowed=False
    )

    assert result["opened"] == []
    assert result["entries_allowed"] is False

