from pathlib import Path

import pandas as pd

from app.strategies.momentum import generate_signals

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"

results = []

for symbol in [
    "BANK-USDT",
    "EVAA-USDT",
    "STRK-USDT",
    "POWER-USDT"
]:

    candles = pd.read_csv(
        DATA / "historical" / f"{symbol}_5m.csv"
    )

    trades = pd.read_csv(
        DATA / f"backtest_{symbol}.csv"
    )

    candles["timestamp"] = pd.to_datetime(
        candles["timestamp"], utc=True
    )

    trades["entry_time"] = pd.to_datetime(
        trades["entry_time"], utc=True
    )

    trades["exit_candle_time"] = pd.to_datetime(
        trades["exit_candle_time"], utc=True
    )

    candles = candles.sort_values(
        "timestamp"
    ).reset_index(drop=True)

    candles = generate_signals(candles)

    previous_close = candles["close"].shift(1)

    true_range = pd.concat([
        candles["high"] - candles["low"],
        (candles["high"] - previous_close).abs(),
        (candles["low"] - previous_close).abs()
    ], axis=1).max(axis=1)

    candles["atr14"] = true_range.rolling(14).mean()

    candles["atr_pct"] = (
        candles["atr14"] / candles["close"] * 100
    )

    candles["ema_distance_pct"] = (
        candles["close"] / candles["ema21"] - 1
    ) * 100

    candles["signal_body_pct"] = (
        candles["close"] / candles["open"] - 1
    ) * 100

    features = [
        "atr_pct",
        "ema_distance_pct",
        "signal_body_pct",
        "rvol"
    ]

    # Only use information available before entry.
    candles[features] = candles[features].shift(1)

    merged = trades.merge(
        candles[["timestamp"] + features],
        left_on="entry_time",
        right_on="timestamp",
        how="left",
        validate="many_to_one"
    )

    merged["symbol"] = symbol

    merged["same_candle_exit"] = (
        merged["entry_time"]
        == merged["exit_candle_time"]
    )

    merged["winner"] = merged["pnl"] > 0

    merged["volatility_regime"] = pd.cut(
        merged["atr_pct"],
        bins=[0, 0.5, 1, 2, 5, float("inf")],
        labels=[
            "VERY LOW",
            "LOW",
            "MODERATE",
            "HIGH",
            "EXTREME"
        ],
        include_lowest=True
    )

    results.append(merged)

    print(f"\n{symbol}")
    print("=" * 60)
    print(f"Trades: {len(merged)}")
    print(f"Average ATR: {merged['atr_pct'].mean():.2f}%")
    print(
        f"Same-candle exits: "
        f"{merged['same_candle_exit'].sum()}"
    )

    print("\nWINNERS VS LOSERS")

    print(
        merged.groupby("winner")[features]
        .mean().round(3).to_string()
    )

    print("\nVOLATILITY PERFORMANCE")

    print(
        merged.groupby(
            "volatility_regime",
            observed=True
        ).agg(
            trades=("pnl", "size"),
            net_pnl=("pnl", "sum"),
            expectancy=("pnl", "mean"),
            win_rate=("winner", "mean")
        ).round(3).to_string()
    )

combined = pd.concat(results, ignore_index=True)

combined.to_csv(
    DATA / "backtest_diagnostics.csv",
    index=False
)

print("\nCOMBINED VOLATILITY PERFORMANCE")
print("=" * 60)

print(
    combined.groupby(
        "volatility_regime",
        observed=True
    ).agg(
        trades=("pnl", "size"),
        net_pnl=("pnl", "sum"),
        expectancy=("pnl", "mean"),
        win_rate=("winner", "mean")
    ).round(3).to_string()
)

print("\nDiagnostics saved to data/backtest_diagnostics.csv")
