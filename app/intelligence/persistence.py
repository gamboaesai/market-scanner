from datetime import datetime, timezone
from decimal import Decimal

from app.intelligence.database import connect, initialize
from app.intelligence.derivatives import collect


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def save_derivatives(snapshot):
    if snapshot["provider"] != "BLOFIN":
        raise ValueError("Unexpected provider")

    if snapshot["execution_eligible"] is not False:
        raise ValueError("Research isolation violation")

    if snapshot["status"] != "AVAILABLE":
        raise ValueError("Stale observation")

    now = datetime.now(timezone.utc)

    for key in ("ticker", "open_interest", "mark_price"):
        source = datetime.fromisoformat(
            snapshot["freshness"][key]["source_time"]
        )
        age = (now - source).total_seconds()

        if not -5 <= age <= 180:
            raise ValueError("Expired source observation")

    m = snapshot["metrics"]

    if datetime.fromisoformat(m["next_funding_time"]) <= now:
        raise ValueError("Expired funding schedule")

    for key in (
        "last_price",
        "open_interest_contracts",
        "open_interest_base",
        "open_interest_notional_estimate_usdt",
        "funding_rate_pct",
        "mark_price",
        "index_price",
        "spread_pct",
        "mark_index_basis_pct"
    ):
        if not Decimal(m[key]).is_finite():
            raise ValueError("Invalid numeric observation")

    source_time = snapshot["freshness"][
        "open_interest"
    ]["source_time"]

    values = (
        snapshot["provider"],
        snapshot["symbol"],
        snapshot["observed_at"],
        source_time,
        m["last_price"],
        m["open_interest_contracts"],
        m["open_interest_base"],
        m["open_interest_notional_estimate_usdt"],
        m["funding_rate_pct"],
        str(m["funding_interval"]),
        m["funding_interval_unit"],
        m["mark_price"],
        m["index_price"],
        m["spread_pct"],
        m["mark_index_basis_pct"]
    )

    conn = connect()

    try:
        cursor = conn.execute("""
            INSERT INTO derivatives_snapshots (
                provider,
                symbol,
                observed_at,
                source_time,
                last_price,
                open_interest_contracts,
                open_interest_base,
                open_interest_notional_usdt,
                funding_rate_pct,
                funding_interval,
                funding_interval_unit,
                mark_price,
                index_price,
                spread_pct,
                basis_pct
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?
            )
            ON CONFLICT(provider, symbol, source_time)
            DO NOTHING
        """, values)

        conn.commit()
        return cursor.rowcount == 1

    finally:
        conn.close()


def run():
    initialize()

    symbols = [
        "BTC-USDT",
        "ETH-USDT",
        "SOL-USDT"
    ]

    conn = connect()

    try:
        cursor = conn.execute("""
            INSERT INTO collection_runs (
                provider, started_at, status
            ) VALUES (?, ?, ?)
        """, ("BLOFIN", utc_now(), "RUNNING"))

        run_id = cursor.lastrowid
        conn.commit()

    finally:
        conn.close()

    received = 0
    saved = 0
    failures = 0

    for symbol in symbols:
        try:
            snapshot = collect(symbol)
            received += 1

            inserted = save_derivatives(snapshot)
            saved += int(inserted)

            metrics = snapshot["metrics"]

            print(
                symbol,
                "| OI:", metrics[
                    "open_interest_notional_estimate_usdt"
                ],
                "| Funding:", metrics["funding_rate_pct"],
                "|", "SAVED" if inserted else "DUPLICATE"
            )

        except Exception as exc:
            failures += 1
            print(symbol, "| FAILED:", type(exc).__name__)

    status = (
        "SUCCESS" if failures == 0
        else "FAILED" if failures == len(symbols)
        else "PARTIAL"
    )

    conn = connect()

    try:
        conn.execute("""
            UPDATE collection_runs
            SET finished_at = ?,
                status = ?,
                records_received = ?,
                records_saved = ?,
                error_code = ?
            WHERE id = ?
        """, (
            utc_now(),
            status,
            received,
            saved,
            "COLLECTION_ERROR" if failures else None,
            run_id
        ))

        conn.commit()

    finally:
        conn.close()

    print("Collection status:", status)
    print("Received:", received)
    print("Saved:", saved)
    print("Failures:", failures)

    return status


if __name__ == "__main__":
    raise SystemExit(0 if run() == "SUCCESS" else 1)
