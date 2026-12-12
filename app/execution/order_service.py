from app.execution.exchange_adapter import (
    ExecutionMode,
    OrderStatus
)


class OrderService:

    def __init__(self, journal, adapter):

        if adapter.mode not in (
            ExecutionMode.PAPER,
            ExecutionMode.SANDBOX
        ):
            raise ValueError("Live execution disabled")

        self.journal = journal
        self.adapter = adapter

    def check_mode(self):
        if self.adapter.mode not in (
            ExecutionMode.PAPER,
            ExecutionMode.SANDBOX
        ):
            raise ValueError("Live execution disabled")

    def submit(self, request):

        self.check_mode()

        self.journal.reserve(
            request,
            self.adapter.venue,
            self.adapter.mode
        )

        try:
            result = self.adapter.submit_order(request)

            if result.client_order_id != request.client_order_id:
                raise ValueError("Order identity mismatch")

            if result.status == OrderStatus.UNKNOWN:
                return self.journal.mark_unknown(
                    request.client_order_id
                )

            return self.journal.record_result(result)

        except Exception:
            self.journal.mark_unknown(
                request.client_order_id
            )
            raise

    def reconcile(self, client_order_id):

        self.check_mode()

        row = self.journal.get(client_order_id)

        if row is None:
            raise ValueError("Unknown local order")

        if (
            row["venue"] != self.adapter.venue
            or row["mode"] != self.adapter.mode.value
        ):
            raise ValueError("Execution environment mismatch")

        if row["status"] in (
            "FILLED", "CANCELLED", "REJECTED"
        ):
            return row

        result = self.adapter.get_order(
            row["symbol"], client_order_id
        )

        if result.client_order_id != client_order_id:
            raise ValueError("Order identity mismatch")

        if result.status == OrderStatus.UNKNOWN:
            return self.journal.mark_unknown(
                client_order_id
            )

        return self.journal.record_result(result)
