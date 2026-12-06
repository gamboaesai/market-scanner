import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from app.strategies.momentum import generate_signals

ROOT = Path(__file__).resolve().parents[2]

INITIAL_CAPITAL = 1000.0
RISK_PER_TRADE = 0.005

STOP_PCT = 0.01
TARGET_PCT = 0.02

FEE = 0.0006
SLIPPAGE = 0.0005

MAX_HOLD = 9


def backtest(df):
    df = generate_signals(df)

    previous_close = df["close"].shift(1)

    true_range = pd.concat([
        df["high"] - df["low"],
        (df["high"] - previous_close).abs(),
        (df["low"] - previous_close).abs()
    ], axis=1).max(axis=1)

    df["atr14"] = true_range.rolling(14).mean()


    equity = INITIAL_CAPITAL
    trades = []
    position = None

    peak = equity
    max_drawdown = 0.0

    for i in range(51, len(df)):

        candle = df.iloc[i]
        previous = df.iloc[i - 1]

        if position is None and previous["signal"]:

            entry = float(candle["open"]) * (1 + SLIPPAGE)

            atr = float(previous["atr14"])

            if not np.isfinite(atr) or atr <= 0:
                continue

            stop_distance = min(
                max(1.5 * atr / entry, 0.005),
                0.10
            )

            stop = entry * (1 - stop_distance)
            target = entry * (1 + 2 * stop_distance)

            risk_budget = equity * RISK_PER_TRADE

            stop_fill = stop * (1 - SLIPPAGE)

            risk_per_unit = (
                entry - stop_fill
                + FEE * (entry + stop_fill)
            )

            quantity = min(
                risk_budget / risk_per_unit,
                equity / (entry * (1 + FEE))
            )

            position = {
                "entry_time": candle["timestamp"],
                "entry": entry,
                "stop": stop,
                "target": target,
                "quantity": quantity,
                "entry_index": i,
                "risk": quantity * risk_per_unit
            }

        if position is not None:

            exit_price = None
            reason = None

            if candle["open"] <= position["stop"]:
                exit_price = float(candle["open"])
                reason = "GAP STOP"

            elif candle["low"] <= position["stop"]:
                exit_price = position["stop"]
                reason = "STOP LOSS"

            elif candle["high"] >= position["target"]:
                exit_price = position["target"]
                reason = "PROFIT TARGET"

            elif i - position["entry_index"] + 1 >= MAX_HOLD:
                exit_price = float(candle["close"])
                reason = "TIME EXIT"

            elif i == len(df) - 1:
                exit_price = float(candle["close"])
                reason = "END OF DATA"

            if exit_price is not None:

                exit_price *= (1 - SLIPPAGE)

                quantity = position["quantity"]

                gross_pnl = (
                    exit_price - position["entry"]
                ) * quantity

                fees = (
                    position["entry"] + exit_price
                ) * quantity * FEE

                pnl = gross_pnl - fees
                equity += pnl

                trades.append({
                    "entry_time": position["entry_time"],
                    "exit_candle_time": candle["timestamp"],
                    "entry": position["entry"],
                    "exit": exit_price,
                    "quantity": quantity,
                    "fees": fees,
                    "pnl": pnl,
                    "r_multiple": pnl / position["risk"],
                    "reason": reason,
                    "equity": equity
                })

                position = None

        marked_equity = equity

        if position is not None:
            mark = float(candle["close"]) * (1 - SLIPPAGE)
            qty = position["quantity"]

            marked_equity += (
                (mark - position["entry"]) * qty
                - (mark + position["entry"]) * qty * FEE
            )

        peak = max(peak, marked_equity)

        drawdown = (
            (peak - marked_equity) / peak
        ) * 100

        max_drawdown = max(max_drawdown, drawdown)

    return pd.DataFrame(trades), equity, max_drawdown


def report(trades, equity, drawdown):

    print("\nMARKET SCANNER | ADAPTIVE BACKTEST")
    print("=" * 60)

    print(f"Starting capital: ${INITIAL_CAPITAL:,.2f}")
    print(f"Ending capital:   ${equity:,.2f}")

    if trades.empty:
        print("No qualifying trades found.")
        return

    winners = trades[trades["pnl"] > 0]
    losers = trades[trades["pnl"] < 0]

    gross_profit = winners["pnl"].sum()
    gross_loss = abs(losers["pnl"].sum())

    profit_factor = (
        gross_profit / gross_loss
        if gross_loss > 0 else float("inf")
    )

    win_rate = len(winners) / len(trades) * 100

    net_return = (
        equity / INITIAL_CAPITAL - 1
    ) * 100

    print(f"Total trades:     {len(trades)}")
    print(f"Winning trades:   {len(winners)}")
    print(f"Losing trades:    {len(losers)}")
    print(f"Win rate:         {win_rate:.2f}%")
    print(f"Profit factor:    {profit_factor:.2f}")
    print(f"Net return:       {net_return:.2f}%")
    print(f"Net P&L:          ${equity - INITIAL_CAPITAL:.2f}")
    print(f"Maximum drawdown: {drawdown:.2f}%")
    print(f"Expectancy:       ${trades['pnl'].mean():.2f}")
    print(f"Average R:        {trades['r_multiple'].mean():.2f}")
    print(f"Total fees:       ${trades['fees'].sum():.2f}")

    print("\nEXIT DISTRIBUTION")
    print(trades["reason"].value_counts().to_string())

    print("\nTRADE JOURNAL")
    print(trades.to_string(index=False))


if __name__ == "__main__":

    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="BANK-USDT")

    args = parser.parse_args()

    path = (
        ROOT / "data" / "historical"
        / f"{args.symbol.upper()}_5m.csv"
    )

    df = pd.read_csv(path)

    df["timestamp"] = pd.to_datetime(
        df["timestamp"], utc=True
    )

    df = df.sort_values("timestamp").reset_index(drop=True)

    if len(df) < 52:
        raise ValueError("Insufficient historical data")

    if not df["timestamp"].diff().dropna().eq(
        pd.Timedelta(minutes=5)
    ).all():
        raise ValueError("Missing or duplicate candles")

    columns = ["open", "high", "low", "close", "volume"]

    if not np.isfinite(df[columns].to_numpy()).all():
        raise ValueError("Invalid numeric candle data")

    if (df[["open", "high", "low", "close"]] <= 0).any().any():
        raise ValueError("Invalid prices")

    if (df["volume"] < 0).any():
        raise ValueError("Invalid volume")

    if (
        (df["high"] < df[["open", "close"]].max(axis=1))
        | (df["low"] > df[["open", "close"]].min(axis=1))
    ).any():
        raise ValueError("Invalid candle structure")

    trades, equity, drawdown = backtest(df)

    report(trades, equity, drawdown)

    if not trades.empty:
        output = (
            ROOT / "data"
            / f"adaptive_{args.symbol.upper()}.csv"
        )

        trades.to_csv(output, index=False)

        print(f"\nTrade journal saved: {output}")
