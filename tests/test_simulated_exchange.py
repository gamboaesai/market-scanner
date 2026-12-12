import sqlite3
from decimal import Decimal as D

import pytest

from app.execution.exchange_adapter import (
    ExecutionMode,
    OrderRequest,
    OrderSide
)
from app.execution.order_journal import OrderJournal
from app.execution.order_service import OrderService
from app.execution.simulated_exchange import SimulatedExchange


@pytest.fixture
def setup(tmp_path):

    journal = OrderJournal(tmp_path / "orders.db")
    exchange = SimulatedExchange()
    service = OrderService(journal, exchange)

    request = OrderRequest(
        "test-001", "BTC-USDT",
        OrderSide.BUY, D("10")
    )

    return journal, exchange, service, request


def test_submission(setup):

    journal, exchange, service, request = setup

    row = service.submit(request)

    assert row["status"] == "ACCEPTED"
    assert exchange.submission_count == 1


def test_duplicate_submission(setup):

    journal, exchange, service, request = setup

    service.submit(request)

    with pytest.raises(sqlite3.IntegrityError):
        service.submit(request)

    assert exchange.submission_count == 1


def test_partial_fill(setup):

    journal, exchange, service, request = setup

    service.submit(request)
    exchange.fill("test-001", "4", "100")

    row = service.reconcile("test-001")

    assert row["status"] == "PARTIALLY_FILLED"
    assert D(row["filled_quantity"]) == D("4")


def test_weighted_average_fill(setup):

    journal, exchange, service, request = setup

    service.submit(request)

    exchange.fill("test-001", "4", "100")
    service.reconcile("test-001")

    exchange.fill("test-001", "6", "110")
    row = service.reconcile("test-001")

    assert row["status"] == "FILLED"
    assert D(row["average_price"]) == D("106")
    assert journal.unresolved() == []


def test_lost_response_recovery(setup):

    journal, exchange, service, request = setup

    exchange.fail_after_accept = True

    with pytest.raises(TimeoutError):
        service.submit(request)

    assert journal.get("test-001")["status"] == "UNKNOWN"

    reopened = OrderJournal(journal.path)
    recovered = OrderService(reopened, exchange)

    row = recovered.reconcile("test-001")

    assert row["status"] == "ACCEPTED"
    assert exchange.submission_count == 1


def test_cancel_after_partial_fill(setup):

    journal, exchange, service, request = setup

    service.submit(request)

    exchange.fill("test-001", "4", "100")
    service.reconcile("test-001")

    exchange.cancel_order("BTC-USDT", "test-001")

    row = service.reconcile("test-001")

    assert row["status"] == "CANCELLED"
    assert D(row["filled_quantity"]) == D("4")


def test_overfill_rejected(setup):

    journal, exchange, service, request = setup

    service.submit(request)

    with pytest.raises(ValueError):
        exchange.fill("test-001", "11", "100")


def test_live_mode_blocked(setup):

    journal, exchange, service, request = setup

    exchange.mode = ExecutionMode.LIVE

    with pytest.raises(ValueError):
        service.submit(request)

    assert exchange.submission_count == 0
