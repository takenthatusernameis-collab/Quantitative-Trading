"""Tests for EMACrossover strategy."""

from datetime import datetime

import pandas as pd
import pytest

from quant_trading.strategies.examples import EMACrossover


def make_df(prices):
    dates = pd.date_range(end=datetime.now(), periods=len(prices), freq="D")
    return pd.DataFrame(
        {
            "open": prices,
            "high": [p * 1.01 for p in prices],
            "low": [p * 0.99 for p in prices],
            "close": prices,
            "volume": [1_000_000] * len(prices),
        },
        index=dates,
    )


def test_initialization():
    s = EMACrossover(fast_period=5, slow_period=20)
    assert s.fast_period == 5
    assert s.slow_period == 20


def test_defaults():
    s = EMACrossover()
    assert s.fast_period == 12
    assert s.slow_period == 26


def test_validate_parameters():
    with pytest.raises(ValueError):
        EMACrossover(fast_period=0, slow_period=20)
    with pytest.raises(ValueError):
        EMACrossover(fast_period=5, slow_period=5)
    with pytest.raises(ValueError):
        EMACrossover(fast_period=20, slow_period=5)


def test_insufficient_data():
    prices = [100.0] * 5
    data = {"A": make_df(prices)}
    s = EMACrossover(fast_period=3, slow_period=10)
    assert s.generate_signals(data) == []


def test_no_signal_flat():
    prices = [100.0] * 30
    data = {"A": make_df(prices)}
    s = EMACrossover(fast_period=5, slow_period=10)
    assert s.generate_signals(data) == []


def test_multiple_symbols():
    prices = list(range(100, 130))
    data = {"A": make_df(prices), "B": make_df(prices)}
    s = EMACrossover(fast_period=5, slow_period=10)
    sigs = s.generate_signals(data)
    assert isinstance(sigs, list)


def test_skips_nan_close():
    prices = [100.0] * 29 + [float("nan")]
    data = {"A": make_df(prices)}
    s = EMACrossover(fast_period=5, slow_period=10)
    assert s.generate_signals(data) == []
