import logging
import sqlite3

from fastapi import APIRouter, HTTPException

from app.execution.analytics import performance_report

router = APIRouter(
    prefix="/api/execution",
    tags=["Paper Trading"]
)

logger = logging.getLogger(__name__)


def get_report():
    try:
        return performance_report()
    except (sqlite3.Error, TypeError, ValueError):
        logger.exception("Execution database unavailable")
        raise HTTPException(
            status_code=503,
            detail="Execution data unavailable"
        )


@router.get("/performance")
def performance():
    return get_report()


@router.get("/portfolio")
def portfolio():
    report = get_report()
    account = report["account"]
    positions = report["open_positions"]

    allocated = sum(
        p["notional"] + p["entry_fee"]
        for p in positions
    )

    return {
        "execution": "PAPER",
        "updated_at": report["updated_at"],
        "account": account,
        "open_positions": len(positions),
        "allocated_capital": allocated,
        "available_capital": (
            account["balance"] - allocated
        ),
        "open_risk": sum(
            p["risk_usdt"] for p in positions
        ),
        "signal_status": report["signal_status"]
    }


@router.get("/trades")
def trades():
    report = get_report()

    return {
        "execution": "PAPER",
        "updated_at": report["updated_at"],
        "open_positions": report["open_positions"],
        "closed_trades": report["trade_history"]
    }


@router.get("/equity")
def equity():
    from app.execution.equity import equity_report

    try:
        return equity_report()
    except (sqlite3.Error, TypeError, ValueError):
        logger.exception("Equity valuation unavailable")
        raise HTTPException(
            status_code=503,
            detail="Equity valuation unavailable"
        )
