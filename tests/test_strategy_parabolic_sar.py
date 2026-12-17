"""Tests for ParabolicSARStrategy (sar) strategy."""

from collections.abc import Sequence
from typing import cast

import pandas as pd
import pytest

from quant_trading.strategies.examples import ParabolicSARStrategy


def create_sar_data(
    symbol: str, highs: Sequence[float], lows: Sequence[float], closes: Sequence[float]
) -> pd.DataFrame:
    """Create deterministic OHLC data for Parabolic SAR tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return cast(
        pd.DataFrame, pd.DataFrame({"high": highs, "low": lows, "close": closes}, index=dates)
    )


class TestParabolicSARStrategy:
    """Tests for ParabolicSARStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = ParabolicSARStrategy(step=0.01, max_step=0.1, name="Test_SAR")
        assert strategy.name == "Test_SAR"
        assert strategy.step == 0.01
        assert strategy.max_step == 0.1
        assert strategy.parameters == {"step": 0.01, "max_step": 0.1}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = ParabolicSARStrategy()
        assert strategy.step == 0.02
        assert strategy.max_step == 0.2
        assert strategy.name == "Parabolic_SAR"
        assert strategy.parameters == {"step": 0.02, "max_step": 0.2}

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive values."""
        with pytest.raises(ValueError, match="invalid step: the value must be positive"):
            ParabolicSARStrategy(step=0)
        with pytest.raises(ValueError, match="invalid step: the value must be positive"):
            ParabolicSARStrategy(step=-0.01)
        with pytest.raises(ValueError, match="invalid max_step: the value must be positive"):
            ParabolicSARStrategy(max_step=0)
        with pytest.raises(ValueError, match="invalid max_step: the value must be positive"):
            ParabolicSARStrategy(max_step=-0.1)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "0.02", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                ParabolicSARStrategy(step=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                ParabolicSARStrategy(max_step=bad)  # type: ignore[arg-type]

    def test_validate_parameters_step_must_be_lte_max_step(self) -> None:
        """Test that step must be <= max_step."""
        with pytest.raises(
            ValueError, match="invalid step: the value must be less than or equal to max_step"
        ):
            ParabolicSARStrategy(step=0.3, max_step=0.2)

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid values are accepted."""
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.02)
        assert strategy.step == 0.02
        assert strategy.max_step == 0.02

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer than 2 bars."""
        strategy = ParabolicSARStrategy()
        highs = [11.0]
        lows = [9.0]
        closes = [10.0]
        data = {"AAPL": create_sar_data("AAPL", highs, lows, closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects a bullish reversal (buy)."""
        closes = [10, 11, 12, 13, 14, 13, 12, 11, 10, 9, 8, 9, 10, 11, 12]
        highs = [c + 1 for c in closes]
        lows = [c - 1 for c in closes]
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.2)
        data = {"AAPL": create_sar_data("AAPL", highs, lows, closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(12)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1.0)
        assert signal.metadata["signal_type"] == "trend_reversal_bullish"
        assert signal.metadata["sar"] == pytest.approx(7.0)

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects a bearish reversal (sell)."""
        closes = [12, 11, 10, 9, 8, 9, 10, 11, 12, 13, 14, 13, 12, 11, 10]
        highs = [c + 1 for c in closes]
        lows = [c - 1 for c in closes]
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.2)
        data = {"AAPL": create_sar_data("AAPL", highs, lows, closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(10)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1.0)
        assert signal.metadata["signal_type"] == "trend_reversal_bearish"
        assert signal.metadata["sar"] == pytest.approx(15.0)

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no reversal occurs."""
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.2)
        closes = [100.0 + i for i in range(15)]
        highs = [c + 1 for c in closes]
        lows = [c - 1 for c in closes]
        data = {"AAPL": create_sar_data("AAPL", highs, lows, closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.2)
        closes = [100.0] * 15
        highs = [100.0] * 15
        lows = [100.0] * 15
        data = {"AAPL": create_sar_data("AAPL", highs, lows, closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.2)
        closes_buy = [10, 11, 12, 13, 14, 13, 12, 11, 10, 9, 8, 9, 10, 11, 12]
        closes_sell = [12, 11, 10, 9, 8, 9, 10, 11, 12, 13, 14, 13, 12, 11, 10]
        data = {
            "AAPL": create_sar_data(
                "AAPL", [c + 1 for c in closes_buy], [c - 1 for c in closes_buy], closes_buy
            ),
            "MSFT": create_sar_data(
                "MSFT", [c + 1 for c in closes_sell], [c - 1 for c in closes_sell], closes_sell
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.2)
        closes = [10, 11, 12, 13, 14, 13, 12, 11, 10, 9, 8, 9, 10, 11, float("nan")]
        highs = [c + 1 for c in closes[:-1]] + [12.0]
        lows = [c - 1 for c in closes[:-1]] + [10.0]
        data = {"AAPL": create_sar_data("AAPL", highs, lows, closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        closes = [10, 11, 12, 13, 14, 13, 12, 11, 10, 9, 8, 9, 10, 11, 12]
        highs = [c + 1 for c in closes]
        lows = [c - 1 for c in closes]
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.2)
        data = {"AAPL": create_sar_data("AAPL", highs, lows, closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with default params on a trending series."""
        strategy = ParabolicSARStrategy()
        closes = [100.0 + i * 0.5 for i in range(30)]
        highs = [c + 1 for c in closes]
        lows = [c - 1 for c in closes]
        data = {"AAPL": create_sar_data("AAPL", highs, lows, closes)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_missing_column_raises(self) -> None:
        """Test generate_signals raises KeyError when a required column is missing."""
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.2)
        df = pd.DataFrame(
            {"volume": [1_000_000.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_interior(self) -> None:
        """Test generate_signals skips when an interior close is NaN."""
        strategy = ParabolicSARStrategy(step=0.02, max_step=0.2)
        closes = [10.0] * 7 + [float("nan")] + [10.0] * 7
        highs = [11.0] * 15
        lows = [9.0] * 15
        data = {"AAPL": create_sar_data("AAPL", highs, lows, closes)}
        # Should not crash; may or may not produce signal
        result = strategy.generate_signals(data)
        assert isinstance(result, list)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
