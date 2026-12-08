import pytest
import pandas as pd

from app.execution.analytics import calculate_metrics


def make_trade(trade_id, pnl, risk=5, duration=15):
    entry = pd.Timestamp(
        "2026-12-08T08:00:00Z"
    ) + pd.Timedelta(hours=trade_id)

    return {
        "id": trade_id,
        "pnl": pnl,
        "risk_usdt": risk,
        "entry_time": entry.isoformat(),
        "exit_time": (
            entry + pd.Timedelta(minutes=duration)
        ).isoformat()
    }


@pytest.fixture
def metrics():
    trades = [
        make_trade(1, 15),
        make_trade(2, -5),
        make_trade(3, 10),
        make_trade(4, -5),
        make_trade(5, 0)
    ]

    return calculate_metrics(trades, 1000)


def test_empty_portfolio():
    result = calculate_metrics([], 1000)

    assert result["total_trades"] == 0
    assert result["net_pnl"] == 0
    assert result["win_rate_pct"] is None
    assert result["profit_factor"] is None
    assert result["expectancy_usdt"] is None


def test_trade_distribution(metrics):
    assert metrics["total_trades"] == 5
    assert metrics["wins"] == 2
    assert metrics["losses"] == 2
    assert metrics["breakeven"] == 1


def test_win_rate(metrics):
    assert metrics["win_rate_pct"] == pytest.approx(40)


def test_profit_factor(metrics):
    assert metrics["gross_profit"] == 25
    assert metrics["gross_loss"] == 10
    assert metrics["profit_factor"] == pytest.approx(2.5)


def test_net_profit(metrics):
    assert metrics["net_pnl"] == 15
    assert metrics["return_pct"] == pytest.approx(1.5)


def test_expectancy(metrics):
    assert metrics["expectancy_usdt"] == pytest.approx(3)


def test_average_win_loss(metrics):
    assert metrics["average_win"] == pytest.approx(12.5)
    assert metrics["average_loss"] == pytest.approx(5)


def test_drawdown(metrics):
    assert metrics["max_realized_drawdown_usdt"] == 5

    assert metrics[
        "max_realized_drawdown_pct"
    ] == pytest.approx(5 / 1015 * 100)


def test_equity_curve(metrics):
    balances = [
        point["balance"]
        for point in metrics["equity_curve"]
    ]

    assert balances == [
        1000, 1015, 1010, 1020, 1015, 1015
    ]


def test_average_r_multiple(metrics):
    assert metrics["average_r_multiple"] == pytest.approx(0.6)


def test_average_duration(metrics):
    assert metrics[
        "average_duration_minutes"
    ] == pytest.approx(15)


def test_only_winning_trades():
    result = calculate_metrics([
        make_trade(1, 10),
        make_trade(2, 15)
    ], 1000)

    assert result["win_rate_pct"] == 100
    assert result["profit_factor"] is None
    assert result["max_realized_drawdown_usdt"] == 0


def test_only_losing_trades():
    result = calculate_metrics([
        make_trade(1, -5),
        make_trade(2, -10)
    ], 1000)

    assert result["win_rate_pct"] == 0
    assert result["profit_factor"] == 0
    assert result["max_realized_drawdown_usdt"] == 15
    assert result["max_realized_drawdown_pct"] == pytest.approx(1.5)
