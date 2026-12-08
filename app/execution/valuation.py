import math

from contextlib import closing
from datetime import datetime, timezone

import pandas as pd

from app.execution.journal import connect
from app.execution.paper import FEE, SLIPPAGE


def initialize_valuations():
    with closing(connect()) as conn, conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS position_valuations (
                trade_id INTEGER PRIMARY KEY,
                market_price REAL NOT NULL,
                estimated_exit REAL NOT NULL,
                unrealized_pnl REAL NOT NULL,
                candle_time TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(trade_id)
                    REFERENCES paper_trades(id)
            )
        """)


def calculate_valuation(position, market_price):
    if not math.isfinite(market_price) or market_price <= 0:
        raise ValueError("Invalid market price")

    estimated_exit = market_price * (1 - SLIPPAGE)
    quantity = position["quantity"]
    exit_fee = estimated_exit * quantity * FEE

    pnl = (
        (estimated_exit - position["entry"]) * quantity
        - position["entry_fee"]
        - exit_fee
    )

    if not math.isfinite(pnl):
        raise ValueError("Invalid valuation")

    return {
        "market_price": market_price,
        "estimated_exit": estimated_exit,
        "unrealized_pnl": pnl
    }


def save_valuation(position, candle):
    valuation = calculate_valuation(
        position, float(candle["close"])
    )

    candle_time = (
        pd.Timestamp(candle["timestamp"])
        + pd.Timedelta(minutes=5)
    ).isoformat()

    initialize_valuations()

    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")

        current = conn.execute("""
            SELECT status FROM paper_trades
            WHERE id = ?
        """, (position["id"],)).fetchone()

        if current is None or current["status"] != "OPEN":
            return valuation

        conn.execute("""
            INSERT INTO position_valuations (
                trade_id,
                market_price,
                estimated_exit,
                unrealized_pnl,
                candle_time,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(trade_id) DO UPDATE SET
                market_price = excluded.market_price,
                estimated_exit = excluded.estimated_exit,
                unrealized_pnl = excluded.unrealized_pnl,
                candle_time = excluded.candle_time,
                updated_at = excluded.updated_at
            WHERE excluded.candle_time
                >= position_valuations.candle_time
        """, (
            position["id"],
            valuation["market_price"],
            valuation["estimated_exit"],
            valuation["unrealized_pnl"],
            candle_time,
            datetime.now(timezone.utc).isoformat()
        ))

    return valuation


if __name__ == "__main__":
    initialize_valuations()
    print("Position valuation database initialized.")
