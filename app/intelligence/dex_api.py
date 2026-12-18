import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException

router = APIRouter()

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data/intelligence/address_discovery.json"

MAX_AGE_SECONDS = 300


def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError, OverflowError):
        return None


@router.get("/api/intelligence/dex")
def dex_intelligence(symbol: str = "PEPE-USDT"):
    symbol = symbol.strip().upper()

    if not re.fullmatch(r"[A-Z0-9]{1,30}-USDT", symbol):
        raise HTTPException(422, "Invalid market symbol")

    base = symbol.removesuffix("-USDT")
    now = datetime.now(timezone.utc)

    try:
        source = json.loads(DATA.read_text())
        updated = datetime.fromisoformat(source["updated_at"])
        age = (now - updated).total_seconds()
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(503, "DEX snapshot unavailable")

    pools = []

    for item in source.get("candidates", []):
        if str(item.get("symbol", "")).upper() != base:
            continue

        if item.get("quality", {}).get("status") != "SCREEN_PASSED":
            continue

        if item.get("identity_status") != "REFERENCE_MATCHED":
            continue

        liquidity = number(
            (item.get("liquidity") or {}).get("usd")
        )

        if liquidity is None or liquidity <= 0:
            continue

        try:
            observed = datetime.fromisoformat(item["observed_at"])
            pool_age = (now - observed).total_seconds()
        except (ValueError, KeyError, TypeError):
            continue

        txns = item.get("transactions") or {}

        pools.append({
            "chain": item.get("chain"),
            "dex": item.get("dex"),
            "token_address": item.get("token_address"),
            "pair_address": item.get("pair_address"),
            "price_usd": number(item.get("price_usd")),
            "liquidity_usd": liquidity,
            "volume_5m": number(
                (item.get("volume") or {}).get("m5")
            ),
            "volume_1h": number(
                (item.get("volume") or {}).get("h1")
            ),
            "volume_24h": number(
                (item.get("volume") or {}).get("h24")
            ),
            "transactions_5m": txns.get("m5"),
            "transactions_1h": txns.get("h1"),
            "price_change": item.get("price_change"),
            "observed_at": observed.isoformat(),
            "age_seconds": round(pool_age, 2),
            "fresh": -5 <= pool_age <= MAX_AGE_SECONDS,
            "identity_status": "REFERENCE_MATCHED",
            "exchange_verified": False,
            "execution_eligible": False
        })

    pools.sort(
        key=lambda pool: pool["liquidity_usd"],
        reverse=True
    )

    fresh = (
        bool(pools)
        and -5 <= age <= MAX_AGE_SECONDS
        and all(pool["fresh"] for pool in pools)
    )

    return {
        "provider": "DEXSCREENER",
        "symbol": symbol,
        "mode": "RESEARCH",
        "status": (
            "NO_MATCH" if not pools
            else "REFERENCE_MATCHED" if fresh
            else "STALE"
        ),
        "identity_verified": False,
        "exchange_verified": False,
        "execution_eligible": False,
        "updated_at": updated.isoformat(),
        "age_seconds": round(age, 2),
        "pool_count": len(pools),
        "source_partial": bool(source.get("errors")),
        "pools": pools[:10],
        "served_at": now.isoformat()
    }
