import pytest

from test_forward_exit import db, instrument, make_book, NOW
from test_forward_cycle import register

from app.execution.forward_entry import (
    execute_entry,
    EntryAuthorizationRevoked
)
from app.execution.forward_database import connect
from app.execution.forward_portfolio import portfolio_status


@pytest.mark.parametrize("revoke_at", [1, 2, 3])
def test_revocation_rolls_back_entry(db, instrument, revoke_at):

    signal = register(db)
    calls = 0

    def authorization():
        nonlocal calls
        calls += 1
        return calls < revoke_at

    with pytest.raises(EntryAuthorizationRevoked):
        execute_entry(
            signal["signal_id"],
            make_book("99.99"),
            instrument,
            db,
            NOW,
            authorization=authorization
        )

    conn = connect(db)

    try:
        assert conn.execute(
            "SELECT COUNT(*) FROM positions"
        ).fetchone()[0] == 0

        assert conn.execute(
            "SELECT status FROM signals WHERE id=?",
            (signal["signal_id"],)
        ).fetchone()[0] == "PENDING"

        assert conn.execute("""
            SELECT COUNT(*) FROM execution_events
            WHERE event_type='POSITION_OPENED'
        """).fetchone()[0] == 0
    finally:
        conn.close()

    state = portfolio_status(db, NOW)

    assert state["balance"] == 1000
    assert state["allocated_capital"] == 0
    assert state["open_risk"] == 0


def test_authorized_entry_commits(db, instrument):

    signal = register(db)

    result = execute_entry(
        signal["signal_id"],
        make_book("99.99"),
        instrument,
        db,
        NOW,
        authorization=lambda: True
    )

    assert result["status"] == "OPEN"
    assert portfolio_status(db, NOW)["open_positions"] == 1
