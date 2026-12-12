import math

import pandas as pd

from app.candle_api import get_market_candles
from app.strategies.momentum_intelligence import (
    calculate_momentum,
    classify_momentum,
)


TIMEFRAME_SECONDS = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "1H": 3600,
    "4H": 14400,
    "1D": 86400,
}


def finite_number(value):
    value = float(value)
    return value if math.isfinite(value) else None


def get_momentum_intelligence(
    symbol, timeframe, limit=100, *, after=None
):
    if timeframe not in TIMEFRAME_SECONDS:
        raise ValueError("Unsupported timeframe")

    if not 1 <= limit <= 100:
        raise ValueError("Invalid limit")

    seconds = TIMEFRAME_SECONDS[timeframe]

    # Retrieve extra candles for indicator warmup.
    frames = []
    cursor = after

    for _ in range(3):
        payload = get_market_candles(
            symbol, timeframe, 100, after=cursor
        )

        candles = payload["candles"]

        if not candles:
            break

        oldest = min(c["time"] for c in candles)
        next_cursor = oldest * 1000

        if cursor is not None and next_cursor >= cursor:
            raise ValueError("Pagination did not advance")

        frames.extend(candles)
        cursor = next_cursor

    if not frames:
        raise ValueError("No candles available")

    df = (
        pd.DataFrame(frames)
        .drop_duplicates("time")
        .sort_values("time")
        .reset_index(drop=True)
    )

    if not df["time"].diff().dropna().eq(seconds).all():
        raise ValueError("Missing candle intervals")

    if len(df) < limit + 150:
        raise ValueError("Insufficient indicator warmup")

    df["timestamp"] = pd.to_datetime(
        df["time"], unit="s", utc=True
    )

    result = classify_momentum(
        calculate_momentum(df)
    ).tail(limit)

    points = []

    for row in result.itertuples(index=False):
        points.append({
            "time": int(row.time),
            "closed_at": int(row.time) + seconds,
            "close": finite_number(row.close),
            "velocity": finite_number(row.velocity),
            "acceleration": finite_number(row.acceleration),
            "rvol": finite_number(row.rvol),
            "ema9": finite_number(row.ema9),
            "ema21": finite_number(row.ema21),
            "ema50": finite_number(row.ema50),
            "ema9_21_spread": finite_number(
                row.ema9_21_spread
            ),
            "spread_change": finite_number(
                row.spread_change
            ),
            "structure": row.structure,
            "state": row.momentum_state,
        })

    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "source": "BloFin",
        "version": "0.1.0",
        "experimental": True,
        "completed_only": True,
        "count": len(points),
        "latest": points[-1],
        "points": points,
    }
