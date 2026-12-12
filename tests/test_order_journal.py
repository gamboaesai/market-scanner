from dataclasses import replace
from decimal import Decimal as D

import pytest
import sqlite3

from app.execution.exchange_adapter import (
    ExecutionMode,
    OrderRequest,
    OrderResult,
    OrderSide,
    OrderStatus
)
from app.execution.order_journal import OrderJournal


@pytest.fixture
def journal(tmp_path):
    journal = OrderJournal(tmp_path / "orders.db")

    journal.reserve(
        OrderRequest(
            "test-001",
            "BTC-USDT",
            OrderSide.BUY,
            D("10")
        ),
        "TEST",
        ExecutionMode.SANDBOX
    )

    return journal


def result(status, quantity):
    return OrderResult(
        client_order_id="test-001",
        exchange_order_id="exchange-001",
        status=status,
        filled_quantity=D(quantity),
        average_price=D("100") if D(quantity) else None,
        fee=None,
        fee_currency=None
    )


def test_full_fill(journal):
    row = journal.record_result(
        result(OrderStatus.FILLED, "10")
    )
    assert row["status"] == "FILLED"
    assert row["filled_quantity"] == "10"
    assert journal.unresolved() == []


def test_partial_to_full(journal):
    journal.record_result(
        result(OrderStatus.PARTIALLY_FILLED, "4")
    )
    row = journal.record_result(
        result(OrderStatus.FILLED, "10")
    )
    assert row["filled_quantity"] == "10"


def test_stale_fill_rejected(journal):
    journal.record_result(
        result(OrderStatus.PARTIALLY_FILLED, "6")
    )
    with pytest.raises(ValueError):
        journal.record_result(
            result(OrderStatus.PARTIALLY_FILLED, "2")
        )
    assert journal.get("test-001")["filled_quantity"] == "6"


def test_unknown_preserves_fill(journal):
    journal.record_result(
        result(OrderStatus.PARTIALLY_FILLED, "4")
    )
    row = journal.mark_unknown("test-001")
    assert row["status"] == "UNKNOWN"
    assert row["filled_quantity"] == "4"
    assert row["exchange_order_id"] == "exchange-001"


def test_recovery_after_restart(journal):
    journal.mark_unknown("test-001")
    reopened = OrderJournal(journal.path)

    assert len(reopened.unresolved()) == 1

    row = reopened.record_result(
        result(OrderStatus.FILLED, "10")
    )
    assert row["status"] == "FILLED"


def test_duplicate_reservation(journal):
    with pytest.raises(sqlite3.IntegrityError):
        journal.reserve(
            OrderRequest(
                "test-001", "BTC-USDT",
                OrderSide.BUY, D("10")
            ),
            "TEST",
            ExecutionMode.SANDBOX
        )


def test_terminal_immutable(journal):
    journal.record_result(
        result(OrderStatus.FILLED, "10")
    )
    with pytest.raises(ValueError):
        journal.mark_unknown("test-001")


def test_duplicate_confirmation(journal):
    fill = result(OrderStatus.FILLED, "10")
    first = journal.record_result(fill)
    second = journal.record_result(fill)
    assert first == second


def test_exchange_identity_mismatch(journal):
    journal.record_result(
        result(OrderStatus.PARTIALLY_FILLED, "4")
    )
    with pytest.raises(ValueError):
        journal.record_result(
            replace(
                result(OrderStatus.FILLED, "10"),
                exchange_order_id="wrong-id"
            )
        )


def test_cancelled_partial_fill(journal):
    journal.record_result(
        result(OrderStatus.PARTIALLY_FILLED, "4")
    )
    row = journal.record_result(
        result(OrderStatus.CANCELLED, "4")
    )
    assert row["status"] == "CANCELLED"
    assert row["filled_quantity"] == "4"
