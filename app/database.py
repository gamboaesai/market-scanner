import sqlite3
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "market_history.db"


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")

    return conn


def initialize():
    with connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                symbol TEXT NOT NULL,
                price REAL NOT NULL,
                score_5m REAL,
                score_15m REAL,
                score_1H REAL,
                rvol_5m REAL,
                rvol_15m REAL,
                rvol_1H REAL,
                confluence REAL,
                classification TEXT,
                UNIQUE(timestamp, symbol)
            )
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_symbol_time
            ON snapshots(symbol, timestamp)
        """)


def save_snapshot(df, timestamp=None):
    initialize()

    timestamp = timestamp or datetime.now(
        timezone.utc
    ).isoformat()

    rows = []

    for row in df.to_dict(orient="records"):
        rows.append((
            timestamp,
            row["symbol"],
            row["price_5m"],
            row["score_5m"],
            row["score_15m"],
            row["score_1H"],
            row["rvol_5m"],
            row["rvol_15m"],
            row["rvol_1H"],
            row["confluence"],
            row["classification"]
        ))

    with connect() as conn:
        cursor = conn.executemany("""
            INSERT OR IGNORE INTO snapshots (
                timestamp, symbol, price,
                score_5m, score_15m, score_1H,
                rvol_5m, rvol_15m, rvol_1H,
                confluence, classification
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, rows)

        return cursor.rowcount


def get_history(symbol, limit=100):
    initialize()

    with connect() as conn:
        rows = conn.execute("""
            SELECT *
            FROM snapshots
            WHERE symbol = ?
            ORDER BY timestamp DESC
            LIMIT ?
        """, (symbol, limit)).fetchall()

    return [dict(row) for row in rows]


def statistics():
    initialize()

    with connect() as conn:
        row = conn.execute("""
            SELECT
                COUNT(*) AS observations,
                COUNT(DISTINCT symbol) AS markets,
                COUNT(DISTINCT timestamp) AS scans,
                MIN(timestamp) AS first_scan,
                MAX(timestamp) AS latest_scan
            FROM snapshots
        """).fetchone()

    return dict(row)


if __name__ == "__main__":
    initialize()

    print("MARKET SCANNER | DATABASE ENGINE")
    print("=" * 50)
    print(f"Database: {DB_PATH}")

    for key, value in statistics().items():
        print(f"{key}: {value}")
