"""Tests for VolumePriceTrendStrategy."""

import numpy as np
import pytest

from quant_trading.strategies.examples import VolumePriceTrendStrategy
from tests.test_helpers import ohlcv_from_closes


class TestVolumePriceTrendStrategy:
    """Tests for VolumePriceTrendStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13, name="Test_VPT")
        assert strategy.name == "Test_VPT"
        assert strategy.fast_period == 5
        assert strategy.slow_period == 13
        assert strategy.parameters == {"fast_period": 5, "slow_period": 13}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = VolumePriceTrendStrategy()
        assert strategy.fast_period == 5
        assert strategy.slow_period == 13
        assert strategy.name == "Volume_Price_Trend"
        assert strategy.parameters == {"fast_period": 5, "slow_period": 13}

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on non-positive or misordered periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            VolumePriceTrendStrategy(fast_period=0, slow_period=13)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            VolumePriceTrendStrategy(fast_period=5, slow_period=0)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            VolumePriceTrendStrategy(fast_period=13, slow_period=13)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                VolumePriceTrendStrategy(fast_period=bad, slow_period=13)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                VolumePriceTrendStrategy(fast_period=5, slow_period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_periods(self) -> None:
        """Test that a valid fast < slow pair is accepted."""
        strategy = VolumePriceTrendStrategy(fast_period=3, slow_period=8)
        assert strategy.fast_period == 3
        assert strategy.slow_period == 8

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than slow_period + 2."""
        # slow_period=13 -> needs at least 15 bars; 14 is insufficient.
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 14, high_factor=1.0, low_factor=1.0, volume=1_000_000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects the fast VPT EMA crossing above slow (buy)."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        # 25 flat bars keep both EMAs at zero; the final bar jumps to 300,
        # pushing the fast VPT EMA above the slow VPT EMA on the last bar only.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 25 + [300.0], high_factor=1.0, low_factor=1.0, volume=1_000_000.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(300.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.4)
        assert signal.metadata["signal_type"] == "vpt_bullish_crossover"
        assert signal.metadata["vpt"] == pytest.approx(2_000_000.0)
        assert signal.metadata["fast_ema"] == pytest.approx(666666.6666666666)
        assert signal.metadata["slow_ema"] == pytest.approx(285714.2857142857)
        assert signal.metadata["fast_period"] == 5
        assert signal.metadata["slow_period"] == 13

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects the fast VPT EMA crossing below slow (sell)."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 25 + [1.0], high_factor=1.0, low_factor=1.0, volume=1_000_000.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(1.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.4)
        assert signal.metadata["signal_type"] == "vpt_bearish_crossover"
        assert signal.metadata["vpt"] == pytest.approx(-990000.0)
        assert signal.metadata["fast_ema"] == pytest.approx(-330000.0)
        assert signal.metadata["slow_ema"] == pytest.approx(-141428.57142857142)
        assert signal.metadata["fast_period"] == 5
        assert signal.metadata["slow_period"] == 13

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no fresh cross hits the last bar."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        # A steady linear rise keeps the fast EMA above the slow EMA, so the
        # final bar is not a fresh crossover.
        closes = [100.0 + i for i in range(30)]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1_000_000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 30, high_factor=1.0, low_factor=1.0, volume=1_000_000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 25 + [300.0], high_factor=1.0, low_factor=1.0, volume=1_000_000.0
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT", [100.0] * 25 + [1.0], high_factor=1.0, low_factor=1.0, volume=1_000_000.0
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when close column is missing."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        df = ohlcv_from_closes(
            "AAPL", [100.0] * 25 + [300.0], high_factor=1.0, low_factor=1.0, volume=1_000_000.0
        ).drop(columns=["close"])
        with pytest.raises(KeyError, match="close"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_volume_column_raises(self) -> None:
        """Test generate_signals raises KeyError when volume column is missing."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        df = ohlcv_from_closes(
            "AAPL", [100.0] * 25 + [300.0], high_factor=1.0, low_factor=1.0, volume=1_000_000.0
        ).drop(columns=["volume"])
        with pytest.raises(KeyError, match="volume"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        closes = [100.0] * 25 + [float("nan")]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1_000_000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_last_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        closes = [100.0] * 25 + [0.0]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1_000_000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_calculate_vpt_up(self) -> None:
        """Test VPT rises on an up bar (volume-weighted price gain)."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        df = ohlcv_from_closes(
            "AAPL", [100.0, 110.0], high_factor=1.0, low_factor=1.0, volume=1000.0
        )
        vpt = strategy._calculate_vpt(df)
        assert len(vpt) == 2
        assert vpt.iloc[0] == pytest.approx(0.0)
        assert vpt.iloc[-1] == pytest.approx(100.0)

    def test_calculate_vpt_down(self) -> None:
        """Test VPT falls on a down bar (volume-weighted price loss)."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        df = ohlcv_from_closes(
            "AAPL", [100.0, 90.0], high_factor=1.0, low_factor=1.0, volume=1000.0
        )
        vpt = strategy._calculate_vpt(df)
        assert vpt.iloc[-1] == pytest.approx(-100.0)

    def test_calculate_vpt_flat(self) -> None:
        """Test VPT stays flat when price does not change."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        df = ohlcv_from_closes(
            "AAPL", [100.0, 100.0, 100.0], high_factor=1.0, low_factor=1.0, volume=1000.0
        )
        vpt = strategy._calculate_vpt(df)
        assert vpt.iloc[-1] == pytest.approx(0.0)

    def test_calculate_vpt_zero_prev_close(self) -> None:
        """Test VPT treats a zero previous close as a zero increment (no divide by zero)."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        # The middle close of 0 makes the last bar's prev_close 0; the guarded
        # division must yield a zero increment rather than inf/NaN.
        df = ohlcv_from_closes(
            "AAPL", [100.0, 0.0, 110.0], high_factor=1.0, low_factor=1.0, volume=1000.0
        )
        vpt = strategy._calculate_vpt(df)
        assert np.isfinite(vpt.iloc[-1])
        assert vpt.iloc[-1] == pytest.approx(-1000.0)

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = VolumePriceTrendStrategy(fast_period=5, slow_period=13)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 25 + [300.0], high_factor=1.0, low_factor=1.0, volume=1_000_000.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with custom larger periods."""
        strategy = VolumePriceTrendStrategy(fast_period=10, slow_period=20)
        # Need at least 22 bars for slow_period=20.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 25 + [300.0], high_factor=1.0, low_factor=1.0, volume=1_000_000.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["fast_period"] == 10
        assert signals[0].metadata["slow_period"] == 20


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
