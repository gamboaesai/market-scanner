"""Limitless Discord notification transport."""

import argparse
import re
from pathlib import Path
from datetime import datetime, timezone

import httpx


VERSION = "0.1.0"

CHANNELS = {
    "market-radar": "discord-radar.secret",
    "volume-alerts": "discord-volume.secret",
    "strategy-signals": "discord-strategy.secret",
    "derivatives-watch": "discord-derivatives.secret",
}

COLORS = {
    "market-radar": 3447003,
    "volume-alerts": 15105570,
    "strategy-signals": 10181046,
    "derivatives-watch": 15844367,
}

SECRET_DIR = Path.home() / ".config/limitless"

WEBHOOK_PATTERN = re.compile(
    r"https://discord\.com/api/webhooks/"
    r"[0-9]+/[A-Za-z0-9_-]+"
)


def load_webhook(channel: str) -> str:
    if channel not in CHANNELS:
        raise ValueError("Unknown notification channel")

    path = SECRET_DIR / CHANNELS[channel]

    if not path.is_file():
        raise ValueError("Channel not configured")

    if path.stat().st_mode & 0o077:
        raise ValueError("Insecure secret file permissions")

    webhook = path.read_text().strip()

    if not WEBHOOK_PATTERN.fullmatch(webhook):
        raise ValueError("Invalid webhook configuration")

    return webhook


def build_message(channel, title, description, fields):
    return {
        "username": "Limitless Intelligence",
        "allowed_mentions": {"parse": []},
        "embeds": [{
            "title": title,
            "description": description,
            "color": COLORS[channel],
            "fields": fields,
            "timestamp": datetime.now(
                timezone.utc
            ).isoformat(),
            "footer": {
                "text": (
                    "SDDT | Limitless Intelligence "
                    "| Research Only"
                )
            }
        }]
    }


def send_notification(channel, payload):
    try:
        webhook = load_webhook(channel)

        response = httpx.post(
            webhook,
            json=payload,
            timeout=15,
            follow_redirects=False,
        )

        if response.status_code in (200, 204):
            return True, "Delivered"

        if response.status_code == 429:
            return False, "Rate limited; no retry attempted"

        return False, f"Discord HTTP {response.status_code}"

    except ValueError as exc:
        return False, str(exc)

    except (httpx.HTTPError, OSError):
        return False, "Delivery failed or unconfirmed"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--test",
        choices=CHANNELS.keys(),
        required=True
    )
    args = parser.parse_args()

    channel = args.test

    payload = build_message(
        channel,
        "LIMITLESS | SYSTEM TEST",
        "Notification transport connectivity test.",
        [
            {
                "name": "Engine",
                "value": f"v{VERSION}",
                "inline": True
            },
            {
                "name": "Destination",
                "value": channel,
                "inline": True
            },
            {
                "name": "Publishing",
                "value": "Manual test only",
                "inline": False
            }
        ]
    )

    success, result = send_notification(channel, payload)

    print(f"Channel: {channel}")
    print(f"Result: {result}")

    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
