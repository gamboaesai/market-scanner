from dataclasses import replace
from decimal import Decimal as D

import pytest

from app.execution.exchange_adapter import (
    OrderRequest,
    OrderResult,
    OrderSide,
    OrderStatus,
    validate_order_result,
)


REQUEST = OrderRequest(
    client_order_id="test-001",
    symbol="BTC-USDT",
    side=OrderSide.BUY,
    quantity=D("10")
)

RESULT = OrderResult(
    client_order_id="test-001",
    exchange_order_id="exchange-001",
    status=OrderStatus.FILLED,
    filled_quantity=D("10"),
    average_price=D("100"),
    fee=D("0.60"),
    fee_currency="USDT"
)


def test_valid_full_fill():
    assert validate_order_result(
        REQUEST, RESULT
    ) == RESULT


def test_valid_partial_fill():
    result = replace(
        RESULT,
        status=OrderStatus.PARTIALLY_FILLED,
        filled_quantity=D("4")
    )

    assert validate_order_result(
        REQUEST, result
    ) == result


def test_cancelled_partial_fill():
    result = replace(
        RESULT,
        status=OrderStatus.CANCELLED,
        filled_quantity=D("4")
    )

    assert validate_order_result(
        REQUEST, result
    ) == result


def test_unknown_order():
    result = OrderResult(
        client_order_id="test-001",
        exchange_order_id=None,
        status=OrderStatus.UNKNOWN,
        filled_quantity=D("0"),
        average_price=None,
        fee=None,
        fee_currency=None
    )

    assert validate_order_result(
        REQUEST, result
    ) == result


@pytest.mark.parametrize("changes", [
    {"client_order_id": "wrong-id"},
    {"filled_quantity": D("-1")},
    {"filled_quantity": D("11")},
    {"filled_quantity": D("NaN")},
    {"filled_quantity": D("Infinity")},
    {"filled_quantity": D("5")},
    {"average_price": None},
    {"average_price": D("0")},
    {"average_price": D("NaN")},
    {"exchange_order_id": None},
    {"fee": D("-1")},
    {"fee_currency": None},
    {"status": OrderStatus.REJECTED},
    {"status": OrderStatus.PENDING},
    {"status": OrderStatus.ACCEPTED},
    {"status": OrderStatus.PARTIALLY_FILLED},
])
def test_invalid_results(changes):
    with pytest.raises(ValueError):
        validate_order_result(
            REQUEST,
            replace(RESULT, **changes)
        )
