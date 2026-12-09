import pytest
import time

from app.execution import forward_worker as worker


@pytest.fixture(autouse=True)
def reset_stop():
    worker.STOP.clear()
    yield
    worker.STOP.clear()


@pytest.fixture
def discovery():
    state = worker.DiscoveryState()

    state.update(
        discovery_status="HEALTHY",
        last_discovery_monotonic=time.monotonic()
    )

    return state


def test_healthy_worker_allows_entries(discovery):
    assert worker.entries_permitted(
        discovery, {"consecutive_failures": 0}
    )


@pytest.mark.parametrize("failures", [1, 2, 10])
def test_execution_failure_blocks_entries(discovery, failures):
    assert not worker.entries_permitted(
        discovery, {"consecutive_failures": failures}
    )


def test_successful_recovery_restores_permission(discovery):
    state = {"consecutive_failures": 1}

    assert not worker.entries_permitted(discovery, state)

    state["consecutive_failures"] = 0

    assert worker.entries_permitted(discovery, state)


def test_shutdown_blocks_entries(discovery):
    worker.STOP.set()

    assert not worker.entries_permitted(
        discovery, {"consecutive_failures": 0}
    )


def test_once_mode_blocks_entries(discovery):
    assert not worker.entries_permitted(
        discovery,
        {"consecutive_failures": 0},
        once=True
    )


def test_unhealthy_discovery_blocks_entries(discovery):
    discovery.update(discovery_status="DEGRADED")

    assert not worker.entries_permitted(
        discovery, {"consecutive_failures": 0}
    )


def test_stale_discovery_blocks_entries(discovery):
    discovery.update(
        last_discovery_monotonic=(
            time.monotonic()
            - worker.DISCOVERY_MAX_AGE
            - 1
        )
    )

    assert not worker.entries_permitted(
        discovery, {"consecutive_failures": 0}
    )
