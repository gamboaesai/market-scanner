from dataclasses import dataclass, asdict
from decimal import Decimal

from app.execution.instruments import positive_decimal


@dataclass(frozen=True)
class SimulatedFill:

    symbol: str
    side: str
    contracts: Decimal
    base_quantity: Decimal
    average_price: Decimal
    best_price: Decimal
    worst_price: Decimal
    notional: Decimal
    fee: Decimal
    slippage_bps: Decimal
    levels_used: int
    exchange_time: str
    observed_at: str

    def to_dict(self):

        return {
            key: str(value)
            if isinstance(value, Decimal)
            else value
            for key, value in asdict(self).items()
        }


def simulate_fill(
    book,
    instrument,
    contracts,
    side="BUY",
    fee_rate="0.0006"
):

    if book.symbol != instrument.symbol:
        raise ValueError("Instrument mismatch")

    if side not in ("BUY", "SELL"):
        raise ValueError("Invalid execution side")

    contracts = positive_decimal(contracts)

    if instrument.round_contracts(contracts) != contracts:
        raise ValueError("Invalid contract increment or size")

    fee_rate = Decimal(str(fee_rate))

    if not fee_rate.is_finite() or not 0 <= fee_rate < 1:
        raise ValueError("Invalid fee rate")

    levels = book.asks if side == "BUY" else book.bids

    remaining = contracts
    notional = Decimal("0")
    levels_used = 0
    worst_price = None

    best_price = positive_decimal(levels[0][0])

    for raw_price, raw_size in levels:

        price = positive_decimal(raw_price)
        size = positive_decimal(raw_size)

        consumed = min(remaining, size)

        quantity = instrument.base_quantity(consumed)

        notional += quantity * price

        remaining -= consumed

        levels_used += 1
        worst_price = price

        if remaining == 0:
            break

    if remaining > 0:
        raise ValueError(
            "Insufficient displayed liquidity"
        )

    quantity = instrument.base_quantity(contracts)

    average_price = notional / quantity

    if side == "BUY":
        slippage = (
            average_price / best_price - 1
        ) * 10000
    else:
        slippage = (
            1 - average_price / best_price
        ) * 10000

    return SimulatedFill(
        symbol=book.symbol,
        side=side,
        contracts=contracts,
        base_quantity=quantity,
        average_price=average_price,
        best_price=best_price,
        worst_price=worst_price,
        notional=notional,
        fee=notional * fee_rate,
        slippage_bps=slippage,
        levels_used=levels_used,
        exchange_time=book.exchange_time,
        observed_at=book.observed_at
    )
