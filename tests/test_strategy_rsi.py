"""Tests for RSIStrategy."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import RSIStrategy


def create_rsi_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic close-only data for RSI tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return pd.DataFrame({"close": list(closes)}, index=dates)  # type: ignore[no-any-return]


class TestRSIStrategy:
    """Tests for RSIStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = RSIStrategy(period=10, oversold=25, overbought=75, name="Test_RSI")
        assert strategy.name == "Test_RSI"
        assert strategy.period == 10
        assert strategy.oversold == 25
        assert strategy.overbought == 75
        assert strategy.parameters == {
            "period": 10,
            "oversold": 25,
            "overbought": 75,
        }

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = RSIStrategy()
        assert strategy.period == 14
        assert strategy.oversold == 30
        assert strategy.overbought == 70
        assert strategy.name == "RSI_MeanReversion"
        assert strategy.parameters == {
            "period": 14,
            "oversold": 30,
            "overbought": 70,
        }

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive periods and invalid thresholds."""
        with pytest.raises(ValueError, match="the value must be positive"):
            RSIStrategy(period=0)
        with pytest.raises(ValueError, match="the value must be positive"):
            RSIStrategy(period=-5)
        with pytest.raises(ValueError, match="the value must be between 0 and 100"):
            RSIStrategy(oversold=0)
        with pytest.raises(ValueError, match="the value must be between 0 and 100"):
            RSIStrategy(overbought=100)
        with pytest.raises(ValueError, match="the value must be less than overbought"):
            RSIStrategy(oversold=50, overbought=50)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                RSIStrategy(period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                RSIStrategy(oversold=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                RSIStrategy(overbought=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_positive_period(self) -> None:
        """Test that positive periods and valid thresholds are accepted."""
        strategy = RSIStrategy(period=5, oversold=20, overbought=80)
        assert strategy.period == 5
        assert strategy.oversold == 20
        assert strategy.overbought == 80

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 1."""
        # period=5 -> needs at least 6 bars; 5 is insufficient.
        strategy = RSIStrategy(period=5)
        data = {"AAPL": create_rsi_data("AAPL", [100.0] * 5)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects RSI crossing above oversold threshold (buy)."""
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        # 5 declining bars drive RSI to 0; a final upturn lifts RSI above 30.
        closes = [100.0, 98.0, 96.0, 94.0, 92.0, 95.0]
        data = {"AAPL": create_rsi_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(95.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1.0)
        assert signal.metadata["signal_type"] == "oversold_bounce"
        assert signal.metadata["rsi"] == pytest.approx(60.0)

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects RSI crossing below overbought threshold (sell)."""
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        # 5 rising bars drive RSI to 100; a final downturn pulls RSI below 70.
        closes = [100.0, 102.0, 104.0, 106.0, 108.0, 105.0]
        data = {"AAPL": create_rsi_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(105.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1.0)
        assert signal.metadata["signal_type"] == "overbought_rejection"
        assert signal.metadata["rsi"] == pytest.approx(40.0)

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when RSI never crosses thresholds."""
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        # Steady uptrend keeps RSI at 100, no fresh cross on last bar
        closes = [100.0 + i * 0.5 for i in range(10)]
        data = {"AAPL": create_rsi_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data (RSI is NaN)."""
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        data = {"AAPL": create_rsi_data("AAPL", [100.0] * 30)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        # BUY pattern for AAPL
        closes_buy = [100.0, 98.0, 96.0, 94.0, 92.0, 95.0]
        # SELL pattern for MSFT
        closes_sell = [100.0, 102.0, 104.0, 106.0, 108.0, 105.0]
        data = {
            "AAPL": create_rsi_data("AAPL", closes_buy),
            "MSFT": create_rsi_data("MSFT", closes_sell),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        closes = [100.0] * 5 + [float("nan")]
        df = create_rsi_data("AAPL", closes)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_rsi(self) -> None:
        """Test generate_signals skips when the last RSI value is NaN."""
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        # Flat data has zero gain/loss, so RSI is NaN while the last close is valid.
        df = create_rsi_data("AAPL", [100.0] * 30)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_calculate_rsi_up(self) -> None:
        """Test RSI is positive on a momentum reversal to the upside."""
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        closes = [100.0, 98.0, 96.0, 94.0, 92.0, 95.0]
        df = create_rsi_data("AAPL", closes)
        rsi = strategy._calculate_rsi(df["close"])
        assert rsi.iloc[-1] == pytest.approx(60.0)
        assert rsi.iloc[-1] > 0

    def test_calculate_rsi_down(self) -> None:
        """Test RSI is positive on a momentum reversal to the downside."""
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        closes = [100.0, 102.0, 104.0, 106.0, 108.0, 105.0]
        df = create_rsi_data("AAPL", closes)
        rsi = strategy._calculate_rsi(df["close"])
        assert rsi.iloc[-1] == pytest.approx(40.0)
        assert rsi.iloc[-1] < 100

    def test_calculate_rsi_flat(self) -> None:
        """Test RSI is NaN on flat data (zero gain/loss denominator)."""
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        rsi = strategy._calculate_rsi(pd.Series([100.0] * 30))
        assert pd.isna(rsi.iloc[-1])

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        closes = [100.0, 98.0, 96.0, 94.0, 92.0, 95.0]
        data = {"AAPL": create_rsi_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with custom larger period (period=14)."""
        strategy = RSIStrategy(period=14, oversold=30, overbought=70)
        # Default periods - need at least 15 bars; construct a downtrend then upturn
        closes = [100.0 - i * 0.5 for i in range(15)] + [105.0]
        data = {"AAPL": create_rsi_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["signal_type"] == "oversold_bounce"
        assert signal.metadata["rsi"] == pytest.approx(64.86486486486487)
        assert signal.strength == pytest.approx(1.0)

    def test_generate_signals_missing_close_column_skips(self) -> None:
        """Test generate_signals silently skips when the close column is missing."""
        strategy = RSIStrategy(period=2, oversold=30, overbought=70)
        df = create_rsi_data("AAPL", [100.0] * 10).drop(columns=["close"])
        assert strategy.generate_signals({"AAPL": df}) == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
