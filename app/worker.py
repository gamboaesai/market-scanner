import argparse
import fcntl
import json
import logging
import os
import signal
import threading
import time

from datetime import datetime, timezone
from pathlib import Path

from confluence import run as run_confluence
from momentum import analyze_momentum

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
STATE = DATA / "worker_status.json"
LOCK = DATA / "scanner.lock"

STOP = threading.Event()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

log = logging.getLogger("scanner-worker")


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def write_status(**values):
    temporary = STATE.with_suffix(".tmp")

    payload = {
        "pid": os.getpid(),
        "updated_at": utc_now(),
        **values
    }

    temporary.write_text(
        json.dumps(payload, indent=2)
    )

    temporary.replace(STATE)


def shutdown(signum, frame):
    log.info("Shutdown requested")
    STOP.set()


def run_worker(interval, limit, min_volume, once):
    DATA.mkdir(parents=True, exist_ok=True)
    os.chdir(ROOT)

    failures = 0
    completed = 0
    last_success = None

    with LOCK.open("a+") as lock:
        try:
            fcntl.flock(
                lock,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )
        except BlockingIOError:
            log.error("Another scanner worker is running")
            return 1

        log.info("Autonomous scanner started")

        try:
            while not STOP.is_set():
                started = time.monotonic()
                started_at = utc_now()

                write_status(
                    status="SCANNING",
                    completed_cycles=completed,
                    consecutive_failures=failures,
                    last_success=last_success,
                    scan_started_at=started_at
                )

                try:
                    run_confluence(limit, min_volume)
                    analyze_momentum()

                    completed += 1
                    failures = 0
                    last_success = utc_now()

                    duration = round(
                        time.monotonic() - started, 2
                    )

                    log.info(
                        "Cycle %s completed in %ss",
                        completed,
                        duration
                    )

                    write_status(
                        status="IDLE",
                        completed_cycles=completed,
                        consecutive_failures=0,
                        last_success=last_success,
                        duration_seconds=duration
                    )

                    if once:
                        return 0

                    delay = max(
                        0,
                        interval - duration
                    )

                except Exception as exc:
                    failures += 1

                    delay = min(
                        60 * 2 ** min(failures - 1, 5),
                        1800
                    )

                    log.exception("Scan failed")

                    write_status(
                        status="RETRYING",
                        completed_cycles=completed,
                        consecutive_failures=failures,
                        last_success=last_success,
                        error=str(exc),
                        retry_seconds=delay
                    )

                    if once:
                        return 1

                log.info(
                    "Next cycle in %.1f seconds",
                    delay
                )

                STOP.wait(delay)

        finally:
            write_status(
                status="STOPPED",
                completed_cycles=completed,
                consecutive_failures=failures,
                last_success=last_success
            )

            log.info("Scanner worker stopped")

    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--interval", type=int, default=300
    )

    parser.add_argument(
        "--limit", type=int, default=25
    )

    parser.add_argument(
        "--min-volume", type=float, default=100000
    )

    parser.add_argument(
        "--once", action="store_true"
    )

    args = parser.parse_args()

    if (
        args.interval < 60
        or args.limit < 1
        or args.min_volume < 0
    ):
        parser.error("Invalid scanner configuration")

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    raise SystemExit(
        run_worker(
            args.interval,
            args.limit,
            args.min_volume,
            args.once
        )
    )
