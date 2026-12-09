from types import SimpleNamespace

import pandas as pd
import pytest

from app.execution.freshness import (
    validate_execution_snapshot
)


NOW = pd.Timestamp("2026-12-08T21:00:00Z")


def timestamp(seconds):

    return (
        NOW + pd.Timedelta(seconds=seconds)
    ).isoformat()


def snapshot(observed=-0.2, exchange=-0.3):

    return SimpleNamespace(
        symbol="BANK-USDT",
        observed_at=timestamp(observed),
        exchange_time=timestamp(exchange)
    )


def test_fresh_snapshot():

    result = validate_execution_snapshot(
        snapshot(), timestamp(-1), NOW
    )

    assert result["status"] == "VALID"
    assert result["execution"] == "PAPER"
    assert result["execution_time"] == NOW.isoformat()


@pytest.mark.parametrize("age", [0, 1, 2, 3])
def test_valid_age_boundaries(age):

    result = validate_execution_snapshot(
        snapshot(-age, -age),
        timestamp(-10),
        NOW
    )

    assert result["status"] == "VALID"


@pytest.mark.parametrize("age", [3.1, 10, 60])
def test_expired_observation(age):

    with pytest.raises(ValueError, match="Expired"):

        validate_execution_snapshot(
            snapshot(-age, -age),
            timestamp(-100),
            NOW
        )


def test_expired_exchange_snapshot():

    with pytest.raises(
        ValueError, match="Expired exchange"
    ):

        validate_execution_snapshot(
            snapshot(-0.1, -4),
            timestamp(-10),
            NOW
        )


def test_observation_before_signal():

    with pytest.raises(ValueError, match="predates"):

        validate_execution_snapshot(
            snapshot(-2, -2),
            timestamp(-1),
            NOW
        )


def test_exchange_before_signal():

    with pytest.raises(
        ValueError, match="Exchange snapshot predates"
    ):

        validate_execution_snapshot(
            snapshot(-0.1, -2),
            timestamp(-1),
            NOW
        )


def test_future_observation():

    with pytest.raises(ValueError, match="future"):

        validate_execution_snapshot(
            snapshot(1, -0.1),
            timestamp(-1),
            NOW
        )


def test_future_exchange_timestamp():

    with pytest.raises(ValueError, match="future"):

        validate_execution_snapshot(
            snapshot(-0.1, 3),
            timestamp(-1),
            NOW
        )


def test_future_signal():

    with pytest.raises(ValueError, match="future"):

        validate_execution_snapshot(
            snapshot(),
            timestamp(1),
            NOW
        )


def test_naive_timestamp():

    with pytest.raises(ValueError):

        validate_execution_snapshot(
            snapshot(),
            "2026-12-08T20:59:59",
            NOW
        )


def test_missing_timestamp():

    with pytest.raises(ValueError):

        validate_execution_snapshot(
            snapshot(),
            "NaT",
            NOW
        )
