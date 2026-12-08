import sqlite3
import pandas as pd

from database import DB_PATH, initialize
from storage import atomic_csv


def analyze_momentum():
    initialize()

    with sqlite3.connect(DB_PATH) as conn:
        df = pd.read_sql_query("""
            SELECT *
            FROM snapshots
            ORDER BY timestamp ASC
        """, conn)

    results = []

    for symbol, history in df.groupby("symbol"):
        if len(history) < 2:
            continue

        previous = history.iloc[-2]
        current = history.iloc[-1]

        change = current["confluence"] - previous["confluence"]

        price_change = (
            current["price"] / previous["price"] - 1
        ) * 100

        if change >= 20:
            status = "RAPID EXPANSION"
        elif change >= 10:
            status = "ACCELERATING"
        elif change > 0:
            status = "IMPROVING"
        elif change <= -20:
            status = "RAPID DETERIORATION"
        elif change < 0:
            status = "WEAKENING"
        else:
            status = "STABLE"

        results.append({
            "symbol": symbol,
            "previous_score": previous["confluence"],
            "current_score": current["confluence"],
            "score_change": round(change, 2),
            "price_change_pct": round(price_change, 4),
            "rvol_5m": current["rvol_5m"],
            "rvol_change": round(
                current["rvol_5m"] - previous["rvol_5m"], 2
            ),
            "observations": len(history),
            "status": status
        })

    if not results:
        print("Waiting for additional historical scans.")
        return

    ranking = pd.DataFrame(results)
    ranking = ranking.sort_values(
        "score_change", ascending=False
    )

    print("\nMARKET SCANNER | MOMENTUM INTELLIGENCE")
    print("=" * 110)
    print(ranking.to_string(index=False))

    atomic_csv(
        ranking,
        DB_PATH.parent / "momentum.csv"
    )

    print("\nSaved to data/momentum.csv")


if __name__ == "__main__":
    analyze_momentum()
