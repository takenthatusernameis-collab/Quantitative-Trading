"""Tests for the MACD Histogram strategy."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import MACDHistogramStrategy


def create_macd_hist_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic close data for MACD Histogram tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return pd.DataFrame({"close": closes}, index=dates)  # type: ignore[no-any-return]


def _buy_cross_closes() -> list[float]:
    """Close series whose MACD histogram crosses above zero on the last bar."""
    return [100.0 - i * 0.5 for i in range(37)] + [100.0 - 37 * 0.5 + i * 1.0 for i in range(3)]


def _sell_cross_closes() -> list[float]:
    """Close series whose MACD histogram crosses below zero on the last bar."""
    return [100.0 + i * 0.5 for i in range(37)] + [100.0 + 37 * 0.5 - i * 1.0 for i in range(3)]


class TestMACDHistogramStrategy:
    """Tests for the MACD Histogram strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = MACDHistogramStrategy(
            fast_period=8, slow_period=21, signal_period=5, name="Test_MACD_Hist"
        )
        assert strategy.name == "Test_MACD_Hist"
        assert strategy.fast_period == 8
        assert strategy.slow_period == 21
        assert strategy.signal_period == 5
        assert strategy.parameters == {
            "fast_period": 8,
            "slow_period": 21,
            "signal_period": 5,
        }

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = MACDHistogramStrategy()
        assert strategy.fast_period == 12
        assert strategy.slow_period == 26
        assert strategy.signal_period == 9
        assert strategy.name == "MACD_Histogram"
        assert strategy.parameters == {
            "fast_period": 12,
            "slow_period": 26,
            "signal_period": 9,
        }

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive and mis-ordered values."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            MACDHistogramStrategy(fast_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            MACDHistogramStrategy(slow_period=-5)
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            MACDHistogramStrategy(signal_period=0)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            MACDHistogramStrategy(fast_period=26, slow_period=26)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            MACDHistogramStrategy(fast_period=30, slow_period=20)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                MACDHistogramStrategy(fast_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                MACDHistogramStrategy(slow_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                MACDHistogramStrategy(signal_period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid parameter values are accepted."""
        strategy = MACDHistogramStrategy(fast_period=5, slow_period=10, signal_period=3)
        assert strategy.fast_period == 5
        assert strategy.slow_period == 10
        assert strategy.signal_period == 3

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than slow + signal + 2."""
        strategy = MACDHistogramStrategy()
        # min_required = 26 + 9 + 2 = 37; 36 bars is insufficient.
        data = {"AAPL": create_macd_hist_data("AAPL", [100.0] * 36)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects the histogram crossing above zero (buy)."""
        strategy = MACDHistogramStrategy()
        data = {"AAPL": create_macd_hist_data("AAPL", _buy_cross_closes())}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "histogram_zero_bullish"
        assert "histogram" in signal.metadata

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects the histogram crossing below zero (sell)."""
        strategy = MACDHistogramStrategy()
        data = {"AAPL": create_macd_hist_data("AAPL", _sell_cross_closes())}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "histogram_zero_bearish"
        assert "histogram" in signal.metadata

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing on flat data (histogram stays at zero)."""
        strategy = MACDHistogramStrategy()
        data = {"AAPL": create_macd_hist_data("AAPL", [100.0] * 60)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = MACDHistogramStrategy()
        data = {
            "AAPL": create_macd_hist_data("AAPL", _buy_cross_closes()),
            "MSFT": create_macd_hist_data("MSFT", _sell_cross_closes()),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = MACDHistogramStrategy()
        closes = _buy_cross_closes()[:-1] + [float("nan")]
        data = {"AAPL": create_macd_hist_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_price(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = MACDHistogramStrategy()
        closes = _buy_cross_closes()[:-1] + [0.0]
        data = {"AAPL": create_macd_hist_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_missing_close_column_skips(self) -> None:
        """Test generate_signals skips a symbol whose close column is missing."""
        strategy = MACDHistogramStrategy()
        df = pd.DataFrame(
            {"volume": [1000.0] * 40},
            index=pd.date_range("2023-01-01", periods=40, freq="D"),
        )
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_strength_bounded(self) -> None:
        """Test that signal strength is bounded within [0, 1]."""
        strategy = MACDHistogramStrategy()
        data = {"AAPL": create_macd_hist_data("AAPL", _buy_cross_closes())}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_default_parameters(self) -> None:
        """Test generate_signals runs with the default (12, 26, 9) parameters."""
        strategy = MACDHistogramStrategy()
        # 40 bars is above min_required = 37; a steady series emits no cross.
        data = {"AAPL": create_macd_hist_data("AAPL", [100.0 + i * 0.05 for i in range(40)])}
        assert strategy.generate_signals(data) == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
