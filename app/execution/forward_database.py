import sqlite3
import json

from pathlib import Path
from datetime import datetime, timezone


ROOT = Path(__file__).resolve().parents[2]
import os

ACCOUNT_DATABASES = {
    "research": ROOT / "data" / "execution_v02.db",
    "pilot": ROOT / "data" / "execution_pilot_100.db",
}

ACTIVE_ACCOUNT = os.environ.get(
    "LIMITLESS_PAPER_ACCOUNT", "research"
)

if ACTIVE_ACCOUNT not in ACCOUNT_DATABASES:
    raise RuntimeError("Invalid paper account selection")

DB = ACCOUNT_DATABASES[ACTIVE_ACCOUNT]

if ACTIVE_ACCOUNT == "pilot" and not DB.is_file():
    raise RuntimeError("Pilot database does not exist")


EXECUTION_VERSION = "0.2.0"
EXECUTION_MODEL = "FORWARD_ORDERBOOK_PAPER"
INITIAL_CAPITAL = "1000"


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def connect(path=None):

    path = Path(path) if path is not None else DB
    path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row

    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("PRAGMA busy_timeout=30000")

    return conn


def initialize_database(
    path=None,
    initial_capital=INITIAL_CAPITAL,
    initial_state="RUNNING"
):
    from decimal import Decimal

    capital = Decimal(str(initial_capital))

    if not capital.is_finite() or capital <= 0:
        raise ValueError("Invalid initial capital")

    if initial_state not in ("RUNNING", "PAUSED", "LOCKED"):
        raise ValueError("Invalid automation state")

    initial_capital = str(capital)


    conn = connect(path)

    try:

        conn.executescript("""
        BEGIN IMMEDIATE;

        CREATE TABLE IF NOT EXISTS metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS account (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            initial_capital TEXT NOT NULL,
            balance TEXT NOT NULL,
            realized_pnl TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            strategy TEXT NOT NULL,
            symbol TEXT NOT NULL,
            decision_time TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            stop_loss TEXT NOT NULL,
            take_profit TEXT NOT NULL,
            status TEXT NOT NULL CHECK (
                status IN (
                    'PENDING',
                    'FILLED',
                    'REJECTED',
                    'EXPIRED'
                )
            ),
            reason TEXT,
            payload TEXT NOT NULL,
            UNIQUE(strategy, symbol, decision_time)
        );

        CREATE TABLE IF NOT EXISTS positions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            signal_id INTEGER NOT NULL UNIQUE,
            strategy TEXT NOT NULL,
            symbol TEXT NOT NULL,
            direction TEXT NOT NULL CHECK (
                direction = 'LONG'
            ),
            contracts TEXT NOT NULL,
            base_quantity TEXT NOT NULL,
            contract_value TEXT NOT NULL,
            entry_price TEXT NOT NULL,
            entry_notional TEXT NOT NULL,
            entry_fee TEXT NOT NULL,
            entry_cost TEXT NOT NULL,
            stop_loss TEXT NOT NULL,
            take_profit TEXT NOT NULL,
            reserved_risk TEXT NOT NULL,
            entry_time TEXT NOT NULL,
            exchange_time TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            status TEXT NOT NULL CHECK (
                status IN ('OPEN', 'CLOSED')
            ),
            exit_time TEXT,
            exit_price TEXT,
            exit_fee TEXT,
            realized_pnl TEXT,
            exit_reason TEXT,
            entry_payload TEXT NOT NULL,
            exit_payload TEXT,
            FOREIGN KEY(signal_id)
                REFERENCES signals(id)
        );

        CREATE UNIQUE INDEX IF NOT EXISTS
            unique_open_symbol
        ON positions(symbol)
        WHERE status = 'OPEN';

        CREATE TABLE IF NOT EXISTS execution_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            event_type TEXT NOT NULL,
            signal_id INTEGER,
            position_id INTEGER,
            symbol TEXT,
            payload TEXT NOT NULL,
            FOREIGN KEY(signal_id)
                REFERENCES signals(id),
            FOREIGN KEY(position_id)
                REFERENCES positions(id)
        );


        CREATE TABLE IF NOT EXISTS automation_control (
            id INTEGER PRIMARY KEY CHECK(id=1),
            state TEXT NOT NULL CHECK(
                state IN ('RUNNING', 'PAUSED', 'LOCKED')
            ),
            updated_at TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS daily_risk (
            utc_date TEXT PRIMARY KEY,
            realized_pnl TEXT NOT NULL DEFAULT '0',
            halted INTEGER NOT NULL DEFAULT 0
                CHECK(halted IN (0, 1)),
            halt_reason TEXT,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS
            idx_signals_status
        ON signals(status);

        CREATE INDEX IF NOT EXISTS
            idx_positions_status
        ON positions(status);

        CREATE INDEX IF NOT EXISTS
            idx_events_created
        ON execution_events(created_at);
        """)

        metadata = {
            "execution_version": EXECUTION_VERSION,
            "execution_model": EXECUTION_MODEL,
            "execution_mode": "PAPER",
            "currency": "USDT",
            "created_at": utc_now()
        }

        for key, value in metadata.items():

            conn.execute(
                """
                INSERT OR IGNORE INTO metadata
                (key, value) VALUES (?, ?)
                """,
                (key, value)
            )

        stored = dict(
            conn.execute(
                "SELECT key, value FROM metadata"
            ).fetchall()
        )

        for key in (
            "execution_version",
            "execution_model",
            "execution_mode",
            "currency"
        ):

            if stored.get(key) != metadata[key]:
                raise RuntimeError(
                    f"Incompatible database: {key}"
                )

        now = utc_now()

        conn.execute(
            """
            INSERT OR IGNORE INTO account (
                id,
                initial_capital,
                balance,
                realized_pnl,
                created_at,
                updated_at
            )
            VALUES (1, ?, ?, '0', ?, ?)
            """,
            (
                initial_capital,
                initial_capital,
                now,
                now
            )
        )


        conn.execute("""
            INSERT OR IGNORE INTO automation_control
            (id, state, updated_at, revision)
            VALUES (1, ?, ?, 0)
        """, (initial_state, now))

        conn.commit()

    except Exception:

        conn.rollback()
        raise

    finally:

        conn.close()


def database_status(path=None):

    conn = connect(path)

    try:

        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")

        metadata = dict(
            conn.execute(
                "SELECT key, value FROM metadata"
            ).fetchall()
        )

        account = dict(
            conn.execute(
                "SELECT * FROM account WHERE id=1"
            ).fetchone()
        )

        tables = [
            "signals",
            "positions",
            "execution_events",
            "daily_risk"
        ]

        counts = {
            table: conn.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]
            for table in tables
        }

        return {
            "database": str(path or DB),
            "metadata": metadata,
            "account": account,
            "records": counts,
            "integrity": conn.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0],
            "foreign_key_violations": len(
                conn.execute(
                    "PRAGMA foreign_key_check"
                ).fetchall()
            )
        }

    finally:

        conn.close()


if __name__ == "__main__":

    initialize_database()

    print(json.dumps(
        database_status(),
        indent=2
    ))
