# Limitless Discord Plus v0.1

## SIMMER chart attachments

Upgrades the existing automatic `market-radar` notification, without changing
its destination, existing enable gate, freshness limit, repeat suppression,
cooldown, or deduplication. Each queued SIMMER lifecycle event is enriched
with a PNG when the complete corresponding 24h or 72h historical window exists
in the local SIMMER cache. It reads only bars completed by the original
event timestamp, not later candles. Display aggregation: 5m bars for 24h,
15m aggregated bars for 72h. Raw volume histogram, USD/USDT quote prices,
UTC axes. No future path, entry, target, stop or simulated trade is inferred.
The first available chart is embedded and additional charts are attached.
No exchange calls; no plotting package dependency. If a window is missing or
invalid, the text alert still sends. If upload delivery is ambiguous,
there is no text retry. Existing active SIMMER alerts receive charts after
installation; existing disabled alerts stay disabled.

Local preview: 
`cd ~/market-scanner && .venv/bin/python -m app.notifications.chart_alerts --preview`
then `xdg-open ~/SIMMER-chart-preview.png`. This does not post to Discord.

## Daily performance recap

Separate new Discord destination: #performance-tracker. Create a webhook in
that channel and store its URL (never paste into chat) in
`~/.config/limitless/discord-performance.secret` with permissions 0600.
Preview via `python -m app.notifications.daily_recap --preview`, then explicitly
enable publication using `--enable`. Run `--publish` for the latest closed UTC
day immediately, or activate the installed timer
`systemctl --user enable --now limitless-daily-recap.timer`.
The timer runs at 00:15 UTC every day (4:15 PM PST / 5:15 PM PDT).
Only the latest completed UTC accounting day is reported. One delivery attempt
per day; an unconfirmed delivery is not replayed. No scheduled backlog.
The pilot is simulated only; long and optional initialized short databases
are checked by model identity. Separate positions and performance,
including zero-trade days, winning/losing/breakeven counts, closed-trade
fees and net realized P&L, realized daily/cumulative returns, and
within-day realized-equity drawdown from opening realized balance.
Profit factor uses net outcome per winning/losing trade; no-loss or
empty samples are N/A. Open-at-cutoff count is reconstructed.
No unrealized mark-to-market, funding adjustment, live account or private
exchange data is included. Short database missing/unavailable is not
represented as a zero-result account. Long ledger error blocks the report.
The recap and notification ledger are independent of execution controls.

Status: `python -m app.notifications.daily_recap --status`.
Disable: `python -m app.notifications.daily_recap --disable` and
`systemctl --user disable --now limitless-daily-recap.timer`.
Posting performance exposes simulated results to everyone with access to the
chosen Discord channel; set permissions accordingly, or keep it private.

## Installation

Run install.py in the extracted directory. Requires existing SIMMER alerts
v0.1 and prior paper notifications. Source anchor guards, source backup,
old and new automated tests. Test failures restore old SIMMER code and
remove new source files. No execution worker, scanner, or HTTP API restart.
The new performance timer and publishing gate are not activated by installation.
