# ADR-001: Cross-Market Intelligence Architecture

Date: 2026-12-13
Project: Limitless / Market Scanner
Author: Esai J. Gamboa
Status: Accepted for research implementation
Version: 0.1.0

## Context

Limitless initially focused on centralized exchange
market data, technical analysis, quantitative strategy
evaluation, risk management and paper execution.

Technical indicators alone provide limited visibility
into on-chain activity, global derivatives positioning,
liquidity migration and capital rotation.

The project will therefore introduce an independent
Cross-Market Intelligence (CMI) research subsystem.

## Objectives

- Combine centralized and decentralized market data.
- Resolve token identities using blockchain addresses.
- Detect unreliable or inactive market data.
- Build a proprietary historical research dataset.
- Investigate relationships between on-chain activity
  and centralized exchange price movements.
- Research derivatives positioning and liquidations.
- Preserve existing strategy and execution safeguards.

## Provider Decisions

### BloFin

Purpose:
Exchange-specific market intelligence.

Data:
- Instrument listings
- OHLCV
- Order books
- Funding rates
- Open interest, where available

Rationale:
Provides continuity with the existing market scanner
and paper execution research environment.

Live execution remains disabled.

### DEX Screener

Purpose:
Decentralized market discovery and activity monitoring.

Data:
- Token and pair addresses
- Prices
- Liquidity
- Trading volume
- Transaction counts
- Price changes
- Market capitalization and FDV, when available

Rationale:
Provides visibility into on-chain markets that is
not available from centralized exchange candles alone.

Status:
Initial discovery integration operational.

### CoinGecko

Purpose:
Reference asset metadata and identity resolution.

Rationale:
Ticker symbols are not unique identifiers.
Blockchain and contract address metadata provide
a stronger foundation for cross-market matching.

CoinGecko metadata is reference evidence, not
independent proof of exchange instrument identity.

Status:
Identity resolution implementation pending validation.

### Birdeye

Purpose:
Advanced on-chain research.

Potential data:
- Historical OHLCV
- Transaction-level activity
- Unique traders
- Large transactions
- Holder concentration
- Wallet behavior

Rationale:
Transaction counts alone cannot establish the
direction or magnitude of net capital flows.

Status:
Optional experimental integration.

Constraint:
Use free access only where available.
No paid subscription authorized.

### CoinGlass

Purpose:
Aggregated derivatives market intelligence.

Potential data:
- Open interest
- Funding rates
- Liquidations
- Long/short ratios
- Taker volume
- Estimated liquidation zones

Rationale:
Technical breakouts may occur under different
derivatives positioning and leverage conditions.

Status:
Paid API integration deferred.

Alternative:
Investigate public exchange market data endpoints
to construct an independent derivatives dataset.

This alternative will not reproduce proprietary
CoinGlass models or complete historical coverage.

## Initial Discovery Results

Observed: 2026-12-13

BloFin instruments returned: 522
Target watchlist symbols: 15
Symbols with exchange candidates: 15
DEX token candidates: 45
API lookup errors: 0

Quality screening:
- Passed preliminary screening: 6
- Required further review: 39
- Flagged percentage: 86.67%

No token identities were fully verified.

## Important Findings

1. Multiple unrelated tokens can share a ticker.
2. High reported liquidity does not guarantee quality.
3. Some pools reported hundreds of millions of
   dollars in liquidity with negligible volume.
4. Two different GOAT assets passed the quality screen.
5. Transaction counts do not measure dollar flows.
6. Exchange contract price multipliers require
   explicit normalization.
7. Missing observations must remain distinct from zero.

## Preliminary Quality Rules

- Minimum liquidity: USD 25,000
- Minimum 24-hour volume: USD 1,000
- Minimum volume/liquidity ratio: 0.001
- At least one transaction during the preceding hour

These are experimental screening thresholds.
They are not validated trading criteria.

Passing the screen does not establish token identity,
liquidity authenticity or execution eligibility.

## Architectural Constraints

- Additional API subscription budget: USD 0.
- Paid providers must remain optional.
- Provider failures must not interrupt execution.
- Preserve raw source observations and timestamps.
- Store normalized values separately from raw values.
- Do not match assets using ticker symbols alone.
- Do not expose API credentials in source control.
- Do not modify BANK strategy rules without testing.
- Keep experimental intelligence research-only.
- No live trading authorization is granted.

## Consequences

Benefits:
- Broader market visibility.
- Independent historical research.
- Reduced dependency on individual data providers.
- More testable strategy hypotheses.

Costs and risks:
- Increased storage requirements.
- API rate limits and availability.
- Incorrect token identity resolution.
- Inconsistent market data definitions.
- Timestamp synchronization challenges.
- Potential licensing restrictions.
- Increased system complexity.

## Success Criteria

- Verified asset mappings.
- Repeatable market observations.
- Persistent historical storage.
- Explicit missing-data handling.
- Provider health monitoring.
- Reproducible research results.
- No interference with existing paper execution.


## Implementation Update: Reference-Based Discovery

Date: 2026-12-13

CoinGecko returned 13 reference addresses across six
assets before encountering an HTTP 429 rate limit.

The initial identity module reported zero errors,
but the rate limit prevented complete coverage.
WIF and BRETT remain pending.

PEPE, POPCAT, GOAT and BOME contained candidates
matching retrieved reference addresses.

The original MOG and BONK candidates did not match
their retrieved reference addresses.

Two distinct GOAT tokens passed preliminary quality
screening, demonstrating that activity screening
cannot substitute for identity resolution.

Decision:
Replace ticker-first discovery for known assets
with reference-address-based discovery.

Rationale:
Reduce symbol collisions and prevent unrelated
assets from contaminating cross-market research.

Implementation:
app/intelligence/address_discovery.py

Design considerations:
- Preserve case-sensitive Solana addresses.
- Normalize EVM addresses for comparison.
- Preserve original provider pair payloads.
- Deduplicate blockchain and pair addresses.
- Keep exchange identity verification separate.
- Reuse cached reference metadata to reduce API calls.

Limitations:
- Reference metadata is not definitive verification.
- Free API access may be rate-limited.
- Quote-side pools are currently excluded.
- No execution eligibility is granted.
- Automated regression tests remain pending.

Validation:
Address-based discovery implementation awaits
runtime verification and regression testing.

