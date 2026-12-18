import json
import time
from pathlib import Path
from datetime import datetime, timezone

import httpx

ROOT = Path(__file__).resolve().parents[2]
DIRECTORY = ROOT / "data/intelligence"

BASE_URL = "https://api.coingecko.com/api/v3"

REFERENCE_IDS = {
    "PEPE": "pepe",
    "POPCAT": "popcat",
    "GOAT": "goatseus-maximus",
    "BOME": "book-of-meme",
    "MOG": "mog-coin",
    "BONK": "bonk",
    "WIF": "dogwifcoin",
    "BRETT": "brett",
}

CHAIN_MAP = {
    "ethereum": "ethereum",
    "solana": "solana",
    "base": "base",
    "binance-smart-chain": "bsc",
    "arbitrum-one": "arbitrum",
    "polygon-pos": "polygon",
    "ton": "ton",
}


def run():
    references = []
    errors = []

    with httpx.Client(timeout=20) as client:
        for symbol, coin_id in REFERENCE_IDS.items():
            try:
                response = client.get(
                    f"{BASE_URL}/coins/{coin_id}",
                    params={
                        "localization": "false",
                        "tickers": "false",
                        "market_data": "false",
                        "community_data": "false",
                        "developer_data": "false"
                    }
                )

                if response.status_code == 429:
                    print("Rate limit reached. Stopping.")
                    break

                response.raise_for_status()
                data = response.json()

                if data.get("symbol", "").upper() != symbol:
                    raise ValueError("Reference symbol mismatch")

                for platform, address in (
                    data.get("platforms") or {}
                ).items():
                    if not address:
                        continue

                    chain = CHAIN_MAP.get(platform)

                    if not chain:
                        continue

                    references.append({
                        "symbol": symbol,
                        "name": data.get("name"),
                        "coingecko_id": coin_id,
                        "chain": chain,
                        "token_address": address,
                        "reference_source": "COINGECKO",
                        "reference_url": (
                            f"https://www.coingecko.com/en/coins/{coin_id}"
                        ),
                        "identity_status": "REFERENCE_CANDIDATE",
                        "exchange_verified": False,
                        "execution_eligible": False,
                        "observed_at": datetime.now(
                            timezone.utc
                        ).isoformat()
                    })

                    print(symbol, chain, address)

            except (httpx.HTTPError, ValueError) as exc:
                errors.append({
                    "symbol": symbol,
                    "error_type": type(exc).__name__
                })
                print(symbol, "Reference lookup failed")

            time.sleep(3)

    output = {
        "mode": "RESEARCH",
        "references": references,
        "errors": errors,
        "updated_at": datetime.now(
            timezone.utc
        ).isoformat()
    }

    path = DIRECTORY / "identity_candidates.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(output, indent=2))
    temporary.replace(path)

    print("\nReference addresses:", len(references))
    print("Errors:", len(errors))
    print("Saved:", path)


if __name__ == "__main__":
    run()
