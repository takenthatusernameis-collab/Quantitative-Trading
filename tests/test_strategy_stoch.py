"""Tests for StochasticOscillatorStrategy."""

from typing import cast

import pandas as pd
import pytest

from quant_trading.strategies.examples import StochasticOscillatorStrategy


def create_stoch_data(
    symbol: str,
    closes: list[float],
    highs: list[float] | None = None,
    lows: list[float] | None = None,
) -> pd.DataFrame:
    """Create deterministic OHLC data for Stochastic Oscillator tests."""
    n = len(closes)
    if highs is None:
        highs = [c + 1.0 for c in closes]
    if lows is None:
        lows = [c - 1.0 for c in closes]
    dates = pd.date_range("2023-01-01", periods=n, freq="D")
    frame = pd.DataFrame(
        {
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": [1_000_000] * n,
        },
        index=dates,
    )
    return cast(pd.DataFrame, frame)


class TestStochasticOscillatorStrategy:
    """Tests for StochasticOscillatorStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = StochasticOscillatorStrategy(
            k_period=10, d_period=2, oversold=30, overbought=70, use_midline=True, name="Test_Stoch"
        )
        assert strategy.name == "Test_Stoch"
        assert strategy.k_period == 10
        assert strategy.d_period == 2
        assert strategy.oversold == 30
        assert strategy.overbought == 70
        assert strategy.use_midline is True
        assert strategy.parameters == {
            "k_period": 10,
            "d_period": 2,
            "oversold": 30,
            "overbought": 70,
            "use_midline": True,
        }

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = StochasticOscillatorStrategy()
        assert strategy.k_period == 14
        assert strategy.d_period == 3
        assert strategy.oversold == 20
        assert strategy.overbought == 80
        assert strategy.use_midline is False
        assert strategy.name == "Stochastic_Oscillator"
        assert strategy.parameters == {
            "k_period": 14,
            "d_period": 3,
            "oversold": 20,
            "overbought": 80,
            "use_midline": False,
        }

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive periods and invalid thresholds."""
        with pytest.raises(ValueError, match="the value must be positive"):
            StochasticOscillatorStrategy(k_period=0)
        with pytest.raises(ValueError, match="the value must be positive"):
            StochasticOscillatorStrategy(d_period=-5)
        with pytest.raises(ValueError, match="the value must be between 0 and 100"):
            StochasticOscillatorStrategy(oversold=0)
        with pytest.raises(ValueError, match="the value must be between 0 and 100"):
            StochasticOscillatorStrategy(overbought=100)
        with pytest.raises(ValueError, match="the value must be less than overbought"):
            StochasticOscillatorStrategy(oversold=50, overbought=50)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                StochasticOscillatorStrategy(k_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                StochasticOscillatorStrategy(d_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                StochasticOscillatorStrategy(oversold=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                StochasticOscillatorStrategy(overbought=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_positive_period(self) -> None:
        """Test that positive periods and valid thresholds are accepted."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3, oversold=15, overbought=85)
        assert strategy.k_period == 5
        assert strategy.d_period == 3
        assert strategy.oversold == 15
        assert strategy.overbought == 85

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than k_period + d_period + 1."""
        # k=5, d=3 -> needs at least 9 bars; 8 is insufficient.
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3)
        data = {"AAPL": create_stoch_data("AAPL", [100.0] * 8)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects %K crossing above %D in oversold territory (buy)."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3, oversold=20, overbought=80)
        # Constructed data: downtrend pushes %K/%D low, then gentle upturn crosses %D while still oversold
        closes = [
            100.00,
            98.59,
            99.68,
            100.41,
            101.41,
            101.29,
            102.05,
            103.00,
            103.06,
            101.25,
            101.87,
            103.89,
            102.66,
            101.58,
            100.25,
            97.69,
        ]
        highs = [
            101.40,
            100.07,
            101.12,
            101.02,
            102.51,
            101.88,
            102.64,
            103.89,
            104.87,
            101.96,
            103.74,
            105.43,
            103.55,
            103.11,
            100.88,
            99.01,
        ]
        lows = [
            99.18,
            98.09,
            98.63,
            99.83,
            99.64,
            100.40,
            100.81,
            101.99,
            101.26,
            100.62,
            101.09,
            102.27,
            101.90,
            100.29,
            99.71,
            95.77,
        ]
        data = {"AAPL": create_stoch_data("AAPL", closes, highs, lows)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(97.69)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.506211180125)
        assert signal.metadata["signal_type"] == "oversold_crossover"
        assert signal.metadata["k_percent"] == pytest.approx(19.8757763975)
        assert signal.metadata["d_percent"] == pytest.approx(18.1378707009)

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects %K crossing below %D in overbought territory (sell)."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3, oversold=20, overbought=80)
        # Constructed data: uptrend pushes %K/%D high, then gentle downturn crosses %D while still overbought
        closes = [
            100.00,
            101.60,
            103.56,
            101.83,
            104.36,
            106.02,
            104.95,
            105.52,
            106.00,
            106.06,
            107.67,
            110.29,
            110.33,
            112.76,
            114.57,
            117.53,
        ]
        highs = [
            101.84,
            102.61,
            104.62,
            102.48,
            105.73,
            106.58,
            106.14,
            106.83,
            106.93,
            107.45,
            108.21,
            110.85,
            112.06,
            113.80,
            115.27,
            118.82,
        ]
        lows = [
            98.35,
            100.78,
            102.12,
            101.21,
            103.78,
            104.73,
            103.63,
            104.06,
            104.41,
            104.10,
            106.39,
            109.31,
            108.63,
            111.86,
            113.42,
            116.91,
        ]
        data = {"AAPL": create_stoch_data("AAPL", closes, highs, lows)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(117.53)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.8670264966)
        assert signal.metadata["signal_type"] == "overbought_crossover"
        assert signal.metadata["k_percent"] == pytest.approx(87.3405299313)
        assert signal.metadata["d_percent"] == pytest.approx(89.5786658546)

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when %K never crosses %D."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3)
        # Steady uptrend keeps %K and %D roughly parallel
        closes = [100.0 + i * 0.5 for i in range(20)]
        data = {"AAPL": create_stoch_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data (%K is NaN)."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3)
        data = {"AAPL": create_stoch_data("AAPL", [100.0] * 30)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3, oversold=20, overbought=80)
        # BUY pattern for AAPL
        closes_buy = [
            100.00,
            98.59,
            99.68,
            100.41,
            101.41,
            101.29,
            102.05,
            103.00,
            103.06,
            101.25,
            101.87,
            103.89,
            102.66,
            101.58,
            100.25,
            97.69,
        ]
        highs_buy = [
            101.40,
            100.07,
            101.12,
            101.02,
            102.51,
            101.88,
            102.64,
            103.89,
            104.87,
            101.96,
            103.74,
            105.43,
            103.55,
            103.11,
            100.88,
            99.01,
        ]
        lows_buy = [
            99.18,
            98.09,
            98.63,
            99.83,
            99.64,
            100.40,
            100.81,
            101.99,
            101.26,
            100.62,
            101.09,
            102.27,
            101.90,
            100.29,
            99.71,
            95.77,
        ]
        # SELL pattern for MSFT
        closes_sell = [
            100.00,
            101.60,
            103.56,
            101.83,
            104.36,
            106.02,
            104.95,
            105.52,
            106.00,
            106.06,
            107.67,
            110.29,
            110.33,
            112.76,
            114.57,
            117.53,
        ]
        highs_sell = [
            101.84,
            102.61,
            104.62,
            102.48,
            105.73,
            106.58,
            106.14,
            106.83,
            106.93,
            107.45,
            108.21,
            110.85,
            112.06,
            113.80,
            115.27,
            118.82,
        ]
        lows_sell = [
            98.35,
            100.78,
            102.12,
            101.21,
            103.78,
            104.73,
            103.63,
            104.06,
            104.41,
            104.10,
            106.39,
            109.31,
            108.63,
            111.86,
            113.42,
            116.91,
        ]
        data = {
            "AAPL": create_stoch_data("AAPL", closes_buy, highs_buy, lows_buy),
            "MSFT": create_stoch_data("MSFT", closes_sell, highs_sell, lows_sell),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3)
        closes = [100.0] * 15 + [float("nan")]
        df = create_stoch_data("AAPL", closes)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_k(self) -> None:
        """Test generate_signals skips when the last %K value is NaN."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3)
        # Flat data has zero range, so %K is NaN while the last close is valid.
        df = create_stoch_data("AAPL", [100.0] * 30)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_calculate_stochastic_up(self) -> None:
        """Test %K is positive on a momentum reversal to the upside."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3)
        closes = [
            100.00,
            98.59,
            99.68,
            100.41,
            101.41,
            101.29,
            102.05,
            103.00,
            103.06,
            101.25,
            101.87,
            103.89,
            102.66,
            101.58,
            100.25,
            97.69,
        ]
        highs = [
            101.40,
            100.07,
            101.12,
            101.02,
            102.51,
            101.88,
            102.64,
            103.89,
            104.87,
            101.96,
            103.74,
            105.43,
            103.55,
            103.11,
            100.88,
            99.01,
        ]
        lows = [
            99.18,
            98.09,
            98.63,
            99.83,
            99.64,
            100.40,
            100.81,
            101.99,
            101.26,
            100.62,
            101.09,
            102.27,
            101.90,
            100.29,
            99.71,
            95.77,
        ]
        df = create_stoch_data("AAPL", closes, highs, lows)
        k, _ = strategy._calculate_stochastic(df["high"], df["low"], df["close"])
        assert k.iloc[-1] == pytest.approx(19.8757763975)
        assert k.iloc[-1] > 0

    def test_calculate_stochastic_down(self) -> None:
        """Test %K is positive on a momentum reversal to the downside."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3)
        closes = [
            100.00,
            101.60,
            103.56,
            101.83,
            104.36,
            106.02,
            104.95,
            105.52,
            106.00,
            106.06,
            107.67,
            110.29,
            110.33,
            112.76,
            114.57,
            117.53,
        ]
        highs = [
            101.84,
            102.61,
            104.62,
            102.48,
            105.73,
            106.58,
            106.14,
            106.83,
            106.93,
            107.45,
            108.21,
            110.85,
            112.06,
            113.80,
            115.27,
            118.82,
        ]
        lows = [
            98.35,
            100.78,
            102.12,
            101.21,
            103.78,
            104.73,
            103.63,
            104.06,
            104.41,
            104.10,
            106.39,
            109.31,
            108.63,
            111.86,
            113.42,
            116.91,
        ]
        df = create_stoch_data("AAPL", closes, highs, lows)
        k, _ = strategy._calculate_stochastic(df["high"], df["low"], df["close"])
        assert k.iloc[-1] == pytest.approx(87.3405299313)
        assert k.iloc[-1] > 0

    def test_calculate_stochastic_flat(self) -> None:
        """Test %K is NaN on flat data (zero-range denominator)."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3)
        # True flat data: high == low == close, so denominator is zero
        k, _ = strategy._calculate_stochastic(
            pd.Series([100.0] * 30), pd.Series([100.0] * 30), pd.Series([100.0] * 30)
        )
        assert pd.isna(k.iloc[-1])

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3, oversold=20, overbought=80)
        closes = [
            100.00,
            98.59,
            99.68,
            100.41,
            101.41,
            101.29,
            102.05,
            103.00,
            103.06,
            101.25,
            101.87,
            103.89,
            102.66,
            101.58,
            100.25,
            97.69,
        ]
        highs = [
            101.40,
            100.07,
            101.12,
            101.02,
            102.51,
            101.88,
            102.64,
            103.89,
            104.87,
            101.96,
            103.74,
            105.43,
            103.55,
            103.11,
            100.88,
            99.01,
        ]
        lows = [
            99.18,
            98.09,
            98.63,
            99.83,
            99.64,
            100.40,
            100.81,
            101.99,
            101.26,
            100.62,
            101.09,
            102.27,
            101.90,
            100.29,
            99.71,
            95.77,
        ]
        data = {"AAPL": create_stoch_data("AAPL", closes, highs, lows)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with custom larger periods (k=14, d=3)."""
        strategy = StochasticOscillatorStrategy(k_period=14, d_period=3, oversold=20, overbought=80)
        # Default periods - need at least 18 bars; construct a downtrend then upturn
        closes = [
            100.00,
            100.34,
            99.27,
            98.94,
            100.35,
            98.56,
            98.34,
            99.46,
            98.89,
            98.48,
            98.52,
            99.81,
            99.43,
            99.20,
            98.97,
            100.82,
            102.66,
            103.57,
            103.99,
            104.69,
            105.98,
            105.36,
            106.40,
            105.53,
            105.15,
            103.09,
        ]
        highs = [
            101.45,
            100.98,
            100.42,
            100.08,
            101.59,
            99.70,
            99.31,
            100.60,
            100.73,
            100.39,
            99.77,
            101.25,
            100.10,
            100.17,
            100.09,
            102.62,
            103.54,
            104.79,
            105.97,
            105.97,
            107.40,
            106.04,
            108.14,
            106.94,
            106.47,
            104.10,
        ]
        lows = [
            99.04,
            99.21,
            97.75,
            97.12,
            99.09,
            97.06,
            96.97,
            98.02,
            97.38,
            96.71,
            97.90,
            98.17,
            98.56,
            98.40,
            97.61,
            100.18,
            100.83,
            102.13,
            102.41,
            104.16,
            104.59,
            104.02,
            105.66,
            104.80,
            103.61,
            102.11,
        ]
        data = {"AAPL": create_stoch_data("AAPL", closes, highs, lows)}
        signals = strategy.generate_signals(data)
        # This specific data may or may not produce a signal; just ensure no crash
        assert isinstance(signals, list)

    def test_generate_signals_missing_high_column_skips(self) -> None:
        """Test generate_signals silently skips when the high column is missing."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3)
        df = pd.DataFrame(
            {"low": [99.0] * 20, "close": [100.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_missing_low_column_skips(self) -> None:
        """Test generate_signals silently skips when the low column is missing."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3)
        df = pd.DataFrame(
            {"high": [101.0] * 20, "close": [100.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_missing_close_column_skips(self) -> None:
        """Test generate_signals silently skips when the close column is missing."""
        strategy = StochasticOscillatorStrategy(k_period=5, d_period=3)
        df = pd.DataFrame(
            {"high": [101.0] * 20, "low": [99.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        assert strategy.generate_signals({"AAPL": df}) == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
