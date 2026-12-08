import json

from collections import defaultdict, Counter
from contextlib import closing
from datetime import datetime, timezone

import pandas as pd

from app.execution.journal import connect


def calculate_metrics(trades, initial_capital):
    pnls = [float(t["pnl"]) for t in trades]

    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    breakeven = [p for p in pnls if p == 0]

    total = len(trades)
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    net_pnl = sum(pnls)

    balance = initial_capital
    peak = initial_capital
    max_drawdown = 0.0
    max_drawdown_pct = 0.0

    equity_curve = [{
        "timestamp": None,
        "balance": initial_capital,
        "trade_id": None
    }]

    r_multiples = []
    durations = []

    for trade in trades:
        pnl = float(trade["pnl"])

        balance += pnl
        peak = max(peak, balance)

        drawdown = peak - balance

        max_drawdown = max(
            max_drawdown, drawdown
        )

        if peak > 0:
            max_drawdown_pct = max(
                max_drawdown_pct,
                drawdown / peak * 100
            )

        risk = float(trade["risk_usdt"])

        if risk > 0:
            r_multiples.append(pnl / risk)

        duration = (
            pd.Timestamp(trade["exit_time"])
            - pd.Timestamp(trade["entry_time"])
        ).total_seconds() / 60

        durations.append(duration)

        equity_curve.append({
            "timestamp": trade["exit_time"],
            "balance": round(balance, 8),
            "trade_id": trade["id"]
        })

    return {
        "total_trades": total,
        "wins": len(wins),
        "losses": len(losses),
        "breakeven": len(breakeven),
        "win_rate_pct": (
            len(wins) / total * 100
            if total else None
        ),
        "gross_profit": gross_profit,
        "gross_loss": gross_loss,
        "net_pnl": net_pnl,
        "profit_factor": (
            gross_profit / gross_loss
            if gross_loss else None
        ),
        "expectancy_usdt": (
            net_pnl / total if total else None
        ),
        "average_win": (
            gross_profit / len(wins)
            if wins else None
        ),
        "average_loss": (
            gross_loss / len(losses)
            if losses else None
        ),
        "return_pct": (
            net_pnl / initial_capital * 100
        ),
        "max_realized_drawdown_usdt": max_drawdown,
        "max_realized_drawdown_pct": max_drawdown_pct,
        "average_r_multiple": (
            sum(r_multiples) / len(r_multiples)
            if r_multiples else None
        ),
        "average_duration_minutes": (
            sum(durations) / len(durations)
            if durations else None
        ),
        "equity_curve": equity_curve
    }


def performance_report():
    with closing(connect()) as conn:
        conn.execute("PRAGMA query_only = ON")
        conn.execute("BEGIN")

        account = dict(conn.execute("""
            SELECT * FROM paper_account
            WHERE id = 1
        """).fetchone())

        trades = [
            dict(row) for row in conn.execute("""
                SELECT
                    p.*,
                    s.strategy
                FROM paper_trades p
                LEFT JOIN signals s
                    ON p.signal_id = s.id
                WHERE p.status = 'CLOSED'
                ORDER BY p.exit_time, p.id
            """).fetchall()
        ]

        open_positions = [
            dict(row) for row in conn.execute("""
                SELECT *
                FROM paper_trades
                WHERE status = 'OPEN'
                ORDER BY id
            """).fetchall()
        ]

        signal_status = {
            row["status"]: row["total"]
            for row in conn.execute("""
                SELECT status, COUNT(*) AS total
                FROM signals
                GROUP BY status
            """).fetchall()
        }

    metrics = calculate_metrics(
        trades, account["initial_capital"]
    )

    markets = defaultdict(list)
    strategies = defaultdict(list)

    for trade in trades:
        markets[trade["symbol"]].append(
            float(trade["pnl"])
        )

        strategies[
            trade["strategy"] or "UNKNOWN"
        ].append(float(trade["pnl"]))

    def breakdown(groups):
        return [
            {
                "name": name,
                "trades": len(values),
                "net_pnl": sum(values),
                "win_rate_pct": (
                    sum(p > 0 for p in values)
                    / len(values) * 100
                )
            }
            for name, values in sorted(
                groups.items(),
                key=lambda item: sum(item[1]),
                reverse=True
            )
        ]

    return {
        "version": "0.1.0",
        "execution": "PAPER",
        "updated_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "account": account,
        "metrics": metrics,
        "market_performance": breakdown(markets),
        "strategy_performance": breakdown(strategies),
        "exit_distribution": dict(Counter(
            t["exit_reason"] for t in trades
        )),
        "signal_status": signal_status,
        "open_positions": open_positions,
        "trade_history": trades
    }


if __name__ == "__main__":
    print(json.dumps(
        performance_report(),
        indent=2,
        allow_nan=False
    ))
