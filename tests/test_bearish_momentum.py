import numpy as np
import pandas as pd

from app.strategies.bearish_momentum import (
    generate_bearish_signals,
    bearish_trend,
)


def candles(bearish=True, elevated_volume=True):
    close = np.linspace(
        100 if bearish else 50,
        50 if bearish else 100,
        100
    )

    volume = np.full(100, 100.0)

    if elevated_volume:
        volume[-1] = 300.0

    return pd.DataFrame({
        "open": close + 0.05,
        "high": close + 0.10,
        "low": close - 0.10,
        "close": close,
        "volume": volume,
    })


def test_bearish_breakdown_qualifies():
    result = generate_bearish_signals(candles())
    assert bool(result["signal"].iloc[-1])


def test_bullish_market_rejected():
    result = generate_bearish_signals(
        candles(bearish=False)
    )
    assert not bool(result["signal"].iloc[-1])


def test_low_volume_rejected():
    result = generate_bearish_signals(
        candles(elevated_volume=False)
    )
    assert not bool(result["signal"].iloc[-1])


def test_warmup_signals_disabled():
    result = generate_bearish_signals(candles())
    assert not result["signal"].iloc[:50].any()


def test_support_excludes_current_candle():
    df = candles()
    result = generate_bearish_signals(df)
    expected = df["low"].iloc[-21:-1].min()
    assert result["support"].iloc[-1] == expected


def test_volume_excludes_current_candle():
    result = generate_bearish_signals(candles())
    assert result["rvol"].iloc[-1] == 3.0


def test_bearish_regime():
    assert bearish_trend(candles())


def test_bullish_regime_rejected():
    assert not bearish_trend(candles(bearish=False))


def test_original_dataframe_unchanged():
    df = candles()
    original = df.copy(deep=True)
    generate_bearish_signals(df)
    pd.testing.assert_frame_equal(df, original)


def test_zero_volume_baseline_rejected():
    df = candles()
    df["volume"] = 0.0
    df.loc[df.index[-1], "volume"] = 300.0
    result = generate_bearish_signals(df)
    assert not bool(result["signal"].iloc[-1])


def test_no_future_candle_dependency():
    df = candles()
    full = generate_bearish_signals(df)
    partial = generate_bearish_signals(df.iloc[:80])

    pd.testing.assert_series_equal(
        full["signal"].iloc[:80],
        partial["signal"]
    )


def test_no_breakdown_rejected():
    df = candles()
    df.loc[df.index[-2], "low"] = 40.0

    result = generate_bearish_signals(df)

    assert not bool(result["signal"].iloc[-1])
