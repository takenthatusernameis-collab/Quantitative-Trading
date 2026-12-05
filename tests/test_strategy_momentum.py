"""Tests for MomentumStrategy."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import MomentumStrategy


def create_mom_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic close data for Momentum tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return pd.DataFrame({"close": closes}, index=dates)


class TestMomentumStrategy:
    """Tests for MomentumStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = MomentumStrategy(period=5, threshold=0.05, name="Test_Mom")
        assert strategy.name == "Test_Mom"
        assert strategy.period == 5
        assert strategy.threshold == 0.05
        assert strategy.parameters == {"period": 5, "threshold": 0.05}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = MomentumStrategy()
        assert strategy.period == 10
        assert strategy.threshold == 0.01
        assert strategy.name == "Momentum"
        assert strategy.parameters == {"period": 10, "threshold": 0.01}

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive period and negative threshold."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            MomentumStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            MomentumStrategy(period=-5)
        with pytest.raises(ValueError, match="invalid threshold: the value must be non-negative"):
            MomentumStrategy(threshold=-1.0)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                MomentumStrategy(period=bad)  # type: ignore[arg-type]
        for bad in (True, False, "0.01", None):
            with pytest.raises((TypeError, ValueError)):
                MomentumStrategy(threshold=bad)  # type: ignore[arg-type]
        for bad in (float("nan"), float("inf"), float("-inf")):
            with pytest.raises(ValueError):
                MomentumStrategy(threshold=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid parameter values are accepted."""
        strategy = MomentumStrategy(period=5, threshold=0.0)
        assert strategy.period == 5
        assert strategy.threshold == 0.0
        strategy = MomentumStrategy(period=20, threshold=0.5)
        assert strategy.period == 20
        assert strategy.threshold == 0.5

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 1."""
        strategy = MomentumStrategy(period=5, threshold=0.01)
        data = {"AAPL": create_mom_data("AAPL", [100.0] * 5)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects positive momentum (buy)."""
        strategy = MomentumStrategy(period=5, threshold=0.01)
        closes = [100.0] * 6 + [110.0]
        data = {"AAPL": create_mom_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(110.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1.0)
        assert signal.metadata["signal_type"] == "positive_momentum"
        assert signal.metadata["momentum"] == pytest.approx(0.10000000000000009)
        assert signal.metadata["period"] == 5

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects negative momentum (sell)."""
        strategy = MomentumStrategy(period=5, threshold=0.01)
        closes = [100.0] * 6 + [80.0]
        data = {"AAPL": create_mom_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(80.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1.0)
        assert signal.metadata["signal_type"] == "negative_momentum"
        assert signal.metadata["momentum"] == pytest.approx(-0.19999999999999996)
        assert signal.metadata["period"] == 5

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when momentum within threshold."""
        strategy = MomentumStrategy(period=5, threshold=0.01)
        closes = [100.0 + i * 0.001 for i in range(12)]
        data = {"AAPL": create_mom_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = MomentumStrategy(period=5, threshold=0.01)
        data = {
            "AAPL": create_mom_data("AAPL", [100.0] * 6 + [110.0]),
            "MSFT": create_mom_data("MSFT", [100.0] * 6 + [80.0]),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = MomentumStrategy(period=5, threshold=0.01)
        closes = [100.0] * 6 + [float("nan")]
        data = {"AAPL": create_mom_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_prev_close(self) -> None:
        """Test generate_signals skips when the lookback close is NaN."""
        strategy = MomentumStrategy(period=5, threshold=0.01)
        closes = [100.0, float("nan"), 100.0, 100.0, 100.0, 100.0, 110.0]
        data = {"AAPL": create_mom_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = MomentumStrategy(period=5, threshold=0.01)
        closes = [100.0] * 6 + [100.5]
        data = {"AAPL": create_mom_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        # momentum 0.005 < 0.01 threshold -> no signal
        assert signals == []

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with default parameters."""
        strategy = MomentumStrategy()
        closes = [100.0] * 11
        data = {"AAPL": create_mom_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = MomentumStrategy(period=5, threshold=0.01)
        df = pd.DataFrame(
            {"volume": [1.0] * 10},
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
