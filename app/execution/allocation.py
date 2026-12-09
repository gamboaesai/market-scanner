from decimal import Decimal

from app.execution.instruments import positive_decimal
from app.execution.fills import simulate_fill


D = Decimal


def allocate_entry(
    book,
    instrument,
    available_capital,
    fee_rate="0.0006"
):

    capital = positive_decimal(available_capital)

    if book.symbol != instrument.symbol:
        raise ValueError("Instrument mismatch")

    fee_rate = D(str(fee_rate))

    if not fee_rate.is_finite() or not 0 <= fee_rate < 1:
        raise ValueError("Invalid fee rate")

    lot = instrument.lot_size

    available_depth = sum(
        D(str(size))
        for _, size in book.asks
    )

    theoretical_max = (
        capital
        / (
            D(str(book.ask))
            * instrument.contract_value
            * (1 + fee_rate)
        )
    )

    upper_contracts = instrument.round_contracts(
        min(
            theoretical_max,
            available_depth,
            instrument.max_market_size
        )
    )

    low = int(instrument.min_size / lot)
    high = int(upper_contracts / lot)

    best = None

    while low <= high:

        midpoint = (low + high) // 2

        contracts = D(midpoint) * lot

        fill = simulate_fill(
            book,
            instrument,
            contracts,
            side="BUY",
            fee_rate=fee_rate
        )

        total_cost = fill.notional + fill.fee

        if total_cost <= capital:

            best = fill
            low = midpoint + 1

        else:

            high = midpoint - 1

    if best is None:
        raise ValueError(
            "Insufficient capital or displayed liquidity"
        )

    total_cost = best.notional + best.fee

    if total_cost > capital:
        raise RuntimeError("Capital allocation violation")

    return {
        "symbol": book.symbol,
        "capital_limit": capital,
        "contracts": best.contracts,
        "base_quantity": best.base_quantity,
        "entry_notional": best.notional,
        "entry_fee": best.fee,
        "total_cost": total_cost,
        "unused_capital": capital - total_cost,
        "utilization_pct": total_cost / capital * 100,
        "fill": best,
        "execution": "PAPER"
    }
