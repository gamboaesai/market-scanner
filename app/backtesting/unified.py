import numpy as np
import pandas as pd

from app.strategies.momentum import generate_signals


def backtest(
    df,
    signal_function=generate_signals,
    capital=1000.0,
    risk=0.005,
    stop_mode="fixed",
    stop_pct=0.01,
    atr_multiplier=1.5,
    reward_risk=2.0,
    fee=0.0006,
    slippage=0.0005,
    max_hold=9
):
    df = signal_function(df)

    previous_close = df["close"].shift(1)

    true_range = pd.concat([
        df["high"] - df["low"],
        (df["high"] - previous_close).abs(),
        (df["low"] - previous_close).abs()
    ], axis=1).max(axis=1)

    df["atr14"] = true_range.rolling(14).mean()


    equity = capital
    trades = []
    position = None

    peak = equity
    max_drawdown = 0.0

    for i in range(51, len(df)):

        candle = df.iloc[i]
        previous = df.iloc[i - 1]

        if position is None and previous["signal"]:

            entry = float(candle["open"]) * (1 + slippage)

            if stop_mode == "atr":
                atr = float(previous["atr14"])

                if not np.isfinite(atr) or atr <= 0:
                    continue

                stop_distance = min(
                    max(atr_multiplier * atr / entry, 0.005),
                    0.10
                )
            else:
                stop_distance = stop_pct

            stop = entry * (1 - stop_distance)
            target = entry * (1 + reward_risk * stop_distance)

            risk_budget = equity * risk

            stop_fill = stop * (1 - slippage)

            risk_per_unit = (
                entry - stop_fill
                + fee * (entry + stop_fill)
            )

            quantity = min(
                risk_budget / risk_per_unit,
                equity / (entry * (1 + fee))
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

            elif candle["open"] >= position["target"]:
                exit_price = position["target"]
                reason = "PROFIT TARGET"

            elif candle["low"] <= position["stop"]:
                exit_price = position["stop"]
                reason = "STOP LOSS"

            elif candle["high"] >= position["target"]:
                exit_price = position["target"]
                reason = "PROFIT TARGET"

            elif i - position["entry_index"] + 1 >= max_hold:
                exit_price = float(candle["close"])
                reason = "TIME EXIT"

            elif i == len(df) - 1:
                exit_price = float(candle["close"])
                reason = "END OF DATA"

            if exit_price is not None:

                exit_price *= (1 - slippage)

                quantity = position["quantity"]

                gross_pnl = (
                    exit_price - position["entry"]
                ) * quantity

                fees = (
                    position["entry"] + exit_price
                ) * quantity * fee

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
            mark = float(candle["close"]) * (1 - slippage)
            qty = position["quantity"]

            marked_equity += (
                (mark - position["entry"]) * qty
                - (mark + position["entry"]) * qty * fee
            )

        peak = max(peak, marked_equity)

        drawdown = (
            (peak - marked_equity) / peak
        ) * 100

        max_drawdown = max(max_drawdown, drawdown)

    return pd.DataFrame(trades), equity, max_drawdown


