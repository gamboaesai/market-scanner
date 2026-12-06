import pandas as pd

from app.strategies.momentum import generate_signals


def generate_retest_signals(df):

    df = generate_signals(df)

    df["breakout_signal"] = df["signal"]
    df["signal"] = False
    df["retest_level"] = float("nan")

    pending = None

    for i in range(51, len(df)):

        candle = df.iloc[i]

        if pending is not None:

            level = pending["level"]
            age = i - pending["index"]

            if age > 12:
                pending = None

            elif candle["close"] < level * 0.995:
                pending = None

            elif (
                candle["low"] <= level * 1.003
                and candle["close"] >= level
                and candle["close"] > candle["open"]
                and candle["close"] > candle["ema21"]
            ):

                df.loc[df.index[i], "signal"] = True

                df.loc[
                    df.index[i], "retest_level"
                ] = level

                pending = None
                continue

        if pending is None and candle["breakout_signal"]:

            pending = {
                "level": float(candle["resistance"]),
                "index": i
            }

    return df
