# ADR-002: Derivatives Intelligence

Date: 2026-12-13
Author: Esai J. Gamboa
Status: Research implementation pending validation

## Context

Limitless requires derivatives market context beyond
candlestick prices and volume observations.

CoinGlass offers aggregated derivatives intelligence,
but the current additional subscription budget is zero.

## Decision

Use BloFin public market endpoints as the initial
exchange-specific derivatives data provider.

Keep CoinGlass as an optional future provider.

## Confirmed API Capabilities

- Instrument specifications
- Market tickers
- Current open interest
- Current funding rate
- Funding rate history
- Mark and index prices

The tested standalone index and historical open
interest endpoints returned provider code 404.

## Implementation

Independent read-only derivatives collector.

Validate exact instrument identity and supported
linear USDT swap specifications.

Normalize percentage values and preserve raw data.

Record source timestamps and observation timestamps.

Estimate open interest notional using reported base
quantity multiplied by mark price.

Flag stale observations rather than presenting
them as current.

## Rationale

Open interest, funding and mark-index basis provide
additional context for market behavior.

These observations do not independently establish
trade direction or strategy profitability.

## Future Work

- Historical SQLite observation database
- Open interest percentage changes
- Historical funding ingestion
- Periodic collection with rate limits
- Provider health and partial failure handling
- Market-specific frontend intelligence panel
- Optional CoinGlass integration
- Automated validation tests

## Limitations

BloFin observations are exchange-specific.

Open interest notional is an estimate.

Funding schedule validation is not proof of
funding quote freshness.

Current collector writes latest snapshots only.

Historical open interest must be collected over time.

Liquidation data and long-short ratios are not
currently available from the tested endpoints.

No new strategy rules or execution permissions
are introduced by this module.

## Cost

Additional paid API subscriptions: $0.

## Runtime Validation Update

AT-USDT and BTC-USDT successfully collected on
2026-12-13 at approximately 08:53 UTC.

AT contract value: 1.
BTC contract value: 0.001.

Both observations passed initial timestamp freshness
checks and returned consistent contract/base quantities.

## API Distribution

Introduce a read-only market-specific derivatives API.

Endpoint:
GET /api/intelligence/derivatives

Use a provisional 60-second in-memory cache with
a maximum of 100 market entries.

Recalculate freshness when serving cached observations.

Exclude raw provider payloads from frontend responses.

This API does not authorize or submit trades.

## Remaining Limitations

The initial cache serializes collection requests.
Concurrent request handling and rate limiting require
further development before commercial deployment.

API observations are not yet persisted historically.

Automated regression tests remain necessary.

CoinGlass aggregated data remains unavailable.
