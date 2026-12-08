import pytest

from app.execution.valuation import calculate_valuation


POSITION = {
    "entry": 100,
    "quantity": 2,
    "entry_fee": 0.12
}


def test_profitable_position():
    result = calculate_valuation(POSITION, 110)

    assert result["unrealized_pnl"] > 0
    assert result["estimated_exit"] < 110


def test_losing_position():
    result = calculate_valuation(POSITION, 95)

    assert result["unrealized_pnl"] < 0


def test_trading_costs():
    result = calculate_valuation(POSITION, 100)

    assert result["unrealized_pnl"] < 0


def test_exact_valuation():
    result = calculate_valuation(POSITION, 110)

    assert result["unrealized_pnl"] == pytest.approx(
        19.638066
    )


@pytest.mark.parametrize("price", [
    0, -1, float("nan"), float("inf")
])
def test_invalid_price(price):
    with pytest.raises(ValueError):
        calculate_valuation(POSITION, price)
