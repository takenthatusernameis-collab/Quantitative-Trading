"""Tests for AverageTrueRangeStrategy."""

from typing import cast

import pandas as pd
import pytest

from quant_trading.strategies.examples import AverageTrueRangeStrategy


def create_atr_data(
    symbol: str,
    closes: list[float],
) -> pd.DataFrame:
    """Create deterministic OHLC data for Average True Range tests.

    ``high`` and ``low`` are derived from ``close`` (``close + 1.0`` /
    ``close - 1.0``) so the true range is a clean constant 2.0 and ATR is
    deterministic.
    """
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    frame = pd.DataFrame(
        {
            "close": closes,
            "high": [c + 1.0 for c in closes],
            "low": [c - 1.0 for c in closes],
        },
        index=dates,
    )
    return cast(pd.DataFrame, frame)


class TestAverageTrueRangeStrategy:
    """Tests for AverageTrueRangeStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = AverageTrueRangeStrategy(period=10, atr_multiplier=1.5, name="Test_ATR")
        assert strategy.name == "Test_ATR"
        assert strategy.period == 10
        assert strategy.atr_multiplier == 1.5
        assert strategy.parameters == {"period": 10, "atr_multiplier": 1.5}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = AverageTrueRangeStrategy()
        assert strategy.period == 14
        assert strategy.atr_multiplier == 2.0
        assert strategy.name == "Average_True_Range"
        assert strategy.parameters == {"period": 14, "atr_multiplier": 2.0}

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive period and atr_multiplier."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            AverageTrueRangeStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            AverageTrueRangeStrategy(period=-5)
        with pytest.raises(ValueError, match="invalid atr_multiplier: the value must be positive"):
            AverageTrueRangeStrategy(atr_multiplier=0)
        with pytest.raises(ValueError, match="invalid atr_multiplier: the value must be positive"):
            AverageTrueRangeStrategy(atr_multiplier=-2.0)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                AverageTrueRangeStrategy(period=bad)  # type: ignore[arg-type]
        for bad in (True, False, "2.0", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                AverageTrueRangeStrategy(atr_multiplier=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid period and atr_multiplier values are accepted."""
        strategy = AverageTrueRangeStrategy(period=5, atr_multiplier=1.5)
        assert strategy.period == 5
        assert strategy.atr_multiplier == 1.5

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        # period=5 requires at least 7 bars; 6 is insufficient.
        strategy = AverageTrueRangeStrategy(period=5, atr_multiplier=2.0)
        data = {"AAPL": create_atr_data("AAPL", [100.0] * 6)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects a bullish ATR channel breakout (buy)."""
        # Downtrend then a spike up -> close crosses above upper band on the last bar.
        strategy = AverageTrueRangeStrategy(period=5, atr_multiplier=2.0)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 105.0]
        data = {"AAPL": create_atr_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(105.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.008000000000000023)
        assert signal.metadata["signal_type"] == "atr_bullish_breakout"
        assert signal.metadata["atr"] == pytest.approx(6.666666666666666)
        assert signal.metadata["upper_band"] == pytest.approx(103.33333333333333)
        assert signal.metadata["lower_band"] == pytest.approx(76.66666666666667)
        assert signal.metadata["period"] == 5
        assert signal.metadata["atr_multiplier"] == 2.0
        assert "crossover_type" not in signal.metadata

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects a bearish ATR channel breakout (sell)."""
        # Uptrend then a crash down -> close crosses below lower band on the last bar.
        strategy = AverageTrueRangeStrategy(period=5, atr_multiplier=2.0)
        closes = [90.0, 91.0, 92.0, 93.0, 94.0, 95.0, 96.0, 97.0, 98.0, 99.0, 100.0, 80.0]
        data = {"AAPL": create_atr_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(80.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.020408163265306097)
        assert signal.metadata["signal_type"] == "atr_bearish_breakout"
        assert signal.metadata["atr"] == pytest.approx(8.333333333333334)
        assert signal.metadata["upper_band"] == pytest.approx(116.66666666666667)
        assert signal.metadata["lower_band"] == pytest.approx(83.33333333333333)
        assert signal.metadata["period"] == 5
        assert signal.metadata["atr_multiplier"] == 2.0
        assert "crossover_type" not in signal.metadata

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when price stays within the ATR channel."""
        # Steady uptrend keeps price between the bands with no breakout.
        strategy = AverageTrueRangeStrategy(period=5, atr_multiplier=2.0)
        closes = [100.0 + i * 0.5 for i in range(20)]
        data = {"AAPL": create_atr_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        # Flat data: ATR stabilizes at 2.0, bands at 96/104, price at 100 -> no breakout.
        strategy = AverageTrueRangeStrategy(period=5, atr_multiplier=2.0)
        data = {"AAPL": create_atr_data("AAPL", [100.0] * 15)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = AverageTrueRangeStrategy(period=5, atr_multiplier=2.0)
        closes_buy = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 105.0]
        closes_sell = [90.0, 91.0, 92.0, 93.0, 94.0, 95.0, 96.0, 97.0, 98.0, 99.0, 100.0, 80.0]
        data = {
            "AAPL": create_atr_data("AAPL", closes_buy),
            "MSFT": create_atr_data("MSFT", closes_sell),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = AverageTrueRangeStrategy(period=5, atr_multiplier=2.0)
        closes = [100.0] * 11 + [float("nan")]
        data = {"AAPL": create_atr_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_indicator(self) -> None:
        """Test generate_signals skips when an interior close is NaN (NaN ATR/band)."""
        # A NaN inside the lookback window makes ATR/bands NaN at the last bar.
        strategy = AverageTrueRangeStrategy(period=5, atr_multiplier=2.0)
        closes = [100.0, 100.0, float("nan"), 100.0, 100.0, 100.0]
        data = {"AAPL": create_atr_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_calculate_true_range_rising(self) -> None:
        """Test true range on rising closes (high-low dominates)."""
        strategy = AverageTrueRangeStrategy(period=5, atr_multiplier=2.0)
        closes = [100.0, 101.0, 102.0, 103.0]
        df = create_atr_data("AAPL", closes)
        tr = strategy._true_range(df)
        # With high=close+1, low=close-1, true range = 2.0 for all bars
        assert tr.iloc[0] == pytest.approx(2.0)
        assert tr.iloc[1] == pytest.approx(2.0)
        assert tr.iloc[2] == pytest.approx(2.0)
        assert tr.iloc[3] == pytest.approx(2.0)

    def test_calculate_true_range_falling(self) -> None:
        """Test true range on falling closes (high-low dominates)."""
        strategy = AverageTrueRangeStrategy(period=5, atr_multiplier=2.0)
        closes = [100.0, 99.0, 98.0, 97.0]
        df = create_atr_data("AAPL", closes)
        tr = strategy._true_range(df)
        assert tr.iloc[0] == pytest.approx(2.0)
        assert tr.iloc[1] == pytest.approx(2.0)
        assert tr.iloc[2] == pytest.approx(2.0)
        assert tr.iloc[3] == pytest.approx(2.0)

    def test_calculate_true_range_flat(self) -> None:
        """Test true range on flat closes."""
        strategy = AverageTrueRangeStrategy(period=5, atr_multiplier=2.0)
        closes = [100.0, 100.0, 100.0, 100.0]
        df = create_atr_data("AAPL", closes)
        tr = strategy._true_range(df)
        assert tr.iloc[0] == pytest.approx(2.0)
        assert tr.iloc[1] == pytest.approx(2.0)
        assert tr.iloc[2] == pytest.approx(2.0)
        assert tr.iloc[3] == pytest.approx(2.0)

    def test_calculate_atr_up(self) -> None:
        """Test ATR calculation on rising closes."""
        strategy = AverageTrueRangeStrategy(period=2, atr_multiplier=2.0)
        closes = [100.0, 101.0, 102.0, 103.0]
        df = create_atr_data("AAPL", closes)
        atr = strategy._atr(df)
        # With period=2 and constant TR=2.0, ATR should stabilize at 2.0
        assert atr.iloc[0] == pytest.approx(2.0)
        assert atr.iloc[1] == pytest.approx(2.0)
        assert atr.iloc[2] == pytest.approx(2.0)
        assert atr.iloc[3] == pytest.approx(2.0)

    def test_calculate_atr_down(self) -> None:
        """Test ATR calculation on falling closes."""
        strategy = AverageTrueRangeStrategy(period=2, atr_multiplier=2.0)
        closes = [100.0, 99.0, 98.0, 97.0]
        df = create_atr_data("AAPL", closes)
        atr = strategy._atr(df)
        assert atr.iloc[0] == pytest.approx(2.0)
        assert atr.iloc[1] == pytest.approx(2.0)
        assert atr.iloc[2] == pytest.approx(2.0)
        assert atr.iloc[3] == pytest.approx(2.0)

    def test_calculate_atr_flat(self) -> None:
        """Test ATR calculation on flat closes."""
        strategy = AverageTrueRangeStrategy(period=2, atr_multiplier=2.0)
        closes = [100.0, 100.0, 100.0, 100.0]
        df = create_atr_data("AAPL", closes)
        atr = strategy._atr(df)
        assert atr.iloc[0] == pytest.approx(2.0)
        assert atr.iloc[1] == pytest.approx(2.0)
        assert atr.iloc[2] == pytest.approx(2.0)
        assert atr.iloc[3] == pytest.approx(2.0)

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = AverageTrueRangeStrategy(period=5, atr_multiplier=2.0)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 105.0]
        data = {"AAPL": create_atr_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with the default (14, 2.0) parameters."""
        # 21 bars is above min_required = period + 2 = 16; steady trend -> no signal.
        strategy = AverageTrueRangeStrategy()
        closes = [100.0 + i * 0.5 for i in range(21)]
        data = {"AAPL": create_atr_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when a required column is missing."""
        # AverageTrueRangeStrategy reads ``close``/``high``/``low``; a missing column raises KeyError.
        strategy = AverageTrueRangeStrategy(period=5, atr_multiplier=2.0)
        df = pd.DataFrame(
            {"volume": [1.0] * 10},
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
