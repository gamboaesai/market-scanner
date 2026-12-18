import json
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from app.intelligence.quality import assess

ROOT = Path(__file__).resolve().parents[2]
DIRECTORY = ROOT / "data/intelligence"

BASE_URL = "https://api.dexscreener.com"

EVM_CHAINS = {
    "ethereum", "base", "bsc",
    "arbitrum", "polygon"
}


def normalize_address(chain, address):
    if chain in EVM_CHAINS:
        return address.lower()
    return address


def run():
    source = json.loads(
        (DIRECTORY / "identity_candidates.json").read_text()
    )

    candidates = []
    errors = []
    seen = set()

    with httpx.Client(timeout=20) as client:
        for ref in source["references"]:
            chain = ref["chain"]
            address = ref["token_address"]

            try:
                response = client.get(
                    f"{BASE_URL}/token-pairs/v1/{chain}/{address}"
                )

                if response.status_code == 429:
                    errors.append({
                        "symbol": ref["symbol"],
                        "error": "RATE_LIMITED"
                    })
                    break

                response.raise_for_status()
                pairs = response.json()

                if not isinstance(pairs, list):
                    raise ValueError("Unexpected response")

                matched = []

                for pair in pairs:
                    base = pair.get("baseToken") or {}

                    if pair.get("chainId") != chain:
                        continue

                    if normalize_address(
                        chain, base.get("address", "")
                    ) != normalize_address(chain, address):
                        continue

                    pair_address = pair.get("pairAddress")

                    if not pair_address:
                        continue

                    key = (
                        chain,
                        normalize_address(chain, pair_address)
                    )

                    if key in seen:
                        continue

                    seen.add(key)

                    candidate = assess({
                        "symbol": ref["symbol"],
                        "name": ref["name"],
                        "chain": chain,
                        "token_address": address,
                        "pair_address": pair_address,
                        "dex": pair.get("dexId"),
                        "price_usd": pair.get("priceUsd"),
                        "liquidity": pair.get("liquidity"),
                        "volume": pair.get("volume"),
                        "transactions": pair.get("txns"),
                        "price_change": pair.get("priceChange"),
                        "market_cap": pair.get("marketCap"),
                        "fdv": pair.get("fdv"),
                        "url": pair.get("url"),
                        "reference_id": ref["coingecko_id"],
                        "identity_status": "REFERENCE_MATCHED",
                        "identity_verified": False,
                        "exchange_verified": False,
                        "execution_eligible": False,
                        "observed_at": datetime.now(
                            timezone.utc
                        ).isoformat(),
                        "raw_pair": pair
                    })

                    matched.append(candidate)

                candidates.extend(matched)

                passed = sum(
                    c["quality"]["status"] == "SCREEN_PASSED"
                    for c in matched
                )

                print(
                    ref["symbol"],
                    chain,
                    "pairs:", len(matched),
                    "passed:", passed
                )

            except (httpx.HTTPError, ValueError, TypeError) as exc:
                errors.append({
                    "symbol": ref["symbol"],
                    "chain": chain,
                    "error": type(exc).__name__
                })

            time.sleep(0.5)

    output = {
        "module": "ADDRESS_DISCOVERY",
        "version": "0.1.0",
        "mode": "RESEARCH",
        "updated_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "reference_count": len(source["references"]),
        "candidate_count": len(candidates),
        "screen_passed": sum(
            c["quality"]["status"] == "SCREEN_PASSED"
            for c in candidates
        ),
        "errors": errors,
        "candidates": candidates
    }

    path = DIRECTORY / "address_discovery.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(output, indent=2))
    temporary.replace(path)

    print("\n=== ADDRESS DISCOVERY SUMMARY ===")
    print("References:", output["reference_count"])
    print("Pairs:", output["candidate_count"])
    print("Screen passed:", output["screen_passed"])
    print("Errors:", len(errors))
    print("Saved:", path)


if __name__ == "__main__":
    run()
