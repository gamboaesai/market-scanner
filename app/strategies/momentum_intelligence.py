import numpy as np
import pandas as pd


def calculate_momentum(df, volume_period=20):
    """
    Calculate momentum intelligence features.

    Input: chronological OHLCV candles.
    Output: original candles plus research indicators.

    Does not generate or execute orders.
    """

    if volume_period < 1:
        raise ValueError("Invalid volume period")

    required = ["timestamp", "open", "high",
                "low", "close", "volume"]

    if not set(required).issubset(df.columns):
        raise ValueError("Missing OHLCV columns")

    df = df.copy()

    df["timestamp"] = pd.to_datetime(
        df["timestamp"], utc=True, errors="raise"
    )

    df = df.sort_values("timestamp").reset_index(drop=True)

    if df["timestamp"].isna().any():
        raise ValueError("Missing timestamps")

    if df["timestamp"].duplicated().any():
        raise ValueError("Duplicate candles")

    for col in required[1:]:
        df[col] = pd.to_numeric(df[col], errors="raise")

    if not np.isfinite(df[required[1:]].to_numpy()).all():
        raise ValueError("Invalid numeric data")

    if (df[["open", "high", "low", "close"]] <= 0).any().any():
        raise ValueError("Invalid price")

    if (df["volume"] < 0).any():
        raise ValueError("Invalid volume")

    close = df["close"]

    # Price movement
    df["velocity"] = close.pct_change() * 100
    df["acceleration"] = df["velocity"].diff()

    # Volume participation
    baseline = (
        df["volume"].shift(1)
        .rolling(volume_period).mean()
    )

    df["rvol"] = df["volume"] / baseline.where(
        baseline > 0
    )

    # Directional volume proxy
    df["signed_volume"] = (
        np.sign(close - df["open"]) * df["volume"]
    )

    # Trend structure
    for period in (9, 21, 50):
        df[f"ema{period}"] = close.ewm(
            span=period,
            adjust=False,
            min_periods=period
        ).mean()

    df["ema9_21_spread"] = (
        df["ema9"] / df["ema21"] - 1
    ) * 100

    df["ema21_50_spread"] = (
        df["ema21"] / df["ema50"] - 1
    ) * 100

    df["spread_change"] = df["ema9_21_spread"].diff()

    bullish = (
        (df["ema9"] > df["ema21"])
        & (df["ema21"] > df["ema50"])
    )

    bearish = (
        (df["ema9"] < df["ema21"])
        & (df["ema21"] < df["ema50"])
    )

    df["structure"] = np.select(
        [
            df["ema50"].isna(),
            bullish,
            bearish
        ],
        [
            "WARMUP",
            "BULLISH",
            "BEARISH"
        ],
        default="MIXED"
    )

    return df


def classify_momentum(df, elevated_volume=2.0):
    """
    Experimental descriptive momentum states.
    No execution or trading authorization.
    """

    if not np.isfinite(elevated_volume) or elevated_volume <= 0:
        raise ValueError("Invalid volume threshold")

    df = df.copy()

    velocity = df["velocity"]
    acceleration = df["acceleration"]
    spread = df["spread_change"]
    rvol = df["rvol"]

    ready = (
        df["structure"].ne("WARMUP")
        & velocity.notna()
        & acceleration.notna()
        & spread.notna()
        & rvol.notna()
    )

    bullish = df["structure"].eq("BULLISH")
    active_volume = rvol >= elevated_volume

    conditions = [
        ~ready,

        df["volume"].eq(0),

        (velocity < 0)
        & active_volume,

        bullish
        & active_volume
        & (velocity >= 0)
        & (acceleration <= 0)
        & (spread <= 0),

        bullish
        & (velocity > 0)
        & (acceleration > 0)
        & active_volume
        & (spread > 0),

        bullish
        & (velocity > 0)
        & (acceleration > 0)
        & (spread < 0),

        bullish
        & (velocity > 0)
        & (spread > 0),

        bullish
        & (spread < 0)
    ]

    states = [
        "INSUFFICIENT_DATA",
        "INACTIVE",
        "SELLING_PRESSURE",
        "EXHAUSTION_WATCH",
        "EXPANSION",
        "RECOVERY",
        "CONTINUATION",
        "CONTRACTION"
    ]

    df["momentum_state"] = np.select(
        conditions,
        states,
        default="NEUTRAL"
    )

    return df
