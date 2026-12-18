# SIMMER v0.2 — On-demand market lifecycle intelligence

Confirmed baseline 2026-12-15 21:57 PST: 12 automatic SIMMER markets and six DEX reference markets collected with no reported errors. The PEPE snapshot traversed the frontend proxy, returned 10 displayed pools, five screening passes and no source-partial flag. It remained exchange-unverified, research-only. This confirms collection/transport, not predictive validity.

## Added
- A selected market's Analyze market button, including markets outside the automatic 12-market watchlist.
- POST /api/simmer/market with JSON symbol starts at most one bounded research job per local API process. GET /api/simmer/market?symbol=... returns progress/result; GET never contacts the provider.
- Public BloFin exact instrument lookup, only supported live linear USDT swaps, 5m completed candle collection using existing cache, 24h/72h structure and BANK/EDEN comparisons. No partial-bar inference or filling absent candles.
- Instrument metadata: listing date, asset class, live state, API permission and scheduled offline time from the exchange. A live reduce-only instrument remains researchable; it is not execution-eligible. No analysis when offline schedule has passed.
- Memory cache 32 symbols, duplicate/coalesced request handling, short cooldown, fresh response checks, no background job queue. On-demand job state does not survive restarting API. Raw candles and feature observations use existing isolated SIMMER SQLite schema; no execution DB or live order imports.
- Existing automatic collector, DEX collector, timers, rule parameters, reference templates, execution service and routes unchanged. DEX expansion still requires asset reference verification. Existing app selects valid hyphenated symbols; use LYN or LYN-USDT.

## Installation
Run python3 install.py from extracted upgrade folder. Guard original frontend and API with hashes, back up files, refuse if unexpected changes, run original five tests plus six new regression tests, compile check, frontend build. On failure restores original sources. Restart only the Market Scanner API after successful installation, not execution worker or collectors. No new services required.

## Validation
New local offline tests: exact instrument gate, restricted metadata, invalid inputs, duplicate single-worker requests, concurrency gate, stale candle results. Real provider and frontend build need verification on the user's machine. Research-only; does not evaluate profitability or predict breakouts.
