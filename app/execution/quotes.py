import math
import time
from dataclasses import dataclass, asdict

import httpx
import pandas as pd

from app.scanner import BASE_URL


MAX_QUOTE_AGE_SECONDS = 15
MAX_REQUEST_LATENCY_SECONDS = 5
MAX_FUTURE_SECONDS = 2


@dataclass(frozen=True)
class MarketQuote:
    symbol: str
    bid: float
    ask: float
    bid_size: float
    ask_size: float
    last: float
    exchange_time: str
    observed_at: str
    latency_ms: float
    age_seconds: float
    spread_pct: float
    spread_bps: float

    def to_dict(self):
        return asdict(self)


def validate_quote(row, observed_at, latency_ms):

    observed_at = pd.Timestamp(observed_at)

    if observed_at.tzinfo is None:
        raise ValueError("Observation timestamp must be timezone-aware")

    observed_at = observed_at.tz_convert("UTC")

    if pd.isna(observed_at):
        raise ValueError("Invalid observation timestamp")

    latency_ms = float(latency_ms)

    if not math.isfinite(latency_ms):
        raise ValueError("Invalid request latency")

    if not 0 <= latency_ms <= MAX_REQUEST_LATENCY_SECONDS * 1000:
        raise ValueError("Excessive request latency")

    symbol = row["instId"]

    bid = float(row["bidPrice"])
    ask = float(row["askPrice"])
    bid_size = float(row["bidSize"])
    ask_size = float(row["askSize"])
    last = float(row["last"])

    values = [bid, ask, bid_size, ask_size, last]

    if not all(math.isfinite(v) and v > 0 for v in values):
        raise ValueError("Invalid quote values")

    if bid > ask:
        raise ValueError("Crossed market quote")

    exchange_time = pd.to_datetime(
        int(row["ts"]),
        unit="ms",
        utc=True
    )

    age = (observed_at - exchange_time).total_seconds()

    if not -MAX_FUTURE_SECONDS <= age <= MAX_QUOTE_AGE_SECONDS:
        raise ValueError(f"Invalid quote age: {age:.3f}s")

    midpoint = bid / 2 + ask / 2
    spread_pct = (ask - bid) / midpoint * 100

    return MarketQuote(
        symbol=symbol,
        bid=bid,
        ask=ask,
        bid_size=bid_size,
        ask_size=ask_size,
        last=last,
        exchange_time=exchange_time.isoformat(),
        observed_at=observed_at.isoformat(),
        latency_ms=latency_ms,
        age_seconds=age,
        spread_pct=spread_pct,
        spread_bps=spread_pct * 100
    )


def fetch_quotes(symbols, client=None):

    if client is None:
        with httpx.Client(
            timeout=MAX_REQUEST_LATENCY_SECONDS
        ) as session:
            return fetch_quotes(symbols, client=session)


    symbols = set(symbols)

    if not symbols:
        return {}

    started = time.monotonic()

    response = client.get(
        f"{BASE_URL}/api/v1/market/tickers"
    )

    observed_at = pd.Timestamp.now(tz="UTC")

    latency_ms = (
        time.monotonic() - started
    ) * 1000

    response.raise_for_status()

    payload = response.json()

    if str(payload["code"]) != "0":
        raise RuntimeError(payload.get("msg", "Market API error"))

    quotes = {}

    for row in payload["data"]:

        symbol = row.get("instId")

        if symbol not in symbols:
            continue

        if symbol in quotes:
            raise ValueError(f"Duplicate quote: {symbol}")

        quotes[symbol] = validate_quote(
            row, observed_at, latency_ms
        )

    missing = symbols - quotes.keys()

    if missing:
        raise ValueError(
            f"Missing quotes: {sorted(missing)}"
        )

    return quotes


def fetch_quote(symbol, client=None):
    return fetch_quotes([symbol], client=client)[symbol]


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--symbol",
        default="BTC-USDT"
    )

    args = parser.parse_args()

    quote = fetch_quote(args.symbol.upper())

    print("LIMITLESS | LIVE QUOTE ENGINE v0.2")
    print("=" * 60)

    print(json.dumps(
        quote.to_dict(),
        indent=2,
        allow_nan=False
    ))

    print("MODE: PUBLIC MARKET DATA ONLY")
