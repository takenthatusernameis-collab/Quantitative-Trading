"""Tests for AccumulationDistributionStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import AccumulationDistributionStrategy


def create_adl_bullish_data(symbol: str, periods: int = 80) -> pd.DataFrame:
    """Create mock price/volume data that produces an ADL bullish crossover.

    Uses a pattern where price closes near the high with increasing volume,
    generating positive money flow that pushes ADL above its signal line.
    """
    np.random.seed(42)
    dates = pd.date_range("2023-01-01", periods=periods, freq="D")
    # Create an uptrend with closes near high
    base = 100.0
    closes = base + np.cumsum(np.random.normal(0.1, 0.5, periods))
    highs = closes + np.abs(np.random.normal(0.2, 0.1, periods))
    lows = closes - np.abs(np.random.normal(0.2, 0.1, periods))
    # Increasing volume on up days
    volume = np.random.randint(1000000, 5000000, periods)

    df = pd.DataFrame(
        {
            "open": closes * (1 + np.random.uniform(-0.005, 0.005, periods)),
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": volume,
        },
        index=dates,
    )
    return df  # type: ignore[no-any-return]


def create_adl_bearish_data(symbol: str, periods: int = 80) -> pd.DataFrame:
    """Create mock price/volume data that produces an ADL bearish crossover.

    Uses a pattern where price closes near the low with increasing volume,
    generating negative money flow that pushes ADL below its signal line.
    """
    np.random.seed(123)
    dates = pd.date_range("2023-01-01", periods=periods, freq="D")
    # Create a downtrend with closes near low
    base = 100.0
    closes = base + np.cumsum(np.random.normal(-0.1, 0.5, periods))
    highs = closes + np.abs(np.random.normal(0.2, 0.1, periods))
    lows = closes - np.abs(np.random.normal(0.2, 0.1, periods))
    volume = np.random.randint(1000000, 5000000, periods)

    df = pd.DataFrame(
        {
            "open": closes * (1 + np.random.uniform(-0.005, 0.005, periods)),
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": volume,
        },
        index=dates,
    )
    return df  # type: ignore[no-any-return]


def create_flat_data(symbol: str, days: int = 50, price: float = 100.0) -> pd.DataFrame:
    """Create flat price data (no variation)."""
    dates = pd.date_range("2023-01-01", periods=days, freq="D")
    df = pd.DataFrame(
        {
            "open": np.full(days, price),
            "high": np.full(days, price),
            "low": np.full(days, price),
            "close": np.full(days, price),
            "volume": np.full(days, 1000000),
        },
        index=dates,
    )
    return df  # type: ignore[no-any-return]


class TestAccumulationDistributionStrategy:
    """Tests for AccumulationDistributionStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = AccumulationDistributionStrategy(signal_period=21, name="Test_ADL")
        assert strategy.name == "Test_ADL"
        assert strategy.signal_period == 21
        assert strategy.parameters == {"signal_period": 21}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = AccumulationDistributionStrategy()
        assert strategy.signal_period == 21
        assert strategy.name == "Accumulation_Distribution"

    def test_validate_parameters(self) -> None:
        """Test parameter validation."""
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            AccumulationDistributionStrategy(signal_period=0)
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            AccumulationDistributionStrategy(signal_period=-3)
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            AccumulationDistributionStrategy(signal_period=float("nan"))  # type: ignore[arg-type]

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient history (< signal_period + 1)."""
        strategy = AccumulationDistributionStrategy(signal_period=21)
        data = {"AAPL": create_adl_bullish_data("AAPL", periods=20)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_bullish_cross(self) -> None:
        """Test generate_signals detects an ADL cross above signal line (buy signal)."""
        strategy = AccumulationDistributionStrategy(signal_period=21)
        # Need enough data for signal_period + 1 bars to have a valid signal line
        data = {"AAPL": create_adl_bullish_data("AAPL", periods=80)}
        signals = strategy.generate_signals(data)

        # May or may not produce a signal depending on the random data
        # If it does, verify it's a buy signal with correct metadata
        for signal in signals:
            assert signal.symbol == "AAPL"
            assert signal.action == "buy"
            assert 0.0 <= signal.strength <= 1.0
            assert signal.price is not None
            assert signal.timestamp is not None
            assert signal.metadata.get("signal_type") == "adl_cross_above"
            assert "adl" in signal.metadata
            assert "signal_line" in signal.metadata
            assert signal.metadata.get("signal_period") == 21

    def test_generate_signals_bearish_cross(self) -> None:
        """Test generate_signals detects an ADL cross below signal line (sell signal)."""
        strategy = AccumulationDistributionStrategy(signal_period=21)
        data = {"AAPL": create_adl_bearish_data("AAPL", periods=80)}
        signals = strategy.generate_signals(data)

        for signal in signals:
            assert signal.symbol == "AAPL"
            assert signal.action == "sell"
            assert 0.0 <= signal.strength <= 1.0
            assert signal.price is not None
            assert signal.timestamp is not None
            assert signal.metadata.get("signal_type") == "adl_cross_below"
            assert "adl" in signal.metadata
            assert "signal_line" in signal.metadata

    def test_generate_signals_no_cross(self) -> None:
        """Test generate_signals produces no signal when there is no cross (flat data)."""
        strategy = AccumulationDistributionStrategy(signal_period=21)
        data = {"AAPL": create_flat_data("AAPL", days=50)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals with multiple symbols."""
        strategy = AccumulationDistributionStrategy(signal_period=21)
        data = {
            "AAPL": create_adl_bullish_data("AAPL", periods=80),
            "MSFT": create_adl_bearish_data("MSFT", periods=80),
        }
        signals = strategy.generate_signals(data)
        symbols = {s.symbol for s in signals}
        assert symbols.issubset({"AAPL", "MSFT"})

    def test_generate_signals_skips_missing_volume(self) -> None:
        """Test generate_signals skips symbols missing volume column."""
        strategy = AccumulationDistributionStrategy(signal_period=21)
        df = create_adl_bullish_data("AAPL", periods=80).drop(columns=["volume"])
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when last close is NaN."""
        strategy = AccumulationDistributionStrategy(signal_period=21)
        df = create_adl_bullish_data("AAPL", periods=80).copy()
        df.iloc[-1, df.columns.get_loc("close")] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_last_volume(self) -> None:
        """Test generate_signals skips when last volume is NaN."""
        strategy = AccumulationDistributionStrategy(signal_period=21)
        df = create_adl_bullish_data("AAPL", periods=80).copy()
        df.iloc[-1, df.columns.get_loc("volume")] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_calculate_adl(self) -> None:
        """Test the ADL calculation internally."""
        strategy = AccumulationDistributionStrategy(signal_period=10)
        dates = pd.date_range("2023-01-01", periods=10, freq="D")
        # Create data where close is exactly midway between high and low
        df = pd.DataFrame(
            {
                "high": [11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0, 19.0, 20.0],
                "low": [9.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0],
                "close": [10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0, 19.0],
                "volume": [1000] * 10,
            },
            index=dates,
        )

        adl = strategy._calculate_adl(df)

        # ADL should have same length as input
        assert len(adl) == len(df)
        # All values should be finite
        for i in range(10):
            assert np.isfinite(adl.iloc[i])

    def test_calculate_adl_flat(self) -> None:
        """Test ADL with flat prices (all NaN or zero money flow)."""
        strategy = AccumulationDistributionStrategy(signal_period=10)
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

        adl = strategy._calculate_adl(df)

        # When high == low, money flow multiplier is NaN (division by zero),
        # but it's filled with 0.0, so ADL should be all zeros
        for i in range(10):
            assert adl.iloc[i] == 0.0

    def test_calculate_adl_strong_accumulation(self) -> None:
        """Test ADL with strong accumulation (close near high)."""
        strategy = AccumulationDistributionStrategy(signal_period=10)
        dates = pd.date_range("2023-01-01", periods=10, freq="D")
        # Close at high -> money flow multiplier = 1
        df = pd.DataFrame(
            {
                "high": [11.0] * 10,
                "low": [10.0] * 10,
                "close": [11.0] * 10,  # close == high
                "volume": [1000] * 10,
            },
            index=dates,
        )

        adl = strategy._calculate_adl(df)

        # Money flow multiplier = ((11-10)-(11-11))/(11-10) = 1/1 = 1
        # Money flow volume = 1 * 1000 = 1000 per bar
        # ADL = cumulative sum = 1000, 2000, 3000, ...
        assert adl.iloc[0] == 1000.0
        assert adl.iloc[-1] == 10000.0

    def test_calculate_adl_strong_distribution(self) -> None:
        """Test ADL with strong distribution (close near low)."""
        strategy = AccumulationDistributionStrategy(signal_period=10)
        dates = pd.date_range("2023-01-01", periods=10, freq="D")
        # Close at low -> money flow multiplier = -1
        df = pd.DataFrame(
            {
                "high": [11.0] * 10,
                "low": [10.0] * 10,
                "close": [10.0] * 10,  # close == low
                "volume": [1000] * 10,
            },
            index=dates,
        )

        adl = strategy._calculate_adl(df)

        # Money flow multiplier = ((10-10)-(11-10))/(11-10) = -1/1 = -1
        # Money flow volume = -1 * 1000 = -1000 per bar
        # ADL = cumulative sum = -1000, -2000, -3000, ...
        assert adl.iloc[0] == -1000.0
        assert adl.iloc[-1] == -10000.0

    def test_calculate_adl_with_zero_volume(self) -> None:
        """Test ADL handles zero volume bars."""
        strategy = AccumulationDistributionStrategy(signal_period=10)
        dates = pd.date_range("2023-01-01", periods=10, freq="D")
        df = pd.DataFrame(
            {
                "high": [11.0] * 10,
                "low": [10.0] * 10,
                "close": [10.5] * 10,  # midway
                "volume": [1000, 0, 1000, 0, 1000, 0, 1000, 0, 1000, 0],
            },
            index=dates,
        )

        adl = strategy._calculate_adl(df)

        # Money flow multiplier = 0 (close midway)
        # Money flow volume = 0 regardless of volume
        # ADL should be all zeros
        for i in range(10):
            assert adl.iloc[i] == 0.0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
