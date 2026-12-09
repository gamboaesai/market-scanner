import pandas as pd


MAX_EXCHANGE_AGE_SECONDS = 3
MAX_OBSERVATION_AGE_SECONDS = 3
MAX_FUTURE_SECONDS = 2


def utc_timestamp(value):

    timestamp = pd.Timestamp(value)

    if pd.isna(timestamp) or timestamp.tzinfo is None:
        raise ValueError("Invalid timezone-aware timestamp")

    return timestamp.tz_convert("UTC")


def validate_execution_snapshot(
    book,
    signal_recorded_at,
    now=None
):

    current = utc_timestamp(
        now if now is not None
        else pd.Timestamp.now(tz="UTC")
    )

    observed = utc_timestamp(book.observed_at)
    exchange = utc_timestamp(book.exchange_time)
    signal = utc_timestamp(signal_recorded_at)

    if signal > current:
        raise ValueError("Signal timestamp is in the future")

    if observed < signal:
        raise ValueError("Snapshot predates signal")

    if observed > current:
        raise ValueError("Observation timestamp is in the future")

    observation_age = (
        current - observed
    ).total_seconds()

    exchange_age = (
        current - exchange
    ).total_seconds()

    if observation_age > MAX_OBSERVATION_AGE_SECONDS:
        raise ValueError("Expired observation")

    if exchange_age > MAX_EXCHANGE_AGE_SECONDS:
        raise ValueError("Expired exchange snapshot")

    if exchange_age < -MAX_FUTURE_SECONDS:
        raise ValueError("Exchange timestamp is in the future")

    if exchange < signal:
        raise ValueError("Exchange snapshot predates signal")

    return {
        "symbol": book.symbol,
        "execution_time": current.isoformat(),
        "signal_recorded_at": signal.isoformat(),
        "exchange_time": exchange.isoformat(),
        "observed_at": observed.isoformat(),
        "observation_age_seconds": observation_age,
        "exchange_age_seconds": exchange_age,
        "signal_age_seconds": (
            current - signal
        ).total_seconds(),
        "status": "VALID",
        "execution": "PAPER"
    }
