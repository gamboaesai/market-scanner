import json
import math

from contextlib import closing

import pandas as pd

from app.candles import fetch_candles
from app.execution.signals import prepare_candles
from app.execution.journal import connect
from app.execution.paper import FEE, SLIPPAGE
from app.execution.portfolio import (
    initialize_portfolio,
    portfolio_status,
    MAX_HOLD_MINUTES
)


def close_position(position, candle, price, reason):
    exit_price = price * (1 - SLIPPAGE)

    quantity = position["quantity"]
    exit_fee = exit_price * quantity * FEE

    pnl = (
        (exit_price - position["entry"]) * quantity
        - position["entry_fee"]
        - exit_fee
    )

    if not math.isfinite(pnl):
        raise ValueError("Invalid P&L")

    exit_time = (
        candle["timestamp"] + pd.Timedelta(minutes=5)
    ).isoformat()

    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")

        cursor = conn.execute("""
            UPDATE paper_trades
            SET status = 'CLOSED',
                exit_time = ?,
                exit_price = ?,
                exit_fee = ?,
                pnl = ?,
                exit_reason = ?
            WHERE id = ? AND status = 'OPEN'
        """, (
            exit_time,
            exit_price,
            exit_fee,
            pnl,
            reason,
            position["id"]
        ))

        if cursor.rowcount != 1:
            return "ALREADY CLOSED"

        conn.execute("""
            UPDATE paper_account
            SET balance = balance + ?,
                realized_pnl = realized_pnl + ?
            WHERE id = 1
        """, (pnl, pnl))

    return f"{reason} | P&L: ${pnl:+.2f}"


def monitor_position(position):
    symbol = position["symbol"]

    entry_time = pd.Timestamp(position["entry_time"])
    now = pd.Timestamp.now(tz="UTC")

    deadline = entry_time + pd.Timedelta(
        minutes=MAX_HOLD_MINUTES
    )

    df = prepare_candles(
        fetch_candles(symbol, "5m", 100),
        5
    )

    df = df[
        (df["timestamp"] >= entry_time)
        & (
            df["timestamp"] + pd.Timedelta(minutes=5)
            <= now
        )
    ]

    if df.empty:
        return "WAITING FOR CANDLES"

    if df.iloc[0]["timestamp"] != entry_time:
        return "DATA GAP - REVIEW REQUIRED"

    stop = position["stop_loss"]
    target = position["take_profit"]

    for _, candle in df.iterrows():

        price = None
        reason = None

        if candle["open"] <= stop:
            price = float(candle["open"])
            reason = "GAP STOP"

        elif candle["open"] >= target:
            price = target
            reason = "PROFIT TARGET"

        elif candle["low"] <= stop:
            price = stop
            reason = "STOP LOSS"

        elif candle["high"] >= target:
            price = target
            reason = "PROFIT TARGET"

        elif (
            candle["timestamp"] + pd.Timedelta(minutes=5)
            >= deadline
        ):
            price = float(candle["close"])
            reason = "TIME EXIT"

        if reason:
            return close_position(
                position, candle, price, reason
            )

    latest = float(df.iloc[-1]["close"])

    estimated_exit = latest * (1 - SLIPPAGE)

    unrealized = (
        (estimated_exit - position["entry"])
        * position["quantity"]
        - position["entry_fee"]
        - estimated_exit * position["quantity"] * FEE
    )

    return f"OPEN | Estimated P&L: ${unrealized:+.2f}"


def monitor_positions():
    initialize_portfolio()

    with closing(connect()) as conn:
        positions = conn.execute("""
            SELECT *
            FROM paper_trades
            WHERE status = 'OPEN'
            ORDER BY id
        """).fetchall()

    print(f"Open positions: {len(positions)}")

    for position in positions:
        try:
            result = monitor_position(position)
            print(f"{position['symbol']:<18} {result}")

        except Exception as exc:
            print(f"{position['symbol']:<18} ERROR: {exc}")


if __name__ == "__main__":
    print("LIMITLESS | POSITION MONITOR v0.1")
    print("=" * 60)

    monitor_positions()

    print("\nPORTFOLIO STATUS")
    print(json.dumps(portfolio_status(), indent=2))
