# Limitless alerts v0.1

Separate read-only monitor for the existing $100 paper pilot and market scanner.
No execution, exchange API calls, strategy alterations, account sizing or API restart.
Uses the existing Discord transport and publishing_controls table. The owner must
explicitly enable a channel before any real notifications are attempted. Account
balance, size, risk budget and credentials are excluded from outgoing content.

## Usage
From ~/market-scanner using .venv/bin/python -m app.notifications.monitor:
- --preview: inspect recent candidates without publishing.
- --enable strategy-signals volume-alerts: validates webhook configuration, sets
  activation cutoff, enables selected existing controls. These webhooks may point
  at shared SDDT channels; verify intended audience before enabling.
- --status: activation, cooldown and delivery counters.
- --disable strategy-signals volume-alerts: close publishing gates.
- no arguments: run a single collection and dispatch.

After enabling chosen channels, run systemctl --user daemon-reload and
systemctl --user enable --now limitless-alerts.timer.
To stop: systemctl --user disable --now limitless-alerts.timer; then disable channels.

## Behavior
- Actual recorded positions and exits, not PENDING, EXPIRED or REJECTED signals.
- PAPER metadata validated; pilot DB only. Up to five events per message.
- Volume-only anomalies: latest observed scanner 5m RVOL >= 3x; independent of price
  direction, strategy, or SIMMER; 30-minute repeat suppression per symbol.
- Source observations must be within 10 minutes and after channel activation.
- Existing publishing cooldowns (normally 300 seconds) remain in force. First
  eligible event in a quiet channel is dispatched on the next poll; bursts may
  batch or wait for cooldown. Candidates can expire before delivery.
- Timer polls every 15 seconds after completion, while laptop and user session
  are running. New volume observations depend on scanner cycles (about 5 min).
- Local at-most-once attempts in alert_monitor.db. Unconfirmed sends are logged
  but not retried. No obsolete backlog on enable. Preview does not send.
- No phone app or guaranteed push; enable Discord mobile notifications for the
  channel and keep it unmuted. On shared channels these messages are visible to
  authorized members. Paper experiments and anomalies are not validated signals.
