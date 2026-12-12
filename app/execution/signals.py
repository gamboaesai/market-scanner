import json
import math
import argparse

import pandas as pd

from app.candles import fetch_candles
from app.strategies.momentum import generate_signals
from app.strategies.retest import generate_retest_signals
from app.execution.risk import calculate_trade


STRATEGY_ID = "BANK-001"


def prepare_candles(df, minutes):
    df = df.copy()
    df["timestamp"] = pd.to_datetime(
        df["timestamp"], utc=True
    )

    df = df.sort_values("timestamp").reset_index(drop=True)

    if len(df) < 51:
        raise ValueError("Insufficient candle history")

    if not df["timestamp"].diff().dropna().eq(
        pd.Timedelta(minutes=minutes)
    ).all():
        raise ValueError("Missing or duplicate candles")

    for column in ["open", "high", "low", "close", "volume"]:
        if not df[column].map(math.isfinite).all():
            raise ValueError("Invalid candle data")

    if (df[["open", "high", "low", "close"]] <= 0).any().any():
        raise ValueError("Invalid prices")

    if (df["volume"] < 0).any():
        raise ValueError("Invalid volume")

    if (
        (df["high"] < df[["open", "close"]].max(axis=1))
        | (df["low"] > df[["open", "close"]].min(axis=1))
        | (df["high"] < df["low"])
    ).any():
        raise ValueError("Invalid candle structure")

    return df


def bullish_trend(df):
    close = df["close"]

    ema9 = close.ewm(span=9, adjust=False).mean().iloc[-1]
    ema21 = close.ewm(span=21, adjust=False).mean().iloc[-1]
    ema50 = close.ewm(span=50, adjust=False).mean().iloc[-1]

    return bool(close.iloc[-1] > ema9 > ema21 > ema50)


def evaluate_market(symbol, strategy_id="BANK-001"):

    if strategy_id not in {"BANK-001", "BANK-002"}:
        raise ValueError("Unsupported strategy")
    now = pd.Timestamp.now(tz="UTC")

    frames = {}

    for timeframe, minutes in [
        ("5m", 5),
        ("15m", 15),
        ("1H", 60)
    ]:
        df = prepare_candles(
            fetch_candles(symbol, timeframe, 100),
            minutes
        )

        df["closed_at"] = (
            df["timestamp"] + pd.Timedelta(minutes=minutes)
        )

        frames[timeframe] = df[df["closed_at"] <= now].copy()

    decision_time = frames["5m"]["closed_at"].iloc[-1]

    for timeframe, minutes in [
        ("5m", 5),
        ("15m", 15),
        ("1H", 60)
    ]:
        df = frames[timeframe]

        df = df[df["closed_at"] <= decision_time]

        if len(df) < 51:
            raise ValueError("Insufficient aligned candles")

        age = decision_time - df["closed_at"].iloc[-1]

        if age >= pd.Timedelta(minutes=minutes):
            raise ValueError("Stale timeframe data")

        frames[timeframe] = df

    if now - decision_time > pd.Timedelta(minutes=10):
        raise ValueError("Stale market data")

    generator = (
        generate_signals
        if strategy_id == "BANK-001"
        else generate_retest_signals
    )

    df5 = generator(frames["5m"])
    candle = df5.iloc[-1]

    rvol = float(candle["rvol"])

    checks = {
        "momentum_5m": bool(candle["signal"]),
        "bullish_15m": bullish_trend(frames["15m"]),
        "bullish_1h": bullish_trend(frames["1H"]),
        "volume_confirmed": math.isfinite(rvol) and rvol >= 2
    }

    result = {
        "strategy": strategy_id,
        "symbol": symbol,
        "direction": "LONG",
        "decision_time": decision_time.isoformat(),
        "price": float(candle["close"]),
        "relative_volume": rvol if math.isfinite(rvol) else None,
        "checks": checks,
        "execution": "PAPER",
        "status": "WATCHING"
    }

    if not all(checks.values()):
        return result

    entry = float(candle["close"])

    stop = float(df5["low"].tail(5).min())

    distance = entry - stop

    if distance <= 0 or distance / entry > 0.10:
        result["status"] = "REJECTED_STRUCTURE"
        return result

    target = entry + 3 * distance

    trade = calculate_trade(entry, stop, target)

    result["trade"] = trade

    result["status"] = (
        "QUALIFIED" if trade["qualified"]
        else "REJECTED_RISK"
    )

    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument("--symbol", default="BTC-USDT")

    args = parser.parse_args()

    result = evaluate_market(args.symbol.upper())

    print("LIMITLESS | BANK-001 SIGNAL ENGINE")
    print("=" * 50)
    print(json.dumps(result, indent=2, allow_nan=False))
