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
    version="0.7.0"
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
        "version": "0.7.0",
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
