"""Read-only forward execution risk intelligence."""

import json

from datetime import datetime
from decimal import Decimal

from app.execution.forward_database import connect
from app.execution.forward_analytics import summarize_trades
from app.execution.trading_config import CONFIG


D = Decimal
ZERO = D("0")

NETWORK_ERRORS = {
    "ConnectError",
    "ConnectTimeout",
    "ReadTimeout",
    "NetworkError",
    "ReadError",
    "WriteError",
    "WriteTimeout",
    "RemoteProtocolError",
}


def decode_payload(value):
    if not value:
        return {}

    try:
        result = json.loads(value)
        return result if isinstance(result, dict) else {}
    except (TypeError, ValueError):
        return {}


def duration_seconds(start, end):
    if not start or not end:
        return None

    return (
        datetime.fromisoformat(end)
        - datetime.fromisoformat(start)
    ).total_seconds()


def analyze_trade(row, failures):
    pnl = D(row["realized_pnl"])
    reserved = D(row["reserved_risk"])

    realized_loss = max(ZERO, -pnl)
    excess_loss = max(ZERO, realized_loss - reserved)

    duration = duration_seconds(
        row["entry_time"],
        row["exit_time"]
    ) / 60

    entry = decode_payload(row["entry_payload"])
    exit_data = decode_payload(row["exit_payload"])

    trigger = exit_data.get("trigger") or {}
    fill = exit_data.get("fill") or {}

    trigger_latency = duration_seconds(
        trigger.get("triggered_at"),
        row["exit_time"]
    )

    stop = D(row["stop_loss"])
    exit_price = D(row["exit_price"])

    stop_deviation = None

    if row["exit_reason"] == "STOP_LOSS" and stop > ZERO:
        stop_deviation = (
            (stop - exit_price) / stop * 100
        )

    network_failures = sum(
        1 for event in failures
        if decode_payload(event["payload"]).get(
            "error_type"
        ) in NETWORK_ERRORS
    )

    # One minute of tolerance for polling and processing.
    # This is a diagnostic threshold, not a strategy change.
    hold_limit = CONFIG.max_hold_minutes
    hold_overrun = max(0, duration - hold_limit)

    flags = []

    if excess_loss > ZERO:
        flags.append("RESERVED_RISK_OVERRUN")

    if hold_overrun > 1:
        flags.append("HOLD_TIME_OVERRUN")

    if network_failures:
        flags.append("NETWORK_FAILURE_RECORDED")

    if trigger_latency is not None and trigger_latency < 0:
        flags.append("CLOCK_ANOMALY")

    if failures:
        flags.append("EXIT_FAILURE_RECORDED")

    return {
        "position_id": row["id"],
        "strategy": row["strategy"],
        "symbol": row["symbol"],
        "entry_time": row["entry_time"],
        "exit_time": row["exit_time"],
        "exit_reason": row["exit_reason"],
        "reserved_risk": reserved,
        "entry_risk_budget": entry.get(
            "plan", {}
        ).get("risk_budget"),
        "realized_pnl": pnl,
        "realized_loss": realized_loss,
        "excess_loss": excess_loss,
        "r_multiple": (
            pnl / reserved if reserved > ZERO else None
        ),
        "duration_minutes": duration,
        "hold_limit_minutes": hold_limit,
        "hold_overrun_minutes": hold_overrun,
        "stop_price": stop,
        "exit_price": exit_price,
        "stop_deviation_pct": stop_deviation,
        "trigger_latency_ms": (
            trigger_latency * 1000
            if trigger_latency is not None else None
        ),
        "fill_slippage_bps": fill.get("slippage_bps"),
        "exit_failure_count": len(failures),
        "network_failure_count": network_failures,
        "flags": flags,
    }


def rolling_performance(rows):
    result = []

    for window in (25, 50, 100, 250):
        sample = rows[-window:]

        result.append({
            "window": window,
            "available_trades": len(sample),
            "remaining_trades": max(
                0, window - len(sample)
            ),
            "complete": len(sample) == window,
            "summary": summarize_trades(sample),
        })

    return result


def forward_risk_analytics(path=None):
    conn = connect(path)

    try:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")

        rows = conn.execute("""
            SELECT *
            FROM positions
            WHERE status = 'CLOSED'
            ORDER BY exit_time, id
        """).fetchall()

        failures = {}

        for event in conn.execute("""
            SELECT position_id, created_at, payload
            FROM execution_events
            WHERE event_type = 'EXIT_ATTEMPT_FAILED'
              AND position_id IS NOT NULL
            ORDER BY id
        """):
            failures.setdefault(
                event["position_id"], []
            ).append(event)

        diagnostics = [
            analyze_trade(
                row,
                failures.get(row["id"], [])
            )
            for row in rows
        ]

        network_ids = {
            item["position_id"]
            for item in diagnostics
            if item["network_failure_count"] > 0
        }

        network_affected = [
            row for row in rows
            if row["id"] in network_ids
        ]

        no_network_failure = [
            row for row in rows
            if row["id"] not in network_ids
        ]

        risk_overruns = [
            item for item in diagnostics
            if item["excess_loss"] > ZERO
        ]

        hold_overruns = [
            item for item in diagnostics
            if item["hold_overrun_minutes"] > 1
        ]

        return {
            "execution": "PAPER",
            "analytics_version": "1.0.0",
            "validated_profitability": False,
            "official_performance": summarize_trades(rows),
            "risk_summary": {
                "closed_trades": len(rows),
                "risk_overrun_count": len(risk_overruns),
                "hold_overrun_count": len(hold_overruns),
                "network_affected_count": len(network_ids),
                "total_excess_loss": sum(
                    (
                        item["excess_loss"]
                        for item in diagnostics
                    ),
                    ZERO
                ),
                "exit_failure_count": sum(
                    item["exit_failure_count"]
                    for item in diagnostics
                ),
                "network_failure_count": sum(
                    item["network_failure_count"]
                    for item in diagnostics
                ),
            },
            "diagnostic_performance": {
                "network_affected": summarize_trades(
                    network_affected
                ),
                "no_recorded_network_failure": summarize_trades(
                    no_network_failure
                ),
                "note": (
                    "Diagnostic subsets only. "
                    "Official performance includes every trade. "
                    "Absence of recorded errors does not prove "
                    "uninterrupted execution."
                ),
            },
            "rolling_performance": rolling_performance(rows),
            "trade_diagnostics": diagnostics,
        }

    finally:
        conn.close()
