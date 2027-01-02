"""Tests for CoppockCurveStrategy."""

from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import CoppockCurveStrategy


def create_flat_then_jump_data(symbol: str, days: int = 30, jump_to: float = 200.0) -> pd.DataFrame:
    """Flat prices then a jump on the last bar (coppock crosses above zero)."""
    dates = pd.date_range(end=datetime.now(), periods=days, freq="D")
    prices = np.full(days, 100.0, dtype=float)
    prices[-1] = jump_to
    df = pd.DataFrame(
        {
            "open": prices,
            "high": prices * 1.01,
            "low": prices * 0.99,
            "close": prices,
            "volume": np.full(days, 1_000_000),
        },
        index=dates,
    )
    result: pd.DataFrame = df
    return result


def create_flat_then_drop_data(symbol: str, days: int = 30, drop_to: float = 50.0) -> pd.DataFrame:
    """Flat prices then a drop on the last bar (coppock crosses below zero)."""
    dates = pd.date_range(end=datetime.now(), periods=days, freq="D")
    prices = np.full(days, 100.0, dtype=float)
    prices[-1] = drop_to
    df = pd.DataFrame(
        {
            "open": prices,
            "high": prices * 1.01,
            "low": prices * 0.99,
            "close": prices,
            "volume": np.full(days, 1_000_000),
        },
        index=dates,
    )
    result: pd.DataFrame = df
    return result


def create_steady_rise_data(symbol: str, days: int = 40) -> pd.DataFrame:
    """Steadily rising prices (coppock stays positive, no cross at the end)."""
    dates = pd.date_range(end=datetime.now(), periods=days, freq="D")
    prices = 100.0 + np.arange(days) * 2.0
    df = pd.DataFrame(
        {
            "open": prices,
            "high": prices * 1.01,
            "low": prices * 0.99,
            "close": prices,
            "volume": np.full(days, 1_000_000),
        },
        index=dates,
    )
    result: pd.DataFrame = df
    return result


class TestCoppockCurveStrategy:
    """Tests for CoppockCurveStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = CoppockCurveStrategy(
            long_period=14, short_period=11, wma_period=10, name="Test_Coppock"
        )
        assert strategy.name == "Test_Coppock"
        assert strategy.long_period == 14
        assert strategy.short_period == 11
        assert strategy.wma_period == 10
        assert strategy.parameters["long_period"] == 14
        assert strategy.parameters["short_period"] == 11
        assert strategy.parameters["wma_period"] == 10

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = CoppockCurveStrategy()
        assert strategy.long_period == 14
        assert strategy.short_period == 11
        assert strategy.wma_period == 10

    def test_validate_parameters(self) -> None:
        """Test parameter validation."""
        with pytest.raises(ValueError, match="invalid long_period: the value must be positive"):
            CoppockCurveStrategy(long_period=0)
        with pytest.raises(ValueError, match="invalid long_period: the value must be positive"):
            CoppockCurveStrategy(long_period=-5)
        with pytest.raises(ValueError, match="invalid short_period: the value must be positive"):
            CoppockCurveStrategy(short_period=0)
        with pytest.raises(ValueError, match="invalid short_period: the value must be positive"):
            CoppockCurveStrategy(short_period=-5)
        with pytest.raises(ValueError, match="invalid wma_period: the value must be positive"):
            CoppockCurveStrategy(wma_period=0)
        with pytest.raises(ValueError, match="invalid wma_period: the value must be positive"):
            CoppockCurveStrategy(wma_period=-5)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient history (< long_period + wma_period + 2)."""
        strategy = CoppockCurveStrategy(long_period=14, short_period=11, wma_period=10)
        # min_history = 14 + 10 + 2 = 26
        data = {"AAPL": create_flat_then_jump_data("AAPL", days=25)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_cross_above_zero(self) -> None:
        """Test generate_signals detects a coppock cross above zero (buy signal)."""
        strategy = CoppockCurveStrategy(long_period=14, short_period=11, wma_period=10)
        data = {"AAPL": create_flat_then_jump_data("AAPL", days=30, jump_to=200.0)}
        signals = strategy.generate_signals(data)

        assert len(signals) >= 1
        for signal in signals:
            assert signal.symbol == "AAPL"
            assert signal.action == "buy"
            assert 0.0 <= signal.strength <= 1.0
            assert signal.price is not None
            assert signal.timestamp is not None
            assert signal.metadata.get("signal_type") == "coppock_cross_above_zero"
            assert "coppock" in signal.metadata
            assert "coppock_prev" in signal.metadata

    def test_generate_signals_cross_below_zero(self) -> None:
        """Test generate_signals detects a coppock cross below zero (sell signal)."""
        strategy = CoppockCurveStrategy(long_period=14, short_period=11, wma_period=10)
        data = {"AAPL": create_flat_then_drop_data("AAPL", days=30, drop_to=50.0)}
        signals = strategy.generate_signals(data)

        assert len(signals) >= 1
        for signal in signals:
            assert signal.symbol == "AAPL"
            assert signal.action == "sell"
            assert 0.0 <= signal.strength <= 1.0
            assert signal.price is not None
            assert signal.timestamp is not None
            assert signal.metadata.get("signal_type") == "coppock_cross_below_zero"

    def test_generate_signals_no_cross(self) -> None:
        """Test generate_signals produces no signal when there is no zero cross."""
        strategy = CoppockCurveStrategy(long_period=14, short_period=11, wma_period=10)
        data = {"AAPL": create_steady_rise_data("AAPL", days=40)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals with multiple symbols."""
        strategy = CoppockCurveStrategy(long_period=14, short_period=11, wma_period=10)
        data = {
            "AAPL": create_flat_then_jump_data("AAPL", days=30, jump_to=200.0),
            "MSFT": create_flat_then_drop_data("MSFT", days=30, drop_to=50.0),
        }
        signals = strategy.generate_signals(data)
        symbols = {s.symbol for s in signals}
        assert symbols.issubset({"AAPL", "MSFT"})
        actions = {s.action for s in signals}
        assert "buy" in actions
        assert "sell" in actions

    def test_rate_of_change(self) -> None:
        """Test the rate-of-change calculation."""
        strategy = CoppockCurveStrategy(long_period=14, short_period=11, wma_period=10)
        close = pd.Series([100.0, 110.0, 120.0, 130.0])
        roc = strategy._rate_of_change(close, 2)
        # First two values are NaN (shift(2) has no prior value)
        assert pd.isna(roc.iloc[0])
        assert pd.isna(roc.iloc[1])
        # (120 - 100) / 100 * 100 = 20
        assert roc.iloc[2] == 20.0
        # (130 - 110) / 110 * 100
        assert abs(roc.iloc[3] - 20.0 / 1.1) < 1e-9

    def test_wma(self) -> None:
        """Test the weighted moving average calculation."""
        strategy = CoppockCurveStrategy(long_period=14, short_period=11, wma_period=10)
        series = pd.Series([1.0, 2.0, 3.0, 4.0])
        wma = strategy._wma(series, 2)
        # index 0: only value 1 with weight 2 -> 1.0
        assert wma.iloc[0] == 1.0
        # index 1: (1*1 + 2*2) / (1 + 2) = 5/3
        assert abs(wma.iloc[1] - 5.0 / 3.0) < 1e-9
        # index 2: (2*1 + 3*2) / 3 = 8/3
        assert abs(wma.iloc[2] - 8.0 / 3.0) < 1e-9

    def test_coppock_calculation_flat(self) -> None:
        """Flat prices produce a zero coppock curve (no momentum)."""
        strategy = CoppockCurveStrategy(long_period=14, short_period=11, wma_period=10)
        close = pd.Series([100.0] * 40)
        coppock = strategy._coppock_curve(close)
        # After sufficient history, roc is 0 and WMA of zeros is 0.
        assert coppock.iloc[-1] == 0.0
        assert coppock.iloc[-2] == 0.0

    def test_coppock_calculation_rising(self) -> None:
        """Strongly rising prices produce a positive coppock reading."""
        strategy = CoppockCurveStrategy(long_period=14, short_period=11, wma_period=10)
        close = pd.Series(100.0 + np.arange(60) * 5.0)
        coppock = strategy._coppock_curve(close)
        assert coppock.iloc[-1] > 0.0

    def test_coppock_calculation_falling(self) -> None:
        """Strongly falling prices produce a negative coppock reading."""
        strategy = CoppockCurveStrategy(long_period=14, short_period=11, wma_period=10)
        close = pd.Series(100.0 * np.exp(-np.arange(60) * 0.05))
        coppock = strategy._coppock_curve(close)
        assert coppock.iloc[-1] < 0.0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
