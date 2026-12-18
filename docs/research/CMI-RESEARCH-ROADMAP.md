# Cross-Market Intelligence Research Roadmap

Date: 2026-12-13
Project: Limitless
Status: Experimental

## Research Philosophy

Collect evidence before modifying strategy rules.
Treat market relationships as hypotheses rather
than established predictive signals.

## Research Hypotheses

### H001: Cross-Market Momentum

Investigate whether decentralized market momentum
precedes centralized exchange momentum.

### H002: Liquidity Expansion

Investigate whether changes in DEX liquidity provide
useful information about subsequent market activity.

### H003: Transaction Imbalance

Investigate relationships between transaction counts,
trade sizes, dollar flows and future price movements.

### H004: Derivatives Positioning

Investigate whether open interest and funding changes
improve the interpretation of technical breakouts.

### H005: Liquidation-Driven Expansion

Investigate whether observed liquidation events
distinguish forced position closure from sustained
momentum.

### H006: Capital Rotation

Investigate whether synchronized observations across
assets reveal measurable capital rotation patterns.

### H007: Strategy Enrichment

Test whether additional intelligence improves
BANK-001 or BANK-002 out-of-sample performance
after fees, slippage and realistic execution costs.

## Implementation Roadmap

- [x] BloFin instrument discovery
- [x] DEX Screener discovery
- [x] Initial cross-market snapshot
- [x] Preliminary quality screening
- [ ] Automated quality regression tests
- [ ] Reference token identity resolution
- [ ] Exchange underlying asset verification
- [ ] Contract price normalization
- [ ] Persistent SQLite research database
- [ ] Scheduled DEX market observations
- [ ] Public derivatives data collection
- [ ] Optional free Birdeye integration
- [ ] Provider health and rate-limit monitoring
- [ ] Cross-market intelligence API
- [ ] Limitless intelligence dashboard
- [ ] Historical research and hypothesis testing
- [ ] Out-of-sample strategy validation

## Future Integrations

CoinGlass:
Deferred until API access is financially justified.

Birdeye:
Experiment with free access where available.

Neither provider is required for core functionality.

## Research Controls

All experimental signals remain research-only.
No automatic strategy changes.
No live order submission.
No profitability claims without supporting evidence.

