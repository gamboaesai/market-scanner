import argparse
import fcntl
import signal
import threading
import time

from datetime import datetime, timezone

from app.execution.scan import scan_signals
from app.execution.journal import save_signals, ROOT
from app.execution.paper import process_signals
from app.execution.monitor import monitor_positions
from app.execution.portfolio import (
    initialize_portfolio,
    portfolio_status
)

STOP = threading.Event()
LOCK = ROOT / "data" / "execution_worker.lock"


def log(message):
    timestamp = datetime.now(timezone.utc).isoformat()
    print(f"[{timestamp}] {message}", flush=True)


def shutdown(*args):
    STOP.set()


def execution_cycle():
    log("Monitoring existing positions")
    monitor_positions()

    log("Processing pending signals")
    process_signals()

    log("Monitoring newly opened positions")
    monitor_positions()

    status = portfolio_status()

    log(
        f"Balance: ${status['balance']:.2f} | "
        f"Open: {status['open_positions']} | "
        f"Closed: {status['closed_trades']} | "
        f"Realized P&L: ${status['realized_pnl']:+.2f}"
    )


def discovery_cycle(limit):
    log("Starting BANK-001 discovery")

    payload = scan_signals(limit)

    inserted = save_signals(payload)

    log(
        f"Evaluated: {payload['markets_evaluated']} | "
        f"Qualified: {payload['qualified_signals']} | "
        f"New signals: {inserted} | "
        f"Errors: {len(payload['errors'])}"
    )


def run(limit=10, once=False):
    initialize_portfolio()

    with LOCK.open("a") as lock:

        try:
            fcntl.flock(
                lock,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )
        except BlockingIOError:
            raise SystemExit(
                "Execution worker already running"
            )

        log("LIMITLESS | AUTONOMOUS EXECUTION v0.1")
        log("MODE: PAPER ONLY")

        next_scan = 0

        while not STOP.is_set():

            try:
                execution_cycle()

                if time.monotonic() >= next_scan:
                    discovery_cycle(limit)
                    next_scan = time.monotonic() + 300

            except Exception as exc:
                log(f"CYCLE ERROR: {exc}")

                if once:
                    raise

            if once:
                break

            STOP.wait(30)

        log("Execution worker stopped")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--limit", type=int, default=10
    )

    parser.add_argument(
        "--once", action="store_true"
    )

    args = parser.parse_args()

    if not 1 <= args.limit <= 25:
        parser.error("Limit must be between 1 and 25")

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    run(args.limit, args.once)
