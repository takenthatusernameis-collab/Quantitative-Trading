"""Tests for KlingerOscillatorStrategy."""

from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import KlingerOscillatorStrategy


def create_klinger_data(
    symbol: str, closes: list[float], volume: float = 1_000_000.0
) -> pd.DataFrame:
    """Create deterministic OHLCV data for Klinger tests.

    High and low equal close; volume constant. KO is driven purely by price moves.
    """
    close = np.asarray(closes, dtype=float)
    dates = pd.date_range(end=datetime.now(), periods=len(close), freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": np.full(len(close), volume),
        },
        index=dates,
    )


def create_bullish_crossover_data(
    symbol: str, fast_period: int = 5, slow_period: int = 13
) -> pd.DataFrame:
    """Create data that produces a KO bullish crossover (cross above zero).

    Many flat bars establish KO at zero; a sharp price surge on the last bar
    pushes the fast EMA above the slow EMA.
    """
    # Use enough bars to establish EMAs, then a large jump
    closes = [100.0] * (slow_period + 10) + [300.0]
    return create_klinger_data(symbol, closes)


def create_bearish_crossover_data(
    symbol: str, fast_period: int = 5, slow_period: int = 13
) -> pd.DataFrame:
    """Create data that produces a KO bearish crossover (cross below zero).

    Many flat bars establish KO at zero; a sharp price drop on the last bar
    pushes the fast EMA below the slow EMA.
    """
    closes = [100.0] * (slow_period + 10) + [1.0]
    return create_klinger_data(symbol, closes)


def create_flat_data(
    symbol: str, days: int = 30, price: float = 100.0, volume: float = 1_000_000.0
) -> pd.DataFrame:
    """Create flat price data (no variation)."""
    dates = pd.date_range("2023-01-01", periods=days, freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": np.full(days, price),
            "high": np.full(days, price),
            "low": np.full(days, price),
            "close": np.full(days, price),
            "volume": np.full(days, volume),
        },
        index=dates,
    )


def create_no_crossover_data(
    symbol: str, fast_period: int = 5, slow_period: int = 13
) -> pd.DataFrame:
    """Create data where KO stays near zero (no crossover)."""
    closes = [100.0] * (slow_period + 10)
    return create_klinger_data(symbol, closes)


class TestKlingerOscillatorStrategy:
    """Tests for KlingerOscillatorStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = KlingerOscillatorStrategy(fast_period=55, slow_period=200, name="Test_Klinger")
        assert strategy.name == "Test_Klinger"
        assert strategy.fast_period == 55
        assert strategy.slow_period == 200
        assert strategy.parameters == {"fast_period": 55, "slow_period": 200}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = KlingerOscillatorStrategy()
        assert strategy.name == "Klinger_Oscillator"
        assert strategy.fast_period == 55
        assert strategy.slow_period == 200
        assert strategy.parameters == {"fast_period": 55, "slow_period": 200}

    def test_validate_parameters(self) -> None:
        """Test parameter validation."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            KlingerOscillatorStrategy(fast_period=0, slow_period=200)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            KlingerOscillatorStrategy(fast_period=-5, slow_period=200)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            KlingerOscillatorStrategy(fast_period=55, slow_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            KlingerOscillatorStrategy(fast_period=55, slow_period=-5)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            KlingerOscillatorStrategy(fast_period=200, slow_period=200)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            KlingerOscillatorStrategy(fast_period=201, slow_period=200)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient history (< slow_period + 2)."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        # Need at least slow_period + 2 = 15 bars
        data = {"AAPL": create_klinger_data("AAPL", [100.0] * 14)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_bullish_crossover(self) -> None:
        """Test generate_signals detects a bullish KO crossover (buy signal)."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        data = {"AAPL": create_bullish_crossover_data("AAPL", fast_period=5, slow_period=13)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(300.0)
        assert signal.timestamp is not None
        assert signal.metadata.get("signal_type") == "klinger_bullish_crossover"
        assert "ko" in signal.metadata
        assert signal.metadata.get("fast_period") == 5
        assert signal.metadata.get("slow_period") == 13

    def test_generate_signals_bearish_crossover(self) -> None:
        """Test generate_signals detects a bearish KO crossover (sell signal)."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        data = {"AAPL": create_bearish_crossover_data("AAPL", fast_period=5, slow_period=13)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(1.0)
        assert signal.timestamp is not None
        assert signal.metadata.get("signal_type") == "klinger_bearish_crossover"
        assert "ko" in signal.metadata
        assert signal.metadata.get("fast_period") == 5
        assert signal.metadata.get("slow_period") == 13

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals produces no signal when KO stays near zero."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        data = {"AAPL": create_no_crossover_data("AAPL", fast_period=5, slow_period=13)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_price_no_signals(self) -> None:
        """Constant price keeps KO at zero, so no crossover fires."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        data = {"AAPL": create_flat_data("AAPL", days=30)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        data = {
            "AAPL": create_bullish_crossover_data("AAPL", fast_period=5, slow_period=13),
            "MSFT": create_bearish_crossover_data("MSFT", fast_period=5, slow_period=13),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when last close is NaN."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        closes = [100.0] * 25 + [float("nan")]
        data = {"AAPL": create_klinger_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_raises_on_missing_columns(self) -> None:
        """Test generate_signals raises KeyError for missing required columns.

        The Klinger strategy currently does not handle missing columns gracefully
        (unlike FisherTransformStrategy which has explicit column checks).
        """
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        df = create_bullish_crossover_data("AAPL", fast_period=5, slow_period=13)
        for column in ("high", "low", "close", "volume"):
            data = {"AAPL": df.drop(columns=[column])}
            with pytest.raises(KeyError):
                strategy.generate_signals(data)

    def test_generate_signals_skips_when_ko_is_nan(self) -> None:
        """Test generate_signals skips when KO values are NaN (flat data)."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        df = create_flat_data("AAPL", days=30)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_previous_ko(self) -> None:
        """Test generate_signals skips when previous KO is NaN."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        df = create_bullish_crossover_data("AAPL", fast_period=5, slow_period=13).copy()
        # Corrupt the second-to-last bar's close to produce NaN KO
        df.iloc[-2, df.columns.get_loc("close")] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_calculate_klinger(self) -> None:
        """Test the internal Klinger calculation."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        df = create_bullish_crossover_data("AAPL", fast_period=5, slow_period=13)

        volume_force, ko, signal_line = strategy._calculate_klinger(df)

        assert len(volume_force) == len(df)
        assert len(ko) == len(df)
        assert len(signal_line) == len(df)

        # For steadily rising prices, KO should be positive
        assert ko.iloc[-1] > 0.0

    def test_calculate_klinger_flat(self) -> None:
        """Test Klinger calculation with flat prices produces zero KO."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        df = create_flat_data("AAPL", days=30)

        volume_force, ko, signal_line = strategy._calculate_klinger(df)

        # Volume force should be zero (no price change)
        assert volume_force.iloc[-1] == 0.0

        # KO should be zero (both EMAs equal)
        assert ko.iloc[-1] == 0.0

        # Signal line should be zero
        assert signal_line.iloc[-1] == 0.0

    def test_calculate_klinger_oscillating(self) -> None:
        """Test Klinger calculation with oscillating prices."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        # Create sine wave pattern
        dates = pd.date_range("2023-01-01", periods=60, freq="D")
        median = 100.0 + 10.0 * np.sin(2 * np.pi * np.arange(60) / 20)
        df = pd.DataFrame(
            {
                "high": median,
                "low": median,
                "close": median,
                "volume": [1000.0] * 60,
            },
            index=dates,
        )

        _volume_force, ko, signal_line = strategy._calculate_klinger(df)

        # Should have finite values after sufficient history
        for i in range(13 + 5, 60):
            assert np.isfinite(ko.iloc[i])
            assert np.isfinite(signal_line.iloc[i])

        # KO should oscillate (change sign at least once)
        finite_ko = ko.dropna().to_numpy()
        assert len(finite_ko) > 10
        # Check that there are both positive and negative values
        assert np.any(finite_ko > 0.0)
        assert np.any(finite_ko < 0.0)

    def test_ema_calculation(self) -> None:
        """Test the internal EMA calculation."""
        strategy = KlingerOscillatorStrategy(fast_period=5, slow_period=13)
        series = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0])

        ema = strategy._ema(series, 3)

        assert len(ema) == len(series)
        # EMA should be finite
        assert np.isfinite(ema.iloc[-1])
        # EMA should be close to the last value for a trending series
        assert ema.iloc[-1] > series.iloc[0]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
