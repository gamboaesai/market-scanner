import math


def analyze_volume(df):
    if len(df) < 21:
        raise ValueError("Insufficient volume history")

    latest = df.iloc[-1]
    previous = df.iloc[-21:-1]

    opening = float(latest["open"])
    closing = float(latest["close"])
    high = float(latest["high"])
    low = float(latest["low"])

    volume = float(latest["volume"])
    quote_volume = float(latest["quote_volume"])

    avg_volume = float(previous["volume"].mean())
    median_volume = float(previous["volume"].median())

    values = [
        opening, closing, high, low,
        volume, quote_volume,
        avg_volume, median_volume
    ]

    if not all(math.isfinite(v) for v in values):
        raise ValueError("Invalid candle data")

    if opening <= 0 or closing <= 0:
        raise ValueError("Invalid candle price")

    if high < max(opening, closing) or low > min(opening, closing):
        raise ValueError("Invalid candle structure")

    if min(volume, quote_volume, avg_volume, median_volume) < 0:
        raise ValueError("Invalid volume")

    rvol = volume / avg_volume if avg_volume > 0 else None

    body_pct = ((closing - opening) / opening) * 100
    range_pct = ((high - low) / opening) * 100

    upper_wick = (
        (high - max(opening, closing)) / opening
    ) * 100

    lower_wick = (
        (min(opening, closing) - low) / opening
    ) * 100

    resistance = float(previous["high"].max())
    support = float(previous["low"].min())

    breakout = closing > resistance
    breakdown = closing < support

    if rvol is None:
        event = "INSUFFICIENT VOLUME BASELINE"

    elif rvol >= 50:
        event = "EXTREME VOLUME ANOMALY"

    elif quote_volume < 10000:
        event = "LOW TURNOVER"

    elif rvol >= 5 and body_pct <= -3:
        event = "CAPITULATION CANDIDATE"

    elif rvol >= 3 and body_pct >= 1 and breakout:
        event = "BULLISH IGNITION"

    elif rvol >= 3 and body_pct <= -1 and breakdown:
        event = "BEARISH EXPANSION"

    elif rvol >= 5 and abs(body_pct) <= 0.3:
        event = "ABSORPTION CANDIDATE"

    elif rvol >= 2:
        event = "VOLUME EXPANSION"

    else:
        event = "NORMAL ACTIVITY"

    return {
        "candle_time": latest["timestamp"].isoformat(),
        "volume": volume,
        "quote_volume": quote_volume,
        "average_volume": avg_volume,
        "median_volume": median_volume,
        "rvol": round(rvol, 2) if rvol is not None else None,
        "body_pct": round(body_pct, 4),
        "range_pct": round(range_pct, 4),
        "upper_wick_pct": round(upper_wick, 4),
        "lower_wick_pct": round(lower_wick, 4),
        "breakout": breakout,
        "breakdown": breakdown,
        "volume_event": event
    }


if __name__ == "__main__":
    import argparse
    from candles import fetch_candles

    parser = argparse.ArgumentParser()

    parser.add_argument("--symbol", default="BIGTIME-USDT")
    parser.add_argument("--timeframe", default="5m")

    args = parser.parse_args()

    df = fetch_candles(args.symbol, args.timeframe)
    result = analyze_volume(df)

    print("\nMARKET SCANNER | VOLUME INTELLIGENCE")
    print("=" * 55)
    print(f"Symbol: {args.symbol}")
    print(f"Timeframe: {args.timeframe}")

    for key, value in result.items():
        print(f"{key}: {value}")
