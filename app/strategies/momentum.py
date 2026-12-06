def generate_signals(df):
    df = df.copy()

    close = df["close"]

    df["ema9"] = close.ewm(span=9, adjust=False).mean()
    df["ema21"] = close.ewm(span=21, adjust=False).mean()
    df["ema50"] = close.ewm(span=50, adjust=False).mean()

    df["resistance"] = (
        df["high"].shift(1).rolling(20).max()
    )

    df["average_volume"] = (
        df["volume"].shift(1).rolling(20).mean()
    )

    df["rvol"] = (
        df["volume"] /
        df["average_volume"].replace(0, float("nan"))
    )

    df["signal"] = (
        (df["close"] > df["ema9"])
        & (df["ema9"] > df["ema21"])
        & (df["ema21"] > df["ema50"])
        & (df["close"] > df["resistance"])
        & (df["rvol"] >= 2)
    )

    df.loc[df.index[:50], "signal"] = False

    return df
