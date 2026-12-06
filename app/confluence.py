from pathlib import Path
import argparse
import time
import pandas as pd

from scanner import scan_market
from strategy import evaluate
from database import save_snapshot


def run(limit, min_volume):
    markets = scan_market()

    markets = markets[
        markets["estimated_volume_usdt"] >= min_volume
    ].nlargest(limit, "range_pct")

    results = []
    volume_results = []

    print("\nCLUSTERPULSE | CONFLUENCE ENGINE v0.3")
    print("=" * 70)
    print(f"Markets selected: {len(markets)}")

    for symbol in markets["instId"]:
        print(f"\nAnalyzing {symbol}...")

        frames = {}

        for timeframe in ["5m", "15m", "1H"]:
            try:
                result = evaluate(symbol, timeframe)

                if result:
                    frames[timeframe] = result

            except Exception as exc:
                print(f"{timeframe}: ERROR - {exc}")

            time.sleep(0.5)

        if len(frames) != 3:
            print("Incomplete data; skipping")
            continue

        for timeframe, frame in frames.items():
            volume_results.append({
                "symbol": symbol,
                "timeframe": timeframe,
                **frame["volume_data"]
            })

        s5 = frames["5m"]["score"]
        s15 = frames["15m"]["score"]
        s1h = frames["1H"]["score"]

        confluence = (
            s5 * 0.25
            + s15 * 0.35
            + s1h * 0.40
        )

        if confluence >= 80:
            classification = "HIGH CONFLUENCE"
        elif confluence >= 60:
            classification = "DEVELOPING"
        elif confluence >= 40:
            classification = "WATCHLIST"
        else:
            classification = "LOW CONFLUENCE"

        results.append({
            "symbol": symbol,
            "price_5m": frames["5m"]["price"],
            "score_5m": s5,
            "score_15m": s15,
            "score_1H": s1h,
            "rvol_5m": frames["5m"]["rvol"],
            "rvol_15m": frames["15m"]["rvol"],
            "rvol_1H": frames["1H"]["rvol"],
            "confluence": round(confluence, 2),
            "classification": classification
        })

        print(f"5m: {s5} | 15m: {s15} | 1H: {s1h}")
        print(f"Confluence: {confluence:.2f}")

    if not results:
        print("No complete results")
        return

    df = pd.DataFrame(results)

    df = df.sort_values(
        "confluence", ascending=False
    )

    print("\nMULTI-TIMEFRAME RANKINGS")
    print("=" * 100)
    print(df.to_string(index=False))

    df.to_csv("data/confluence.csv", index=False)
    volume_df = pd.DataFrame(volume_results)

    volume_df.to_csv(
        "data/volume_intelligence.tmp",
        index=False
    )

    Path("data/volume_intelligence.tmp").replace(
        "data/volume_intelligence.csv"
    )

    print(f"Volume observations: {len(volume_df)}")

    saved = save_snapshot(df)
    print(f"Historical observations saved: {saved}")

    print("\nSaved to data/confluence.csv")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--limit", type=int, default=25
    )

    parser.add_argument(
        "--min-volume", type=float, default=100000
    )

    args = parser.parse_args()

    if args.limit < 1 or args.min_volume < 0:
        parser.error("Invalid limit or minimum volume")

    run(args.limit, args.min_volume)
