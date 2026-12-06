import pandas as pd
import pytest

from app.backtesting import unified as engine


def make_candles():

    return pd.DataFrame({
        "timestamp": pd.date_range(
            "2026-01-01",
            periods=60,
            freq="5min",
            tz="UTC"
        ),
        "open": 100.0,
        "high": 100.1,
        "low": 99.9,
        "close": 100.0,
        "volume": 1000.0,
        "signal": False
    })


@pytest.fixture
def candles(monkeypatch):

    monkeypatch.setattr(
        engine,
        "generate_signals",
        lambda df: df.copy()
    )

    df = make_candles()
    df.loc[50, "signal"] = True

    return df


def test_profit_target(candles):

    candles.loc[51, "high"] = 103.0

    trades, equity, drawdown = engine.backtest(candles, signal_function=lambda df: df.copy())

    assert len(trades) == 1
    assert trades.iloc[0]["reason"] == "PROFIT TARGET"
    assert equity > 1000
    assert trades.iloc[0]["r_multiple"] > 1


def test_stop_loss(candles):

    candles.loc[51, "low"] = 98.0

    trades, equity, drawdown = engine.backtest(candles, signal_function=lambda df: df.copy())

    assert len(trades) == 1
    assert trades.iloc[0]["reason"] == "STOP LOSS"
    assert equity == pytest.approx(995.0)
    assert trades.iloc[0]["r_multiple"] == pytest.approx(-1)


def test_ambiguous_candle(candles):

    candles.loc[51, "high"] = 103.0
    candles.loc[51, "low"] = 98.0

    trades, equity, drawdown = engine.backtest(candles, signal_function=lambda df: df.copy())

    assert len(trades) == 1
    assert trades.iloc[0]["reason"] == "STOP LOSS"


def test_gap_stop(candles):

    candles.loc[52, "open"] = 97.0
    candles.loc[52, "low"] = 96.0
    candles.loc[52, "high"] = 98.0
    candles.loc[52, "close"] = 97.0

    trades, equity, drawdown = engine.backtest(candles, signal_function=lambda df: df.copy())

    assert len(trades) == 1
    assert trades.iloc[0]["reason"] == "GAP STOP"
    assert equity < 995.0


def test_gap_above_target(candles):

    candles.loc[52, "open"] = 104.0
    candles.loc[52, "high"] = 105.0
    candles.loc[52, "low"] = 98.0
    candles.loc[52, "close"] = 100.0

    trades, equity, drawdown = engine.backtest(
        candles,
        signal_function=lambda df: df.copy()
    )

    assert len(trades) == 1
    assert trades.iloc[0]["reason"] == "PROFIT TARGET"
    assert equity > 1000
