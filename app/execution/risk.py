import math


def calculate_trade(
    entry,
    stop,
    target,
    equity=1000.0,
    risk_pct=0.005,
    fee=0.0006,
    slippage=0.0005,
    min_rr=2.0
):
    values = [
        entry, stop, target, equity,
        risk_pct, fee, slippage, min_rr
    ]

    if not all(math.isfinite(v) for v in values):
        raise ValueError("Invalid numeric input")

    if not 0 < stop < entry < target:
        raise ValueError("Invalid long trade structure")

    if equity <= 0 or not 0 < risk_pct <= 0.01:
        raise ValueError("Invalid risk configuration")

    if not 0 <= fee < 1 or not 0 <= slippage < 1:
        raise ValueError("Invalid trading costs")

    if min_rr <= 0:
        raise ValueError("Invalid reward-risk threshold")

    entry_fill = entry * (1 + slippage)
    stop_fill = stop * (1 - slippage)
    target_fill = target * (1 - slippage)

    risk_budget = equity * risk_pct

    loss_per_unit = (
        entry_fill - stop_fill
        + fee * (entry_fill + stop_fill)
    )

    profit_per_unit = (
        target_fill - entry_fill
        - fee * (entry_fill + target_fill)
    )

    quantity = min(
        risk_budget / loss_per_unit,
        equity / (entry_fill * (1 + fee))
    )

    estimated_loss = quantity * loss_per_unit
    estimated_profit = quantity * profit_per_unit

    net_rr = profit_per_unit / loss_per_unit

    return {
        "direction": "LONG",
        "entry": entry,
        "stop_loss": stop,
        "take_profit": target,
        "estimated_entry_fill": entry_fill,
        "quantity": quantity,
        "notional_usdt": quantity * entry_fill,
        "risk_budget_usdt": risk_budget,
        "estimated_loss_usdt": estimated_loss,
        "estimated_profit_usdt": estimated_profit,
        "gross_reward_risk": (
            (target - entry) / (entry - stop)
        ),
        "net_reward_risk": net_rr,
        "qualified": net_rr >= min_rr,
        "execution": "PAPER"
    }


if __name__ == "__main__":
    import json

    result = calculate_trade(
        entry=0.050,
        stop=0.048,
        target=0.056
    )

    print("LIMITLESS | RISK ENGINE v0.1")
    print("=" * 50)
    print(json.dumps(result, indent=2))
