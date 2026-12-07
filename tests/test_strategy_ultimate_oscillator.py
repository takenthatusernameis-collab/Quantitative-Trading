"""Tests for UltimateOscillatorStrategy."""

from collections.abc import Sequence

import numpy as np
import pytest

from quant_trading.strategies.examples import UltimateOscillatorStrategy
from tests.test_helpers import ohlcv_from_closes


class TestUltimateOscillatorStrategy:
    """Tests for UltimateOscillatorStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = UltimateOscillatorStrategy(
            short_period=3, medium_period=6, long_period=10, name="Test_UO"
        )
        assert strategy.name == "Test_UO"
        assert strategy.short_period == 3
        assert strategy.medium_period == 6
        assert strategy.long_period == 10
        assert strategy.parameters == {
            "short_period": 3,
            "medium_period": 6,
            "long_period": 10,
        }

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = UltimateOscillatorStrategy()
        assert strategy.short_period == 7
        assert strategy.medium_period == 14
        assert strategy.long_period == 28
        assert strategy.name == "Ultimate_Oscillator"
        assert strategy.parameters == {"short_period": 7, "medium_period": 14, "long_period": 28}

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on non-positive or misordered periods."""
        with pytest.raises(ValueError, match="invalid short_period: the value must be positive"):
            UltimateOscillatorStrategy(short_period=0, medium_period=14, long_period=28)
        with pytest.raises(ValueError, match="invalid medium_period: the value must be positive"):
            UltimateOscillatorStrategy(short_period=7, medium_period=0, long_period=28)
        with pytest.raises(ValueError, match="invalid long_period: the value must be positive"):
            UltimateOscillatorStrategy(short_period=7, medium_period=14, long_period=0)
        with pytest.raises(
            ValueError,
            match="invalid periods: the value must be in increasing order: short < medium < long",
        ):
            UltimateOscillatorStrategy(short_period=14, medium_period=7, long_period=28)
        with pytest.raises(
            ValueError,
            match="invalid periods: the value must be in increasing order: short < medium < long",
        ):
            UltimateOscillatorStrategy(short_period=10, medium_period=20, long_period=15)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "7", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                UltimateOscillatorStrategy(
                    short_period=bad, medium_period=14, long_period=28  # type: ignore[arg-type]
                )
            with pytest.raises(ValueError):
                UltimateOscillatorStrategy(
                    short_period=7, medium_period=bad, long_period=28  # type: ignore[arg-type]
                )
            with pytest.raises(ValueError):
                UltimateOscillatorStrategy(
                    short_period=7, medium_period=14, long_period=bad  # type: ignore[arg-type]
                )

    def test_validate_parameters_accepts_valid_periods(self) -> None:
        """Test that a valid increasing period triple is accepted."""
        strategy = UltimateOscillatorStrategy(short_period=2, medium_period=3, long_period=4)
        assert strategy.short_period == 2
        assert strategy.medium_period == 3
        assert strategy.long_period == 4

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than long_period + 2."""
        # long_period=28 -> needs at least 30 bars; 29 is insufficient.
        strategy = UltimateOscillatorStrategy()
        closes = list(np.linspace(100.0, 70.0, 29))
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects an oversold-rising Ultimate Oscillator (buy)."""
        strategy = UltimateOscillatorStrategy()
        # 29 declining bars drive UO to 0; the final up bar lifts it to ~18.07,
        # still below 30 and rising vs the previous bar -> buy on the last bar.
        closes = list(np.linspace(100.0, 70.0, 29)) + [72.0]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(72.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.3976482163681665)
        assert signal.metadata["signal_type"] == "ultimate_oversold_rising"
        assert signal.metadata["uo"] == pytest.approx(18.070553508955005)
        assert signal.metadata["short_period"] == 7
        assert signal.metadata["medium_period"] == 14
        assert signal.metadata["long_period"] == 28

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects an overbought-falling Ultimate Oscillator (sell)."""
        strategy = UltimateOscillatorStrategy()
        # 29 rising bars drive UO to 100; the final down bar drags it to ~81.93,
        # still above 70 and falling vs the previous bar -> sell on the last bar.
        closes = list(np.linspace(70.0, 100.0, 29)) + [98.0]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(98.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.3976482163681666)
        assert signal.metadata["signal_type"] == "ultimate_overbought_falling"
        assert signal.metadata["uo"] == pytest.approx(81.929446491045)
        assert signal.metadata["short_period"] == 7
        assert signal.metadata["medium_period"] == 14
        assert signal.metadata["long_period"] == 28

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no fresh condition hits the last bar."""
        # A steady linear rise keeps UO at 100, which is overbought but not
        # falling on the final bar, so no sell signal fires.
        strategy = UltimateOscillatorStrategy()
        closes = [100.0 + i for i in range(40)]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data (UO is NaN)."""
        strategy = UltimateOscillatorStrategy()
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 40, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = UltimateOscillatorStrategy()
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL",
                list(np.linspace(100.0, 70.0, 29)) + [72.0],
                high_factor=1.0,
                low_factor=1.0,
                volume=1000.0,
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT",
                list(np.linspace(70.0, 100.0, 29)) + [98.0],
                high_factor=1.0,
                low_factor=1.0,
                volume=1000.0,
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_missing_high_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the high column is missing."""
        strategy = UltimateOscillatorStrategy()
        closes = list(np.linspace(100.0, 70.0, 29)) + [72.0]
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0).drop(
            columns=["high"]
        )
        with pytest.raises(KeyError, match="high"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_low_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the low column is missing."""
        strategy = UltimateOscillatorStrategy()
        closes = list(np.linspace(100.0, 70.0, 29)) + [72.0]
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0).drop(
            columns=["low"]
        )
        with pytest.raises(KeyError, match="low"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = UltimateOscillatorStrategy()
        closes = list(np.linspace(100.0, 70.0, 29)) + [72.0]
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0).drop(
            columns=["close"]
        )
        with pytest.raises(KeyError, match="close"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = UltimateOscillatorStrategy()
        closes = list(np.linspace(100.0, 70.0, 29)) + [float("nan")]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_last_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = UltimateOscillatorStrategy()
        closes = list(np.linspace(100.0, 70.0, 29)) + [0.0]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_calculate_ultimate_up(self) -> None:
        """Test UO reaches 100 on a sustained rise (all buying pressure)."""
        strategy = UltimateOscillatorStrategy()
        df = ohlcv_from_closes(
            "AAPL", [100.0 + i for i in range(28)], high_factor=1.0, low_factor=1.0, volume=1000.0
        )
        uo = strategy._calculate_ultimate(df)
        assert len(uo) == 28
        assert uo.iloc[-1] == pytest.approx(100.0)

    def test_calculate_ultimate_down(self) -> None:
        """Test UO reaches 0 on a sustained fall (no buying pressure)."""
        strategy = UltimateOscillatorStrategy()
        df = ohlcv_from_closes(
            "AAPL", [100.0 - i for i in range(28)], high_factor=1.0, low_factor=1.0, volume=1000.0
        )
        uo = strategy._calculate_ultimate(df)
        assert uo.iloc[-1] == pytest.approx(0.0)

    def test_calculate_ultimate_flat(self) -> None:
        """Test UO is NaN on flat data (zero true range, zero buying pressure)."""
        strategy = UltimateOscillatorStrategy()
        df = ohlcv_from_closes("AAPL", [100.0] * 28, high_factor=1.0, low_factor=1.0, volume=1000.0)
        uo = strategy._calculate_ultimate(df)
        assert np.isnan(uo.iloc[-1])

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = UltimateOscillatorStrategy()
        closes = list(np.linspace(100.0, 70.0, 29)) + [72.0]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with custom larger periods (short=3, med=6, long=10)."""
        strategy = UltimateOscillatorStrategy(short_period=3, medium_period=6, long_period=10)
        # long_period=10 -> needs at least 12 bars.
        closes = list(np.linspace(100.0, 70.0, 11)) + [72.0]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["signal_type"] == "ultimate_oversold_rising"
        assert signals[0].metadata["uo"] == pytest.approx(18.63228049840626)
        assert signals[0].metadata["short_period"] == 3
        assert signals[0].metadata["medium_period"] == 6
        assert signals[0].metadata["long_period"] == 10


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
