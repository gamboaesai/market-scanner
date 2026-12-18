# SIMMER notifications v0.1

An independent monitor for automatic watch.json observations (not historical replay
or on-demand analysis), using the existing market-radar Discord webhook and
publishing control. Existing paper and volume notifications continue unchanged.

Alert meanings:
- FIRST_SIMMER: first fresh observed SIMMER on a market/window; no known transition.
- ENTER_SIMMER: observed transition to SIMMER.
- EXPANSION_CANDIDATE: engine classified a fresh transition to its expansion candidate
  state; this is not a confirmed breakout or trading recommendation.
- STRUCTURE_FAILED: observed transition from SIMMER or EXPANSION_CANDIDATE to
  FAILED_STRUCTURE; no assumption of a live or simulated trade.
- SIMMER_CLEARED: a move from SIMMER to another non-expansion, non-failure state.

Independent 24h/72h windows, completed candles, 15-minute source freshness limit,
30-minute repeat suppression per market/window/kind. First activation seeds
the current baseline silently; only subsequent observations can generate alerts.
Markets rotating out of the limited watchlist are not treated as failed. Gaps
greater than 15 minutes cannot establish transitions. New markets can notify
when first observed in SIMMER. Existing market-radar cooldown (normally 300s)
applies; up to five window events per message. Pending events can expire before
delivery, and ambiguous deliveries are not retried.

No additional exchange calls, execution changes, account data or API restart.
The currently supported engine version is 0.1.0 (SIMMER UI may be v0.2/v0.3).
Pattern correlations are descriptive, not probabilities or proof of prediction.
Discord channel access governs who can see the alerts.

## Use
cd ~/market-scanner
.venv/bin/python -m app.notifications.simmer_alerts --preview
.venv/bin/python -m app.notifications.simmer_alerts --enable
systemctl --user daemon-reload
systemctl --user enable --now limitless-simmer-alerts.timer
.venv/bin/python -m app.notifications.simmer_alerts --status
journalctl --user -u limitless-simmer-alerts.service -f

Disable:
systemctl --user disable --now limitless-simmer-alerts.timer
.venv/bin/python -m app.notifications.simmer_alerts --disable
