import httpx
import pandas as pd

BASE_URL = "https://openapi.blofin.com"


def fetch_tickers():
    response = httpx.get(
        f"{BASE_URL}/api/v1/market/tickers",
        timeout=15
    )

    response.raise_for_status()
    payload = response.json()

    if payload.get("code") != "0":
        raise RuntimeError(payload.get("msg", "API error"))

    return payload["data"]


def scan_market():
    df = pd.DataFrame(fetch_tickers())

    df = df[df["instId"].str.endswith("-USDT")].copy()

    columns = [
        "last",
        "open24h",
        "high24h",
        "low24h",
        "volCurrency24h"
    ]

    for column in columns:
        df[column] = pd.to_numeric(
            df[column], errors="coerce"
        )

    df = df.dropna(subset=columns)
    df = df[(df["open24h"] > 0) & (df["last"] > 0)]

    df["change_pct"] = (
        (df["last"] - df["open24h"])
        / df["open24h"] * 100
    )

    df["range_pct"] = (
        (df["high24h"] - df["low24h"])
        / df["open24h"] * 100
    )

    df["estimated_volume_usdt"] = (
        df["volCurrency24h"] * df["last"]
    )

    return df


if __name__ == "__main__":
    df = scan_market()

    columns = [
        "instId",
        "last",
        "change_pct",
        "range_pct",
        "estimated_volume_usdt"
    ]

    print("\nCLUSTERPULSE | MARKET SCANNER v0.1")
    print("=" * 80)
    print(f"USDT markets scanned: {len(df)}")

    print("\nTOP 15 GAINERS")
    print(df.nlargest(15, "change_pct")[columns]
          .round(4).to_string(index=False))

    print("\nTOP 15 LOSERS")
    print(df.nsmallest(15, "change_pct")[columns]
          .round(4).to_string(index=False))

    print("\nTOP 15 VOLATILE MARKETS")
    print(df.nlargest(15, "range_pct")[columns]
          .round(4).to_string(index=False))
