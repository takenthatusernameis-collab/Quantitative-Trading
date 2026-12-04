"""Tests for FisherTransformStrategy."""

from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import FisherTransformStrategy


def create_trending_data(symbol: str, days: int = 100, trend: float = 0.001) -> pd.DataFrame:
    """Create mock price data with a trend."""
    np.random.seed(42)
    dates = pd.date_range(end=datetime.now(), periods=days, freq="D")
    returns = np.random.normal(trend, 0.02, days)
    prices = 100 * np.exp(np.cumsum(returns))

    df = pd.DataFrame(
        {
            "open": prices * (1 + np.random.uniform(-0.005, 0.005, days)),
            "high": prices * (1 + np.random.uniform(0, 0.01, days)),
            "low": prices * (1 - np.random.uniform(0, 0.01, days)),
            "close": prices,
            "volume": np.random.randint(1000000, 10000000, days),
        },
        index=dates,
    )
    return df  # type: ignore[no-any-return]


def create_fisher_bullish_data(symbol: str, periods: int = 80) -> pd.DataFrame:
    """Create mock price data that produces a Fisher bullish crossover.

    Uses an oscillating median price (sine wave) that produces regular
    Fisher Transform oscillations. The bullish cross occurs at specific
    phase points in the cycle.
    """
    median = np.array([100.0 + 10.0 * np.sin(2 * np.pi * i / 20) for i in range(periods)])
    dates = pd.date_range("2023-01-01", periods=periods, freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": median,
            "high": median + 1.0,
            "low": median - 1.0,
            "close": median,
            "volume": np.full(periods, 1000),
        },
        index=dates,
    )


def create_fisher_bearish_data(symbol: str, periods: int = 80) -> pd.DataFrame:
    """Create mock price data that produces a Fisher bearish crossover.

    Same oscillating pattern but uses a different slice to catch the
    bearish crossover.
    """
    median = np.array([100.0 + 10.0 * np.sin(2 * np.pi * i / 20) for i in range(periods)])
    dates = pd.date_range("2023-01-01", periods=periods, freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": median,
            "high": median + 1.0,
            "low": median - 1.0,
            "close": median,
            "volume": np.full(periods, 1000),
        },
        index=dates,
    )


def create_flat_data(symbol: str, days: int = 50, price: float = 100.0) -> pd.DataFrame:
    """Create flat price data (no variation)."""
    dates = pd.date_range("2023-01-01", periods=days, freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": np.full(days, price),
            "high": np.full(days, price),
            "low": np.full(days, price),
            "close": np.full(days, price),
            "volume": np.full(days, 1000000),
        },
        index=dates,
    )


class TestFisherTransformStrategy:
    """Tests for FisherTransformStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = FisherTransformStrategy(period=14, name="Test_Fisher")
        assert strategy.name == "Test_Fisher"
        assert strategy.period == 14
        assert strategy.parameters == {"period": 14}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = FisherTransformStrategy()
        assert strategy.period == 9
        assert strategy.name == "Fisher_Transform"

    def test_validate_parameters(self) -> None:
        """Test parameter validation."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            FisherTransformStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            FisherTransformStrategy(period=-3)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient history (< period + 2)."""
        strategy = FisherTransformStrategy(period=9)
        # Need at least period + 2 = 11 bars
        data = {"AAPL": create_fisher_bullish_data("AAPL", periods=10)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_bullish_cross(self) -> None:
        """Test generate_signals detects a bullish Fisher/signal cross (buy signal)."""
        strategy = FisherTransformStrategy(period=9)
        # Slice at 19 bars produces a bullish cross in the oscillating pattern
        data = {"AAPL": create_fisher_bullish_data("AAPL", periods=80).iloc[:19]}
        signals = strategy.generate_signals(data)

        assert len(signals) >= 1
        for signal in signals:
            assert signal.symbol == "AAPL"
            assert signal.action == "buy"
            assert 0.0 <= signal.strength <= 1.0
            assert signal.price is not None
            assert signal.timestamp is not None
            assert signal.metadata.get("signal_type") == "bullish_cross"
            assert "fisher" in signal.metadata
            assert "signal_line" in signal.metadata
            assert signal.metadata.get("period") == 9

    def test_generate_signals_bearish_cross(self) -> None:
        """Test generate_signals detects a bearish Fisher/signal cross (sell signal)."""
        strategy = FisherTransformStrategy(period=9)
        # Slice at 29 bars produces a bearish cross
        data = {"AAPL": create_fisher_bearish_data("AAPL", periods=80).iloc[:29]}
        signals = strategy.generate_signals(data)

        assert len(signals) >= 1
        for signal in signals:
            assert signal.symbol == "AAPL"
            assert signal.action == "sell"
            assert 0.0 <= signal.strength <= 1.0
            assert signal.price is not None
            assert signal.timestamp is not None
            assert signal.metadata.get("signal_type") == "bearish_cross"
            assert "fisher" in signal.metadata
            assert "signal_line" in signal.metadata

    def test_generate_signals_no_cross(self) -> None:
        """Test generate_signals produces no signal when there is no cross."""
        strategy = FisherTransformStrategy(period=9)
        # Slice at 12 bars - no cross yet
        data = {"AAPL": create_fisher_bullish_data("AAPL", periods=80).iloc[:12]}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals with multiple symbols."""
        strategy = FisherTransformStrategy(period=9)
        data = {
            "AAPL": create_fisher_bullish_data("AAPL", periods=80).iloc[:19],
            "MSFT": create_fisher_bearish_data("MSFT", periods=80).iloc[:29],
        }
        signals = strategy.generate_signals(data)
        symbols = {s.symbol for s in signals}
        assert symbols.issubset({"AAPL", "MSFT"})
        actions = {s.symbol: s.action for s in signals}
        assert actions.get("AAPL") == "buy"
        assert actions.get("MSFT") == "sell"

    def test_generate_signals_skips_missing_columns(self) -> None:
        """Test generate_signals skips symbols missing required columns."""
        strategy = FisherTransformStrategy(period=9)
        df = create_fisher_bullish_data("AAPL", periods=80).iloc[:19]
        for column in ("high", "low", "close"):
            data = {"AAPL": df.drop(columns=[column])}
            assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when last close is NaN."""
        strategy = FisherTransformStrategy(period=9)
        df = create_fisher_bullish_data("AAPL", periods=80).iloc[:19].copy()
        df.iloc[-1, df.columns.get_loc("close")] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_when_fisher_is_nan(self) -> None:
        """Test generate_signals skips when Fisher values are NaN (flat data)."""
        strategy = FisherTransformStrategy(period=9)
        # Flat data produces NaN Fisher (zero span -> division by zero -> NaN)
        df = create_flat_data("AAPL", days=20)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_previous_fisher(self) -> None:
        """Test generate_signals skips when previous Fisher is NaN."""
        strategy = FisherTransformStrategy(period=9)
        df = create_fisher_bullish_data("AAPL", periods=80).iloc[:20].copy()
        # Corrupt the second-to-last bar's high/low to produce NaN Fisher
        df.iloc[-2, df.columns.get_loc("high")] = np.nan
        df.iloc[-2, df.columns.get_loc("low")] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_calculate_fisher_transform(self) -> None:
        """Test the Fisher Transform calculation internally."""
        strategy = FisherTransformStrategy(period=5)
        # Create simple test data with clear high/low pattern
        dates = pd.date_range("2023-01-01", periods=10, freq="D")
        df = pd.DataFrame(
            {
                "high": [10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0, 19.0],
                "low": [8.0, 9.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0],
                "close": [9.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0],
                "volume": [1000] * 10,
            },
            index=dates,
        )

        fisher = strategy._calculate_fisher_transform(df)

        # First (period-1) values should be NaN (insufficient window)
        assert pd.isna(fisher.iloc[0])
        assert pd.isna(fisher.iloc[1])
        assert pd.isna(fisher.iloc[2])
        assert pd.isna(fisher.iloc[3])

        # From index 4 onwards, should have finite values
        for i in range(4, 10):
            assert np.isfinite(fisher.iloc[i])

        # For steadily rising prices, Fisher should be positive
        assert fisher.iloc[-1] > 0.0

    def test_calculate_fisher_transform_flat(self) -> None:
        """Test Fisher Transform with flat prices (all NaN after period)."""
        strategy = FisherTransformStrategy(period=5)
        dates = pd.date_range("2023-01-01", periods=10, freq="D")
        df = pd.DataFrame(
            {
                "high": [100.0] * 10,
                "low": [100.0] * 10,
                "close": [100.0] * 10,
                "volume": [1000] * 10,
            },
            index=dates,
        )

        fisher = strategy._calculate_fisher_transform(df)

        # All values should be NaN because span is zero (high == low)
        for i in range(10):
            assert pd.isna(fisher.iloc[i])

    def test_calculate_fisher_transform_oscillating(self) -> None:
        """Test Fisher Transform with oscillating prices produces alternating signs."""
        strategy = FisherTransformStrategy(period=10)
        # Create sine wave pattern
        dates = pd.date_range("2023-01-01", periods=60, freq="D")
        median = 100.0 + 10.0 * np.sin(2 * np.pi * np.arange(60) / 20)
        df = pd.DataFrame(
            {
                "high": median + 1.0,
                "low": median - 1.0,
                "close": median,
                "volume": [1000] * 60,
            },
            index=dates,
        )

        fisher = strategy._calculate_fisher_transform(df)

        # Should have finite values after the initial period
        for i in range(10, 60):
            assert np.isfinite(fisher.iloc[i])

        # Fisher should oscillate (change sign at least once)
        finite_values = fisher.dropna().to_numpy()
        assert len(finite_values) > 10
        # Check that there are both positive and negative values
        assert np.any(finite_values > 0.0)
        assert np.any(finite_values < 0.0)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
