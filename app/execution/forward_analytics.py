"""Read-only forward paper trading analytics."""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from app.execution.forward_database import connect

ZERO = Decimal("0")


def summarize_trades(rows):
    pnls = [Decimal(r["realized_pnl"]) for r in rows]

    wins = [p for p in pnls if p > ZERO]
    losses = [p for p in pnls if p < ZERO]

    total = len(rows)
    profit = sum(wins, ZERO)
    loss = abs(sum(losses, ZERO))

    multiples = [
        Decimal(r["realized_pnl"]) /
        Decimal(r["reserved_risk"])
        for r in rows
        if Decimal(r["reserved_risk"]) > ZERO
    ]

    durations = [
        (
            datetime.fromisoformat(r["exit_time"]) -
            datetime.fromisoformat(r["entry_time"])
        ).total_seconds() / 60
        for r in rows
    ]

    return {
        "trades": total,
        "wins": len(wins),
        "losses": len(losses),
        "breakeven": total - len(wins) - len(losses),
        "net_pnl": sum(pnls, ZERO),
        "gross_profit": profit,
        "gross_loss": loss,
        "win_rate": len(wins) / total * 100 if total else None,
        "profit_factor": profit / loss if loss else None,
        "expectancy": sum(pnls, ZERO) / total if total else None,
        "average_r": (
            sum(multiples, ZERO) / len(multiples)
            if multiples else None
        ),
        "average_duration_minutes": (
            sum(durations) / len(durations)
            if durations else None
        ),
        "best_trade": max(pnls) if pnls else None,
        "worst_trade": min(pnls) if pnls else None
    }


def group_trades(rows, field):
    groups = defaultdict(list)

    for row in rows:
        groups[row[field]].append(row)

    return sorted(
        [
            {field: name, **summarize_trades(group)}
            for name, group in groups.items()
        ],
        key=lambda row: row["net_pnl"],
        reverse=True
    )


def strategy_analytics(path=None):
    conn = connect(path)

    try:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")

        rows = conn.execute("""
            SELECT id, strategy, symbol,
                   realized_pnl, reserved_risk,
                   entry_time, exit_time, exit_reason
            FROM positions
            WHERE status = 'CLOSED'
            ORDER BY exit_time, id
        """).fetchall()

        signals = [
            dict(row)
            for row in conn.execute("""
                SELECT status, reason, COUNT(*) AS total
                FROM signals
                GROUP BY status, reason
                ORDER BY total DESC
            """)
        ]

        errors = [
            dict(row)
            for row in conn.execute("""
                SELECT event_type,
                       json_extract(payload, '$.error_type')
                           AS error_type,
                       json_extract(payload, '$.error')
                           AS error,
                       COUNT(*) AS total
                FROM execution_events
                WHERE event_type IN (
                    'ENTRY_ATTEMPT_FAILED',
                    'EXIT_ATTEMPT_FAILED'
                )
                GROUP BY event_type, error_type, error
                ORDER BY total DESC
            """)
        ]

        total = sum(r["total"] for r in signals)

        filled = sum(
            r["total"] for r in signals
            if r["status"] == "FILLED"
        )

        return {
            "execution": "PAPER",
            "validated_profitability": False,
            "summary": summarize_trades(rows),
            "by_symbol": group_trades(rows, "symbol"),
            "by_strategy": group_trades(rows, "strategy"),
            "by_exit_reason": group_trades(rows, "exit_reason"),
            "signals": {
                "total": total,
                "filled": filled,
                "conversion_rate": (
                    filled / total * 100 if total else None
                ),
                "distribution": signals
            },
            "execution_errors": errors
        }

    finally:
        conn.close()
