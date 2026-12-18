"""
BANK-003 short position risk planner.

Fully collateralized paper research.
No order submission or database mutation.
"""

from decimal import Decimal, ROUND_UP

from app.execution.instruments import positive_decimal
from app.execution.fills import simulate_fill

from app.execution.forward_risk import (
    finite_decimal,
    RISK_PER_TRADE,
    MAX_PORTFOLIO_RISK,
    DAILY_LOSS_LIMIT,
    MIN_NET_RR,
    MAX_POSITIONS,
    FEE_RATE,
    EXIT_SLIPPAGE,
)

D = Decimal


def plan_short(
    book,
    instrument,
    stop_loss,
    take_profit,
    balance="100",
    available_capital="100",
    open_risk="0",
    daily_realized_pnl="0",
    initial_capital="100",
    open_positions=0
):

    balance = positive_decimal(balance)
    capital = positive_decimal(available_capital)
    initial = positive_decimal(initial_capital)

    stop = positive_decimal(stop_loss)
    target = positive_decimal(take_profit)

    reserved = finite_decimal(open_risk)
    daily_pnl = finite_decimal(daily_realized_pnl)

    if book.symbol != instrument.symbol:
        raise ValueError("Instrument mismatch")

    if reserved < 0:
        raise ValueError("Invalid open risk")

    if capital > balance:
        raise ValueError("Capital exceeds account balance")

    if type(open_positions) is not int or open_positions < 0:
        raise ValueError("Invalid position count")

    if open_positions >= MAX_POSITIONS:
        raise ValueError("Portfolio capacity reached")

    bid = positive_decimal(book.bid)
    ask = positive_decimal(book.ask)

    if not target < bid < ask < stop:
        raise ValueError("Invalid short market structure")

    trade_budget = balance * RISK_PER_TRADE

    portfolio_remaining = (
        balance * MAX_PORTFOLIO_RISK - reserved
    )

    daily_remaining = (
        initial * DAILY_LOSS_LIMIT
        + min(daily_pnl, D("0"))
        - reserved
    )

    risk_budget = min(
        trade_budget,
        portfolio_remaining,
        daily_remaining
    )

    if risk_budget <= 0:
        raise ValueError("Risk budget exhausted")

    tick = instrument.tick_size

    stop_fill = (
        stop * (1 + EXIT_SLIPPAGE) / tick
    ).to_integral_value(
        rounding=ROUND_UP
    ) * tick

    target_fill = (
        target * (1 + EXIT_SLIPPAGE) / tick
    ).to_integral_value(
        rounding=ROUND_UP
    ) * tick

    if not 0 < target_fill < bid < stop_fill:
        raise ValueError("Invalid modeled exit prices")

    lot = instrument.lot_size

    available_depth = sum(
        positive_decimal(size)
        for _, size in book.bids
    )

    upper_contracts = instrument.round_contracts(
        min(
            available_depth,
            instrument.max_market_size
        )
    )

    low = int(
        (instrument.min_size / lot)
        .to_integral_value(rounding=ROUND_UP)
    )

    high = int(upper_contracts / lot)

    best = None

    while low <= high:

        midpoint = (low + high) // 2

        contracts = D(midpoint) * lot

        fill = simulate_fill(
            book,
            instrument,
            contracts,
            side="SELL",
            fee_rate=FEE_RATE
        )

        quantity = fill.base_quantity

        collateral = fill.notional + fill.fee

        stop_notional = quantity * stop_fill
        stop_fee = stop_notional * FEE_RATE

        target_notional = quantity * target_fill
        target_fee = target_notional * FEE_RATE

        estimated_loss = (
            stop_notional
            + stop_fee
            - fill.notional
            + fill.fee
        )

        estimated_profit = (
            fill.notional
            - fill.fee
            - target_notional
            - target_fee
        )

        if estimated_loss <= 0:
            raise ValueError("Invalid estimated loss")

        net_rr = estimated_profit / estimated_loss

        qualified = (
            fill.average_price > target_fill
            and estimated_loss <= risk_budget
            and collateral <= capital
            and net_rr >= MIN_NET_RR
        )

        if qualified:

            best = {
                "strategy": "BANK-003",
                "symbol": book.symbol,
                "direction": "SHORT",
                "contracts": contracts,
                "base_quantity": quantity,
                "entry_price": fill.average_price,
                "entry_notional": fill.notional,
                "entry_fee": fill.fee,
                "reserved_capital": collateral,
                "stop_loss": stop,
                "take_profit": target,
                "modeled_stop_fill": stop_fill,
                "modeled_target_fill": target_fill,
                "risk_budget": risk_budget,
                "estimated_loss": estimated_loss,
                "estimated_profit": estimated_profit,
                "net_reward_risk": net_rr,
                "risk_pct": estimated_loss / balance * 100,
                "portfolio_risk_after": (
                    reserved + estimated_loss
                ),
                "daily_risk_remaining": (
                    daily_remaining - estimated_loss
                ),
                "entry_slippage_bps": fill.slippage_bps,
                "levels_used": fill.levels_used,
                "exchange_time": book.exchange_time,
                "observed_at": book.observed_at,
                "execution": "PAPER",
                "execution_ready": False,
                "leverage": 1
            }

            low = midpoint + 1

        else:

            high = midpoint - 1

    if best is None:
        raise ValueError(
            "No short quantity satisfies risk requirements"
        )

    return best
