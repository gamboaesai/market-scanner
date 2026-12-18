# SIMMER v0.3 — Prospective outcome tracker
Date: 2026-12-15 PST. Research only, no strategy/execution changes.

## Baseline
User-reported workstation at 22:08 PST: 28,459 cached candles; 364 feature observations across 32 symbols; 19 24h SIMMER, 33 IMPULSE, 311 NO_IMPULSE, 1 PULLBACK. Repeated observations are not independent events or profitability evidence. The antecedent selected BANK and EDEN cases remain descriptive. v0.3 does not retrospectively treat these 364 observations as independent forward tests.

## Why
Automatically register candidate and control market observations before their outcome windows, evaluate future price paths using only completed 5m candles, and retain evidence when the initial hypothesis fails. Source is the existing automatic watch snapshot, not on-demand analyses or manually selected charts. This reduces discretionary selection but the scanner watchlist remains volume-ranked, not representative of all BloFin markets.

## Protocol (frozen before observation)
- Separate data/simmer/forward.db (SQLite WAL). Read data/simmer/watch.json and existing candle cache read-only; no changes to execution, notifications, DEX, or v0.1/v0.2 code. First startup saves research start time; skip snapshots older than startup or stale. No retrospective imports.
- Eligible watch item = research-only, nonfuture fresh completed reference, available 24h classification. Save exact original payload, observation as-of, source update timestamp and registration time.
- First available baseline observation per symbol each rolling 24h. Separate first 24h SIMMER and first 72h SIMMER per symbol each rolling 24h, respectively. Select only SIMMER, not EXPANSION_CANDIDATE. Same row may belong to multiple cohorts; the reported baseline comparison excludes shapes on either scale. 72h is exploratory; 24h uses the frozen v0.1 completed-close approximation of EXP-007, not optimized. Candidate and baseline windows can overlap across cohorts/symbols; avoid claims of independent trials. Existing observations remain untouched.
- Begin windows at next 5m boundary strictly AFTER the registration timestamp. First future candle open is a descriptive measurement reference, not an order entry/fill. Preserve the original observed close and percentage gap to this open separately.
- Evaluate at 1h, 4h, 12h, 24h, after end +30s. Compute max high and max close returns, min low, terminal close and 10/20/50% high/close hit flags separately. Also compare first 20% upward high against 5% adverse low; concurrent thresholds in the same candle are ambiguous. Time-to-high is the opening offset of the first crossing 5m candle, not exact trade time.
- Require every expected valid contiguous completed five-minute bar. Reuse prior cached bars. If gaps, request public BloFin candles with same proven paginated endpoint, at most eight calls per cycle, stop network requests after HTTP 429. Retry missing observations after at least five minutes; after repeated failures and 48h past window end finalize as INCOMPLETE_FINAL, never a hit or miss. Completed metrics not rewritten. No extrapolation or fills.
- Service independently scheduled approximately one minute after each run, nice 15, bounded runtime. Register from atomic watch snapshot; missed snapshots during process downtime may reduce coverage. Raw outcomes and cache grow gradually; retention is deferred.
- Summary shows counts and preliminary cohort labels, no statistical claims. A valid inference requires enough distinct events, chronological and symbol holdouts, coverage audit, simple momentum/volume benchmark, comparable risk/fees/slippage and multiple-testing controls.

## Run and inspect
Install using python3 install.py. Start separately: systemctl --user daemon-reload; systemctl --user enable --now limitless-simmer-forward.timer; systemctl --user start --no-block limitless-simmer-forward.service.
From ~/market-scanner: .venv/bin/python -m app.simmer.forward --status
Logs: journalctl --user -u limitless-simmer-forward.service -n 40 --no-pager
Initial 1h outcomes cannot be available until at least one hour after the first event's prospective window start. Until then PENDING is correct. No API/frontend restart needed. All seven new tests use synthetic fixture data, not live provider data. Runtime installation and actual forward results require verification.
