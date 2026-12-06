import pandas as pd

from app.strategies.momentum import generate_signals


def higher_timeframe(df, rule):

    source = df.set_index("timestamp").sort_index()

    higher = source.resample(
        rule,
        label="right",
        closed="left"
    ).agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
        count=("close", "count")
    )

    expected = int(
        pd.Timedelta(rule) / pd.Timedelta(minutes=5)
    )

    higher = higher[higher["count"] == expected].copy()

    higher["ema9"] = higher["close"].ewm(
        span=9, adjust=False
    ).mean()

    higher["ema21"] = higher["close"].ewm(
        span=21, adjust=False
    ).mean()

    higher["ema50"] = higher["close"].ewm(
        span=50, adjust=False
    ).mean()

    higher["bullish"] = (
        (higher["close"] > higher["ema21"])
        & (higher["ema9"] > higher["ema21"])
        & (higher["ema21"] > higher["ema50"])
    )

    higher.loc[higher.index[:50], "bullish"] = False

    return higher


def generate_multiframe_signals(df):

    df = generate_signals(df)

    df["decision_time"] = (
        df["timestamp"] + pd.Timedelta(minutes=5)
    )

    for label, rule in [
        ("15m", "15min"),
        ("1h", "1h"),
        ("4h", "4h")
    ]:

        higher = higher_timeframe(df, rule)

        column = f"bullish_{label}"

        higher = higher[["bullish"]].rename(
            columns={"bullish": column}
        )

        df = pd.merge_asof(
            df.sort_values("decision_time"),
            higher.reset_index(),
            left_on="decision_time",
            right_on="timestamp",
            direction="backward",
            suffixes=("", "_higher")
        )

        df = df.drop(columns=["timestamp_higher"])

        df[column] = df[column].eq(True)

    df["baseline_signal"] = df["signal"]

    df["signal"] = (
        df["baseline_signal"]
        & df["bullish_15m"]
        & df["bullish_1h"]
        & df["bullish_4h"]
    )

    return df
