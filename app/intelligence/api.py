import logging
import re
import time
from copy import deepcopy
from datetime import datetime, timezone
from threading import Lock

from fastapi import APIRouter, HTTPException

from app.intelligence.derivatives import collect

router = APIRouter()
logger = logging.getLogger(__name__)

CACHE_TTL = 60
MAX_CACHE_SIZE = 100

_cache = {}
_lock = Lock()


def public_snapshot(result):
    payload = deepcopy({
        key: value
        for key, value in result.items()
        if key != "raw"
    })

    now = datetime.now(timezone.utc)

    for key in ["ticker", "open_interest", "mark_price"]:
        item = payload["freshness"][key]

        source = datetime.fromisoformat(
            item["source_time"]
        )

        age = (now - source).total_seconds()

        item["age_seconds"] = round(age, 3)
        item["fresh"] = -5 <= age <= 180

    funding_time = datetime.fromisoformat(
        payload["metrics"]["next_funding_time"]
    )

    payload["freshness"]["funding_schedule_valid"] = (
        funding_time > now
    )

    fresh = all([
        payload["freshness"]["ticker"]["fresh"],
        payload["freshness"]["open_interest"]["fresh"],
        payload["freshness"]["mark_price"]["fresh"],
        payload["freshness"]["funding_schedule_valid"]
    ])

    payload["status"] = (
        "AVAILABLE" if fresh else "STALE"
    )

    payload["served_at"] = now.isoformat()

    return payload


@router.get("/api/intelligence/derivatives")
def derivatives(symbol: str = "BTC-USDT"):
    symbol = symbol.strip().upper()

    if not re.fullmatch(r"[A-Z0-9]{1,30}-USDT", symbol):
        raise HTTPException(
            status_code=422,
            detail="Invalid market symbol"
        )

    with _lock:
        now = time.monotonic()
        cached = _cache.get(symbol)

        if cached and now - cached[0] < CACHE_TTL:
            payload = public_snapshot(cached[1])

            if payload["status"] == "AVAILABLE":
                payload["cached"] = True
                return payload

        try:
            result = collect(symbol)

        except Exception:
            logger.exception(
                "Derivatives collection failed for %s",
                symbol
            )

            raise HTTPException(
                status_code=503,
                detail="Derivatives intelligence unavailable"
            )

        if len(_cache) >= MAX_CACHE_SIZE:
            oldest = min(
                _cache,
                key=lambda key: _cache[key][0]
            )
            _cache.pop(oldest, None)

        _cache[symbol] = (
            time.monotonic(),
            result
        )

        payload = public_snapshot(result)
        payload["cached"] = False

        return payload

from app.intelligence.dex_api import router as dex_router
router.include_router(dex_router)
