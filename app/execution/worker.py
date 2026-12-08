import argparse
import fcntl
import signal
import threading
import time

from datetime import datetime, timezone

from app.execution.health import write_health, utc_now
from app.execution.valuation import initialize_valuations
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


def execution_cycle(entries_allowed=True):
    log("Monitoring existing positions")
    errors = monitor_positions()

    if errors:
        raise RuntimeError(
            f"Entries suspended: monitoring errors: {errors}"
        )

    entry_errors = []

    if entries_allowed:
        log("Processing pending signals")
        entry_errors = process_signals()
    else:
        log("ENTRIES SUSPENDED | Awaiting healthy discovery")

    log("Monitoring newly opened positions")
    monitor_errors = monitor_positions()

    if entry_errors or monitor_errors:
        raise RuntimeError(
            f"Execution errors: {entry_errors + monitor_errors}"
        )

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

    if payload["errors"]:
        raise RuntimeError(
            f"Discovery errors: {payload['errors']}"
        )

    if payload["markets_evaluated"] == 0:
        raise RuntimeError("No markets evaluated")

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

        initialize_valuations()

        state = {
            "status": "STARTING",
            "started_at": utc_now(),
            "completed_cycles": 0,
            "failed_cycles": 0,
            "consecutive_failures": 0,
            "last_success": None,
            "last_discovery": None,
            "last_error": None,
            "entries_allowed": False
        }

        write_health(state)

        next_scan = 0

        try:
            while not STOP.is_set():

                try:
                    state["status"] = "MONITORING"
                    write_health(state)

                    execution_cycle(
                        entries_allowed=state["entries_allowed"]
                    )

                    if time.monotonic() >= next_scan:
                        state["status"] = "DISCOVERING"
                        write_health(state)

                        state["entries_allowed"] = False
                        write_health(state)

                        discovery_cycle(limit)

                        state["entries_allowed"] = True

                        state["last_discovery"] = utc_now()
                        next_scan = time.monotonic() + 300

                    state["completed_cycles"] += 1
                    state["consecutive_failures"] = 0
                    state["last_success"] = utc_now()
                    state["last_error"] = None
                    state["status"] = "IDLE"

                    write_health(state)

                except Exception as exc:
                    state["entries_allowed"] = False
                    next_scan = 0

                    state["failed_cycles"] += 1
                    state["consecutive_failures"] += 1
                    state["last_error"] = str(exc)
                    state["status"] = "DEGRADED"

                    write_health(state)

                    log(f"CYCLE ERROR: {exc}")

                    if once:
                        raise

                if once:
                    break

                STOP.wait(30)

        finally:
            state["entries_allowed"] = False
            state["status"] = "STOPPED"
            write_health(state)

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
