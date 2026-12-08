import json
import os
import tempfile

from datetime import datetime, timezone
from app.execution.journal import ROOT

STATE = ROOT / "data" / "execution_status.json"
STALE_SECONDS = 180


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def write_health(state):
    payload = {
        **state,
        "execution": "PAPER",
        "pid": os.getpid(),
        "updated_at": utc_now()
    }

    STATE.parent.mkdir(parents=True, exist_ok=True)

    fd, temporary = tempfile.mkstemp(
        dir=STATE.parent,
        prefix=".execution-status-"
    )

    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(payload, stream, indent=2)

        os.replace(temporary, STATE)

    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

    return payload


def execution_health():
    unavailable = {
        "execution": "PAPER",
        "status": "UNKNOWN",
        "heartbeat_fresh": False,
        "heartbeat_age_seconds": None
    }

    try:
        state = json.loads(STATE.read_text())

        timestamp = datetime.fromisoformat(
            state["updated_at"]
        )

        age = (
            datetime.now(timezone.utc) - timestamp
        ).total_seconds()

        fresh = 0 <= age <= STALE_SECONDS

        status = state.get("status", "UNKNOWN")

        if status != "STOPPED" and not fresh:
            status = "UNRESPONSIVE"

        return {
            **state,
            "execution": "PAPER",
            "status": status,
            "heartbeat_fresh": fresh,
            "heartbeat_age_seconds": round(age, 2),
            "stale_threshold_seconds": STALE_SECONDS
        }

    except (OSError, ValueError, TypeError, KeyError):
        return unavailable


if __name__ == "__main__":
    print(json.dumps(execution_health(), indent=2))
