"""
BANK-003: Bearish Momentum Breakdown.

Research-only signal generation.
No order execution or portfolio mutation.
"""


def generate_bearish_signals(df):
    df = df.copy()

    close = df["close"]

    df["ema9"] = close.ewm(
        span=9, adjust=False
    ).mean()

    df["ema21"] = close.ewm(
        span=21, adjust=False
    ).mean()

    df["ema50"] = close.ewm(
        span=50, adjust=False
    ).mean()

    df["support"] = (
        df["low"].shift(1).rolling(20).min()
    )

    df["average_volume"] = (
        df["volume"].shift(1).rolling(20).mean()
    )

    df["rvol"] = (
        df["volume"] /
        df["average_volume"].replace(
            0, float("nan")
        )
    )

    df["signal"] = (
        (df["close"] < df["ema9"])
        & (df["ema9"] < df["ema21"])
        & (df["ema21"] < df["ema50"])
        & (df["close"] < df["support"])
        & (df["rvol"] >= 2)
    )

    df.loc[df.index[:50], "signal"] = False

    return df


def bearish_trend(df):
    close = df["close"]

    ema9 = close.ewm(
        span=9, adjust=False
    ).mean().iloc[-1]

    ema21 = close.ewm(
        span=21, adjust=False
    ).mean().iloc[-1]

    ema50 = close.ewm(
        span=50, adjust=False
    ).mean().iloc[-1]

    return bool(
        close.iloc[-1] < ema9 < ema21 < ema50
    )
