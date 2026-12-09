import argparse
import json
import time

from pathlib import Path

import pandas as pd

from app.execution.signals import evaluate_market

ROOT = Path(__file__).resolve().parents[2]


class ScanCancelled(RuntimeError):
    pass


def scan_signals(limit=10, stop_event=None):

    def check_cancelled():
        if stop_event is not None and stop_event.is_set():
            raise ScanCancelled("Discovery cancelled")

    check_cancelled()

    source = ROOT / "data" / "confluence.csv"

    age = time.time() - source.stat().st_mtime

    if not 0 <= age <= 600:
        raise RuntimeError(
            f"Market shortlist is stale: {age:.0f}s"
        )

    markets = pd.read_csv(source)

    if markets.empty:
        raise RuntimeError("Market shortlist is empty")

    symbols = (
        markets.sort_values(
            "confluence", ascending=False
        )["symbol"]
        .drop_duplicates()
        .head(limit)
        .tolist()
    )

    results = []
    errors = []

    for symbol in symbols:

        check_cancelled()

        try:
            result = evaluate_market(symbol)

            result["confirmations"] = sum(
                result["checks"].values()
            )

            results.append(result)

            print(
                f"{symbol:<18} "
                f"{result['confirmations']}/4 "
                f"{result['status']}"
            )

        except Exception as exc:
            errors.append({
                "symbol": symbol,
                "error": str(exc)
            })

            print(f"{symbol:<18} ERROR: {exc}")

        check_cancelled()

        if stop_event is None:
            time.sleep(1)
        elif stop_event.wait(1):
            raise ScanCancelled("Discovery cancelled")

    check_cancelled()

    results.sort(
        key=lambda row: (
            row["status"] == "QUALIFIED",
            row["confirmations"],
            row["relative_volume"] or 0
        ),
        reverse=True
    )

    qualified = [
        row for row in results
        if row["status"] == "QUALIFIED"
    ]

    payload = {
        "strategy": "BANK-001",
        "execution": "PAPER",
        "updated_at": pd.Timestamp.now(
            tz="UTC"
        ).isoformat(),
        "markets_requested": len(symbols),
        "markets_evaluated": len(results),
        "qualified_signals": len(qualified),
        "errors": errors,
        "results": results
    }

    output = ROOT / "data" / "strategy_signals.json"
    temporary = output.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(payload, indent=2, allow_nan=False)
    )

    try:
        check_cancelled()
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)

    print("\nSCAN SUMMARY")
    print("=" * 50)
    print(f"Markets evaluated: {len(results)}")
    print(f"Qualified signals: {len(qualified)}")
    print(f"Errors: {len(errors)}")

    print("\nQUALIFIED TRADE PLANS")

    for trade in qualified:
        print(json.dumps(trade, indent=2))

    print(f"\nResults saved: {output}")

    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()

    if not 1 <= args.limit <= 25:
        parser.error("Limit must be between 1 and 25")

    print("LIMITLESS | BANK-001 MARKET SCANNER")
    print("=" * 50)

    scan_signals(args.limit)
