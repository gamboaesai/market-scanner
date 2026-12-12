from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Protocol
import re


class ExecutionMode(str, Enum):
    PAPER = "PAPER"
    SANDBOX = "SANDBOX"
    LIVE = "LIVE"


class OrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderStatus(str, Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class OrderRequest:
    client_order_id: str
    symbol: str
    side: OrderSide
    quantity: Decimal
    reduce_only: bool = False

    def __post_init__(self):
        if not re.fullmatch(
            r"[A-Za-z0-9_-]{1,32}",
            self.client_order_id
        ):
            raise ValueError("Invalid client order ID")

        if not re.fullmatch(
            r"[A-Z0-9]{1,30}-[A-Z0-9]{1,10}",
            self.symbol
        ):
            raise ValueError("Invalid symbol")

        if not isinstance(self.side, OrderSide):
            raise ValueError("Invalid order side")

        if not isinstance(self.quantity, Decimal):
            raise ValueError("Quantity must be Decimal")

        if (
            not self.quantity.is_finite()
            or self.quantity <= 0
        ):
            raise ValueError("Invalid quantity")

        if type(self.reduce_only) is not bool:
            raise ValueError("Invalid reduce-only flag")


@dataclass(frozen=True)
class OrderResult:
    client_order_id: str
    exchange_order_id: str | None
    status: OrderStatus
    filled_quantity: Decimal
    average_price: Decimal | None
    fee: Decimal | None
    fee_currency: str | None


def validate_order_result(
    request: OrderRequest,
    result: OrderResult
) -> OrderResult:

    if not isinstance(request, OrderRequest):
        raise ValueError("Invalid request")

    if not isinstance(result, OrderResult):
        raise ValueError("Invalid result")

    if result.client_order_id != request.client_order_id:
        raise ValueError("Order identity mismatch")

    if not isinstance(result.status, OrderStatus):
        raise ValueError("Invalid order status")

    quantity = result.filled_quantity

    if not isinstance(quantity, Decimal):
        raise ValueError("Fill quantity must be Decimal")

    if not quantity.is_finite():
        raise ValueError("Non-finite fill quantity")

    if not 0 <= quantity <= request.quantity:
        raise ValueError("Invalid filled quantity")

    if result.exchange_order_id is not None:
        if (
            not isinstance(result.exchange_order_id, str)
            or not result.exchange_order_id.strip()
        ):
            raise ValueError("Invalid exchange order ID")

    if result.status in (
        OrderStatus.ACCEPTED,
        OrderStatus.PARTIALLY_FILLED,
        OrderStatus.FILLED
    ) and not result.exchange_order_id:
        raise ValueError("Missing exchange order ID")

    if result.status == OrderStatus.FILLED:
        if quantity != request.quantity:
            raise ValueError("Incomplete full fill")

    if result.status == OrderStatus.PARTIALLY_FILLED:
        if not 0 < quantity < request.quantity:
            raise ValueError("Invalid partial fill")

    if result.status in (
        OrderStatus.PENDING,
        OrderStatus.ACCEPTED,
        OrderStatus.REJECTED
    ) and quantity != 0:
        raise ValueError("Unexpected filled quantity")

    if quantity > 0:
        if not result.exchange_order_id:
            raise ValueError("Missing fill identity")

        if result.average_price is None:
            raise ValueError("Missing execution price")

    if result.average_price is not None:
        price = result.average_price

        if (
            not isinstance(price, Decimal)
            or not price.is_finite()
            or price <= 0
            or quantity == 0
        ):
            raise ValueError("Invalid execution price")

    if result.fee is not None:
        fee = result.fee

        if (
            not isinstance(fee, Decimal)
            or not fee.is_finite()
            or fee < 0
        ):
            raise ValueError("Invalid execution fee")

        if (
            not isinstance(result.fee_currency, str)
            or not result.fee_currency.strip()
        ):
            raise ValueError("Missing fee currency")

    elif result.fee_currency is not None:
        raise ValueError("Fee currency without fee")

    return result


class ExchangeAdapter(Protocol):

    mode: ExecutionMode
    venue: str

    def submit_order(
        self, request: OrderRequest
    ) -> OrderResult:
        ...

    def get_order(
        self, symbol: str, client_order_id: str
    ) -> OrderResult:
        ...

    def cancel_order(
        self, symbol: str, client_order_id: str
    ) -> OrderResult:
        ...
