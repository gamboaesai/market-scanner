from pathlib import Path
from datetime import datetime, timezone

import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"
DATA = ROOT / "data" / "confluence.csv"

app = FastAPI(
    title="Market Scanner",
    description="Cryptocurrency Market Intelligence Engine",
    version="0.14.0"
)

app.mount(
    "/static",
    StaticFiles(directory=STATIC),
    name="static"
)


@app.get("/")
def dashboard():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    return {
        "status": "healthy",
        "version": "0.14.0",
        "scan_available": DATA.exists()
    }


@app.get("/api/confluence")
def confluence():
    if not DATA.exists():
        raise HTTPException(
            status_code=404,
            detail="Run the confluence scanner first"
        )

    try:
        df = pd.read_csv(DATA)

        updated = datetime.fromtimestamp(
            DATA.stat().st_mtime,
            tz=timezone.utc
        )

        return {
            "updated_at": updated.isoformat(),
            "markets": len(df),
            "results": df.to_dict(orient="records")
        }

    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Unable to read scan results"
        ) from exc


@app.get("/api/momentum")
def momentum():
    path = ROOT / "data" / "momentum.csv"

    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail="Momentum data not available"
        )

    try:
        df = pd.read_csv(path)
        current = pd.read_csv(DATA)

        df = df[df["symbol"].isin(current["symbol"])]

        updated = datetime.fromtimestamp(
            path.stat().st_mtime,
            tz=timezone.utc
        )

        return {
            "updated_at": updated.isoformat(),
            "markets": len(df),
            "results": df.to_dict(orient="records")
        }

    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Unable to read momentum results"
        ) from exc


@app.get("/api/volume")
def volume_intelligence():
    path = ROOT / "data" / "volume_intelligence.csv"

    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail="Volume intelligence unavailable"
        )

    try:
        df = pd.read_csv(path)

        updated = datetime.fromtimestamp(
            path.stat().st_mtime,
            tz=timezone.utc
        )

        return {
            "updated_at": updated.isoformat(),
            "observations": len(df),
            "events": df["volume_event"].value_counts().to_dict(),
            "results": df.astype(object).where(
                pd.notna(df), None
            ).to_dict(orient="records")
        }

    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Unable to read volume intelligence"
        ) from exc


@app.get("/api/backtests")
def get_backtests():

    path = ROOT / "data" / "experiments" / "leaderboard.csv"

    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail="No backtest results available"
        )

    try:

        df = pd.read_csv(path)

        eligible = df[df["trades"] >= 20]

        profitable = df[df["net_pnl"] > 0]

        qualified = eligible[eligible["net_pnl"] > 0]

        ranked = df.sort_values(
            "net_pnl", ascending=False
        )

        return {
            "status": "exploratory",
            "experiments": len(df),
            "profitable": len(profitable),
            "qualified_profitable": len(qualified),
            "markets": int(df["symbol"].nunique()),
            "minimum_trades": 20,
            "best_return": (
                float(eligible["return_pct"].max())
                if not eligible.empty else None
            ),
            "results": ranked.astype(object).where(
                pd.notna(ranked), None
            ).to_dict(orient="records")
        }

    except Exception as exc:

        raise HTTPException(
            status_code=503,
            detail=str(exc)
        )


@app.get("/api/scanner/status")
def get_scanner_status():
    from app.telemetry import scanner_status

    return scanner_status()



@app.get("/api/candles")
def get_candles(
    symbol: str = "BTC-USDT",
    timeframe: str = "5m",
    limit: int = 100,
    after: int | None = None
):
    import re
    from app.candle_api import get_market_candles

    symbol = symbol.strip().upper()

    if not re.fullmatch(r"[A-Z0-9]{1,30}-USDT", symbol):
        raise HTTPException(
            status_code=400,
            detail="Invalid USDT market symbol"
        )

    if timeframe not in ["1m", "5m", "15m", "1H", "4H", "1D", "1W"]:
        raise HTTPException(
            status_code=400,
            detail="Unsupported timeframe"
        )

    if not 1 <= limit <= 100:
        raise HTTPException(
            status_code=400,
            detail="Limit must be between 1 and 100"
        )

    if after is not None:
        import time

        if not 0 < after <= int(time.time() * 1000):
            raise HTTPException(
                status_code=400,
                detail="Invalid historical timestamp"
            )

    try:
        if after is None:
            return get_market_candles(
                symbol, timeframe, limit
            )

        return get_market_candles(
            symbol, timeframe, limit, after=after
        )

    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail="Unable to retrieve exchange candles"
        ) from exc


# Limitless paper execution API
from app.execution.api import router as execution_router

app.include_router(execution_router)


from app.execution.forward_api import router as forward_router

app.include_router(forward_router)


@app.get("/api/execution/v2/config")
def execution_configuration():
    from dataclasses import asdict
    from decimal import Decimal
    from app.execution.trading_config import CONFIG

    settings = {
        key: str(value) if isinstance(value, Decimal) else value
        for key, value in asdict(CONFIG).items()
    }

    return {
        "execution": "PAPER",
        "execution_version": "0.2.0",
        "editable": False,
        "live_enabled": False,
        "configuration": settings
    }


from app.strategy_api import router as strategy_router

app.include_router(strategy_router)


from app.intelligence.api import router as intelligence_router

app.include_router(intelligence_router)

# SIMMER research-only snapshot API
from app.simmer.api import router as simmer_router
app.include_router(simmer_router)
