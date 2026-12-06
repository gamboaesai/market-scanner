import argparse
from pathlib import Path

import pandas as pd

from app.backtesting.unified import backtest
from app.strategies.momentum import generate_signals
from app.strategies.retest import generate_retest_signals
from app.strategies.multiframe import generate_multiframe_signals

STRATEGIES = {
    "momentum": generate_signals,
    "retest": generate_retest_signals,
    "multiframe": generate_multiframe_signals
}


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--strategy", choices=STRATEGIES, default="momentum")
    parser.add_argument("--symbol", default="BANK-USDT")
    parser.add_argument("--risk", type=float, default=0.005)
    parser.add_argument("--stop", choices=["fixed", "atr"], default="fixed")
    parser.add_argument("--reward-risk", type=float, default=2)
    parser.add_argument("--max-hold", type=int, default=9)

    args = parser.parse_args()

    if not 0 < args.risk <= 0.02:
        parser.error("Invalid risk")

    if not 0 < args.reward_risk <= 100 or args.max_hold < 1:
        parser.error("Invalid target or holding period")

    symbol = args.symbol.upper()

    if not symbol.endswith("-USDT") or not symbol[:-5].isalnum():
        parser.error("Invalid symbol")

    root = Path(__file__).resolve().parents[2]
    path = root / "data" / "historical" / f"{symbol}_5m.csv"

    df = pd.read_csv(path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.sort_values("timestamp").reset_index(drop=True)

    trades, equity, drawdown = backtest(
        df,
        signal_function=STRATEGIES[args.strategy],
        risk=args.risk,
        stop_mode=args.stop,
        reward_risk=args.reward_risk,
        max_hold=args.max_hold
    )

    print("\nUNIFIED BACKTEST")
    print("=" * 50)
    print(f"Market: {symbol}")
    print(f"Strategy: {args.strategy}")
    print(f"Stop mode: {args.stop}")
    print(f"Trades: {len(trades)}")
    print(f"Ending capital: ${equity:.2f}")
    print(f"Net P&L: ${equity - 1000:.2f}")
    print(f"Maximum drawdown: {drawdown:.2f}%")

    if not trades.empty:
        print(f"Win rate: {(trades['pnl'] > 0).mean()*100:.2f}%")
        print(f"Expectancy: ${trades['pnl'].mean():.2f}")
        print(f"Average R: {trades['r_multiple'].mean():.2f}")


if __name__ == "__main__":
    main()
