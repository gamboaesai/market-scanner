import argparse
import httpx
import pandas as pd

BASE_URL = "https://openapi.blofin.com"


def fetch_candles(symbol, timeframe="5m", limit=100, *, after=None):
    params = {
        "instId": symbol,
        "bar": timeframe,
        "limit": limit
    }

    if after is not None:
        params["after"] = after

    response = httpx.get(
        f"{BASE_URL}/api/v1/market/candles",
        params=params,
        timeout=15
    )

    response.raise_for_status()
    payload = response.json()

    if str(payload["code"]) != "0":
        raise RuntimeError(payload.get("msg"))

    df = pd.DataFrame(
        payload["data"],
        columns=[
            "timestamp", "open", "high", "low",
            "close", "contracts", "volume",
            "quote_volume", "confirm"
        ]
    )

    df = df[df["confirm"].astype(str) == "1"].copy()

    df["timestamp"] = pd.to_datetime(
        pd.to_numeric(df["timestamp"]),
        unit="ms",
        utc=True
    )

    for col in [
        "open", "high", "low", "close",
        "volume", "quote_volume"
    ]:
        df[col] = pd.to_numeric(df[col])

    return df.sort_values("timestamp").reset_index(drop=True)


def analyze(symbol, timeframe):
    df = fetch_candles(symbol, timeframe)

    if len(df) < 51:
        raise ValueError("Insufficient completed candles")

    df["ema9"] = df["close"].ewm(
        span=9, adjust=False
    ).mean()

    df["ema21"] = df["close"].ewm(
        span=21, adjust=False
    ).mean()

    df["ema50"] = df["close"].ewm(
        span=50, adjust=False
    ).mean()

    df["change_pct"] = df["close"].pct_change() * 100

    df["average_volume"] = (
        df["volume"].shift(1).rolling(20).mean()
    )

    df["relative_volume"] = (
        df["volume"] /
        df["average_volume"].replace(0, float("nan"))
    )

    df["resistance"] = (
        df["high"].shift(1).rolling(20).max()
    )

    df["support"] = (
        df["low"].shift(1).rolling(20).min()
    )

    latest = df.iloc[-1]

    print("\nCLUSTERPULSE | CANDLE ENGINE")
    print("=" * 50)
    print(f"Symbol: {symbol}")
    print(f"Timeframe: {timeframe}")
    print(f"Candle time: {latest['timestamp']}")
    print(f"Close: {latest['close']:.8g}")
    print(f"Change: {latest['change_pct']:.2f}%")
    print(f"Relative volume: {latest['relative_volume']:.2f}x")
    print(f"EMA 9: {latest['ema9']:.8g}")
    print(f"EMA 21: {latest['ema21']:.8g}")
    print(f"EMA 50: {latest['ema50']:.8g}")
    print(f"Resistance: {latest['resistance']:.8g}")
    print(f"Support: {latest['support']:.8g}")

    bullish = (
        latest["close"] > latest["ema9"]
        > latest["ema21"] > latest["ema50"]
    )

    breakout = latest["close"] > latest["resistance"]

    print(f"Bullish alignment: {bullish}")
    print(f"Range breakout: {breakout}")

    print("\nLAST 10 COMPLETED CANDLES")
    print(df[[
        "timestamp", "close",
        "change_pct", "relative_volume"
    ]].tail(10).round({"change_pct": 4, "relative_volume": 4}).to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="EVAA-USDT")
    parser.add_argument(
        "--timeframe",
        choices=["1m", "5m", "15m", "1H", "4H"],
        default="5m"
    )

    args = parser.parse_args()
    analyze(args.symbol.upper(), args.timeframe)
