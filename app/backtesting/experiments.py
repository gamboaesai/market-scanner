from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd

from app.backtesting.unified import backtest
from app.backtesting.run import STRATEGIES

ROOT = Path(__file__).resolve().parents[2]

MARKETS = [
    "BANK-USDT",
    "EVAA-USDT",
    "STRK-USDT",
    "POWER-USDT"
]

STOP_MODES = ["fixed", "atr"]
REWARD_RATIOS = [1.5, 2.0, 3.0]
HOLD_PERIODS = [6, 9, 18]


def main():

    results = []

    configurations = list(product(
        MARKETS,
        STRATEGIES,
        STOP_MODES,
        REWARD_RATIOS,
        HOLD_PERIODS
    ))

    datasets = {}

    for symbol in MARKETS:

        path = (
            ROOT / "data" / "historical"
            / f"{symbol}_5m.csv"
        )

        df = pd.read_csv(path)

        df["timestamp"] = pd.to_datetime(
            df["timestamp"], utc=True
        )

        df = df.sort_values(
            "timestamp"
        ).reset_index(drop=True)

        if not df["timestamp"].diff().dropna().eq(
            pd.Timedelta(minutes=5)
        ).all():
            raise ValueError(f"Invalid timestamps: {symbol}")

        if not np.isfinite(
            df[["open", "high", "low", "close", "volume"]]
            .to_numpy()
        ).all():
            raise ValueError(f"Invalid data: {symbol}")

        if len(df) < 52:
            raise ValueError(f"Insufficient data: {symbol}")

        datasets[symbol] = df

    total = len(configurations)

    print(f"Starting {total} experiments")

    for index, config in enumerate(configurations, 1):

        symbol, strategy, stop, rr, hold = config

        print(
            f"[{index}/{total}] "
            f"{symbol} | {strategy} | "
            f"{stop} | RR {rr} | {hold * 5}m",
            flush=True
        )

        trades, equity, drawdown = backtest(
            datasets[symbol].copy(),
            signal_function=STRATEGIES[strategy],
            capital=1000,
            risk=0.005,
            stop_mode=stop,
            reward_risk=rr,
            max_hold=hold
        )

        count = len(trades)

        if count:

            winners = trades[trades["pnl"] > 0]
            losers = trades[trades["pnl"] < 0]

            profit = winners["pnl"].sum()
            loss = abs(losers["pnl"].sum())

            pf = profit / loss if loss else None

            win_rate = len(winners) / count * 100
            expectancy = trades["pnl"].mean()
            average_r = trades["r_multiple"].mean()
            fees = trades["fees"].sum()

        else:

            pf = None
            win_rate = None
            expectancy = None
            average_r = None
            fees = 0

        results.append({
            "symbol": symbol,
            "strategy": strategy,
            "stop_mode": stop,
            "reward_risk": rr,
            "hold_minutes": hold * 5,
            "trades": count,
            "win_rate": win_rate,
            "profit_factor": pf,
            "net_pnl": equity - 1000,
            "return_pct": (equity / 1000 - 1) * 100,
            "max_drawdown": drawdown,
            "expectancy": expectancy,
            "average_r": average_r,
            "fees": fees
        })

    ranking = pd.DataFrame(results)

    ranking = ranking.sort_values(
        "net_pnl", ascending=False
    )

    output = ROOT / "data" / "experiments"
    output.mkdir(parents=True, exist_ok=True)

    ranking.to_csv(
        output / "leaderboard.csv",
        index=False
    )

    eligible = ranking[ranking["trades"] >= 20]

    print("\nRESEARCH LEADERBOARD")
    print("=" * 80)
    print("Minimum sample filter: 20 trades")

    print(
        eligible.head(20).round(3).to_string(index=False)
    )

    print(f"\nExperiments completed: {len(ranking)}")
    print(f"Profitable configurations: "
          f"{(ranking['net_pnl'] > 0).sum()}")

    print(f"Results saved: {output / 'leaderboard.csv'}")


if __name__ == "__main__":
    main()
