import sqlite3
from decimal import Decimal
from datetime import datetime, timezone
from contextlib import closing

from app.execution.exchange_adapter import (
    OrderRequest,
    OrderSide,
    validate_order_result,
    OrderStatus,
    ExecutionMode,
)


def timestamp():
    return datetime.now(timezone.utc).isoformat()


class OrderJournal:

    def __init__(self, path):
        self.path = str(path)

        with closing(self.connect()) as conn:
            with conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS orders (
                        client_order_id TEXT PRIMARY KEY,
                        venue TEXT NOT NULL,
                        mode TEXT NOT NULL,
                        symbol TEXT NOT NULL,
                        side TEXT NOT NULL,
                        quantity TEXT NOT NULL,
                        reduce_only INTEGER NOT NULL,
                        status TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                """)


                columns = {
                    row["name"]
                    for row in conn.execute(
                        "PRAGMA table_info(orders)"
                    )
                }

                fields = {
                    "exchange_order_id": "TEXT",
                    "filled_quantity": "TEXT NOT NULL DEFAULT '0'",
                    "average_price": "TEXT",
                    "fee": "TEXT",
                    "fee_currency": "TEXT"
                }

                for name, definition in fields.items():
                    if name not in columns:
                        conn.execute(
                            f"ALTER TABLE orders ADD COLUMN "
                            f"{name} {definition}"
                        )

    def connect(self):
        conn = sqlite3.connect(
            self.path, timeout=30
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA synchronous=FULL")
        return conn

    def reserve(self, request, venue, mode):
        if not isinstance(request, OrderRequest):
            raise ValueError("Invalid order request")

        if mode not in (
            ExecutionMode.PAPER,
            ExecutionMode.SANDBOX
        ):
            raise ValueError("Live execution disabled")

        if not isinstance(mode, ExecutionMode):
            raise ValueError("Invalid execution mode")

        if not isinstance(venue, str) or not venue.strip():
            raise ValueError("Invalid venue")

        now = timestamp()

        with closing(self.connect()) as conn:
            with conn:
                conn.execute("""
                    INSERT INTO orders (
                        client_order_id,
                        venue,
                        mode,
                        symbol,
                        side,
                        quantity,
                        reduce_only,
                        status,
                        created_at,
                        updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    request.client_order_id,
                    venue,
                    mode.value,
                    request.symbol,
                    request.side.value,
                    str(request.quantity),
                    int(request.reduce_only),
                    OrderStatus.PENDING.value,
                    now,
                    now
                ))

        return self.get(request.client_order_id)

    def get(self, client_order_id):
        with closing(self.connect()) as conn:
            row = conn.execute("""
                SELECT * FROM orders
                WHERE client_order_id=?
            """, (client_order_id,)).fetchone()

            return dict(row) if row else None

    def unresolved(self):
        with closing(self.connect()) as conn:
            rows = conn.execute("""
                SELECT * FROM orders
                WHERE status IN (
                    'PENDING',
                    'ACCEPTED',
                    'PARTIALLY_FILLED',
                    'UNKNOWN'
                )
                ORDER BY created_at
            """).fetchall()

            return [dict(row) for row in rows]


    def record_result(self, result):

        with closing(self.connect()) as conn:
            with conn:
                conn.execute("BEGIN IMMEDIATE")

                row = conn.execute("""
                    SELECT * FROM orders
                    WHERE client_order_id=?
                """, (result.client_order_id,)).fetchone()

                if row is None:
                    raise ValueError("Unknown order")

                request = OrderRequest(
                    client_order_id=row["client_order_id"],
                    symbol=row["symbol"],
                    side=OrderSide(row["side"]),
                    quantity=Decimal(row["quantity"]),
                    reduce_only=bool(row["reduce_only"])
                )

                validate_order_result(request, result)

                previous = OrderStatus(row["status"])
                incoming = result.status

                old_quantity = Decimal(
                    row["filled_quantity"]
                )

                if incoming == OrderStatus.UNKNOWN:
                    raise ValueError(
                        "Use mark_unknown for uncertain orders"
                    )

                if incoming == OrderStatus.PENDING:
                    raise ValueError(
                        "Cannot reconcile to pending"
                    )

                if result.filled_quantity < old_quantity:
                    raise ValueError("Fill quantity regression")

                if (
                    row["exchange_order_id"]
                    and result.exchange_order_id
                    != row["exchange_order_id"]
                ):
                    raise ValueError("Exchange identity changed")

                values = (
                    result.exchange_order_id,
                    str(result.filled_quantity),
                    str(result.average_price)
                    if result.average_price is not None else None,
                    str(result.fee)
                    if result.fee is not None else None,
                    result.fee_currency
                )

                terminal = {
                    OrderStatus.FILLED,
                    OrderStatus.CANCELLED,
                    OrderStatus.REJECTED
                }

                if previous in terminal:
                    existing = tuple(
                        row[key] for key in (
                            "exchange_order_id",
                            "filled_quantity",
                            "average_price",
                            "fee",
                            "fee_currency"
                        )
                    )

                    if previous == incoming and existing == values:
                        return dict(row)

                    raise ValueError("Terminal order is immutable")

                if (
                    previous == OrderStatus.PARTIALLY_FILLED
                    and incoming not in (
                        OrderStatus.PARTIALLY_FILLED,
                        OrderStatus.FILLED,
                        OrderStatus.CANCELLED
                    )
                ):
                    raise ValueError("Invalid partial fill transition")

                if (
                    row["exchange_order_id"]
                    and incoming == OrderStatus.REJECTED
                ):
                    raise ValueError("Accepted order cannot be rejected")

                if row["fee"] is not None:
                    if (
                        result.fee is None
                        or result.fee_currency != row["fee_currency"]
                        or result.fee < Decimal(row["fee"])
                    ):
                        raise ValueError("Fee regression")

                conn.execute("""
                    UPDATE orders
                    SET status=?,
                        exchange_order_id=?,
                        filled_quantity=?,
                        average_price=?,
                        fee=?,
                        fee_currency=?,
                        updated_at=?
                    WHERE client_order_id=?
                """, (
                    incoming.value,
                    *values,
                    timestamp(),
                    result.client_order_id
                ))

        return self.get(result.client_order_id)

    def mark_unknown(self, client_order_id):

        with closing(self.connect()) as conn:
            with conn:
                updated = conn.execute("""
                    UPDATE orders
                    SET status='UNKNOWN', updated_at=?
                    WHERE client_order_id=?
                    AND status IN (
                        'PENDING',
                        'ACCEPTED',
                        'PARTIALLY_FILLED',
                        'UNKNOWN'
                    )
                """, (
                    timestamp(),
                    client_order_id
                ))

                if updated.rowcount != 1:
                    raise ValueError(
                        "Order cannot be marked unknown"
                    )

        return self.get(client_order_id)
