"""
BANK-003 multi-timeframe bearish momentum evaluator.

Research only. Does not register signals,
reserve capital or execute positions.
"""

import math
import pandas as pd

from app.candles import fetch_candles
from app.execution.signals import prepare_candles
from app.strategies.bearish_momentum import (
    generate_bearish_signals,
    bearish_trend,
)

STRATEGY_ID = "BANK-003"


def evaluate_bearish_market(symbol, now=None):

    now = pd.Timestamp(
        now if now is not None
        else pd.Timestamp.now(tz="UTC")
    )

    if now.tzinfo is None:
        raise ValueError("Timezone required")

    now = now.tz_convert("UTC")

    frames = {}

    timeframes = [
        ("5m", 5),
        ("15m", 15),
        ("1H", 60),
    ]

    for timeframe, minutes in timeframes:

        df = prepare_candles(
            fetch_candles(symbol, timeframe, 100),
            minutes
        )

        df["closed_at"] = (
            df["timestamp"]
            + pd.Timedelta(minutes=minutes)
        )

        frames[timeframe] = df[
            df["closed_at"] <= now
        ].copy()

    if len(frames["5m"]) < 51:
        raise ValueError("Insufficient closed candles")

    decision_time = (
        frames["5m"]["closed_at"].iloc[-1]
    )

    for timeframe, minutes in timeframes:

        df = frames[timeframe]

        df = df[
            df["closed_at"] <= decision_time
        ]

        if len(df) < 51:
            raise ValueError(
                "Insufficient aligned candles"
            )

        age = (
            decision_time
            - df["closed_at"].iloc[-1]
        )

        if age >= pd.Timedelta(minutes=minutes):
            raise ValueError("Stale timeframe data")

        frames[timeframe] = df

    if now - decision_time > pd.Timedelta(minutes=10):
        raise ValueError("Stale market data")

    df5 = generate_bearish_signals(frames["5m"])

    candle = df5.iloc[-1]

    rvol = float(candle["rvol"])

    checks = {
        "momentum_5m": bool(candle["signal"]),
        "bearish_15m": bearish_trend(frames["15m"]),
        "bearish_1h": bearish_trend(frames["1H"]),
        "volume_confirmed": (
            math.isfinite(rvol) and rvol >= 2
        ),
    }

    entry = float(candle["close"])

    result = {
        "strategy": STRATEGY_ID,
        "symbol": symbol,
        "direction": "SHORT",
        "decision_time": decision_time.isoformat(),
        "price": entry,
        "relative_volume": (
            rvol if math.isfinite(rvol) else None
        ),
        "checks": checks,
        "execution": "PAPER",
        "execution_ready": False,
        "status": "WATCHING",
    }

    if not all(checks.values()):
        return result

    stop = float(df5["high"].tail(5).max())

    distance = stop - entry

    if distance <= 0 or distance / entry > 0.10:

        result["status"] = "REJECTED_STRUCTURE"

        return result

    target = entry - 3 * distance

    if target <= 0:

        result["status"] = "REJECTED_STRUCTURE"

        return result

    result["trade"] = {
        "direction": "SHORT",
        "entry_price": entry,
        "stop_loss": stop,
        "take_profit": target,
        "stop_distance_pct": distance / entry * 100,
        "gross_reward_risk": (
            (entry - target) / distance
        ),
    }

    result["status"] = "RESEARCH_CANDIDATE"

    return result
