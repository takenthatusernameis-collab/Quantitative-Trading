"""Tests for BollingerBandsStrategy."""

from typing import cast

import pandas as pd
import pytest

from quant_trading.strategies.examples import BollingerBandsStrategy


def create_bb_data(
    symbol: str,
    closes: list[float],
) -> pd.DataFrame:
    """Create deterministic close data for Bollinger Bands tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return cast(pd.DataFrame, pd.DataFrame({"close": closes}, index=dates))


class TestBollingerBandsStrategy:
    """Tests for BollingerBandsStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = BollingerBandsStrategy(period=10, std_dev=1.5, name="Test_BB")
        assert strategy.name == "Test_BB"
        assert strategy.period == 10
        assert strategy.std_dev == 1.5
        assert strategy.parameters == {"period": 10, "std_dev": 1.5}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = BollingerBandsStrategy()
        assert strategy.period == 20
        assert strategy.std_dev == 2.0
        assert strategy.name == "Bollinger_Bands"
        assert strategy.parameters == {"period": 20, "std_dev": 2.0}

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive period and std_dev."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            BollingerBandsStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            BollingerBandsStrategy(period=-5)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            BollingerBandsStrategy(std_dev=0)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            BollingerBandsStrategy(std_dev=-2.0)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                BollingerBandsStrategy(period=bad)  # type: ignore[arg-type]
        for bad in (True, False, "2.0", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                BollingerBandsStrategy(std_dev=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid period and std_dev values are accepted."""
        strategy = BollingerBandsStrategy(period=5, std_dev=1.5)
        assert strategy.period == 5
        assert strategy.std_dev == 1.5

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period."""
        # period=5 requires at least 5 bars; 4 is insufficient.
        strategy = BollingerBandsStrategy(period=5)
        data = {"AAPL": create_bb_data("AAPL", [100.0] * 4)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_touch(self) -> None:
        """Test generate_signals detects a touch of the lower Bollinger band (buy)."""
        # Five flat bars at 100 then a drop to 96 -> price touches lower band.
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, 96.0]
        data = {"AAPL": create_bb_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(96.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.49604999253712234)
        assert signal.metadata["signal_type"] == "lower_band_touch"
        assert signal.metadata["sma"] == pytest.approx(99.2)
        assert signal.metadata["lower_band"] == pytest.approx(95.62229123600034)
        assert signal.metadata["upper_band"] == pytest.approx(102.77770876399967)
        assert "crossover_type" not in signal.metadata

    def test_generate_signals_sell_touch(self) -> None:
        """Test generate_signals detects a touch of the upper Bollinger band (sell)."""
        # Five flat bars at 100 then a rise to 102 -> price touches upper band.
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, 102.0]
        data = {"AAPL": create_bb_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(102.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.4981519082179563)
        assert signal.metadata["signal_type"] == "upper_band_touch"
        assert signal.metadata["sma"] == pytest.approx(100.4)
        assert signal.metadata["upper_band"] == pytest.approx(102.18885438199983)
        assert signal.metadata["lower_band"] == pytest.approx(98.61114561800018)
        assert "crossover_type" not in signal.metadata

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when price stays within the bands."""
        # Steady uptrend keeps price between the bands with no touch.
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        closes = [100.0 + i * 0.5 for i in range(10)]
        data = {"AAPL": create_bb_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_touches_lower_band(self) -> None:
        """Test flat data produces a single buy (price equals lower band when std=0)."""
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        data = {"AAPL": create_bb_data("AAPL", [100.0] * 12)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.price == pytest.approx(100.0)
        assert signal.strength == pytest.approx(0.5)

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        closes_buy = [100.0, 100.0, 100.0, 100.0, 100.0, 96.0]
        closes_sell = [100.0, 100.0, 100.0, 100.0, 100.0, 102.0]
        data = {
            "AAPL": create_bb_data("AAPL", closes_buy),
            "MSFT": create_bb_data("MSFT", closes_sell),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, float("nan")]
        data = {"AAPL": create_bb_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_indicator(self) -> None:
        """Test generate_signals skips when an interior close is NaN (NaN band)."""
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        # A NaN inside the lookback window makes the band NaN at the last bar.
        closes = [100.0, 100.0, float("nan"), 100.0, 100.0, 100.0]
        data = {"AAPL": create_bb_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, 96.0]
        data = {"AAPL": create_bb_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with the default (20, 2.0) parameters."""
        strategy = BollingerBandsStrategy()
        # 21 bars is above period=20; steady trend -> no band touch.
        closes = [100.0 + i * 0.5 for i in range(21)]
        data = {"AAPL": create_bb_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        df = pd.DataFrame(
            {"volume": [1.0] * 10},
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
