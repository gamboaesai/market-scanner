import argparse
import json
from pathlib import Path

import pandas as pd


def analyze_trade(trade, candles):
    entry_time = pd.Timestamp(trade["entry_time"])
    exit_time = pd.Timestamp(trade["exit_time"])

    candles = candles.copy()
    candles["timestamp"] = pd.to_datetime(
        candles["timestamp"], utc=True
    )

    window = candles[
        (candles["timestamp"] >= entry_time)
        & (candles["timestamp"] < exit_time)
    ].sort_values("timestamp")

    expected = pd.date_range(
        entry_time,
        exit_time,
        freq="5min",
        inclusive="left"
    )

    if (
        window.empty
        or list(window["timestamp"]) != list(expected)
    ):
        raise ValueError("Incomplete trade window")

    entry = float(trade["entry"])
    stop = float(trade["stop_loss"])
    target = float(trade["take_profit"])
    signal = float(trade["signal_price"])

    highest = float(window["high"].max())
    lowest = float(window["low"].min())

    risk = entry - stop

    if not 0 < stop < entry < target:
        raise ValueError("Invalid long trade levels")

    mfe = max(0, highest - entry)
    mae = max(0, entry - lowest)

    peak = window.loc[window["high"].idxmax()]

    return {
        "trade_id": trade["id"],
        "symbol": trade["symbol"],
        "exit_reason": trade["exit_reason"],
        "pnl_usdt": trade["pnl"],
        "relative_volume": trade["relative_volume"],
        "entry_deviation_pct": (
            (entry / signal - 1) * 100
        ),
        "signal_to_entry_minutes": (
            entry_time - pd.Timestamp(
                trade["decision_time"]
            )
        ).total_seconds() / 60,
        "stop_distance_pct": (
            risk / entry * 100
        ),
        "target_distance_pct": (
            (target - entry) / entry * 100
        ),
        "mfe_pct": mfe / entry * 100,
        "mae_pct": mae / entry * 100,
        "mfe_r": mfe / risk,
        "mae_r": mae / risk,
        "realized_net_r": (
            trade["pnl"] / trade["risk_usdt"]
        ),
        "target_progress_pct": (
            mfe / (target - entry) * 100
        ),
        "peak_candle_minutes": (
            peak["timestamp"] - entry_time
        ).total_seconds() / 60,
        "duration_minutes": (
            exit_time - entry_time
        ).total_seconds() / 60,
        "candles_analyzed": len(window)
    }


def run(root):
    trades = json.loads(
        (root / "trades.json").read_text()
    )

    results = []

    for trade in trades:
        candles = pd.read_csv(
            root / f"{trade['symbol']}_5m.csv"
        )

        results.append(
            analyze_trade(trade, candles)
        )

    df = pd.DataFrame(results)

    df.to_csv(
        root / "trade_forensics.csv",
        index=False
    )

    print("LIMITLESS | TRADE FORENSICS v0.1")
    print("=" * 90)

    columns = [
        "trade_id",
        "symbol",
        "pnl_usdt",
        "entry_deviation_pct",
        "mfe_r",
        "mae_r",
        "realized_net_r",
        "target_progress_pct"
    ]

    print(
        df[columns].round(3).to_string(index=False)
    )

    print("\n=== AGGREGATE DIAGNOSTICS ===")

    for column in [
        "mfe_r",
        "mae_r",
        "realized_net_r",
        "entry_deviation_pct",
        "signal_to_entry_minutes",
        "stop_distance_pct",
        "target_distance_pct",
        "target_progress_pct"
    ]:
        print(f"{column}: {df[column].mean():.4f}")

    for level in [0.5, 1, 1.5, 2, 3]:
        count = int((df["mfe_r"] >= level).sum())

        print(
            f"Windows reaching {level}R: "
            f"{count}/{len(df)}"
        )

    print("\nReport:", root / "trade_forensics.csv")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    run(args.archive)
