"""Tests for AwesomeOscillatorStrategy."""

from collections.abc import Sequence
from typing import cast

import pandas as pd
import pytest

from quant_trading.strategies.examples import AwesomeOscillatorStrategy


def create_ao_data(symbol: str, rows: Sequence[tuple[float, float, float]]) -> pd.DataFrame:
    """Create deterministic OHLC data for Awesome Oscillator tests.

    Each row is a ``(high, low, close)`` triple. The AO is driven by the
    median price ``(high + low) / 2``; the volume column is constant.
    """
    dates = pd.date_range("2023-01-01", periods=len(rows), freq="D")
    high = [r[0] for r in rows]
    low = [r[1] for r in rows]
    close = [r[2] for r in rows]
    frame = pd.DataFrame(
        {
            "open": close,
            "high": high,
            "low": low,
            "close": close,
            "volume": [1_000_000] * len(rows),
        },
        index=dates,
    )
    return cast(pd.DataFrame, frame)


class TestAwesomeOscillatorStrategy:
    """Tests for AwesomeOscillatorStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = AwesomeOscillatorStrategy(short_period=5, long_period=34, name="Test_AO")
        assert strategy.name == "Test_AO"
        assert strategy.short_period == 5
        assert strategy.long_period == 34
        assert strategy.parameters == {"short_period": 5, "long_period": 34}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = AwesomeOscillatorStrategy()
        assert strategy.short_period == 5
        assert strategy.long_period == 34
        assert strategy.name == "Awesome_Oscillator"
        assert strategy.parameters == {"short_period": 5, "long_period": 34}

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on non-positive or inverted periods."""
        with pytest.raises(ValueError, match="invalid short_period: the value must be positive"):
            AwesomeOscillatorStrategy(short_period=0, long_period=10)
        with pytest.raises(ValueError, match="invalid short_period: the value must be positive"):
            AwesomeOscillatorStrategy(short_period=-5, long_period=10)
        with pytest.raises(ValueError, match="invalid long_period: the value must be positive"):
            AwesomeOscillatorStrategy(short_period=5, long_period=0)
        with pytest.raises(ValueError, match="invalid long_period: the value must be positive"):
            AwesomeOscillatorStrategy(short_period=5, long_period=-3)
        with pytest.raises(
            ValueError, match="invalid short_period: the value must be less than long_period"
        ):
            AwesomeOscillatorStrategy(short_period=10, long_period=5)
        with pytest.raises(
            ValueError, match="invalid short_period: the value must be less than long_period"
        ):
            AwesomeOscillatorStrategy(short_period=5, long_period=5)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                AwesomeOscillatorStrategy(short_period=bad, long_period=10)  # type: ignore[arg-type]
        for bad in (True, False, "34", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                AwesomeOscillatorStrategy(short_period=5, long_period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_periods(self) -> None:
        """Test that positive periods with short_period < long_period are accepted."""
        strategy = AwesomeOscillatorStrategy(short_period=3, long_period=20)
        assert strategy.short_period == 3
        assert strategy.long_period == 20

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than long_period + 2."""
        # long_period=5 -> needs at least 7 bars; 6 is insufficient.
        strategy = AwesomeOscillatorStrategy(short_period=2, long_period=5)
        data = {"AAPL": create_ao_data("AAPL", [(11, 9, 10)] * 6)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects AO crossing above zero (buy)."""
        # prev_AO = 0.0, current_AO = 1.5 -> crosses above zero on the last bar.
        strategy = AwesomeOscillatorStrategy(short_period=2, long_period=5)
        data = {
            "AAPL": create_ao_data(
                "AAPL",
                [
                    (11, 9, 10),
                    (11, 9, 10),
                    (11, 9, 10),
                    (11, 9, 10),
                    (11, 9, 10),
                    (11, 9, 10),
                    (16, 14, 15),
                ],
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(15.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.6)
        assert signal.metadata["signal_type"] == "ao_cross_above_zero"
        assert signal.metadata["ao"] == pytest.approx(1.5)
        assert signal.metadata["short_period"] == 2
        assert signal.metadata["long_period"] == 5

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects AO crossing below zero (sell)."""
        # prev_AO = 0.0, current_AO = -1.5 -> crosses below zero on the last bar.
        strategy = AwesomeOscillatorStrategy(short_period=2, long_period=5)
        data = {
            "AAPL": create_ao_data(
                "AAPL",
                [(11, 9, 10)] * 6 + [(6, 4, 5)],
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(5.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.6)
        assert signal.metadata["signal_type"] == "ao_cross_below_zero"
        assert signal.metadata["ao"] == pytest.approx(-1.5)
        assert signal.metadata["short_period"] == 2
        assert signal.metadata["long_period"] == 5

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when AO stays above zero."""
        # A steady rise keeps AO positive with no fresh zero cross on the last bar.
        strategy = AwesomeOscillatorStrategy(short_period=2, long_period=5)
        data = {
            "AAPL": create_ao_data(
                "AAPL",
                [
                    (11, 9, 10),
                    (12, 10, 11),
                    (13, 11, 12),
                    (14, 12, 13),
                    (15, 13, 14),
                    (16, 14, 15),
                    (17, 15, 16),
                ],
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data (AO is 0)."""
        # Constant median price -> AO == 0 -> neither cross condition fires.
        strategy = AwesomeOscillatorStrategy(short_period=2, long_period=5)
        data = {"AAPL": create_ao_data("AAPL", [(10, 10, 10)] * 7)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = AwesomeOscillatorStrategy(short_period=2, long_period=5)
        data = {
            "AAPL": create_ao_data("AAPL", [(11, 9, 10)] * 6 + [(16, 14, 15)]),
            "MSFT": create_ao_data("MSFT", [(11, 9, 10)] * 6 + [(6, 4, 5)]),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_missing_high_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the high column is missing."""
        strategy = AwesomeOscillatorStrategy(short_period=2, long_period=5)
        rows = [(11, 9, 10)] * 6 + [(16, 14, 15)]
        df = create_ao_data("AAPL", rows).drop(columns=["high"])
        with pytest.raises(KeyError, match="high"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_low_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the low column is missing."""
        strategy = AwesomeOscillatorStrategy(short_period=2, long_period=5)
        rows = [(11, 9, 10)] * 6 + [(16, 14, 15)]
        df = create_ao_data("AAPL", rows).drop(columns=["low"])
        with pytest.raises(KeyError, match="low"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = AwesomeOscillatorStrategy(short_period=2, long_period=5)
        rows = [(11, 9, 10)] * 6 + [(16, 14, 15)]
        df = create_ao_data("AAPL", rows).drop(columns=["close"])
        with pytest.raises(KeyError, match="close"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = AwesomeOscillatorStrategy(short_period=2, long_period=5)
        rows = [(11, 9, 10)] * 6 + [(16, 14, float("nan"))]
        data = {"AAPL": create_ao_data("AAPL", rows)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_last_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = AwesomeOscillatorStrategy(short_period=2, long_period=5)
        rows = [(11, 9, 10)] * 6 + [(16, 14, 0.0)]
        data = {"AAPL": create_ao_data("AAPL", rows)}
        assert strategy.generate_signals(data) == []

    def test_calculate_ao_up(self) -> None:
        """Test AO is positive on an upward surge (buy scenario)."""
        strategy = AwesomeOscillatorStrategy(short_period=2, long_period=5)
        rows = [(11, 9, 10)] * 6 + [(16, 14, 15)]
        ao = strategy._calculate_ao(create_ao_data("AAPL", rows))
        assert len(ao) == 7
        assert ao.iloc[-1] == pytest.approx(1.5)
        assert ao.iloc[-1] > 0

    def test_calculate_ao_down(self) -> None:
        """Test AO is negative on a downward plunge (sell scenario)."""
        strategy = AwesomeOscillatorStrategy(short_period=2, long_period=5)
        rows = [(11, 9, 10)] * 6 + [(6, 4, 5)]
        ao = strategy._calculate_ao(create_ao_data("AAPL", rows))
        assert len(ao) == 7
        assert ao.iloc[-1] == pytest.approx(-1.5)
        assert ao.iloc[-1] < 0

    def test_calculate_ao_flat(self) -> None:
        """Test AO is zero on flat median prices."""
        strategy = AwesomeOscillatorStrategy(short_period=2, long_period=5)
        ao = strategy._calculate_ao(create_ao_data("AAPL", [(10, 10, 10)] * 7))
        assert len(ao) == 7
        assert ao.iloc[-1] == pytest.approx(0.0)

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = AwesomeOscillatorStrategy(short_period=2, long_period=5)
        rows = [(11, 9, 10)] * 6 + [(16, 14, 15)]
        signals = strategy.generate_signals({"AAPL": create_ao_data("AAPL", rows)})
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with custom larger periods (short=3, long=6)."""
        strategy = AwesomeOscillatorStrategy(short_period=3, long_period=6)
        # 7 quiet bars keep AO at 0; the final bar surges to flip AO positive.
        rows = [(11, 9, 10)] * 7 + [(31, 29, 30)]
        signals = strategy.generate_signals({"AAPL": create_ao_data("AAPL", rows)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["signal_type"] == "ao_cross_above_zero"
        assert signal.metadata["ao"] == pytest.approx(3.3333333333333335)
        assert signal.metadata["short_period"] == 3
        assert signal.metadata["long_period"] == 6
        assert signal.strength == pytest.approx(0.7692307692307693)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
