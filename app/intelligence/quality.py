import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def assess(candidate):
    liquidity = (
        candidate.get("liquidity") or {}
    ).get("usd")

    volume = (
        candidate.get("volume") or {}
    ).get("h24")

    transactions = (
        candidate.get("transactions") or {}
    ).get("h1") or {}

    buys = transactions.get("buys")
    sells = transactions.get("sells")

    flags = []

    if liquidity is None or liquidity <= 0:
        flags.append("MISSING_LIQUIDITY")
    elif liquidity < 25000:
        flags.append("LOW_LIQUIDITY")

    if volume is None:
        flags.append("MISSING_VOLUME")
    elif volume < 1000:
        flags.append("LOW_VOLUME")

    turnover = (
        volume / liquidity
        if liquidity and liquidity > 0
        and volume is not None
        else None
    )

    if turnover is not None and turnover < 0.001:
        flags.append("LOW_LIQUIDITY_TURNOVER")

    total = (
        buys + sells
        if buys is not None and sells is not None
        else None
    )

    if total is None:
        flags.append("MISSING_TRANSACTIONS")
    elif total == 0:
        flags.append("INACTIVE_1H")

    buy_ratio = (
        buys / total
        if total is not None and total > 0
        else None
    )

    return {
        **candidate,
        "quality": {
            "flags": flags,
            "status": (
                "REVIEW_REQUIRED"
                if flags else "SCREEN_PASSED"
            ),
            "turnover_24h": turnover,
            "transactions_1h": total,
            "buy_ratio_1h": buy_ratio,
            "identity_verified": False,
            "execution_eligible": False
        }
    }


def run():
    directory = ROOT / "data/intelligence"

    source = json.loads(
        (directory / "discovery.json").read_text()
    )

    assessed = [
        assess(c) for c in source["candidates"]
    ]

    passed = [
        c for c in assessed
        if c["quality"]["status"] == "SCREEN_PASSED"
    ]

    print("=== DATA QUALITY ASSESSMENT ===")
    print("Candidates:", len(assessed))
    print("Screen passed:", len(passed))
    print("Review required:", len(assessed) - len(passed))

    print("\n=== PROMISING CANDIDATES ===")

    for c in passed:
        print(
            c["symbol"],
            c["chain"],
            c["token_address"],
            "turnover:",
            round(c["quality"]["turnover_24h"] * 100, 3),
            "%"
        )

    print("\n=== FLAGGED CANDIDATES ===")

    for c in assessed:
        if c["quality"]["flags"]:
            print(
                c["symbol"],
                c["chain"],
                ",".join(c["quality"]["flags"])
            )

    output = {
        "mode": "RESEARCH",
        "source_updated_at": source["updated_at"],
        "total": len(assessed),
        "screen_passed": len(passed),
        "review_required": len(assessed) - len(passed),
        "candidates": assessed
    }

    path = directory / "quality.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(output, indent=2))
    temporary.replace(path)

    print("\nSaved:", path)


if __name__ == "__main__":
    run()
