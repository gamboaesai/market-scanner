import math
import time
from dataclasses import dataclass, asdict

import httpx
import pandas as pd

from app.scanner import BASE_URL


MAX_BOOK_AGE_SECONDS = 3
MAX_LATENCY_SECONDS = 5
MAX_FUTURE_SECONDS = 2


@dataclass(frozen=True)
class OrderBook:
    symbol: str
    bids: tuple
    asks: tuple
    exchange_time: str
    observed_at: str
    latency_ms: float
    age_seconds: float

    @property
    def bid(self):
        return self.bids[0][0]

    @property
    def ask(self):
        return self.asks[0][0]

    @property
    def midpoint(self):
        return self.bid / 2 + self.ask / 2

    @property
    def spread_pct(self):
        return (
            (self.ask - self.bid)
            / self.midpoint * 100
        )

    @property
    def spread_bps(self):
        return self.spread_pct * 100

    @property
    def bid_depth(self):
        return sum(size for _, size in self.bids)

    @property
    def ask_depth(self):
        return sum(size for _, size in self.asks)

    @property
    def imbalance(self):
        bid = self.bid_depth
        ask = self.ask_depth

        return (bid - ask) / (bid + ask)

    def to_dict(self):
        return {
            **asdict(self),
            "best_bid": self.bid,
            "best_ask": self.ask,
            "midpoint": self.midpoint,
            "spread_pct": self.spread_pct,
            "spread_bps": self.spread_bps,
            "bid_depth_raw": self.bid_depth,
            "ask_depth_raw": self.ask_depth,
            "imbalance": self.imbalance
        }


def validate_levels(rows, side):

    if not rows:
        raise ValueError(f"Empty {side} book")

    levels = []

    for row in rows:

        if len(row) < 2:
            raise ValueError("Malformed price level")

        price = float(row[0])
        size = float(row[1])

        if not all(
            math.isfinite(v) and v > 0
            for v in (price, size)
        ):
            raise ValueError("Invalid price or size")

        levels.append((price, size))

    prices = [price for price, _ in levels]

    if len(set(prices)) != len(prices):
        raise ValueError("Duplicate price levels")

    if prices != sorted(
        prices, reverse=(side == "bid")
    ):
        raise ValueError(f"Unsorted {side} levels")

    if not math.isfinite(
        sum(size for _, size in levels)
    ):
        raise ValueError("Invalid total depth")

    return tuple(levels)


def validate_book(symbol, row, observed_at, latency_ms):

    observed = pd.Timestamp(observed_at)

    if pd.isna(observed) or observed.tzinfo is None:
        raise ValueError("Invalid observation timestamp")

    observed = observed.tz_convert("UTC")

    latency_ms = float(latency_ms)

    if not math.isfinite(latency_ms):
        raise ValueError("Invalid latency")

    if not 0 <= latency_ms <= MAX_LATENCY_SECONDS * 1000:
        raise ValueError("Excessive request latency")

    exchange_time = pd.to_datetime(
        int(row["ts"]),
        unit="ms",
        utc=True
    )

    age = (observed - exchange_time).total_seconds()

    if not -MAX_FUTURE_SECONDS <= age <= MAX_BOOK_AGE_SECONDS:
        raise ValueError(f"Invalid book age: {age:.3f}s")

    bids = validate_levels(row["bids"], "bid")
    asks = validate_levels(row["asks"], "ask")

    if bids[0][0] >= asks[0][0]:
        raise ValueError("Locked or crossed order book")

    if not math.isfinite(
        sum(size for _, size in bids + asks)
    ):
        raise ValueError("Invalid combined depth")

    return OrderBook(
        symbol=symbol,
        bids=bids,
        asks=asks,
        exchange_time=exchange_time.isoformat(),
        observed_at=observed.isoformat(),
        latency_ms=latency_ms,
        age_seconds=age
    )


def fetch_orderbook(symbol, size=5, client=None):

    if client is None:
        with httpx.Client(
            timeout=MAX_LATENCY_SECONDS
        ) as session:
            return fetch_orderbook(
                symbol, size, client=session
            )

    if not 1 <= size <= 5:
        raise ValueError("Supported depth: 1 to 5 levels")

    started = time.monotonic()

    response = client.get(
        f"{BASE_URL}/api/v1/market/books",
        params={
            "instId": symbol,
            "size": size
        }
    )

    observed = pd.Timestamp.now(tz="UTC")

    latency = (
        time.monotonic() - started
    ) * 1000

    response.raise_for_status()

    payload = response.json()

    if str(payload["code"]) != "0":
        raise RuntimeError(
            payload.get("msg", "Order book API error")
        )

    data = payload["data"]

    if not isinstance(data, list) or len(data) != 1:
        raise ValueError("Unexpected order book response")

    return validate_book(
        symbol,
        data[0],
        observed,
        latency
    )


if __name__ == "__main__":

    import argparse
    import json

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--symbol", default="BTC-USDT"
    )

    args = parser.parse_args()

    book = fetch_orderbook(args.symbol.upper())

    print("LIMITLESS | ORDER BOOK ENGINE v0.2")
    print("=" * 60)

    print(json.dumps(
        book.to_dict(),
        indent=2,
        allow_nan=False
    ))

    print("MODE: PUBLIC MARKET DATA ONLY")
