from app.execution.trading_config import CONFIG

from decimal import Decimal, ROUND_DOWN

from app.execution.instruments import positive_decimal
from app.execution.allocation import allocate_entry
from app.execution.fills import simulate_fill


D = Decimal

RISK_PER_TRADE = CONFIG.risk_per_trade
MAX_PORTFOLIO_RISK = CONFIG.max_portfolio_risk
DAILY_LOSS_LIMIT = CONFIG.daily_loss_limit
MIN_NET_RR = CONFIG.min_net_rr
MAX_POSITIONS = CONFIG.max_positions
FEE_RATE = CONFIG.fee_rate
EXIT_SLIPPAGE = CONFIG.exit_slippage


def finite_decimal(value):

    number = D(str(value))

    if not number.is_finite():
        raise ValueError("Invalid numeric value")

    return number


def plan_long(
    book,
    instrument,
    stop_loss,
    take_profit,
    balance="1000",
    available_capital="1000",
    open_risk="0",
    daily_realized_pnl="0",
    initial_capital="1000",
    open_positions=0
):

    balance = positive_decimal(balance)
    capital = positive_decimal(available_capital)
    initial = positive_decimal(initial_capital)

    stop = positive_decimal(stop_loss)
    target = positive_decimal(take_profit)

    reserved = finite_decimal(open_risk)
    daily_pnl = finite_decimal(daily_realized_pnl)

    if reserved < 0:
        raise ValueError("Invalid open risk")

    if capital > balance:
        raise ValueError("Capital exceeds account balance")

    if (
        type(open_positions) is not int
        or open_positions < 0
    ):
        raise ValueError("Invalid position count")

    if open_positions >= MAX_POSITIONS:
        raise ValueError("Portfolio capacity reached")

    if not stop < D(str(book.bid)) < D(str(book.ask)) < target:
        raise ValueError("Invalid market structure")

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

    allocation = allocate_entry(
        book,
        instrument,
        capital,
        fee_rate=FEE_RATE
    )

    tick = instrument.tick_size

    stop_fill = (
        stop * (1 - EXIT_SLIPPAGE) / tick
    ).to_integral_value(
        rounding=ROUND_DOWN
    ) * tick

    target_fill = (
        target * (1 - EXIT_SLIPPAGE) / tick
    ).to_integral_value(
        rounding=ROUND_DOWN
    ) * tick

    if stop_fill <= 0:
        raise ValueError("Invalid modeled stop fill")

    lot = instrument.lot_size

    low = int(instrument.min_size / lot)
    high = int(allocation["contracts"] / lot)

    best = None

    while low <= high:

        midpoint = (low + high) // 2
        contracts = D(midpoint) * lot

        fill = simulate_fill(
            book,
            instrument,
            contracts,
            side="BUY",
            fee_rate=FEE_RATE
        )

        quantity = fill.base_quantity

        entry_cost = fill.notional + fill.fee

        stop_notional = quantity * stop_fill
        stop_fee = stop_notional * FEE_RATE

        target_notional = quantity * target_fill
        target_fee = target_notional * FEE_RATE

        estimated_loss = (
            entry_cost
            - stop_notional
            + stop_fee
        )

        estimated_profit = (
            target_notional
            - target_fee
            - entry_cost
        )

        if estimated_loss <= 0:
            raise ValueError("Invalid estimated loss")

        net_rr = estimated_profit / estimated_loss

        qualified = (
            estimated_loss <= risk_budget
            and entry_cost <= capital
            and net_rr >= MIN_NET_RR
        )

        if qualified:

            best = {
                "symbol": book.symbol,
                "direction": "LONG",
                "contracts": contracts,
                "base_quantity": quantity,
                "entry_price": fill.average_price,
                "entry_notional": fill.notional,
                "entry_fee": fill.fee,
                "entry_cost": entry_cost,
                "stop_loss": stop,
                "take_profit": target,
                "modeled_stop_fill": stop_fill,
                "modeled_target_fill": target_fill,
                "risk_budget": risk_budget,
                "estimated_loss": estimated_loss,
                "estimated_profit": estimated_profit,
                "net_reward_risk": net_rr,
                "risk_pct": estimated_loss / balance * 100,
                "portfolio_risk_after": reserved + estimated_loss,
                "daily_risk_remaining": daily_remaining - estimated_loss,
                "entry_slippage_bps": fill.slippage_bps,
                "levels_used": fill.levels_used,
                "exchange_time": book.exchange_time,
                "observed_at": book.observed_at,
                "execution": "PAPER"
            }

            low = midpoint + 1

        else:

            high = midpoint - 1

    if best is None:
        raise ValueError(
            "No contract quantity satisfies risk requirements"
        )

    return best
