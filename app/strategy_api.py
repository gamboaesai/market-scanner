import logging
import re

from fastapi import APIRouter, HTTPException

from app.execution.scan import registry
from app.execution.bearish_signals import evaluate_bearish_market

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/api/strategy/list")
def list_strategies():
    return {
        "execution": "PAPER",
        "strategies": [
            {
                "strategy_id": strategy.strategy_id,
                "name": strategy.name,
                "direction": strategy.direction
            }
            for strategy in registry.all()
        ] + [{
            "strategy_id": "BANK-003",
            "name": "Bearish Momentum Breakdown",
            "direction": "SHORT",
            "research_only": True
        }]
    }


@router.get("/api/strategy/evaluate")
def evaluate_strategy(
    symbol: str,
    strategy_id: str = "BANK-001"
):
    symbol = symbol.strip().upper().replace("/", "-")

    if not re.fullmatch(r"[A-Z0-9]{1,30}-USDT", symbol):
        raise HTTPException(
            status_code=422,
            detail="Invalid market symbol"
        )

    try:
        if strategy_id != "BANK-003":
            registry.get(strategy_id)
    except KeyError:
        raise HTTPException(
            status_code=404,
            detail="Unsupported strategy"
        )

    try:
        if strategy_id == "BANK-003":
            result = evaluate_bearish_market(symbol)
        else:
            result = registry.evaluate(strategy_id, symbol)

        if strategy_id == "BANK-003":
            trade = result.get("trade", {})
            result = {
                **result,
                "research_only": True,
                "stop_loss": trade.get("stop_loss"),
                "take_profit": trade.get("take_profit"),
                "gross_reward_risk": trade.get("gross_reward_risk")
            }

        checks = result["checks"]

        return {
            **result,
            "confirmations": sum(checks.values()),
            "total_checks": len(checks),
            "evaluation_only": True
        }

    except Exception:
        logger.exception("Strategy evaluation failed")

        raise HTTPException(
            status_code=503,
            detail="Strategy evaluation unavailable"
        )
