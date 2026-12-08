import math

from datetime import datetime, timezone
from contextlib import closing

import pandas as pd

from app.execution.journal import connect

DAILY_LOSS_LIMIT = 0.02


def calculate_daily_limit(initial_capital, realized_pnl):
    if not math.isfinite(initial_capital) or initial_capital <= 0:
        raise ValueError("Invalid starting capital")

    if not math.isfinite(realized_pnl):
        raise ValueError("Invalid realized P&L")

    limit = initial_capital * DAILY_LOSS_LIMIT

    return {
        "daily_realized_pnl": realized_pnl,
        "daily_loss_limit": limit,
        "daily_loss_limit_pct": DAILY_LOSS_LIMIT * 100,
        "entries_allowed": realized_pnl > -limit
    }


def daily_loss_status(conn=None):
    if conn is None:
        with closing(connect()) as connection:
            return daily_loss_status(connection)

    today = datetime.now(timezone.utc).date()

    account = conn.execute("""
        SELECT initial_capital
        FROM paper_account
        WHERE id = 1
    """).fetchone()

    trades = conn.execute("""
        SELECT exit_time, pnl
        FROM paper_trades
        WHERE status = 'CLOSED'
    """).fetchall()

    pnl = sum(
        float(trade["pnl"])
        for trade in trades
        if pd.Timestamp(trade["exit_time"])
        .tz_convert("UTC").date() == today
    )

    result = calculate_daily_limit(
        float(account["initial_capital"]),
        pnl
    )

    return {
        **result,
        "date": today.isoformat(),
        "timezone": "UTC",
        "execution": "PAPER"
    }


if __name__ == "__main__":
    import json
    print(json.dumps(daily_loss_status(), indent=2))
