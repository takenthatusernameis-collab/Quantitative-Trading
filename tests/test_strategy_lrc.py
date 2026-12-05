"""Tests for LinearRegressionChannelStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import LinearRegressionChannelStrategy


class TestLinearRegressionChannelStrategy:
    def test_initialization(self) -> None:
        s = LinearRegressionChannelStrategy(period=5, num_std=1.5)
        assert s.period == 5
        assert s.num_std == 1.5
        assert s.parameters == {"period": 5, "num_std": 1.5}

    def test_defaults(self) -> None:
        s = LinearRegressionChannelStrategy()
        assert s.period == 20
        assert s.num_std == 2.0
        assert s.parameters == {"period": 20, "num_std": 2.0}

    def test_validate_parameters(self) -> None:
        for kwargs in ({"period": 0}, {"num_std": 0.0}):
            with pytest.raises(ValueError):
                LinearRegressionChannelStrategy(**{"period": 5, "num_std": 2.0, **kwargs})

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        for bad in (True, "x", None, float("nan"), float("inf")):
            s = LinearRegressionChannelStrategy(period=5, num_std=2.0)
            s.period = bad
            with pytest.raises(ValueError):
                s.validate_parameters()
        for bad in (True, "x", None, float("nan"), float("inf")):
            s = LinearRegressionChannelStrategy(period=5, num_std=2.0)
            s.num_std = bad
            with pytest.raises(ValueError):
                s.validate_parameters()

    def test_generate_signals_insufficient_data(self) -> None:
        s = LinearRegressionChannelStrategy(period=5, num_std=2.0)
        df = pd.DataFrame({"close": [100.0] * 5}, index=pd.date_range("2023-01-01", periods=5))
        assert s.generate_signals({"A": df}) == []

    def test_generate_signals_missing_close_column_returns_empty(self) -> None:
        s = LinearRegressionChannelStrategy(period=5, num_std=2.0)
        df = pd.DataFrame({"open": [1.0] * 20}, index=pd.date_range("2023-01-01", periods=20))
        assert s.generate_signals({"A": df}) == []

    def test_generate_signals_skips_nan_last_close(self) -> None:
        s = LinearRegressionChannelStrategy(period=5, num_std=2.0)
        prices = np.arange(20, dtype=float) + 100.0
        prices[-1] = np.nan
        df = pd.DataFrame({"close": prices}, index=pd.date_range("2023-01-01", periods=20))
        assert s.generate_signals({"A": df}) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        s = LinearRegressionChannelStrategy(period=5, num_std=2.0)
        rng = np.random.default_rng(0)
        data = {}
        for sym in ("A", "B"):
            p = 100.0 + np.cumsum(rng.normal(0, 1, 30))
            data[sym] = pd.DataFrame({"close": p}, index=pd.date_range("2023-01-01", periods=30))
        sigs = s.generate_signals(data)
        assert isinstance(sigs, list)

    def test_calculate_channel_length(self) -> None:
        s = LinearRegressionChannelStrategy(period=5, num_std=2.0)
        prices = np.arange(20, dtype=float) + 100.0
        df = pd.DataFrame({"close": prices}, index=pd.date_range("2023-01-01", periods=20))
        m, _u, _l = s._calculate_channel(df)
        assert len(m) == len(df)
        assert not np.isnan(m.iloc[-1])

    def test_generate_signals_buy_cross(self) -> None:
        prices = [101.15372494416204, 101.60220175892682, 101.63686603410349, 100.38914080568438, 101.04504703480339, 100.85333427023964, 101.2214800018586, 102.39245809181562, 103.71245809181562, 104.93145906086153, 107.6865233930668, 109.35164192224696, 109.10556374647425, 108.78726182292688, 111.61541254751586, 111.45208638922294, 111.90795104668977, 114.15281003175914, 116.36812600894173, 113.36812600894173]
        df = pd.DataFrame({"close": prices}, index=pd.date_range("2023-01-01", periods=20))
        s = LinearRegressionChannelStrategy(period=8, num_std=1.5)
        sigs = s.generate_signals({"A": df})
        assert len(sigs) == 1
        sig = sigs[0]
        assert sig.action == "buy"
        assert sig.strength == pytest.approx(0.5140536797457186)
        assert sig.price == pytest.approx(113.36812600894173)
        assert sig.metadata["signal_type"] == "uptrend_pullback"

    def test_generate_signals_sell_cross(self) -> None:
        prices = [98.76844408290893, 99.1622896833606, 99.70778200739898, 100.14032554140289, 99.10937732368409, 98.6877816656309, 98.02200084665154, 99.31057563461887, 98.99027183654144, 96.60820094261103, 96.50670659344212, 97.8889728425131, 98.07414855873567, 98.45362826878188, 97.98968953563079, 95.5183000494456, 93.20804229539266, 91.46209452065678, 90.83526248361706, 93.83526248361706]
        df = pd.DataFrame({"close": prices}, index=pd.date_range("2023-01-01", periods=20))
        s = LinearRegressionChannelStrategy(period=8, num_std=1.5)
        sigs = s.generate_signals({"A": df})
        assert len(sigs) == 1
        sig = sigs[0]
        assert sig.action == "sell"
        assert sig.strength == pytest.approx(0.5646350197591642)
        assert sig.price == pytest.approx(93.83526248361706)
        assert sig.metadata["signal_type"] == "downtrend_rally"

    def test_generate_signals_no_crossover(self) -> None:
        prices = np.arange(20, dtype=float) + 100.0
        df = pd.DataFrame({"close": prices}, index=pd.date_range("2023-01-01", periods=20))
        s = LinearRegressionChannelStrategy(period=5, num_std=2.0)
        assert s.generate_signals({"A": df}) == []

    def test_generate_signals_strength_bounded(self) -> None:
        prices = [101.15372494416204, 101.60220175892682, 101.63686603410349, 100.38914080568438, 101.04504703480339, 100.85333427023964, 101.2214800018586, 102.39245809181562, 103.71245809181562, 104.93145906086153, 107.6865233930668, 109.35164192224696, 109.10556374647425, 108.78726182292688, 111.61541254751586, 111.45208638922294, 111.90795104668977, 114.15281003175914, 116.36812600894173, 113.36812600894173]
        df = pd.DataFrame({"close": prices}, index=pd.date_range("2023-01-01", periods=20))
        s = LinearRegressionChannelStrategy(period=8, num_std=1.5)
        for sig in s.generate_signals({"A": df}):
            assert 0.0 <= sig.strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        s = LinearRegressionChannelStrategy(period=10, num_std=2.0)
        assert s.period == 10
        prices = np.arange(30, dtype=float) + 100.0
        pd.DataFrame({"close": prices}, index=pd.date_range("2023-01-01", periods=30))
