import json
import os
import fcntl
from pathlib import Path
import math

from decimal import Decimal
from datetime import datetime, timezone

from fastapi import APIRouter, Query

from app.execution.forward_database import (
    connect, ACTIVE_ACCOUNT, DB
)
from app.execution.forward_portfolio import account_snapshot
from app.execution.forward_worker import STATE, LOCK

router = APIRouter(
    prefix="/api/execution/v2",
    tags=["Forward Paper Execution"]
)

MODEL = "FORWARD_ORDERBOOK_PAPER"


def envelope(**values):

    return {
        "execution": "PAPER",
        "execution_version": "0.2.0",
        "model": MODEL,
        "paper_account": ACTIVE_ACCOUNT,
        "database": DB.name,
        **values
    }


def serialize(value):

    return json.loads(
        json.dumps(value, default=str, allow_nan=False)
    )


def read_rows(sql, parameters=()):

    conn = connect()

    try:

        conn.execute("PRAGMA query_only=ON")

        return [
            dict(row)
            for row in conn.execute(
                sql, parameters
            ).fetchall()
        ]

    finally:

        conn.close()


@router.get("/portfolio")
def portfolio():

    conn = connect()

    try:

        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")

        state = account_snapshot(conn)

        return serialize(envelope(portfolio=state))

    finally:

        conn.close()


@router.get("/positions")
def positions(
    limit: int = Query(100, ge=1, le=500)
):

    rows = read_rows("""
        SELECT
            id, signal_id, strategy, symbol,
            direction, contracts, base_quantity,
            entry_price, entry_notional, entry_fee,
            entry_cost, stop_loss, take_profit,
            reserved_risk, entry_time, status,
            exit_time, exit_price, exit_fee,
            realized_pnl, exit_reason
        FROM positions
        ORDER BY id DESC
        LIMIT ?
    """, (limit,))

    return envelope(positions=rows)


@router.get("/signals")
def signals(
    limit: int = Query(100, ge=1, le=500)
):

    rows = read_rows("""
        SELECT
            id, strategy, symbol,
            decision_time, recorded_at,
            expires_at, stop_loss,
            take_profit, status, reason
        FROM signals
        ORDER BY id DESC
        LIMIT ?
    """, (limit,))

    return envelope(signals=rows)


@router.get("/events")
def events(
    limit: int = Query(100, ge=1, le=500)
):

    rows = read_rows("""
        SELECT *
        FROM execution_events
        ORDER BY id DESC
        LIMIT ?
    """, (limit,))

    for row in rows:

        row["payload"] = json.loads(row["payload"])

    return envelope(events=rows)


@router.get("/performance")
def performance():

    conn = connect()

    try:

        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")

        account = account_snapshot(conn)

        rows = conn.execute("""
            SELECT realized_pnl, reserved_risk,
                   entry_time, exit_time, exit_reason
            FROM positions
            WHERE status='CLOSED'
            ORDER BY exit_time, id
        """).fetchall()

        pnls = [
            Decimal(row["realized_pnl"])
            for row in rows
        ]

        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p < 0]

        total = len(pnls)
        gross_profit = sum(wins, Decimal("0"))
        gross_loss = abs(sum(losses, Decimal("0")))

        capital = account["initial_capital"]
        equity = capital
        peak = capital

        max_drawdown = Decimal("0")
        max_drawdown_pct = Decimal("0")

        curve = []

        for row, pnl in zip(rows, pnls):

            equity += pnl
            peak = max(peak, equity)

            drawdown = peak - equity

            max_drawdown = max(
                max_drawdown, drawdown
            )

            max_drawdown_pct = max(
                max_drawdown_pct,
                drawdown / peak * 100
            )

            curve.append({
                "timestamp": row["exit_time"],
                "balance": equity,
                "realized_pnl": pnl
            })

        metrics = {
            "initial_capital": capital,
            "balance": account["balance"],
            "realized_pnl": account["realized_pnl"],
            "closed_trades": total,
            "open_positions": account["open_positions"],
            "wins": len(wins),
            "losses": len(losses),
            "breakeven": total - len(wins) - len(losses),
            "win_rate": len(wins) / total * 100 if total else None,
            "gross_profit": gross_profit,
            "gross_loss": gross_loss,
            "profit_factor": (
                gross_profit / gross_loss
                if gross_loss else None
            ),
            "expectancy": (
                sum(pnls) / total
                if total else None
            ),
            "return_pct": (
                account["realized_pnl"] / capital * 100
            ),
            "max_realized_drawdown": max_drawdown,
            "max_realized_drawdown_pct": max_drawdown_pct,
            "average_win": (
                gross_profit / len(wins)
                if wins else None
            ),
            "average_loss": (
                gross_loss / len(losses)
                if losses else None
            ),
            "validated_profitability": False
        }

        return serialize(envelope(
            performance=metrics,
            equity_curve=curve
        ))

    finally:

        conn.close()


def worker_process_alive(pid):

    if type(pid) is not int or pid <= 0:
        return False

    try:
        os.kill(pid, 0)

        command = Path(
            f"/proc/{pid}/cmdline"
        ).read_bytes().split(b"\x00")

        return b"app.execution.forward_worker" in command

    except (OSError, ValueError, OverflowError):
        return False


def worker_lock_held():

    try:
        with LOCK.open("r") as lock:

            try:
                fcntl.flock(
                    lock,
                    fcntl.LOCK_EX | fcntl.LOCK_NB
                )
            except BlockingIOError:
                return True

            fcntl.flock(lock, fcntl.LOCK_UN)
            return False

    except OSError:
        return False


@router.get("/status")
def status():

    try:

        health = json.loads(STATE.read_text())

        timestamp = datetime.fromisoformat(
            health["updated_at"]
        )

        age = (
            datetime.now(timezone.utc) - timestamp
        ).total_seconds()

        if (
            health.get("execution") != "PAPER"
            or health.get("execution_version") != "0.2.0"
            or health.get("model") != MODEL
            or not math.isfinite(age)
        ):
            raise ValueError("Invalid worker health")

        if (
            health.get("paper_account") != ACTIVE_ACCOUNT
            or health.get("database") != DB.name
        ):
            return envelope(
                status="ACCOUNT_MISMATCH",
                operational=False,
                entries_allowed=False
            )

        stale = not 0 <= age <= 60

        reported = health.get("status", "UNKNOWN")

        process_alive = worker_process_alive(
            health.get("pid")
        )

        lock_held = worker_lock_held()

        operational = (
            not stale
            and process_alive
            and lock_held
            and reported in {"IDLE", "MONITORING"}
        )

        effective_status = reported

        if stale:
            effective_status = "STALE"
        elif reported in {"IDLE", "MONITORING"}:
            if not process_alive or not lock_held:
                effective_status = "OFFLINE"

        return envelope(
            status=effective_status,
            process_alive=process_alive,
            lock_held=lock_held,
            operational=operational,
            age_seconds=age,
            entries_allowed=(
                operational
                and health.get("entries_allowed") is True
            ),
            worker=health
        )

    except FileNotFoundError:

        return envelope(
            status="NOT_STARTED",
            operational=False,
            entries_allowed=False
        )

    except Exception:

        return envelope(
            status="UNKNOWN",
            operational=False,
            entries_allowed=False
        )


@router.get("/analytics")
def analytics():

    from app.execution.forward_analytics import strategy_analytics

    return serialize(envelope(
        analytics=strategy_analytics()
    ))


# Local paper automation controls

import hmac

from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel

from app.execution.automation_control import (
    get_control,
    change_control
)


class ControlCommand(BaseModel):
    action: Literal[
        "resume",
        "pause",
        "lock",
        "unlock"
    ]


def authorize_control(request: Request):

    if (
        request.client is None
        or request.client.host not in {
            "127.0.0.1",
            "::1"
        }
    ):
        raise HTTPException(
            status_code=403,
            detail="Local access required"
        )

    if request.headers.get("origin") not in {
        "http://localhost:5173",
        "http://127.0.0.1:5173"
    }:
        raise HTTPException(
            status_code=403,
            detail="Invalid control origin"
        )

    expected = os.environ.get(
        "LIMITLESS_CONTROL_TOKEN", ""
    )

    supplied = request.headers.get(
        "X-Control-Token", ""
    )

    if (
        len(expected) < 32
        or not hmac.compare_digest(
            supplied.encode(),
            expected.encode()
        )
    ):
        raise HTTPException(
            status_code=401,
            detail="Control authentication required"
        )


@router.get("/control")
def automation_status():

    try:
        return envelope(control=get_control())

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Automation state unavailable"
        )


@router.post("/control")
def automation_command(
    command: ControlCommand,
    request: Request
):

    authorize_control(request)

    try:
        if command.action == "resume":
            health = status()
            if not health.get("operational"):
                raise HTTPException(
                    status_code=409,
                    detail="Worker account or health not verified"
                )

        result = change_control(command.action)

    except HTTPException:
        raise

    except ValueError:
        raise HTTPException(
            status_code=409,
            detail="Invalid automation transition"
        )

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Automation control unavailable"
        )

    return envelope(control=result)
