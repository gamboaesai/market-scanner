import json
import sqlite3

from pathlib import Path
from datetime import datetime, timezone
from contextlib import closing

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "data" / "execution.db"


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(DB, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")

    return conn


def initialize():
    with closing(connect()) as conn, conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                strategy TEXT NOT NULL,
                symbol TEXT NOT NULL,
                decision_time TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                direction TEXT NOT NULL,
                entry REAL NOT NULL,
                stop_loss REAL NOT NULL,
                take_profit REAL NOT NULL,
                quantity REAL NOT NULL,
                risk_usdt REAL NOT NULL,
                net_rr REAL NOT NULL,
                relative_volume REAL,
                status TEXT NOT NULL,
                payload TEXT NOT NULL,
                UNIQUE(strategy, symbol, decision_time)
            )
        """)


def save_signals(payload):
    initialize()

    inserted = 0

    with closing(connect()) as conn, conn:
        for row in payload["results"]:

            if row["status"] != "QUALIFIED":
                continue

            trade = row["trade"]

            cursor = conn.execute("""
                INSERT OR IGNORE INTO signals (
                    strategy, symbol, decision_time,
                    recorded_at, direction, entry,
                    stop_loss, take_profit, quantity,
                    risk_usdt, net_rr, relative_volume,
                    status, payload
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                row["strategy"],
                row["symbol"],
                row["decision_time"],
                datetime.now(timezone.utc).isoformat(),
                row["direction"],
                trade["entry"],
                trade["stop_loss"],
                trade["take_profit"],
                trade["quantity"],
                trade["estimated_loss_usdt"],
                trade["net_reward_risk"],
                row["relative_volume"],
                "RECORDED",
                json.dumps(row, allow_nan=False)
            ))

            inserted += cursor.rowcount

    return inserted


def report():
    initialize()

    with closing(connect()) as conn:
        rows = conn.execute("""
            SELECT id, symbol, entry, stop_loss,
                   take_profit, net_rr, status
            FROM signals
            ORDER BY id DESC
        """).fetchall()

    print("\nLIMITLESS | SIGNAL JOURNAL")
    print("=" * 75)

    for row in rows:
        print(
            f"#{row['id']} "
            f"{row['symbol']:<18} "
            f"Entry: {row['entry']:<12g} "
            f"Net R: {row['net_rr']:.2f} "
            f"{row['status']}"
        )

    print(f"\nTotal recorded signals: {len(rows)}")


if __name__ == "__main__":
    source = ROOT / "data" / "strategy_signals.json"

    payload = json.loads(source.read_text())

    inserted = save_signals(payload)

    print(f"New signals recorded: {inserted}")

    report()
