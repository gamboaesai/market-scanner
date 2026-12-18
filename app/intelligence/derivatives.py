import json
import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import httpx

from app.execution.instruments import validate_instrument

ROOT = Path(__file__).resolve().parents[2]
BASE_URL = "https://openapi.blofin.com"


def utc_now():
    return datetime.now(timezone.utc)


def number(value):
    result = Decimal(str(value))

    if not result.is_finite():
        raise ValueError("Invalid numeric value")

    return result


def positive(value):
    result = number(value)

    if result <= 0:
        raise ValueError("Expected positive value")

    return result


def nonnegative(value):
    result = number(value)

    if result < 0:
        raise ValueError("Expected nonnegative value")

    return result


def timestamp(value):
    return datetime.fromtimestamp(
        int(value) / 1000,
        tz=timezone.utc
    )


def freshness(value, observed_at, max_age=180):
    source_time = timestamp(value)
    age = (observed_at - source_time).total_seconds()

    return {
        "source_time": source_time.isoformat(),
        "age_seconds": round(age, 3),
        "fresh": -5 <= age <= max_age
    }


def fetch_row(client, endpoint, symbol):
    response = client.get(
        BASE_URL + endpoint,
        params={"instId": symbol}
    )

    response.raise_for_status()
    payload = response.json()

    if str(payload.get("code")) != "0":
        raise RuntimeError("Provider API error")

    rows = payload.get("data")

    if not isinstance(rows, list):
        raise ValueError("Unexpected provider response")

    matched = [
        row for row in rows
        if row.get("instId") == symbol
    ]

    if len(matched) != 1:
        raise ValueError("Instrument response mismatch")

    return matched[0]


def collect(symbol, client=None):
    symbol = symbol.strip().upper()

    if not re.fullmatch(r"[A-Z0-9]{1,30}-USDT", symbol):
        raise ValueError("Invalid market symbol")

    if client is None:
        with httpx.Client(timeout=10) as session:
            return collect(symbol, session)

    instrument_row = fetch_row(
        client,
        "/api/v1/market/instruments",
        symbol
    )

    instrument = validate_instrument(instrument_row)

    ticker = fetch_row(
        client,
        "/api/v1/market/tickers",
        symbol
    )

    oi = fetch_row(
        client,
        "/api/v1/market/open-interest",
        symbol
    )

    funding = fetch_row(
        client,
        "/api/v1/market/funding-rate",
        symbol
    )

    mark = fetch_row(
        client,
        "/api/v1/market/mark-price",
        symbol
    )

    observed_at = utc_now()

    last = positive(ticker["last"])
    opening = positive(ticker["open24h"])
    bid = positive(ticker["bidPrice"])
    ask = positive(ticker["askPrice"])

    if ask < bid:
        raise ValueError("Crossed market quote")

    midpoint = (bid + ask) / 2

    mark_price = positive(mark["markPrice"])
    index_price = positive(mark["indexPrice"])

    oi_contracts = nonnegative(oi["openInterest"])
    oi_base = nonnegative(oi["openInterestCurrency"])

    ticker_freshness = freshness(
        ticker["ts"], observed_at
    )

    oi_freshness = freshness(
        oi["ts"], observed_at
    )

    mark_freshness = freshness(
        mark["ts"], observed_at
    )

    funding_time = timestamp(funding["fundingTime"])

    funding_schedule_valid = (
        funding_time > observed_at
    )

    fresh = all([
        ticker_freshness["fresh"],
        oi_freshness["fresh"],
        mark_freshness["fresh"],
        funding_schedule_valid
    ])

    return {
        "module": "DERIVATIVES_INTELLIGENCE",
        "version": "0.1.0",
        "mode": "RESEARCH",
        "provider": "BLOFIN",
        "scope": "EXCHANGE_ONLY",
        "symbol": symbol,
        "observed_at": observed_at.isoformat(),
        "status": "AVAILABLE" if fresh else "STALE",
        "execution_eligible": False,
        "instrument": {
            "base_currency": instrument.base_currency,
            "quote_currency": instrument.quote_currency,
            "contract_value": str(instrument.contract_value),
            "type": "LINEAR_SWAP"
        },
        "metrics": {
            "last_price": str(last),
            "change_24h_pct": str(
                (last / opening - 1) * 100
            ),
            "high_24h": str(positive(ticker["high24h"])),
            "low_24h": str(positive(ticker["low24h"])),
            "volume_24h_contracts": str(
                nonnegative(ticker["vol24h"])
            ),
            "volume_24h_base": str(
                nonnegative(ticker["volCurrency24h"])
            ),
            "bid_price": str(bid),
            "ask_price": str(ask),
            "spread_pct": str(
                (ask - bid) / midpoint * 100
            ),
            "open_interest_contracts": str(oi_contracts),
            "open_interest_base": str(oi_base),
            "open_interest_notional_estimate_usdt": str(
                oi_base * mark_price
            ),
            "funding_rate_pct": str(
                number(funding["fundingRate"]) * 100
            ),
            "funding_interval": funding["fundingInterval"],
            "funding_interval_unit": funding["fundingIntervalUnit"],
            "next_funding_time": funding_time.isoformat(),
            "mark_price": str(mark_price),
            "index_price": str(index_price),
            "mark_index_basis_pct": str(
                (mark_price / index_price - 1) * 100
            )
        },
        "freshness": {
            "ticker": ticker_freshness,
            "open_interest": oi_freshness,
            "mark_price": mark_freshness,
            "funding_schedule_valid": funding_schedule_valid
        },
        "unavailable_metrics": [
            "historical_open_interest",
            "aggregated_open_interest",
            "long_liquidations",
            "short_liquidations",
            "long_short_ratio"
        ],
        "raw": {
            "instrument": instrument_row,
            "ticker": ticker,
            "open_interest": oi,
            "funding": funding,
            "mark": mark
        }
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("symbol", nargs="?", default="BTC-USDT")
    args = parser.parse_args()

    result = collect(args.symbol)

    directory = ROOT / "data/intelligence/derivatives"
    directory.mkdir(parents=True, exist_ok=True)

    path = directory / f'{result["symbol"]}.json'
    temporary = path.with_suffix(".tmp")

    temporary.write_text(json.dumps(result, indent=2))
    temporary.replace(path)

    print(json.dumps({
        key: value
        for key, value in result.items()
        if key != "raw"
    }, indent=2))

    print("Saved:", path)
