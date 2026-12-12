from decimal import Decimal
from dataclasses import dataclass


@dataclass(frozen=True)
class TradingConfig:
    strategy_id: str = "BANK-001"
    execution_mode: str = "PAPER"

    risk_per_trade: Decimal = Decimal("0.005")
    max_portfolio_risk: Decimal = Decimal("0.01")
    daily_loss_limit: Decimal = Decimal("0.02")

    max_positions: int = 2
    max_hold_minutes: int = 45
    min_net_rr: Decimal = Decimal("2")

    fee_rate: Decimal = Decimal("0.0006")
    exit_slippage: Decimal = Decimal("0.0005")


CONFIG = TradingConfig()
