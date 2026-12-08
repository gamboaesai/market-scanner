from contextlib import closing

import pandas as pd

from app.candles import fetch_candles
from app.execution.risk import calculate_trade
from app.execution.journal import connect
from app.execution.portfolio import (
    initialize_portfolio,
    portfolio_status,
    MAX_POSITIONS,
    MAX_PORTFOLIO_RISK
)

FEE = 0.0006
SLIPPAGE = 0.0005
SIGNAL_EXPIRY_MINUTES = 10
MAX_ENTRY_DELAY_SECONDS = 120


def update_status(conn, signal_id, status):
    conn.execute(
        "UPDATE signals SET status = ? WHERE id = ? AND status = 'RECORDED'",
        (status, signal_id)
    )


def execute_signal(signal):
    with closing(connect()) as conn:
        current = conn.execute(
            "SELECT status FROM signals WHERE id = ?",
            (signal["id"],)
        ).fetchone()

        if current is None:
            return "UNKNOWN SIGNAL"

        if current["status"] != "RECORDED":
            return "ALREADY PROCESSED"

    symbol = signal["symbol"]

    recorded = pd.Timestamp(signal["recorded_at"])
    decision = pd.Timestamp(signal["decision_time"])

    now = pd.Timestamp.now(tz="UTC")

    eligible_at = recorded.ceil("5min")

    expires_at = decision + pd.Timedelta(
        minutes=SIGNAL_EXPIRY_MINUTES
    )

    if eligible_at > expires_at:
        with closing(connect()) as conn, conn:
            update_status(conn, signal["id"], "EXPIRED")
        return "EXPIRED"

    candle_ready = eligible_at + pd.Timedelta(minutes=5)

    if now < candle_ready:
        return "WAITING FOR ENTRY CANDLE"

    if now > candle_ready + pd.Timedelta(
        seconds=MAX_ENTRY_DELAY_SECONDS
    ):
        with closing(connect()) as conn, conn:
            update_status(conn, signal["id"], "EXPIRED")
        return "STALE ENTRY"

    df = fetch_candles(symbol, "5m", 100)

    now = pd.Timestamp.now(tz="UTC")

    if now > candle_ready + pd.Timedelta(
        seconds=MAX_ENTRY_DELAY_SECONDS
    ):
        with closing(connect()) as conn, conn:
            update_status(conn, signal["id"], "EXPIRED")
        return "STALE ENTRY"

    df["timestamp"] = pd.to_datetime(
        df["timestamp"], utc=True
    )

    df = df.sort_values("timestamp")

    eligible = df[
        (df["timestamp"] == eligible_at)
        & (
            df["timestamp"] + pd.Timedelta(minutes=5)
            <= now
        )
    ]

    if eligible.empty:
        if now >= eligible_at + pd.Timedelta(minutes=10):
            with closing(connect()) as conn, conn:
                update_status(conn, signal["id"], "EXPIRED")
            return "EXPIRED"

        return "WAITING FOR ENTRY CANDLE"

    candle = eligible.iloc[0]

    reference = float(candle["open"])
    stop = float(signal["stop_loss"])
    target = float(signal["take_profit"])

    if not 0 < stop < reference < target:
        with closing(connect()) as conn, conn:
            update_status(
                conn, signal["id"], "REJECTED_ENTRY"
            )
        return "REJECTED ENTRY"

    with closing(connect()) as conn, conn:

        conn.execute("BEGIN IMMEDIATE")

        current = conn.execute(
            "SELECT status FROM signals WHERE id = ?",
            (signal["id"],)
        ).fetchone()

        if current["status"] != "RECORDED":
            return "ALREADY PROCESSED"

        account = conn.execute("""
            SELECT balance
            FROM paper_account
            WHERE id = 1
        """).fetchone()

        balance = float(account["balance"])

        historical = conn.execute("""
            SELECT entry_time, exit_time
            FROM paper_trades
        """).fetchall()

        for previous in historical:
            for field in ("entry_time", "exit_time"):
                value = previous[field]

                if value and pd.Timestamp(value) > eligible_at:
                    update_status(
                        conn,
                        signal["id"],
                        "REJECTED_CHRONOLOGY"
                    )
                    return "CHRONOLOGY CONFLICT"

        historical = conn.execute("""
            SELECT entry_time, exit_time
            FROM paper_trades
        """).fetchall()

        for previous in historical:
            for field in ("entry_time", "exit_time"):
                value = previous[field]

                if value and pd.Timestamp(value) > eligible_at:
                    update_status(
                        conn,
                        signal["id"],
                        "REJECTED_CHRONOLOGY"
                    )
                    return "CHRONOLOGY CONFLICT"

        historical = conn.execute("""
            SELECT entry_time, exit_time
            FROM paper_trades
        """).fetchall()

        for previous in historical:
            for field in ("entry_time", "exit_time"):
                value = previous[field]

                if value and pd.Timestamp(value) > eligible_at:
                    update_status(
                        conn,
                        signal["id"],
                        "REJECTED_CHRONOLOGY"
                    )
                    return "CHRONOLOGY CONFLICT"

        positions = conn.execute("""
            SELECT *
            FROM paper_trades
            WHERE status = 'OPEN'
        """).fetchall()

        if len(positions) >= MAX_POSITIONS:
            update_status(
                conn, signal["id"], "REJECTED_CAPACITY"
            )
            return "POSITION LIMIT"

        if any(p["symbol"] == symbol for p in positions):
            update_status(
                conn, signal["id"], "REJECTED_DUPLICATE"
            )
            return "DUPLICATE POSITION"

        allocated = sum(
            p["notional"] + p["entry_fee"]
            for p in positions
        )

        open_risk = sum(
            p["risk_usdt"] for p in positions
        )

        available = balance - allocated

        if available <= 0 or balance <= 0:
            update_status(
                conn, signal["id"], "REJECTED_CAPITAL"
            )
            return "INSUFFICIENT CAPITAL"

        try:
            trade = calculate_trade(
                reference,
                stop,
                target,
                equity=balance,
                fee=FEE,
                slippage=SLIPPAGE
            )
        except ValueError:
            update_status(
                conn, signal["id"], "REJECTED_RISK"
            )
            return "INVALID RISK"

        entry = trade["estimated_entry_fill"]

        if not trade["qualified"] or entry >= target:
            update_status(
                conn, signal["id"], "REJECTED_RISK"
            )
            return "INSUFFICIENT REWARD"

        quantity = trade["quantity"]
        notional = quantity * entry
        entry_fee = notional * FEE
        risk = trade["estimated_loss_usdt"]

        if notional + entry_fee > available:
            update_status(
                conn, signal["id"], "REJECTED_CAPITAL"
            )
            return "INSUFFICIENT CAPITAL"

        if open_risk + risk > balance * MAX_PORTFOLIO_RISK + 1e-9:
            update_status(
                conn, signal["id"], "REJECTED_RISK"
            )
            return "PORTFOLIO RISK LIMIT"

        conn.execute("""
            INSERT INTO paper_trades (
                signal_id, symbol, direction,
                entry_time, entry, stop_loss,
                take_profit, quantity, notional,
                risk_usdt, entry_fee, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            signal["id"],
            symbol,
            "LONG",
            candle["timestamp"].isoformat(),
            entry,
            stop,
            target,
            quantity,
            notional,
            risk,
            entry_fee,
            "OPEN"
        ))

        update_status(conn, signal["id"], "FILLED")

        return f"PAPER FILLED @ {entry:.10g}"


def process_signals():
    initialize_portfolio()

    with closing(connect()) as conn:
        signals = conn.execute("""
            SELECT *
            FROM signals
            WHERE status = 'RECORDED'
            ORDER BY recorded_at, id
        """).fetchall()

    print(f"Pending signals: {len(signals)}")

    for signal in signals:
        try:
            result = execute_signal(signal)
            print(f"{signal['symbol']:<18} {result}")

        except Exception as exc:
            print(f"{signal['symbol']:<18} ERROR: {exc}")


if __name__ == "__main__":
    import json

    print("LIMITLESS | PAPER EXECUTION v0.1")
    print("=" * 60)

    process_signals()

    print("\nPORTFOLIO STATUS")
    print(json.dumps(portfolio_status(), indent=2))
