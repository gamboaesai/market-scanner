import argparse
import time
from pathlib import Path

import httpx
import pandas as pd

BASE_URL = "https://openapi.blofin.com"

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "historical"

COLUMNS = [
    "timestamp", "open", "high", "low",
    "close", "contracts", "volume",
    "quote_volume", "confirm"
]


def download(symbol, timeframe, target):
    records = {}
    cursor = None

    DATA_DIR.mkdir(parents=True, exist_ok=True)

    print("\nMARKET SCANNER | HISTORICAL DOWNLOADER")
    print("=" * 60)
    print(f"Symbol: {symbol}")
    print(f"Timeframe: {timeframe}")
    print(f"Target candles: {target:,}")

    with httpx.Client(timeout=20) as client:

        while len(records) < target:

            params = {
                "instId": symbol,
                "bar": timeframe,
                "limit": 100
            }

            if cursor is not None:
                params["after"] = str(cursor)

            response = client.get(
                f"{BASE_URL}/api/v1/market/candles",
                params=params
            )

            response.raise_for_status()

            payload = response.json()

            if str(payload.get("code")) != "0":
                raise RuntimeError(payload.get("msg"))

            batch = payload.get("data", [])

            if not batch:
                print("No additional candles returned.")
                break

            oldest = min(int(row[0]) for row in batch)

            if cursor is not None and oldest >= cursor:
                print("Pagination stopped advancing.")
                break

            for row in batch:
                if str(row[-1]) == "1":
                    records[int(row[0])] = row

            cursor = oldest

            print(f"Collected: {len(records):,}/{target:,}")

            time.sleep(0.5)

    if not records:
        raise RuntimeError("No completed candles downloaded")

    df = pd.DataFrame(
        list(records.values()),
        columns=COLUMNS
    )

    df["timestamp"] = pd.to_datetime(
        pd.to_numeric(df["timestamp"]),
        unit="ms",
        utc=True
    )

    for col in COLUMNS[1:-1]:
        df[col] = pd.to_numeric(df[col])

    df = df.sort_values("timestamp")
    df = df.drop_duplicates("timestamp")
    df = df.tail(target).reset_index(drop=True)

    path = DATA_DIR / f"{symbol}_{timeframe}.csv"

    temporary = path.with_suffix(".tmp")
    df.to_csv(temporary, index=False)
    temporary.replace(path)

    print("\nDOWNLOAD COMPLETE")
    print("=" * 60)
    print(f"Candles: {len(df):,}")
    print(f"Start: {df['timestamp'].min()}")
    print(f"End: {df['timestamp'].max()}")
    print(f"Saved: {path}")

    return df


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument("--symbol", default="BANK-USDT")

    parser.add_argument(
        "--timeframe",
        choices=["1m", "5m", "15m", "1H", "4H"],
        default="5m"
    )

    parser.add_argument(
        "--candles",
        type=int,
        default=1000
    )

    args = parser.parse_args()

    if args.candles < 1:
        parser.error("Candle count must be positive")

    download(
        args.symbol.upper(),
        args.timeframe,
        args.candles
    )
