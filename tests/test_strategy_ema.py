"""Tests for EMACrossover."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import EMACrossover


def create_ema_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic close data for EMA crossover tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return pd.DataFrame({"close": closes}, index=dates)  # type: ignore[no-any-return]


class TestEMACrossover:
    """Tests for EMACrossover."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = EMACrossover(fast_period=5, slow_period=13, name="Test_EMA")
        assert strategy.name == "Test_EMA"
        assert strategy.fast_period == 5
        assert strategy.slow_period == 13
        assert strategy.parameters == {"fast_period": 5, "slow_period": 13}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = EMACrossover()
        assert strategy.fast_period == 12
        assert strategy.slow_period == 26
        assert strategy.name == "EMA_Crossover"
        assert strategy.parameters == {"fast_period": 12, "slow_period": 26}

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            EMACrossover(fast_period=0)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            EMACrossover(fast_period=-5)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            EMACrossover(slow_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            EMACrossover(slow_period=-3)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf"), float("-inf")):
            with pytest.raises(ValueError):
                EMACrossover(fast_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                EMACrossover(slow_period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_fast_must_be_less_than_slow(self) -> None:
        """Test that fast_period must be strictly less than slow_period."""
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            EMACrossover(fast_period=30, slow_period=26)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            EMACrossover(fast_period=26, slow_period=26)

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid parameter values are accepted."""
        strategy = EMACrossover(fast_period=5, slow_period=10)
        assert strategy.fast_period == 5
        assert strategy.slow_period == 10
        strategy = EMACrossover(fast_period=1, slow_period=2)
        assert strategy.fast_period == 1
        assert strategy.slow_period == 2

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than slow_period."""
        strategy = EMACrossover(fast_period=3, slow_period=5)
        data = {"AAPL": create_ema_data("AAPL", [100.0] * 4)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects a bullish EMA crossover (buy)."""
        strategy = EMACrossover(fast_period=3, slow_period=5)
        # Downtrend then a sharp up bar on the last bar -> fast crosses above slow.
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 95.0]
        data = {"AAPL": create_ema_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(95.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.5079446642091385)
        assert signal.metadata["signal_type"] == "ema_crossover_bullish"
        assert signal.metadata["fast_ema"] == pytest.approx(92.9978021978022)
        assert signal.metadata["slow_ema"] == pytest.approx(92.92232788781538)

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects a bearish EMA crossover (sell)."""
        strategy = EMACrossover(fast_period=3, slow_period=5)
        # Uptrend then a sharp down bar on the last bar -> fast crosses below slow.
        closes = [
            100.0,
            101.0,
            102.0,
            103.0,
            104.0,
            105.0,
            106.0,
            107.0,
            108.0,
            109.0,
            110.0,
            105.0,
        ]
        data = {"AAPL": create_ema_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(105.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.5071880295225553)
        assert signal.metadata["signal_type"] == "ema_crossover_bearish"
        assert signal.metadata["fast_ema"] == pytest.approx(107.0021978021978)
        assert signal.metadata["slow_ema"] == pytest.approx(107.07767211218463)

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no crossover occurs."""
        strategy = EMACrossover(fast_period=3, slow_period=5)
        # Steady uptrend keeps fast EMA above slow EMA with no cross.
        closes = [100.0 + i for i in range(12)]
        data = {"AAPL": create_ema_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = EMACrossover(fast_period=3, slow_period=5)
        data = {"AAPL": create_ema_data("AAPL", [100.0] * 12)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = EMACrossover(fast_period=3, slow_period=5)
        closes_buy = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 95.0]
        closes_sell = [
            100.0,
            101.0,
            102.0,
            103.0,
            104.0,
            105.0,
            106.0,
            107.0,
            108.0,
            109.0,
            110.0,
            105.0,
        ]
        data = {
            "AAPL": create_ema_data("AAPL", closes_buy),
            "MSFT": create_ema_data("MSFT", closes_sell),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = EMACrossover(fast_period=3, slow_period=5)
        closes = [100.0] * 11 + [float("nan")]
        data = {"AAPL": create_ema_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_indicator(self) -> None:
        """Test generate_signals skips when an interior close is NaN (EMA propagates NaN)."""
        strategy = EMACrossover(fast_period=3, slow_period=5)
        # A NaN at the penultimate close propagates through the EMA to the last bar.
        closes = [100.0] * 10 + [float("nan"), 100.0]
        data = {"AAPL": create_ema_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1 when a signal is generated."""
        strategy = EMACrossover(fast_period=3, slow_period=5)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 95.0]
        data = {"AAPL": create_ema_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with the default (12, 26) periods."""
        strategy = EMACrossover()
        # 40 bars is above slow_period=26; steady trend -> no signal.
        closes = [100.0 + i * 0.5 for i in range(40)]
        data = {"AAPL": create_ema_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = EMACrossover(fast_period=3, slow_period=5)
        df = pd.DataFrame(
            {"volume": [1_000_000.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
