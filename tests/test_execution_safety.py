import pytest

from unittest.mock import Mock
from app.execution import worker, scan


def test_monitoring_failure_blocks_entries(monkeypatch):
    monitor = Mock(return_value=[
        {"symbol": "BTC-USDT", "error": "Network failure"}
    ])

    entries = Mock()

    monkeypatch.setattr(worker, "monitor_positions", monitor)
    monkeypatch.setattr(worker, "process_signals", entries)

    with pytest.raises(RuntimeError, match="Entries suspended"):
        worker.execution_cycle()

    entries.assert_not_called()


def test_healthy_monitoring_allows_entries(monkeypatch):
    monitor = Mock(return_value=[])
    entries = Mock(return_value=[])

    monkeypatch.setattr(worker, "monitor_positions", monitor)
    monkeypatch.setattr(worker, "process_signals", entries)

    monkeypatch.setattr(worker, "portfolio_status", lambda: {
        "balance": 1000,
        "open_positions": 0,
        "closed_trades": 0,
        "realized_pnl": 0
    })

    worker.execution_cycle()

    entries.assert_called_once()
    assert monitor.call_count == 2


def test_entry_failure_preserves_monitoring(monkeypatch):
    monitor = Mock(return_value=[])

    monkeypatch.setattr(worker, "monitor_positions", monitor)

    monkeypatch.setattr(worker, "process_signals", lambda: [
        {"symbol": "BTC-USDT", "error": "Connection failed"}
    ])

    with pytest.raises(RuntimeError, match="Execution errors"):
        worker.execution_cycle()

    assert monitor.call_count == 2


def test_discovery_failure_blocks_signal_recording(monkeypatch):
    save = Mock()

    monkeypatch.setattr(worker, "save_signals", save)

    monkeypatch.setattr(worker, "scan_signals", lambda limit: {
        "errors": [{"error": "Network failure"}],
        "markets_evaluated": 0
    })

    with pytest.raises(RuntimeError, match="Discovery errors"):
        worker.discovery_cycle(10)

    save.assert_not_called()


def test_empty_discovery_blocks_signal_recording(monkeypatch):
    save = Mock()

    monkeypatch.setattr(worker, "save_signals", save)

    monkeypatch.setattr(worker, "scan_signals", lambda limit: {
        "errors": [],
        "markets_evaluated": 0
    })

    with pytest.raises(RuntimeError, match="No markets evaluated"):
        worker.discovery_cycle(10)

    save.assert_not_called()


def test_stale_market_shortlist(tmp_path, monkeypatch):
    import os
    import time

    data = tmp_path / "data"
    data.mkdir()

    source = data / "confluence.csv"
    source.write_text("symbol,confluence\nBTC-USDT,90\n")

    old = time.time() - 1200
    os.utime(source, (old, old))

    monkeypatch.setattr(scan, "ROOT", tmp_path)

    with pytest.raises(RuntimeError, match="shortlist is stale"):
        scan.scan_signals(10)


def test_empty_market_shortlist(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()

    source = data / "confluence.csv"
    source.write_text("symbol,confluence\n")

    monkeypatch.setattr(scan, "ROOT", tmp_path)

    with pytest.raises(RuntimeError, match="shortlist is empty"):
        scan.scan_signals(10)


def test_suspended_entries_preserve_monitoring(monkeypatch):
    monitor = Mock(return_value=[])
    entries = Mock(return_value=[])

    monkeypatch.setattr(worker, "monitor_positions", monitor)
    monkeypatch.setattr(worker, "process_signals", entries)

    monkeypatch.setattr(worker, "portfolio_status", lambda: {
        "balance": 1000,
        "open_positions": 1,
        "closed_trades": 0,
        "realized_pnl": 0
    })

    worker.execution_cycle(entries_allowed=False)

    entries.assert_not_called()
    assert monitor.call_count == 2


def test_worker_recovers_after_discovery_failure(
    monkeypatch, tmp_path
):
    class SimulatedStop:
        def __init__(self):
            self.cycles = 0

        def is_set(self):
            return self.cycles >= 3

        def wait(self, seconds):
            self.cycles += 1

    states = []

    execution = Mock()

    discovery = Mock(side_effect=[
        RuntimeError("Simulated discovery outage"),
        None
    ])

    monkeypatch.setattr(worker, "STOP", SimulatedStop())
    monkeypatch.setattr(worker, "LOCK", tmp_path / "worker.lock")
    monkeypatch.setattr(worker, "initialize_portfolio", Mock())
    monkeypatch.setattr(worker, "initialize_valuations", Mock())
    monkeypatch.setattr(worker, "execution_cycle", execution)
    monkeypatch.setattr(worker, "discovery_cycle", discovery)
    monkeypatch.setattr(worker.time, "monotonic", lambda: 100)

    monkeypatch.setattr(
        worker, "write_health",
        lambda state: states.append(dict(state))
    )

    worker.run(limit=10)

    permissions = [
        call.kwargs["entries_allowed"]
        for call in execution.call_args_list
    ]

    assert permissions == [False, False, True]
    assert discovery.call_count == 2

    degraded = [
        state for state in states
        if state["status"] == "DEGRADED"
    ]

    assert len(degraded) == 1
    assert degraded[0]["entries_allowed"] is False

    assert states[-1]["status"] == "STOPPED"
    assert states[-1]["entries_allowed"] is False
    assert states[-1]["failed_cycles"] == 1
    assert states[-1]["completed_cycles"] == 2
