import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]

BLOFIN = "https://openapi.blofin.com"
DEXSCREENER = "https://api.dexscreener.com"

WATCHLIST = [
    "MOG",
    "PEPE",
    "BONK",
    "WIF",
    "POPCAT",
    "PUMP",
    "BANK",
    "EVAA",
    "BRETT",
    "FARTCOIN",
    "PNUT",
    "GOAT",
    "TURBO",
    "SPX",
    "BOME",
]


def discover():
    results = []
    errors = []

    with httpx.Client(timeout=20) as client:
        response = client.get(
            f"{BLOFIN}/api/v1/market/instruments"
        )
        response.raise_for_status()
        payload = response.json()

        if str(payload.get("code")) != "0":
            raise RuntimeError("BloFin instrument lookup failed")

        instruments = payload["data"]

        print("BloFin instruments:", len(instruments))

        for symbol in WATCHLIST:
            matches = [
                item["instId"]
                for item in instruments
                if item["instId"].endswith("-USDT")
                and re.sub(
                    r"^\d+", "",
                    item["instId"].split("-")[0]
                ) == symbol
            ]

            if not matches:
                print(f"{symbol}: No BloFin candidate")
                continue

            try:
                response = client.get(
                    f"{DEXSCREENER}/latest/dex/search",
                    params={"q": symbol}
                )
                response.raise_for_status()

                pairs = [
                    pair
                    for pair in response.json().get("pairs") or []
                    if pair.get("baseToken", {}).get(
                        "symbol", ""
                    ).upper() == symbol
                ]

                pairs.sort(
                    key=lambda p: (
                        p.get("liquidity") or {}
                    ).get("usd") or 0,
                    reverse=True
                )

                seen = set()
                candidates = []

                for pair in pairs:
                    token = pair["baseToken"]
                    chain = pair.get("chainId")
                    address = token["address"]
                    identity = (chain, address)

                    if identity in seen:
                        continue

                    seen.add(identity)

                    candidates.append({
                        "symbol": symbol,
                        "name": token.get("name"),
                        "chain": chain,
                        "token_address": address,
                        "pair_address": pair.get("pairAddress"),
                        "dex": pair.get("dexId"),
                        "blofin_candidates": matches,
                        "price_usd": pair.get("priceUsd"),
                        "liquidity": pair.get("liquidity"),
                        "volume": pair.get("volume"),
                        "transactions": pair.get("txns"),
                        "price_change": pair.get("priceChange"),
                        "market_cap": pair.get("marketCap"),
                        "fdv": pair.get("fdv"),
                        "url": pair.get("url"),
                        "identity_verified": False,
                        "observed_at": datetime.now(
                            timezone.utc
                        ).isoformat()
                    })

                    if len(candidates) >= 3:
                        break

                results.extend(candidates)

                print(
                    f"{symbol}: "
                    f"{len(matches)} exchange matches | "
                    f"{len(candidates)} token candidates"
                )

            except (httpx.HTTPError, ValueError, KeyError) as exc:
                errors.append({
                    "symbol": symbol,
                    "error_type": type(exc).__name__
                })
                print(f"{symbol}: Lookup failed")

            time.sleep(0.4)

    output = {
        "module": "CROSS_MARKET_INTELLIGENCE",
        "version": "0.1.0",
        "mode": "RESEARCH",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "candidate_count": len(results),
        "errors": errors,
        "candidates": results
    }

    path = ROOT / "data/intelligence/discovery.json"
    temporary = path.with_suffix(".tmp")

    temporary.write_text(json.dumps(output, indent=2))
    temporary.replace(path)

    print("\nCandidates discovered:", len(results))
    print("Lookup errors:", len(errors))
    print("Saved:", path)


if __name__ == "__main__":
    discover()
