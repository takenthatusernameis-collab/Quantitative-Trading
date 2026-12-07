"""Tests for ChoppinessIndexStrategy."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import ChoppinessIndexStrategy
from tests.test_helpers import ohlcv_from_closes_absolute
from tests.test_strategy_chop import create_chop_data


class TestChoppinessIndexStrategy:
    """Tests for ChoppinessIndexStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = ChoppinessIndexStrategy(
            period=10, low_threshold=30.0, high_threshold=70.0, name="Test_CHOP"
        )
        assert strategy.name == "Test_CHOP"
        assert strategy.period == 10
        assert strategy.low_threshold == 30.0
        assert strategy.high_threshold == 70.0
        assert strategy.parameters == {
            "period": 10,
            "low_threshold": 30.0,
            "high_threshold": 70.0,
        }

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = ChoppinessIndexStrategy()
        assert strategy.period == 14
        assert strategy.low_threshold == 38.2
        assert strategy.high_threshold == 61.8
        assert strategy.name == "Choppiness_Index"
        assert strategy.parameters == {
            "period": 14,
            "low_threshold": 38.2,
            "high_threshold": 61.8,
        }

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects invalid values."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ChoppinessIndexStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ChoppinessIndexStrategy(period=-3)
        with pytest.raises(
            ValueError, match="invalid low_threshold: the value must be non-negative"
        ):
            ChoppinessIndexStrategy(low_threshold=-1)
        with pytest.raises(
            ValueError, match="invalid high_threshold: the value must be at most 100"
        ):
            ChoppinessIndexStrategy(high_threshold=101)
        with pytest.raises(
            ValueError,
            match="invalid low_threshold: the value must be less than high_threshold",
        ):
            ChoppinessIndexStrategy(low_threshold=70, high_threshold=61.8)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                ChoppinessIndexStrategy(period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                ChoppinessIndexStrategy(low_threshold=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                ChoppinessIndexStrategy(high_threshold=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that boundary-valid thresholds are accepted."""
        strategy = ChoppinessIndexStrategy(period=14, low_threshold=0, high_threshold=100)
        assert strategy.low_threshold == 0
        assert strategy.high_threshold == 100

        strategy = ChoppinessIndexStrategy(period=14, low_threshold=0, high_threshold=1)
        assert strategy.low_threshold == 0
        assert strategy.high_threshold == 1

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        # period=5 -> min_required = 5 + 2 = 7; 6 bars is insufficient.
        strategy = ChoppinessIndexStrategy(period=5)
        data = {
            "AAPL": ohlcv_from_closes_absolute(
                "AAPL", [100, 104, 100, 104, 100, 104], high_offset=1.0, low_offset=1.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects CHOP crossing below the low threshold (buy)."""
        strategy = ChoppinessIndexStrategy(period=5, low_threshold=38.2, high_threshold=61.8)
        # Choppy oscillation then a trend -> CHOP crosses below 38.2 on the last bar.
        closes = [100, 104, 100, 104, 100, 104, 100, 104, 105, 106, 107]
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", closes, high_offset=1.0, low_offset=1.0)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(107.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.5641522426136086)
        assert signal.metadata["choppiness_index"] == pytest.approx(35.749384332160155)
        assert signal.metadata["signal_type"] == "cross_below_low_threshold"
        assert signal.metadata["period"] == 5

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects CHOP crossing above the high threshold (sell)."""
        strategy = ChoppinessIndexStrategy(period=5, low_threshold=38.2, high_threshold=61.8)
        # Trend then choppy oscillation -> CHOP crosses above 61.8 on the last bar.
        closes = [100, 101, 102, 103, 104, 105, 106, 107, 108, 104, 108, 104]
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", closes, high_offset=1.0, low_offset=1.0)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(104.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.7570681881564716)
        assert signal.metadata["choppiness_index"] == pytest.approx(71.62000478757722)
        assert signal.metadata["signal_type"] == "cross_above_high_threshold"
        assert signal.metadata["period"] == 5

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no threshold crossover occurs."""
        strategy = ChoppinessIndexStrategy(period=5)
        # Steady uptrend keeps CHOP in the trending range with no low-threshold cross.
        closes = [100.0 + i for i in range(12)]
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", closes, high_offset=1.0, low_offset=1.0)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal when bands collapse (flat data)."""
        strategy = ChoppinessIndexStrategy(period=5)
        # Zero band -> high == low -> range_hl == 0 -> CHOP is NaN -> skipped.
        data = {
            "AAPL": ohlcv_from_closes_absolute(
                "AAPL", [100.0] * 12, high_offset=0.0, low_offset=0.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = ChoppinessIndexStrategy(period=5)
        closes_buy = [100, 104, 100, 104, 100, 104, 100, 104, 105, 106, 107]
        closes_sell = [100, 101, 102, 103, 104, 105, 106, 107, 108, 104, 108, 104]
        data = {
            "AAPL": ohlcv_from_closes_absolute("AAPL", closes_buy, high_offset=1.0, low_offset=1.0),
            "MSFT": ohlcv_from_closes_absolute(
                "MSFT", closes_sell, high_offset=1.0, low_offset=1.0
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = ChoppinessIndexStrategy(period=5)
        closes = [100, 104, 100, 104, 100, 104, 100, 104, 105, 106, float("nan")]
        data = {"AAPL": ohlcv_from_closes_absolute("AAPL", closes, high_offset=1.0, low_offset=1.0)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_indicator(self) -> None:
        """Test generate_signals skips when an interior close is NaN (NaN CHOP)."""
        strategy = ChoppinessIndexStrategy(period=5)
        # A NaN in the penultimate close makes the previous CHOP NaN.
        closes = [100, 104, 100, 104, 100, 104, 100, 104, 105, float("nan"), 107]
        data = {"AAPL": create_chop_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_calculate_choppiness_index(self) -> None:
        """Test the Choppiness Index calculation on rising then falling closes."""
        strategy = ChoppinessIndexStrategy(period=5)
        df = create_chop_data("AAPL", [100, 104, 100, 104, 100, 104, 100, 104, 105, 106, 107])
        chop = strategy._calculate_choppiness_index(df)
        # First period - 1 values are NaN (insufficient lookback).
        assert chop.iloc[:4].isna().all()
        assert chop.iloc[-1] == pytest.approx(35.749384332160155)

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1 for both directions."""
        strategy = ChoppinessIndexStrategy(period=5)
        buy_closes = [100, 104, 100, 104, 100, 104, 100, 104, 105, 106, 107]
        sell_closes = [100, 101, 102, 103, 104, 105, 106, 107, 108, 104, 108, 104]
        buy_signals = strategy.generate_signals({"AAPL": create_chop_data("AAPL", buy_closes)})
        sell_signals = strategy.generate_signals({"AAPL": create_chop_data("AAPL", sell_closes)})
        assert len(buy_signals) == 1
        assert len(sell_signals) == 1
        assert 0.0 <= buy_signals[0].strength <= 1.0
        assert 0.0 <= sell_signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with the default (period=14) lookback."""
        strategy = ChoppinessIndexStrategy()
        # 40 bars is above min_required = 14 + 2 = 16; steady trend -> no signal.
        closes = [100.0 + i * 0.5 for i in range(40)]
        data = {"AAPL": create_chop_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_missing_columns_returns_empty(self) -> None:
        """Test generate_signals skips a frame missing high/low/close columns."""
        strategy = ChoppinessIndexStrategy(period=5)
        df = pd.DataFrame(
            {"volume": [1_000_000.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        assert strategy.generate_signals({"AAPL": df}) == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
