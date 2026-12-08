from contextlib import closing

import pandas as pd

from app.execution.journal import connect
from app.execution.portfolio import MAX_HOLD_MINUTES

MAX_PRICE_AGE_SECONDS = 420


def equity_report():
    now = pd.Timestamp.now(tz="UTC")

    with closing(connect()) as conn:
        conn.execute("PRAGMA query_only = ON")
        conn.execute("BEGIN")

        account = dict(conn.execute("""
            SELECT * FROM paper_account
            WHERE id = 1
        """).fetchone())

        positions = [
            dict(row) for row in conn.execute("""
                SELECT
                    p.*,
                    v.market_price,
                    v.estimated_exit,
                    v.unrealized_pnl,
                    v.candle_time,
                    v.updated_at AS valuation_updated_at
                FROM paper_trades p
                LEFT JOIN position_valuations v
                    ON p.id = v.trade_id
                WHERE p.status = 'OPEN'
                ORDER BY p.id
            """).fetchall()
        ]

    total_unrealized = 0.0
    fresh_positions = 0

    for position in positions:
        candle_time = position["candle_time"]
        entry_time = pd.Timestamp(position["entry_time"])

        age = None

        if candle_time:
            age = (
                now - pd.Timestamp(candle_time)
            ).total_seconds()

        fresh = (
            age is not None
            and 0 <= age <= MAX_PRICE_AGE_SECONDS
            and position["unrealized_pnl"] is not None
        )

        position["price_age_seconds"] = age

        position["valuation_status"] = (
            "FRESH" if fresh else
            "STALE" if candle_time else "UNAVAILABLE"
        )

        position["holding_minutes"] = max(
            0, (now - entry_time).total_seconds() / 60
        )

        position["remaining_minutes"] = max(
            0,
            MAX_HOLD_MINUTES - position["holding_minutes"]
        )

        if fresh:
            fresh_positions += 1
            total_unrealized += position["unrealized_pnl"]

        market_price = position["market_price"]

        position["distance_to_stop_pct"] = (
            (market_price - position["stop_loss"])
            / market_price * 100
            if fresh and market_price > 0 else None
        )

        position["distance_to_target_pct"] = (
            (position["take_profit"] - market_price)
            / market_price * 100
            if fresh and market_price > 0 else None
        )

    complete = fresh_positions == len(positions)

    equity = (
        account["balance"] + total_unrealized
        if complete else None
    )

    return {
        "execution": "PAPER",
        "updated_at": now.isoformat(),
        "realized_balance": account["balance"],
        "estimated_equity": equity,
        "unrealized_pnl": (
            total_unrealized if complete else None
        ),
        "equity_return_pct": (
            (equity / account["initial_capital"] - 1) * 100
            if equity is not None else None
        ),
        "valuation_status": (
            "FRESH" if complete else "INCOMPLETE"
        ),
        "price_source": "COMPLETED_5M_CANDLES",
        "fresh_positions": fresh_positions,
        "open_positions": len(positions),
        "positions": positions
    }
