import threading
import time

from app.execution.forward_worker import DiscoveryState


def test_discovery_lock_is_reentrant():

    state = DiscoveryState()

    with state.lock:
        state.update(
            discovery_status="HEALTHY",
            last_discovery_monotonic=time.monotonic()
        )

        assert state.healthy()


def test_discovery_transition_waits_for_transaction():

    state = DiscoveryState()

    state.update(
        discovery_status="HEALTHY",
        last_discovery_monotonic=time.monotonic()
    )

    attempted = threading.Event()
    completed = threading.Event()

    def transition():
        attempted.set()
        state.update(discovery_status="SCANNING")
        completed.set()

    thread = threading.Thread(
        target=transition,
        daemon=True
    )

    with state.lock:
        thread.start()

        assert attempted.wait(2)
        assert not completed.wait(0.05)
        assert state.healthy()

    thread.join(timeout=2)

    assert completed.is_set()
    assert not state.healthy()
