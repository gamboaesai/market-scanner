import numpy as np
import pandas as pd
import pytest

from app.strategies.momentum_intelligence import (
    calculate_momentum,
    classify_momentum,
)


def make_candles(n=100):
    close = np.linspace(100, 120, n)

    return pd.DataFrame({
        "timestamp": pd.date_range(
            "2026-01-01",
            periods=n,
            freq="1min",
            tz="UTC"
        ),
        "open": close - 0.1,
        "high": close + 0.2,
        "low": close - 0.2,
        "close": close,
        "volume": np.full(n, 100.0)
    })


def test_velocity():
    df = make_candles()
    result = calculate_momentum(df)

    expected = (
        df["close"].iloc[-1]
        / df["close"].iloc[-2] - 1
    ) * 100

    assert result["velocity"].iloc[-1] == pytest.approx(expected)


def test_relative_volume():
    df = make_candles()
    df.loc[99, "volume"] = 500

    result = calculate_momentum(df)

    assert result["rvol"].iloc[-1] == pytest.approx(5.0)


def test_bullish_structure():
    result = calculate_momentum(make_candles())

    assert result["structure"].iloc[-1] == "BULLISH"


def test_warmup():
    result = classify_momentum(
        calculate_momentum(make_candles())
    )

    assert result["momentum_state"].iloc[0] == "INSUFFICIENT_DATA"


def test_inactive_market():
    df = make_candles()
    df.loc[99, "volume"] = 0

    result = classify_momentum(calculate_momentum(df))

    assert result["momentum_state"].iloc[-1] == "INACTIVE"


def test_no_input_mutation():
    df = make_candles()
    original = df.copy(deep=True)

    classify_momentum(calculate_momentum(df))

    pd.testing.assert_frame_equal(df, original)


def test_no_lookahead():
    df = make_candles()

    full = classify_momentum(calculate_momentum(df))

    partial = classify_momentum(
        calculate_momentum(df.iloc[:80])
    )

    pd.testing.assert_frame_equal(
        full.iloc[:80].reset_index(drop=True),
        partial.reset_index(drop=True)
    )


@pytest.mark.parametrize(
    "velocity,acceleration,rvol,spread,expected",
    [
        (1, 1, 3, 0.1, "EXPANSION"),
        (1, -1, 1, 0.1, "CONTINUATION"),
        (-0.1, -1, 1, -0.1, "CONTRACTION"),
        (1, 1, 1, -0.1, "RECOVERY"),
        (-1, -1, 3, -0.1, "SELLING_PRESSURE"),
        (0, -1, 3, -0.1, "EXHAUSTION_WATCH"),
        (0, 0, 1, 0, "NEUTRAL"),
    ]
)
def test_momentum_states(
    velocity, acceleration, rvol, spread, expected
):
    df = pd.DataFrame({
        "velocity": [velocity],
        "acceleration": [acceleration],
        "rvol": [rvol],
        "spread_change": [spread],
        "structure": ["BULLISH"],
        "volume": [100]
    })

    result = classify_momentum(df)

    assert result["momentum_state"].iloc[0] == expected


def test_invalid_volume():
    df = make_candles()
    df.loc[99, "volume"] = -1

    with pytest.raises(ValueError):
        calculate_momentum(df)


def test_duplicate_candles():
    df = make_candles()
    df.loc[99, "timestamp"] = df.loc[98, "timestamp"]

    with pytest.raises(ValueError):
        calculate_momentum(df)
