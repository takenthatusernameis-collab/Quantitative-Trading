"""Tests for StochasticOscillatorStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import StochasticOscillatorStrategy


def _make_data(closes: list[float]) -> pd.DataFrame:
    close = np.asarray(closes, dtype=float)
    high = close + 2.0
    low = close - 2.0
    dates = pd.date_range("2023-01-01", periods=len(close), freq="D")
    return pd.DataFrame(
        {
            "high": high,
            "low": low,
            "close": close,
            "volume": np.full(len(close), 1_000_000),
        },
        index=dates,
    )


def test_initialization() -> None:
    s = StochasticOscillatorStrategy(k_period=10, d_period=2, oversold=30, overbought=70)
    assert s.k_period == 10
    assert s.d_period == 2
    assert s.oversold == 30
    assert s.overbought == 70


def test_defaults() -> None:
    s = StochasticOscillatorStrategy()
    assert s.k_period == 14
    assert s.d_period == 3
    assert s.oversold == 20
    assert s.overbought == 80
    assert s.use_midline is False


def test_validate_parameters() -> None:
    with pytest.raises(ValueError):
        StochasticOscillatorStrategy(k_period=0)
    with pytest.raises(ValueError):
        StochasticOscillatorStrategy(d_period=0)
    with pytest.raises(ValueError):
        StochasticOscillatorStrategy(oversold=0)
    with pytest.raises(ValueError):
        StochasticOscillatorStrategy(overbought=100)
    with pytest.raises(ValueError):
        StochasticOscillatorStrategy(oversold=50, overbought=50)


def test_generate_signals_insufficient_data() -> None:
    closes = [100.0] * 5
    df = _make_data(closes)
    s = StochasticOscillatorStrategy(k_period=14, d_period=3)
    assert s.generate_signals({"A": df}) == []


def test_generate_signals_skips_nan_close() -> None:
    closes = [100.0] * 20
    closes[-1] = float("nan")
    df = _make_data(closes)
    s = StochasticOscillatorStrategy()
    assert s.generate_signals({"A": df}) == []


def test_calculate_stochastic() -> None:
    closes = [float(i) for i in range(1, 21)]
    df = _make_data(closes)
    s = StochasticOscillatorStrategy(k_period=5, d_period=2)
    k, _ = s._calculate_stochastic(df["high"], df["low"], df["close"])
    assert len(k) == len(df)
    assert k.iloc[-1] > 0
    assert not pd.isna(k.iloc[-1])
