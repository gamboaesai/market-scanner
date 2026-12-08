import pytest

from app.execution.risk import calculate_trade


def test_valid_trade():
    trade = calculate_trade(0.050, 0.048, 0.056)

    assert trade["qualified"] is True
    assert trade["execution"] == "PAPER"
    assert trade["estimated_loss_usdt"] == pytest.approx(5.0)
    assert trade["net_reward_risk"] > 2


def test_insufficient_reward():
    trade = calculate_trade(100, 99, 102)

    assert trade["qualified"] is False


def test_invalid_stop():
    with pytest.raises(ValueError):
        calculate_trade(100, 105, 110)


def test_excessive_risk():
    with pytest.raises(ValueError):
        calculate_trade(100, 99, 104, risk_pct=0.05)


def test_capital_limit():
    trade = calculate_trade(100, 99.99, 105)

    assert trade["notional_usdt"] <= 1000


def test_invalid_numeric_data():
    with pytest.raises(ValueError):
        calculate_trade(float("nan"), 99, 105)


def test_custom_equity():
    trade = calculate_trade(100, 95, 120, equity=500)

    assert trade["estimated_loss_usdt"] <= 2.50 + 1e-9


def test_trading_costs():
    trade = calculate_trade(100, 95, 120)

    assert trade["net_reward_risk"] < trade["gross_reward_risk"]
