import json
import subprocess
import sys

import pytest

from test_forward_exit import (
    db, instrument, position, make_book, NOW
)

from test_forward_cycle import (
    cycle, failure_events, network_failure
)

from app.execution.forward_exit import execute_exit
from app.execution.forward_portfolio import portfolio_status
from app.execution.forward_database import connect

import app.execution.forward_exit as exit_module

LATER = "2026-12-08T23:05:05Z"


def test_incident_survives_process_boundary(
    db, position, instrument
):
    cycle(db, instrument, loader=network_failure)

    rows = failure_events(
        db, "NETWORK_INCIDENT_STARTED"
    )

    assert len(rows) == 1
    incident_id = rows[0]["id"]

    output = subprocess.check_output(
        [
            sys.executable,
            "-c",
            """
import sys
from app.execution.forward_database import connect
from app.execution.network_incidents import active_incident

conn = connect(sys.argv[1])
try:
    incident = active_incident(conn, int(sys.argv[2]))
    print(incident["id"])
finally:
    conn.close()
""",
            str(db),
            str(position["position_id"])
        ],
        text=True
    )

    assert int(output.strip()) == incident_id

    result = execute_exit(
        position["position_id"],
        make_book("98", LATER),
        instrument, db, LATER
    )

    assert result["status"] == "CLOSED"

    recovered = failure_events(
        db, "NETWORK_INCIDENT_RECOVERED"
    )

    assert len(recovered) == 1

    payload = json.loads(recovered[0]["payload"])

    assert payload["incident_id"] == incident_id
    assert payload["duration_seconds"] == 5


def test_exit_transaction_rollback(
    db, position, instrument, monkeypatch
):
    cycle(db, instrument, loader=network_failure)

    before = portfolio_status(db, NOW)

    original = exit_module.recover_incident

    def interrupted_recovery(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("Simulated transaction interruption")

    with monkeypatch.context() as patch:

        patch.setattr(
            exit_module,
            "recover_incident",
            interrupted_recovery
        )

        with pytest.raises(
            RuntimeError,
            match="Simulated transaction interruption"
        ):
            execute_exit(
                position["position_id"],
                make_book("98", LATER),
                instrument, db, LATER
            )

    after = portfolio_status(db, LATER)

    assert after["balance"] == before["balance"]
    assert after["realized_pnl"] == before["realized_pnl"]
    assert after["open_positions"] == 1

    assert failure_events(
        db, "NETWORK_INCIDENT_RECOVERED"
    ) == []

    assert failure_events(
        db, "POSITION_CLOSED"
    ) == []

    assert len(failure_events(
        db, "NETWORK_INCIDENT_STARTED"
    )) == 1

    result = execute_exit(
        position["position_id"],
        make_book("98", LATER),
        instrument, db, LATER
    )

    assert result["status"] == "CLOSED"

    assert len(failure_events(
        db, "NETWORK_INCIDENT_RECOVERED"
    )) == 1

    assert len(failure_events(
        db, "POSITION_CLOSED"
    )) == 1


def test_failed_fill_preserves_network_incident(
    db, position, instrument
):
    cycle(db, instrument, loader=network_failure)

    with pytest.raises(ValueError, match="liquidity"):
        execute_exit(
            position["position_id"],
            make_book("98", LATER, depth=0.01),
            instrument, db, LATER
        )

    assert failure_events(
        db, "NETWORK_INCIDENT_RECOVERED"
    ) == []

    assert portfolio_status(
        db, LATER
    )["open_positions"] == 1

    result = execute_exit(
        position["position_id"],
        make_book("101", LATER),
        instrument, db, LATER
    )

    assert result["status"] == "CLOSED"
    assert result["exit_reason"] == "STOP_LOSS"

    assert len(failure_events(
        db, "NETWORK_INCIDENT_RECOVERED"
    )) == 1


def test_clock_rollback_does_not_block_exit(
    db, position, instrument
):
    cycle(
        db, instrument,
        loader=network_failure,
        now=LATER
    )

    result = execute_exit(
        position["position_id"],
        make_book("98", NOW),
        instrument, db, NOW
    )

    assert result["status"] == "CLOSED"
    assert result["exit_reason"] == "STOP_LOSS"

    recovered = failure_events(
        db, "NETWORK_INCIDENT_RECOVERED"
    )

    assert len(recovered) == 1

    payload = json.loads(recovered[0]["payload"])

    assert payload["clock_anomaly"] is True
    assert payload["duration_seconds"] is None

    state = portfolio_status(db, NOW)

    assert state["open_positions"] == 0
    assert state["realized_pnl"] == result["realized_pnl"]


def test_clock_rollback_does_not_block_exit(
    db, position, instrument
):
    cycle(
        db, instrument,
        loader=network_failure,
        now=LATER
    )

    result = execute_exit(
        position["position_id"],
        make_book("98", NOW),
        instrument, db, NOW
    )

    assert result["status"] == "CLOSED"
    assert result["exit_reason"] == "STOP_LOSS"

    recovered = failure_events(
        db, "NETWORK_INCIDENT_RECOVERED"
    )

    assert len(recovered) == 1

    payload = json.loads(recovered[0]["payload"])

    assert payload["clock_anomaly"] is True
    assert payload["duration_seconds"] is None

    state = portfolio_status(db, NOW)

    assert state["open_positions"] == 0
    assert state["realized_pnl"] == result["realized_pnl"]
