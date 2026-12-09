import threading
import pytest

from app.execution import scan
from app.execution import forward_worker as worker


@pytest.fixture
def shortlist(tmp_path, monkeypatch):

    data = tmp_path / "data"
    data.mkdir()

    (data / "confluence.csv").write_text(
        "symbol,confluence\n"
        "BANK-USDT,100\n"
        "BTC-USDT,90\n"
    )

    monkeypatch.setattr(scan, "ROOT", tmp_path)

    return data


def test_cancel_before_scan(shortlist):

    stop = threading.Event()
    stop.set()

    with pytest.raises(scan.ScanCancelled):
        scan.scan_signals(2, stop_event=stop)

    assert not (shortlist / "strategy_signals.json").exists()


def test_cancel_during_scan(shortlist, monkeypatch):

    stop = threading.Event()
    evaluated = []

    def evaluate(symbol):
        evaluated.append(symbol)
        stop.set()

        return {
            "symbol": symbol,
            "checks": {"volume": True},
            "status": "WATCHING",
            "relative_volume": 2
        }

    monkeypatch.setattr(scan, "evaluate_market", evaluate)

    with pytest.raises(scan.ScanCancelled):
        scan.scan_signals(2, stop_event=stop)

    assert evaluated == ["BANK-USDT"]
    assert not (shortlist / "strategy_signals.json").exists()


def test_cancel_preserves_previous_results(shortlist, monkeypatch):

    output = shortlist / "strategy_signals.json"
    output.write_text('{"previous": true}')

    stop = threading.Event()

    def evaluate(symbol):
        stop.set()
        return {
            "symbol": symbol,
            "checks": {},
            "status": "WATCHING",
            "relative_volume": 1
        }

    monkeypatch.setattr(scan, "evaluate_market", evaluate)

    with pytest.raises(scan.ScanCancelled):
        scan.scan_signals(2, stop_event=stop)

    assert output.read_text() == '{"previous": true}'


def test_worker_cancellation_is_not_failure():

    state = worker.DiscoveryState()

    def scanner(limit):
        raise scan.ScanCancelled("Shutdown requested")

    assert not worker.discovery_once(
        state, scanner=scanner
    )

    result = state.snapshot()

    assert result["discovery_status"] == "STOPPED"
    assert result["discovery_failed"] == 0
    assert result["discovery_completed"] == 0
