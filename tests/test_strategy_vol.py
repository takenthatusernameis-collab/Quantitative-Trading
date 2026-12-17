"""Tests for VolumeOscillatorStrategy."""

from collections.abc import Sequence
from typing import cast

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import VolumeOscillatorStrategy


def create_vol_data(symbol: str, volumes: Sequence[float], close: float = 100.0) -> pd.DataFrame:
    """Create deterministic close/volume data for Volume Oscillator tests.

    The close is constant so the Volume Oscillator is driven purely by the
    volume series.
    """
    dates = pd.date_range("2023-01-01", periods=len(volumes), freq="D")
    frame = pd.DataFrame(
        {
            "open": [close] * len(volumes),
            "high": [close] * len(volumes),
            "low": [close] * len(volumes),
            "close": [close] * len(volumes),
            "volume": np.asarray(volumes, dtype=float),
        },
        index=dates,
    )
    return cast(pd.DataFrame, frame)


class TestVolumeOscillatorStrategy:
    """Tests for VolumeOscillatorStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13, name="Test_VOL")
        assert strategy.name == "Test_VOL"
        assert strategy.fast_period == 5
        assert strategy.slow_period == 13
        assert strategy.parameters == {"fast_period": 5, "slow_period": 13}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = VolumeOscillatorStrategy()
        assert strategy.fast_period == 5
        assert strategy.slow_period == 13
        assert strategy.name == "Volume_Oscillator"
        assert strategy.parameters == {"fast_period": 5, "slow_period": 13}

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on non-positive or non-increasing periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            VolumeOscillatorStrategy(fast_period=0, slow_period=13)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            VolumeOscillatorStrategy(fast_period=5, slow_period=0)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            VolumeOscillatorStrategy(fast_period=13, slow_period=13)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                VolumeOscillatorStrategy(fast_period=bad, slow_period=13)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                VolumeOscillatorStrategy(fast_period=5, slow_period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_positive_period(self) -> None:
        """Test that a positive fast_period < slow_period is accepted."""
        strategy = VolumeOscillatorStrategy(fast_period=3, slow_period=10)
        assert strategy.fast_period == 3
        assert strategy.slow_period == 10

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than slow_period + 2."""
        # slow_period=13 -> needs at least 15 bars; 14 is insufficient.
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        data = {"AAPL": create_vol_data("AAPL", [1_000_000.0] * 14)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects VOL crossing above zero (buy)."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        # 25 flat bars keep VOL at zero; the final bar doubles volume,
        # pushing VOL to +16.67 on the last bar only.
        data = {"AAPL": create_vol_data("AAPL", [1_000_000.0] * 25 + [2_000_000.0])}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1 / 7)
        assert signal.metadata["signal_type"] == "vol_cross_above_zero"
        assert signal.metadata["vol"] == pytest.approx(100.0 / 6.0)
        assert signal.metadata["fast_period"] == 5
        assert signal.metadata["slow_period"] == 13

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects VOL crossing below zero (sell)."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        # 25 flat bars keep VOL at zero; the final bar halves volume,
        # pushing VOL to -10.26 on the last bar only.
        data = {"AAPL": create_vol_data("AAPL", [1_000_000.0] * 25 + [500_000.0])}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.0930232558139535)
        assert signal.metadata["signal_type"] == "vol_cross_below_zero"
        assert signal.metadata["vol"] == pytest.approx(-40.0 / 3.9)
        assert signal.metadata["fast_period"] == 5
        assert signal.metadata["slow_period"] == 13

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when VOL never crosses zero."""
        # Steadily rising volume keeps VOL positive on both last bars, so no
        # fresh zero-line crossover lands on the last bar.
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        volumes = list(np.linspace(1_000_000, 2_000_000, 20))
        data = {"AAPL": create_vol_data("AAPL", volumes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat volume (VOL is zero)."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        data = {"AAPL": create_vol_data("AAPL", [1_000_000.0] * 30)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        data = {
            "AAPL": create_vol_data("AAPL", [1_000_000.0] * 25 + [2_000_000.0]),
            "MSFT": create_vol_data("MSFT", [1_000_000.0] * 25 + [500_000.0]),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_missing_volume_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the volume column is missing."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        df = create_vol_data("AAPL", [1_000_000.0] * 20).drop(columns=["volume"])
        with pytest.raises(KeyError, match="volume"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        df = create_vol_data("AAPL", [1_000_000.0] * 20).drop(columns=["close"])
        with pytest.raises(KeyError, match="close"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        volumes = [1_000_000.0] * 19 + [1_000_000.0]
        df = create_vol_data("AAPL", volumes)
        df.at[df.index[-1], "close"] = float("nan")
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_zero_last_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        volumes = [1_000_000.0] * 19 + [1_000_000.0]
        df = create_vol_data("AAPL", volumes)
        df.at[df.index[-1], "close"] = 0.0
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_volume(self) -> None:
        """Test generate_signals skips when the last volume is NaN."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        data = {"AAPL": create_vol_data("AAPL", [1_000_000.0] * 25 + [float("nan")])}
        assert strategy.generate_signals(data) == []

    def test_calculate_vol_up(self) -> None:
        """Test VOL is positive on a volume surge (buy scenario)."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        volumes = [1_000_000.0] * 25 + [2_000_000.0]
        vol = strategy._calculate_vol(create_vol_data("AAPL", volumes))
        assert len(vol) == 26
        assert vol.iloc[-1] == pytest.approx(100.0 / 6.0)
        assert vol.iloc[-1] > 0

    def test_calculate_vol_down(self) -> None:
        """Test VOL is negative on a volume drop (sell scenario)."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        volumes = [1_000_000.0] * 25 + [500_000.0]
        vol = strategy._calculate_vol(create_vol_data("AAPL", volumes))
        assert len(vol) == 26
        assert vol.iloc[-1] == pytest.approx(-40.0 / 3.9)
        assert vol.iloc[-1] < 0

    def test_calculate_vol_flat(self) -> None:
        """Test VOL is zero on flat volume."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        vol = strategy._calculate_vol(create_vol_data("AAPL", [1_000_000.0] * 30))
        assert vol.iloc[-1] == 0.0
        assert vol.iloc[-2] == 0.0

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = VolumeOscillatorStrategy(fast_period=5, slow_period=13)
        data = {"AAPL": create_vol_data("AAPL", [1_000_000.0] * 25 + [2_000_000.0])}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with a custom larger period (fast=10, slow=20)."""
        strategy = VolumeOscillatorStrategy(fast_period=10, slow_period=20)
        # 25 flat bars keep VOL at zero; the final bar surges to flip VOL.
        volumes = [1_000_000.0] * 25 + [2_000_000.0]
        signals = strategy.generate_signals({"AAPL": create_vol_data("AAPL", volumes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["signal_type"] == "vol_cross_above_zero"
        assert signal.metadata["vol"] == pytest.approx(7.905138339920942)
        assert signal.metadata["fast_period"] == 10
        assert signal.metadata["slow_period"] == 20
        assert signal.strength == pytest.approx(
            abs(7.905138339920942) / (abs(7.905138339920942) + 100.0)
        )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
