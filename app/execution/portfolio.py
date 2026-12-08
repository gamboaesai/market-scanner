from contextlib import closing
from app.execution.journal import connect, initialize


INITIAL_CAPITAL = 1000.0
MAX_POSITIONS = 2
MAX_PORTFOLIO_RISK = 0.01
MAX_HOLD_MINUTES = 45


def initialize_portfolio():
    initialize()

    with closing(connect()) as conn, conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS paper_account (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                initial_capital REAL NOT NULL,
                balance REAL NOT NULL,
                realized_pnl REAL NOT NULL DEFAULT 0
            )
        """)

        conn.execute("""
            INSERT OR IGNORE INTO paper_account (
                id, initial_capital, balance
            )
            VALUES (1, ?, ?)
        """, (INITIAL_CAPITAL, INITIAL_CAPITAL))

        conn.execute("""
            CREATE TABLE IF NOT EXISTS paper_trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                signal_id INTEGER NOT NULL UNIQUE,
                symbol TEXT NOT NULL,
                direction TEXT NOT NULL,
                entry_time TEXT NOT NULL,
                entry REAL NOT NULL,
                stop_loss REAL NOT NULL,
                take_profit REAL NOT NULL,
                quantity REAL NOT NULL,
                notional REAL NOT NULL,
                risk_usdt REAL NOT NULL,
                entry_fee REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'OPEN',
                exit_time TEXT,
                exit_price REAL,
                exit_fee REAL,
                pnl REAL,
                exit_reason TEXT,
                FOREIGN KEY(signal_id) REFERENCES signals(id)
            )
        """)


def portfolio_status():
    initialize_portfolio()

    with closing(connect()) as conn:

        account = dict(conn.execute("""
            SELECT * FROM paper_account WHERE id = 1
        """).fetchone())

        positions = dict(conn.execute("""
            SELECT
                COUNT(*) AS open_positions,
                COALESCE(SUM(risk_usdt), 0) AS open_risk,
                COALESCE(SUM(notional + entry_fee), 0)
                    AS allocated_capital
            FROM paper_trades
            WHERE status = 'OPEN'
        """).fetchone())

        closed = dict(conn.execute("""
            SELECT
                COUNT(*) AS closed_trades,
                COALESCE(SUM(pnl), 0) AS net_pnl
            FROM paper_trades
            WHERE status = 'CLOSED'
        """).fetchone())

    return {
        **account,
        **positions,
        **closed,
        "available_capital": (
            account["balance"]
            - positions["allocated_capital"]
        ),
        "max_positions": MAX_POSITIONS,
        "max_portfolio_risk": MAX_PORTFOLIO_RISK,
        "max_hold_minutes": MAX_HOLD_MINUTES,
        "execution": "PAPER"
    }


if __name__ == "__main__":
    import json

    print("LIMITLESS | PAPER PORTFOLIO v0.1")
    print("=" * 50)
    print(json.dumps(portfolio_status(), indent=2))
