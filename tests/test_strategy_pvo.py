"""Tests for PercentageVolumeOscillatorStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import PercentageVolumeOscillatorStrategy
from tests.test_strategies_examples import create_ppo_pvo_zero_line_data


def create_pvo_data(
    symbol: str, volumes: list[float], closes: list[float] | None = None
) -> pd.DataFrame:
    """Create deterministic volume/close data for PVO crossover tests.

    Volume is the varying column; close is held constant at 100 by default.
    Explicit volumes make PVO crossover scenarios reproducible.
    """
    volume = np.asarray(volumes, dtype=float)
    dates = pd.date_range("2023-01-01", periods=len(volume), freq="D")
    if closes is None:
        close = np.full(len(volume), 100.0)
    else:
        close = np.asarray(closes, dtype=float)
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": volume,
        },
        index=dates,
    )


def create_flat_pvo_data(
    symbol: str, days: int = 60, price: float = 100.0, volume: float = 1_000_000.0
) -> pd.DataFrame:
    """Create flat price/volume data (no variation)."""
    dates = pd.date_range("2023-01-01", periods=days, freq="D")
    df = pd.DataFrame(
        {
            "open": np.full(days, price),
            "high": np.full(days, price),
            "low": np.full(days, price),
            "close": np.full(days, price),
            "volume": np.full(days, volume),
        },
        index=dates,
    )
    return df  # type: ignore[no-any-return]


def create_pvo_zero_line_data(symbol: str, direction: str) -> pd.DataFrame:
    """Create deterministic data where the PVO line crosses zero on the final
    bar without a signal-line crossover.

    Mirrors `create_ppo_pvo_zero_line_data` in `test_strategies_examples.py`
    but uses a fixed date range for reproducibility.
    """
    return create_ppo_pvo_zero_line_data(symbol, direction, pvo=True)


class TestPercentageVolumeOscillatorStrategy:
    """Tests for PercentageVolumeOscillatorStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=10, slow_period=20, signal_period=7, name="Test_PVO"
        )
        assert strategy.name == "Test_PVO"
        assert strategy.fast_period == 10
        assert strategy.slow_period == 20
        assert strategy.signal_period == 7
        assert strategy.use_zero_line is False
        assert strategy.parameters == {
            "fast_period": 10,
            "slow_period": 20,
            "signal_period": 7,
            "use_zero_line": False,
        }

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = PercentageVolumeOscillatorStrategy()
        assert strategy.fast_period == 12
        assert strategy.slow_period == 26
        assert strategy.signal_period == 9
        assert strategy.use_zero_line is False
        assert strategy.name == "Percentage_Volume_Oscillator"
        assert strategy.parameters == {
            "fast_period": 12,
            "slow_period": 26,
            "signal_period": 9,
            "use_zero_line": False,
        }

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects invalid periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            PercentageVolumeOscillatorStrategy(fast_period=0)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            PercentageVolumeOscillatorStrategy(fast_period=-12)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            PercentageVolumeOscillatorStrategy(slow_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            PercentageVolumeOscillatorStrategy(slow_period=-26)
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            PercentageVolumeOscillatorStrategy(signal_period=0)
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            PercentageVolumeOscillatorStrategy(signal_period=-9)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            PercentageVolumeOscillatorStrategy(fast_period=26, slow_period=12)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            PercentageVolumeOscillatorStrategy(fast_period=12, slow_period=12)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            PercentageVolumeOscillatorStrategy(fast_period=float("nan"))  # type: ignore[arg-type]

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than slow_period + signal_period + 1."""
        # default: slow=26, signal=9 -> needs at least 36 bars; 35 is insufficient.
        strategy = PercentageVolumeOscillatorStrategy()
        data = {"AAPL": create_flat_pvo_data("AAPL", days=35)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_signal_line_cross_above(self) -> None:
        """Test generate_signals detects PVO crossing above its signal line (buy)."""
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5
        )
        # 59 flat bars at volume 1000, then a jump to 1100 on the final bar.
        volumes = [1000.0] * 59 + [1100.0]
        signals = strategy.generate_signals({"AAPL": create_pvo_data("AAPL", volumes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("signal_type") == "pvo_signal_cross_above"
        for key in (
            "pvo",
            "signal",
            "histogram",
            "fast_period",
            "slow_period",
            "signal_period",
        ):
            assert key in signal.metadata
        assert signal.metadata["fast_period"] == 5
        assert signal.metadata["slow_period"] == 13
        assert signal.metadata["signal_period"] == 5

    def test_generate_signals_signal_line_cross_below(self) -> None:
        """Test generate_signals detects PVO crossing below its signal line (sell)."""
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5
        )
        volumes = [1000.0] * 59 + [900.0]
        signals = strategy.generate_signals({"AAPL": create_pvo_data("AAPL", volumes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("signal_type") == "pvo_signal_cross_below"

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing on a steady rise with no fresh cross."""
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5
        )
        volumes = [1000.0] * 59 + [1010.0, 1020.0, 1030.0]
        signals = strategy.generate_signals({"AAPL": create_pvo_data("AAPL", volumes)})
        assert signals == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = PercentageVolumeOscillatorStrategy()
        data = {"AAPL": create_flat_pvo_data("AAPL", days=60)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5
        )
        data = {
            "AAPL": create_pvo_data("AAPL", [1000.0] * 59 + [1100.0]),
            "MSFT": create_pvo_data("MSFT", [1000.0] * 59 + [900.0]),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_zero_line_bullish(self) -> None:
        """Test zero-line crossover generates buy when PVO crosses up."""
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5, use_zero_line=True
        )
        data = {"AAPL": create_pvo_zero_line_data("AAPL", "bullish")}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "pvo_zero_cross_above"
        assert signal.metadata["pvo"] == pytest.approx(4.187430785380328)
        assert signal.metadata["pvo"] > 0
        assert signal.metadata["signal"] == pytest.approx(1.010456893764923)

    def test_generate_signals_zero_line_bearish(self) -> None:
        """Test zero-line crossover generates sell when PVO crosses down."""
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5, use_zero_line=True
        )
        data = {"AAPL": create_pvo_zero_line_data("AAPL", "bearish")}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "pvo_zero_cross_below"
        assert signal.metadata["pvo"] == pytest.approx(-0.1453059852515245)
        assert signal.metadata["pvo"] < 0
        assert signal.metadata["signal"] == pytest.approx(-0.28104965986087066)

    def test_generate_signals_zero_line_disabled(self) -> None:
        """When use_zero_line is False and no signal-line crossover fires,
        no signal is produced."""
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=12, slow_period=26, signal_period=9, use_zero_line=False
        )
        data = {"AAPL": create_pvo_zero_line_data("AAPL", "bullish")}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5
        )
        volumes = [1000.0] * 59 + [1100.0]
        closes = [100.0] * 59 + [float("nan")]
        assert strategy.generate_signals({"AAPL": create_pvo_data("AAPL", volumes, closes)}) == []

    def test_generate_signals_skips_zero_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5
        )
        volumes = [1000.0] * 59 + [1100.0]
        closes = [100.0] * 59 + [0.0]
        assert strategy.generate_signals({"AAPL": create_pvo_data("AAPL", volumes, closes)}) == []

    def test_generate_signals_skips_missing_volume_column(self) -> None:
        """Test generate_signals skips when the volume column is missing."""
        strategy = PercentageVolumeOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5
        )
        data = {"AAPL": pd.DataFrame({"close": [100.0] * 50})}
        assert strategy.generate_signals(data) == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
