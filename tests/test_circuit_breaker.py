import pytest

from app.execution.circuit_breaker import calculate_daily_limit


@pytest.mark.parametrize("pnl,allowed", [
    (0, True),
    (10, True),
    (-5, True),
    (-19.99, True),
    (-20, False),
    (-25, False)
])
def test_daily_loss_threshold(pnl, allowed):
    result = calculate_daily_limit(1000, pnl)

    assert result["entries_allowed"] == allowed
    assert result["daily_loss_limit"] == 20


@pytest.mark.parametrize("capital,pnl", [
    (0, 0),
    (-1000, 0),
    (float("nan"), 0),
    (1000, float("inf"))
])
def test_invalid_account_data(capital, pnl):
    with pytest.raises(ValueError):
        calculate_daily_limit(capital, pnl)
