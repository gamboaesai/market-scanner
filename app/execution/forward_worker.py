import argparse
import fcntl
import json
import os
import signal
import tempfile
import threading
import time

from pathlib import Path
from datetime import datetime, timezone

from app.execution.forward_database import (
    initialize_database, ACTIVE_ACCOUNT, DB
)
from app.execution.forward_cycle import (
    execution_cycle,
    ingest_discovery
)
from app.execution.scan import scan_signals, ScanCancelled

ROOT = Path(__file__).resolve().parents[2]

LOCK = ROOT / "data" / "execution_worker.lock"
STATE = ROOT / "data" / "execution_v02_status.json"

EXECUTION_INTERVAL = 5
DISCOVERY_INTERVAL = 300
DISCOVERY_RETRY = 30
DISCOVERY_MAX_AGE = 600

STOP = threading.Event()


def utc_now():

    return datetime.now(timezone.utc).isoformat()


def log(message):

    print(f"[{utc_now()}] {message}", flush=True)


def shutdown(*args):

    STOP.set()


def write_health(state, destination=None):

    destination = Path(destination or STATE)

    payload = {
        **state,
        "execution": "PAPER",
        "execution_version": "0.2.0",
        "model": "FORWARD_ORDERBOOK_PAPER",
        "paper_account": ACTIVE_ACCOUNT,
        "database": DB.name,
        "pid": os.getpid(),
        "updated_at": utc_now()
    }

    destination.parent.mkdir(
        parents=True, exist_ok=True
    )

    fd, temporary = tempfile.mkstemp(
        dir=destination.parent,
        prefix=".forward-health-"
    )

    try:

        with os.fdopen(fd, "w") as stream:

            json.dump(
                payload, stream,
                indent=2, default=str,
                allow_nan=False
            )

        os.replace(temporary, destination)

    finally:

        if os.path.exists(temporary):
            os.unlink(temporary)

    return payload


class DiscoveryState:

    def __init__(self):

        self.lock = threading.RLock()

        self.state = {
            "discovery_status": "STARTING",
            "discovery_completed": 0,
            "discovery_failed": 0,
            "last_discovery": None,
            "last_discovery_error": None,
            "last_discovery_monotonic": None
        }

    def update(self, **values):

        with self.lock:
            self.state.update(values)

    def snapshot(self):

        with self.lock:
            return dict(self.state)

    def healthy(self):

        state = self.snapshot()

        timestamp = state["last_discovery_monotonic"]

        return (
            state["discovery_status"] == "HEALTHY"
            and timestamp is not None
            and 0 <= time.monotonic() - timestamp
                <= DISCOVERY_MAX_AGE
        )


def discovery_once(
    state, limit=10,
    path=None, scanner=None
):

    if scanner is None:
        def scanner(limit):
            return scan_signals(limit, stop_event=STOP)

    state.update(
        discovery_status="SCANNING"
    )

    try:

        payload = scanner(limit)

        if STOP.is_set():

            state.update(
                discovery_status="STOPPED"
            )

            return False

        results = ingest_discovery(payload, path)

        previous = state.snapshot()

        state.update(
            discovery_status="HEALTHY",
            discovery_completed=(
                previous["discovery_completed"] + 1
            ),
            last_discovery=utc_now(),
            last_discovery_monotonic=time.monotonic(),
            last_discovery_error=None
        )

        log(
            f"Discovery complete | "
            f"Evaluated: {payload['markets_evaluated']} | "
            f"Qualified: {len(results)}"
        )

        return True

    except ScanCancelled:

        state.update(discovery_status="STOPPED")
        log("Discovery cancelled")
        return False

    except Exception as exc:

        previous = state.snapshot()

        state.update(
            discovery_status="DEGRADED",
            discovery_failed=(
                previous["discovery_failed"] + 1
            ),
            last_discovery_error=str(exc)
        )

        log(f"DISCOVERY ERROR: {exc}")

        return False


def discovery_loop(state, limit, path=None):

    while not STOP.is_set():

        success = discovery_once(
            state, limit, path
        )

        STOP.wait(
            DISCOVERY_INTERVAL
            if success
            else DISCOVERY_RETRY
        )


def entries_permitted(discovery, state, once=False):

    return (
        not once
        and not STOP.is_set()
        and state["consecutive_failures"] == 0
        and discovery.healthy()
    )


def run(limit=10, path=None, once=False):

    LOCK.parent.mkdir(
        parents=True, exist_ok=True
    )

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

        STOP.clear()

        initialize_database(path)

        discovery = DiscoveryState()

        state = {
            "status": "STARTING",
            "started_at": utc_now(),
            "completed_cycles": 0,
            "failed_cycles": 0,
            "consecutive_failures": 0,
            "last_success": None,
            "last_error": None,
            "entries_allowed": False
        }

        write_health({
            **state,
            **discovery.snapshot()
        })

        log("LIMITLESS | FORWARD EXECUTION v0.2")
        log("MODE: PAPER ONLY")

        thread = None

        try:

            if not once:

                thread = threading.Thread(
                    target=discovery_loop,
                    args=(discovery, limit, path),
                    daemon=True,
                    name="forward-discovery"
                )

                thread.start()

            while not STOP.is_set():

                try:

                    state["status"] = "MONITORING"

                    state["entries_allowed"] = False

                    write_health({
                        **state,
                        **discovery.snapshot()
                    })

                    def allowed():
                        return entries_permitted(
                            discovery, state, once
                        )

                    allowed.transaction_lock = discovery.lock

                    result = execution_cycle(
                        path=path,
                        entries_allowed=False if once else allowed
                    )

                    if result["errors"]:

                        raise RuntimeError(
                            json.dumps(result["errors"])
                        )

                    state["completed_cycles"] += 1
                    state["consecutive_failures"] = 0
                    state["last_success"] = utc_now()
                    state["last_error"] = None
                    state["status"] = "IDLE"

                    state["entries_allowed"] = (
                        result["entries_allowed"]
                        and entries_permitted(
                            discovery, state, once
                        )
                    )

                    portfolio = result["portfolio"]

                    log(
                        f"Balance: ${portfolio['balance']:.2f} | "
                        f"Open: {portfolio['open_positions']} | "
                        f"Realized: ${portfolio['realized_pnl']:+.2f} | "
                        f"Opened: {len(result['opened'])} | "
                        f"Closed: {len(result['closed'])}"
                    )

                except Exception as exc:

                    state["failed_cycles"] += 1
                    state["consecutive_failures"] += 1
                    state["last_error"] = str(exc)
                    state["status"] = "DEGRADED"
                    state["entries_allowed"] = False

                    log(f"EXECUTION ERROR: {exc}")

                    if once:
                        raise

                write_health({
                    **state,
                    **discovery.snapshot()
                })

                if once:
                    break

                STOP.wait(EXECUTION_INTERVAL)

        finally:

            STOP.set()

            state["status"] = "STOPPING"
            state["entries_allowed"] = False

            try:
                write_health({
                    **state,
                    **discovery.snapshot()
                })
            finally:
                if thread is not None:
                    thread.join()

            state["status"] = "STOPPED"

            write_health({
                **state,
                **discovery.snapshot()
            })

            log("Forward execution worker stopped")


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

    run(args.limit, once=args.once)
