import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "data/intelligence/intelligence.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS derivatives_snapshots (
    id INTEGER PRIMARY KEY,
    provider TEXT NOT NULL,
    symbol TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    source_time TEXT NOT NULL,
    last_price TEXT NOT NULL,
    open_interest_contracts TEXT NOT NULL,
    open_interest_base TEXT NOT NULL,
    open_interest_notional_usdt TEXT NOT NULL,
    funding_rate_pct TEXT NOT NULL,
    funding_interval TEXT,
    funding_interval_unit TEXT,
    mark_price TEXT NOT NULL,
    index_price TEXT NOT NULL,
    spread_pct TEXT,
    basis_pct TEXT,
    UNIQUE(provider, symbol, source_time)
);

CREATE INDEX IF NOT EXISTS idx_derivatives_history
ON derivatives_snapshots(provider, symbol, source_time);

CREATE TABLE IF NOT EXISTS dex_snapshots (
    id INTEGER PRIMARY KEY,
    provider TEXT NOT NULL,
    symbol TEXT NOT NULL,
    chain TEXT NOT NULL,
    token_address TEXT NOT NULL,
    pair_address TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    price_usd REAL,
    liquidity_usd REAL,
    volume_5m REAL,
    volume_1h REAL,
    volume_24h REAL,
    buys_1h INTEGER,
    sells_1h INTEGER,
    identity_status TEXT NOT NULL,
    exchange_verified INTEGER NOT NULL DEFAULT 0,
    UNIQUE(provider, chain, pair_address, observed_at)
);

CREATE INDEX IF NOT EXISTS idx_dex_history
ON dex_snapshots(chain, pair_address, observed_at);

CREATE TABLE IF NOT EXISTS collection_runs (
    id INTEGER PRIMARY KEY,
    provider TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK (
        status IN (
            'RUNNING', 'SUCCESS', 'PARTIAL', 'FAILED'
        )
    ),
    records_received INTEGER NOT NULL DEFAULT 0,
    records_saved INTEGER NOT NULL DEFAULT 0,
    error_code TEXT
);

CREATE INDEX IF NOT EXISTS idx_collection_runs
ON collection_runs(provider, started_at);
"""

def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


def initialize():
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


def status():
    conn = connect()
    try:
        print("Database:", DB_PATH)
        print("Integrity:", conn.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0])

        print("Journal mode:", conn.execute(
            "PRAGMA journal_mode"
        ).fetchone()[0])

        for table in (
            "derivatives_snapshots",
            "dex_snapshots",
            "collection_runs"
        ):
            count = conn.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]

            print(f"{table}: {count} records")
    finally:
        conn.close()


if __name__ == "__main__":
    initialize()
    status()
