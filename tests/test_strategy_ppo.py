"""Tests for PercentagePriceOscillatorStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import PercentagePriceOscillatorStrategy


def create_ppo_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic close/volume data from explicit close prices.

    The close is the only varying column; high/low equal the close and volume
    is held constant. Explicit closes make PPO crossover scenarios
    reproducible.
    """
    close = np.asarray(closes, dtype=float)
    dates = pd.date_range("2023-01-01", periods=len(close), freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": np.full(len(close), 1_000_000.0),
        },
        index=dates,
    )


def create_flat_ppo_data(symbol: str, days: int = 60, price: float = 100.0) -> pd.DataFrame:
    """Create flat price data (no variation)."""
    dates = pd.date_range("2023-01-01", periods=days, freq="D")
    df = pd.DataFrame(
        {
            "open": np.full(days, price),
            "high": np.full(days, price),
            "low": np.full(days, price),
            "close": np.full(days, price),
            "volume": np.full(days, 1_000_000.0),
        },
        index=dates,
    )
    return df  # type: ignore[no-any-return]


def create_ppo_zero_line_data(symbol: str, direction: str) -> pd.DataFrame:
    """Create deterministic data where the PPO line crosses zero on the final
    bar without a signal-line crossover.

    Mirrors `create_ppo_pvo_zero_line_data` in `test_strategies_examples.py`
    but uses a fixed date range for reproducibility.
    """
    closes = [100.0] * 30 + [80.0] + [80.0] * 15 + [80.0 + 0.25 * i for i in range(1, 80)]
    if direction == "bullish":
        closes = closes[:53] + [100.0]
    else:
        closes = closes[:54] + [80.5]
    close = np.asarray(closes, dtype=float)
    dates = pd.date_range("2023-01-01", periods=len(close), freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": np.full(len(close), 1_000_000.0),
        },
        index=dates,
    )


class TestPercentagePriceOscillatorStrategy:
    """Tests for PercentagePriceOscillatorStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = PercentagePriceOscillatorStrategy(
            fast_period=10, slow_period=20, signal_period=7, name="Test_PPO"
        )
        assert strategy.name == "Test_PPO"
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
        strategy = PercentagePriceOscillatorStrategy()
        assert strategy.fast_period == 12
        assert strategy.slow_period == 26
        assert strategy.signal_period == 9
        assert strategy.use_zero_line is False
        assert strategy.name == "Percentage_Price_Oscillator"
        assert strategy.parameters == {
            "fast_period": 12,
            "slow_period": 26,
            "signal_period": 9,
            "use_zero_line": False,
        }

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects invalid periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            PercentagePriceOscillatorStrategy(fast_period=0)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            PercentagePriceOscillatorStrategy(fast_period=-12)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            PercentagePriceOscillatorStrategy(slow_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            PercentagePriceOscillatorStrategy(slow_period=-26)
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            PercentagePriceOscillatorStrategy(signal_period=0)
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            PercentagePriceOscillatorStrategy(signal_period=-9)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            PercentagePriceOscillatorStrategy(fast_period=26, slow_period=12)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            PercentagePriceOscillatorStrategy(fast_period=12, slow_period=12)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            PercentagePriceOscillatorStrategy(fast_period=float("nan"))  # type: ignore[arg-type]

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than slow_period + signal_period + 1."""
        # default: slow=26, signal=9 -> needs at least 36 bars; 35 is insufficient.
        strategy = PercentagePriceOscillatorStrategy()
        data = {"AAPL": create_ppo_data("AAPL", [100.0] * 35)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_signal_line_cross_above(self) -> None:
        """Test generate_signals detects PPO crossing above its signal line (buy)."""
        strategy = PercentagePriceOscillatorStrategy(fast_period=5, slow_period=13, signal_period=5)
        # 59 flat bars then a jump to 110 on the final bar.
        closes = [100.0] * 59 + [110.0]
        signals = strategy.generate_signals({"AAPL": create_ppo_data("AAPL", closes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(110.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("signal_type") == "ppo_signal_cross_above"
        for key in (
            "ppo",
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
        """Test generate_signals detects PPO crossing below its signal line (sell)."""
        strategy = PercentagePriceOscillatorStrategy(fast_period=5, slow_period=13, signal_period=5)
        closes = [100.0] * 59 + [90.0]
        signals = strategy.generate_signals({"AAPL": create_ppo_data("AAPL", closes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(90.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("signal_type") == "ppo_signal_cross_below"

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing on a steady rise with no fresh cross."""
        strategy = PercentagePriceOscillatorStrategy(fast_period=5, slow_period=13, signal_period=5)
        closes = [100.0] * 59 + [101.0, 102.0, 103.0]
        signals = strategy.generate_signals({"AAPL": create_ppo_data("AAPL", closes)})
        assert signals == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = PercentagePriceOscillatorStrategy()
        data = {"AAPL": create_flat_ppo_data("AAPL", days=60)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = PercentagePriceOscillatorStrategy(fast_period=5, slow_period=13, signal_period=5)
        data = {
            "AAPL": create_ppo_data("AAPL", [100.0] * 59 + [110.0]),
            "MSFT": create_ppo_data("MSFT", [100.0] * 59 + [90.0]),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_zero_line_bullish(self) -> None:
        """Test zero-line crossover generates buy when PPO crosses up."""
        strategy = PercentagePriceOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5, use_zero_line=True
        )
        data = {"AAPL": create_ppo_zero_line_data("AAPL", "bullish")}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "ppo_zero_cross_above"
        assert signal.metadata["ppo"] == pytest.approx(4.187430785380317)
        assert signal.metadata["ppo"] > 0

    def test_generate_signals_zero_line_bearish(self) -> None:
        """Test zero-line crossover generates sell when PPO crosses down."""
        strategy = PercentagePriceOscillatorStrategy(
            fast_period=5, slow_period=13, signal_period=5, use_zero_line=True
        )
        data = {"AAPL": create_ppo_zero_line_data("AAPL", "bearish")}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "ppo_zero_cross_below"
        assert signal.metadata["ppo"] == pytest.approx(-0.14530598525153834)
        assert signal.metadata["ppo"] < 0

    def test_generate_signals_zero_line_disabled(self) -> None:
        """When use_zero_line is False and no signal-line crossover fires,
        no signal is produced."""
        strategy = PercentagePriceOscillatorStrategy(
            fast_period=12, slow_period=26, signal_period=9, use_zero_line=False
        )
        data = {"AAPL": create_ppo_zero_line_data("AAPL", "bullish")}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = PercentagePriceOscillatorStrategy(fast_period=5, slow_period=13, signal_period=5)
        closes = [100.0] * 59 + [float("nan")]
        assert strategy.generate_signals({"AAPL": create_ppo_data("AAPL", closes)}) == []

    def test_generate_signals_skips_zero_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = PercentagePriceOscillatorStrategy(fast_period=5, slow_period=13, signal_period=5)
        closes = [100.0] * 59 + [0.0]
        assert strategy.generate_signals({"AAPL": create_ppo_data("AAPL", closes)}) == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
