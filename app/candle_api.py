import math
import time
import threading

from collections import OrderedDict
from datetime import datetime, timezone
from app.candles import fetch_candles

CACHE_TTL = 30
CACHE_MAX = 256

CACHE = OrderedDict()
LOCK = threading.Lock()


def get_market_candles(symbol, timeframe, limit, *, after=None):
    key = (symbol, timeframe, limit, after)

    with LOCK:
        cached = CACHE.get(key)

        if cached:
            expires_at, payload = cached

            if time.monotonic() < expires_at:
                CACHE.move_to_end(key)
                return {**payload, "cached": True}

            CACHE.pop(key, None)

    if after is None:
        df = fetch_candles(symbol, timeframe, limit)
    else:
        df = fetch_candles(symbol, timeframe, limit, after=after)

    df = (
        df.drop_duplicates(subset=["timestamp"])
        .sort_values("timestamp")
        .tail(limit)
    )

    candles = []

    for row in df.itertuples(index=False):
        values = [
            float(row.open),
            float(row.high),
            float(row.low),
            float(row.close),
            float(row.volume)
        ]

        if not all(math.isfinite(v) for v in values):
            continue

        o, h, l, c, v = values

        if (
            min(o, h, l, c) <= 0
            or h < max(o, l, c)
            or l > min(o, h, c)
            or v < 0
        ):
            continue

        candles.append({
            "time": int(row.timestamp.timestamp()),
            "open": o,
            "high": h,
            "low": l,
            "close": c,
            "volume": v
        })

    payload = {
        "symbol": symbol,
        "timeframe": timeframe,
        "source": "BloFin",
        "completed_only": True,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(candles),
        "candles": candles
    }

    if candles:
        with LOCK:
            CACHE[key] = (
                time.monotonic() + CACHE_TTL,
                payload
            )

            CACHE.move_to_end(key)

            while len(CACHE) > CACHE_MAX:
                CACHE.popitem(last=False)

    return {**payload, "cached": False}
