from dataclasses import replace
from decimal import Decimal

from app.execution.exchange_adapter import (
    ExecutionMode,
    OrderRequest,
    OrderResult,
    OrderStatus,
    validate_order_result
)


class SimulatedExchange:

    mode = ExecutionMode.SANDBOX
    venue = "LOCAL_SIMULATOR"

    def __init__(self):
        self.requests = {}
        self.orders = {}
        self.submission_count = 0
        self.fail_after_accept = False

    def submit_order(self, request):

        if not isinstance(request, OrderRequest):
            raise ValueError("Invalid order request")

        key = request.client_order_id

        if key in self.orders:
            if self.requests[key] != request:
                raise ValueError("Conflicting order ID")

            return self.orders[key]

        result = OrderResult(
            client_order_id=key,
            exchange_order_id=f"sim-{key}",
            status=OrderStatus.ACCEPTED,
            filled_quantity=Decimal("0"),
            average_price=None,
            fee=None,
            fee_currency=None
        )

        validate_order_result(request, result)

        self.requests[key] = request
        self.orders[key] = result
        self.submission_count += 1

        if self.fail_after_accept:
            self.fail_after_accept = False
            raise TimeoutError(
                "Simulated lost exchange response"
            )

        return result

    def get_order(self, symbol, client_order_id):

        request = self.requests.get(client_order_id)

        if request is None:
            return OrderResult(
                client_order_id=client_order_id,
                exchange_order_id=None,
                status=OrderStatus.UNKNOWN,
                filled_quantity=Decimal("0"),
                average_price=None,
                fee=None,
                fee_currency=None
            )

        if request.symbol != symbol:
            raise ValueError("Symbol mismatch")

        return self.orders[client_order_id]

    def fill(self, client_order_id, quantity, price):

        request = self.requests[client_order_id]
        previous = self.orders[client_order_id]

        if previous.status not in (
            OrderStatus.ACCEPTED,
            OrderStatus.PARTIALLY_FILLED
        ):
            raise ValueError("Order is not fillable")

        quantity = Decimal(str(quantity))
        price = Decimal(str(price))

        if (
            not quantity.is_finite()
            or quantity <= 0
            or not price.is_finite()
            or price <= 0
        ):
            raise ValueError("Invalid fill")

        total = previous.filled_quantity + quantity

        if total > request.quantity:
            raise ValueError("Overfill")

        previous_value = (
            previous.filled_quantity
            * (previous.average_price or Decimal("0"))
        )

        average = (
            previous_value + quantity * price
        ) / total

        result = replace(
            previous,
            status=(
                OrderStatus.FILLED
                if total == request.quantity
                else OrderStatus.PARTIALLY_FILLED
            ),
            filled_quantity=total,
            average_price=average
        )

        validate_order_result(request, result)
        self.orders[client_order_id] = result

        return result

    def cancel_order(self, symbol, client_order_id):

        previous = self.get_order(
            symbol, client_order_id
        )

        if previous.status not in (
            OrderStatus.ACCEPTED,
            OrderStatus.PARTIALLY_FILLED
        ):
            return previous

        result = replace(
            previous,
            status=OrderStatus.CANCELLED
        )

        validate_order_result(
            self.requests[client_order_id],
            result
        )

        self.orders[client_order_id] = result

        return result
