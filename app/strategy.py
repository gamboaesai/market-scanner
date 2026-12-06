import argparse
import time
import pandas as pd

from scanner import scan_market
from candles import fetch_candles
from volume import analyze_volume


def evaluate(symbol, timeframe):
    df = fetch_candles(symbol, timeframe)

    if len(df) < 51:
        return None

    volume_data = analyze_volume(df)

    close = df["close"]

    ema9 = close.ewm(span=9, adjust=False).mean()
    ema21 = close.ewm(span=21, adjust=False).mean()
    ema50 = close.ewm(span=50, adjust=False).mean()

    price = float(close.iloc[-1])
    change = float(close.pct_change().iloc[-1] * 100)

    avg_volume = df["volume"].iloc[-21:-1].mean()

    rvol = (
        float(df["volume"].iloc[-1] / avg_volume)
        if avg_volume > 0 else 0
    )

    resistance = float(df["high"].iloc[-21:-1].max())
    support = float(df["low"].iloc[-21:-1].min())

    bullish = bool(
        price > ema9.iloc[-1]
        > ema21.iloc[-1]
        > ema50.iloc[-1]
    )

    breakout = price > resistance

    score = 0
    score += 25 if bullish else 0
    score += 25 if breakout else 0
    score += 25 if rvol >= 2 else 0
    score += 25 if change >= 1 else 0

    if bullish and breakout and rvol >= 2 and change >= 1:
        setup = "BREAKOUT CONFIRMED"
    elif bullish and breakout:
        setup = "BULLISH EXPANSION"
    elif change <= -1 and rvol >= 2:
        setup = "SELLING PRESSURE"
    elif price < ema21.iloc[-1] and change > 0:
        setup = "RECOVERY WATCH"
    elif bullish:
        setup = "BULLISH TREND"
    else:
        setup = "NO CLEAR SETUP"

    return {
        "symbol": symbol,
        "price": price,
        "change_pct": round(change, 2),
        "rvol": round(rvol, 2),
        "support": support,
        "resistance": resistance,
        "score": score,
        "setup": setup,
        "volume_data": volume_data
    }


def run(timeframe, limit, min_volume):
    markets = scan_market()

    markets = markets[
        markets["estimated_volume_usdt"] >= min_volume
    ]

    markets = markets.nlargest(limit, "range_pct")

    results = []
    failures = 0

    print("\nCLUSTERPULSE | STRATEGY SCANNER v0.2")
    print("=" * 65)
    print(f"Timeframe: {timeframe}")
    print(f"Candidates: {len(markets)}")
    print(f"Minimum estimated turnover: ${min_volume:,.0f}")

    for symbol in markets["instId"]:
        try:
            result = evaluate(symbol, timeframe)

            if result:
                results.append(result)
                print(f"{symbol}: {result['setup']}")
            else:
                failures += 1
                print(f"{symbol}: insufficient candles")

        except Exception as exc:
            failures += 1
            print(f"{symbol}: ERROR - {exc}")

        time.sleep(0.5)

    print(f"\nSuccessful: {len(results)}")
    print(f"Skipped or failed: {failures}")

    if results:
        df = pd.DataFrame(results)
        df = df.sort_values(
            ["score", "rvol"],
            ascending=False
        )

        print("\nRANKED RESEARCH CANDIDATES")
        print("=" * 100)
        print(df.to_string(index=False))

        df.to_csv(f"data/scan_{timeframe}.csv", index=False)

        print(f"\nSaved to data/scan_{timeframe}.csv")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--timeframe",
        choices=["1m", "5m", "15m", "1H", "4H"],
        default="5m"
    )

    parser.add_argument("--limit", type=int, default=25)

    parser.add_argument(
        "--min-volume",
        type=float,
        default=100000
    )

    args = parser.parse_args()

    if args.limit < 1 or args.min_volume < 0:
        parser.error("Invalid limit or minimum volume")

    run(args.timeframe, args.limit, args.min_volume)
