from decimal import Decimal

from app.execution.forward_analytics import (
    summarize_trades,
    group_trades,
    strategy_analytics,
)
from app.execution.forward_database import initialize_database


def trade(pnl="10", risk="5", symbol="BANK-USDT",
          reason="TAKE_PROFIT", strategy="BANK-001"):
    return {
        "realized_pnl": pnl,
        "reserved_risk": risk,
        "symbol": symbol,
        "strategy": strategy,
        "exit_reason": reason,
        "entry_time": "2026-12-09T20:00:00+00:00",
        "exit_time": "2026-12-09T20:30:00+00:00",
    }


def test_empty_summary():
    result = summarize_trades([])
    assert result["trades"] == 0
    assert result["net_pnl"] == 0
    assert result["win_rate"] is None
    assert result["profit_factor"] is None
    assert result["expectancy"] is None
    assert result["average_r"] is None


def test_single_winner():
    result = summarize_trades([trade()])
    assert result["wins"] == 1
    assert result["losses"] == 0
    assert result["net_pnl"] == 10
    assert result["win_rate"] == 100
    assert result["average_r"] == 2
    assert result["profit_factor"] is None


def test_single_loser():
    result = summarize_trades([trade(pnl="-5")])
    assert result["wins"] == 0
    assert result["losses"] == 1
    assert result["gross_loss"] == 5
    assert result["profit_factor"] == 0
    assert result["average_r"] == -1


def test_mixed_performance():
    result = summarize_trades([
        trade(pnl="15"),
        trade(pnl="-5"),
        trade(pnl="5"),
        trade(pnl="0"),
    ])
    assert result["trades"] == 4
    assert result["wins"] == 2
    assert result["losses"] == 1
    assert result["breakeven"] == 1
    assert result["net_pnl"] == 15
    assert result["gross_profit"] == 20
    assert result["gross_loss"] == 5
    assert result["profit_factor"] == 4
    assert result["win_rate"] == 50
    assert result["expectancy"] == Decimal("3.75")
    assert result["average_r"] == Decimal("0.75")


def test_duration():
    result = summarize_trades([trade()])
    assert result["average_duration_minutes"] == 30


def test_best_and_worst():
    result = summarize_trades([
        trade(pnl="20"),
        trade(pnl="-5"),
        trade(pnl="3"),
    ])
    assert result["best_trade"] == 20
    assert result["worst_trade"] == -5


def test_zero_risk():
    result = summarize_trades([trade(risk="0")])
    assert result["average_r"] is None
    assert result["net_pnl"] == 10


def test_symbol_grouping():
    result = group_trades([
        trade(pnl="10"),
        trade(pnl="5"),
        trade(pnl="-5", symbol="ETH-USDT"),
    ], "symbol")
    assert len(result) == 2
    assert result[0]["symbol"] == "BANK-USDT"
    assert result[0]["trades"] == 2
    assert result[0]["net_pnl"] == 15
    assert result[1]["net_pnl"] == -5


def test_exit_grouping():
    result = group_trades([
        trade(pnl="15", reason="TAKE_PROFIT"),
        trade(pnl="-5", reason="STOP_LOSS"),
        trade(pnl="3", reason="TIME_EXIT"),
    ], "exit_reason")
    totals = {
        row["exit_reason"]: row["net_pnl"]
        for row in result
    }
    assert totals == {
        "TAKE_PROFIT": 15,
        "STOP_LOSS": -5,
        "TIME_EXIT": 3,
    }


def test_strategy_grouping():
    result = group_trades([
        trade(strategy="BANK-001"),
        trade(strategy="BANK-002"),
    ], "strategy")
    assert len(result) == 2
    assert {r["strategy"] for r in result} == {
        "BANK-001", "BANK-002"
    }


def test_totals_reconcile():
    rows = [
        trade(pnl="10"),
        trade(pnl="-5", symbol="ETH-USDT"),
        trade(pnl="3"),
    ]
    summary = summarize_trades(rows)
    groups = group_trades(rows, "symbol")
    assert sum(r["net_pnl"] for r in groups) == summary["net_pnl"]
    assert sum(r["trades"] for r in groups) == summary["trades"]


def test_empty_database(tmp_path):
    path = tmp_path / "analytics.db"
    initialize_database(path)
    result = strategy_analytics(path)

    assert result["execution"] == "PAPER"
    assert result["validated_profitability"] is False
    assert result["summary"]["trades"] == 0
    assert result["by_symbol"] == []
    assert result["by_strategy"] == []
    assert result["by_exit_reason"] == []
    assert result["signals"]["total"] == 0
    assert result["signals"]["conversion_rate"] is None
    assert result["execution_errors"] == []
