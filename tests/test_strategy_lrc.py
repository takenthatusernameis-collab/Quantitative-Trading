"""Tests for LinearRegressionChannelStrategy validation branches."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import LinearRegressionChannelStrategy


def _valid() -> LinearRegressionChannelStrategy:
    return LinearRegressionChannelStrategy(period=10, num_std=2.0)


def test_validate_period_must_be_positive() -> None:
    s = _valid()
    s.period = 0
    with pytest.raises(ValueError, match="invalid period: the value must be positive"):
        s.validate_parameters()


def test_validate_num_std_must_be_positive() -> None:
    s = _valid()
    s.num_std = 0
    with pytest.raises(ValueError, match="invalid num_std: the value must be positive"):
        s.validate_parameters()

    s = _valid()
    s.num_std = float("nan")
    with pytest.raises(ValueError, match="invalid num_std: the value must be positive"):
        s.validate_parameters()


def test_constructor_calls_validate() -> None:
    with pytest.raises(ValueError, match="invalid period: the value must be positive"):
        LinearRegressionChannelStrategy(period=0, num_std=2.0)
    with pytest.raises(ValueError, match="invalid num_std: the value must be positive"):
        LinearRegressionChannelStrategy(period=10, num_std=0.0)
    s = LinearRegressionChannelStrategy(period=10, num_std=2.0)
    assert s.period == 10
    assert s.num_std == 2.0


def test_defaults() -> None:
    s = LinearRegressionChannelStrategy()
    assert s.period == 20
    assert s.num_std == 2.0


def test_insufficient_data_returns_empty() -> None:
    s = LinearRegressionChannelStrategy(period=10, num_std=2.0)
    df = pd.DataFrame({"close": [100.0] * 5}, index=pd.date_range("2020-01-01", periods=5))
    assert s.generate_signals({"A": df}) == []


def test_missing_close_column_skipped() -> None:
    s = LinearRegressionChannelStrategy(period=5, num_std=2.0)
    df = pd.DataFrame({"open": [1.0] * 20}, index=pd.date_range("2020-01-01", periods=20))
    assert s.generate_signals({"A": df}) == []


def test_nan_last_close_skipped() -> None:
    s = LinearRegressionChannelStrategy(period=5, num_std=2.0)
    prices = np.arange(20, dtype=float) + 100.0
    prices[-1] = np.nan
    df = pd.DataFrame({"close": prices}, index=pd.date_range("2020-01-01", periods=20))
    assert s.generate_signals({"A": df}) == []


def test_generate_signals_multiple_symbols() -> None:
    s = LinearRegressionChannelStrategy(period=5, num_std=2.0)
    rng = np.random.default_rng(0)
    data = {}
    for sym in ("A", "B"):
        p = 100.0 + np.cumsum(rng.normal(0, 1, 30))
        data[sym] = pd.DataFrame({"close": p}, index=pd.date_range("2020-01-01", periods=30))
    sigs = s.generate_signals(data)
    assert isinstance(sigs, list)


def test_calculate_channel_length() -> None:
    s = LinearRegressionChannelStrategy(period=5, num_std=2.0)
    prices = np.arange(20, dtype=float) + 100.0
    df = pd.DataFrame({"close": prices}, index=pd.date_range("2020-01-01", periods=20))
    m, _u, _l = s._calculate_channel(df)
    assert len(m) == len(df)
    assert not np.isnan(m.iloc[-1])
