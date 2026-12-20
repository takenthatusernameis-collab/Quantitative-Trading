"""Tests for SuperTrendStrategy."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import SuperTrendStrategy


def create_st_data(
    symbol: str,
    closes: list[float],
) -> pd.DataFrame:
    """Create deterministic OHLC data for SuperTrend tests.

    ``high`` and ``low`` are derived from ``close`` (``close + 1.0`` /
    ``close - 1.0``) so the true range is a clean constant 2.0 and ATR is
    deterministic.
    """
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return pd.DataFrame(
        {
            "close": closes,
            "high": [c + 1.0 for c in closes],
            "low": [c - 1.0 for c in closes],
        },
        index=dates,
    )


class TestSuperTrendStrategy:
    """Tests for SuperTrendStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = SuperTrendStrategy(period=10, multiplier=3.0, name="Test_ST")
        assert strategy.name == "Test_ST"
        assert strategy.period == 10
        assert strategy.multiplier == 3.0
        assert strategy.parameters == {"period": 10, "multiplier": 3.0}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = SuperTrendStrategy()
        assert strategy.period == 10
        assert strategy.multiplier == 3.0
        assert strategy.name == "SuperTrend"
        assert strategy.parameters == {"period": 10, "multiplier": 3.0}

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive period and multiplier."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            SuperTrendStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            SuperTrendStrategy(period=-5)
        with pytest.raises(ValueError, match="invalid multiplier: the value must be positive"):
            SuperTrendStrategy(multiplier=0)
        with pytest.raises(ValueError, match="invalid multiplier: the value must be positive"):
            SuperTrendStrategy(multiplier=-2.0)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                SuperTrendStrategy(period=bad)  # type: ignore[arg-type]
        for bad in (True, False, "2.0", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                SuperTrendStrategy(multiplier=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid period and multiplier values are accepted."""
        strategy = SuperTrendStrategy(period=14, multiplier=2.5)
        assert strategy.period == 14
        assert strategy.multiplier == 2.5

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        # period=5 requires at least 7 bars; 6 is insufficient.
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        data = {"AAPL": create_st_data("AAPL", [100.0] * 6)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects a bullish trend reversal (buy)."""
        # Downtrend then a spike up -> trend flips bearish to bullish on the last bar.
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 105.0]
        data = {"AAPL": create_st_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(105.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1.0)
        assert signal.metadata["signal_type"] == "trend_reversal_bullish"
        assert signal.metadata["trend"] == "bullish"
        assert signal.metadata["supertrend"] == pytest.approx(95.4)
        assert "crossover_type" not in signal.metadata

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects a bearish trend reversal (sell)."""
        # Uptrend then a crash down -> trend flips bullish to bearish on the last bar.
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [90.0, 91.0, 92.0, 93.0, 94.0, 95.0, 96.0, 97.0, 98.0, 99.0, 100.0, 80.0]
        data = {"AAPL": create_st_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(80.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1.0)
        assert signal.metadata["signal_type"] == "trend_reversal_bearish"
        assert signal.metadata["trend"] == "bearish"
        assert signal.metadata["supertrend"] == pytest.approx(91.6)
        assert "crossover_type" not in signal.metadata

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no trend reversal occurs."""
        # Steady uptrend flips to bullish mid-series but ends bullish, so no reversal.
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [100.0 + i * 0.5 for i in range(20)]
        data = {"AAPL": create_st_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        data = {"AAPL": create_st_data("AAPL", [100.0] * 15)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes_buy = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 105.0]
        closes_sell = [90.0, 91.0, 92.0, 93.0, 94.0, 95.0, 96.0, 97.0, 98.0, 99.0, 100.0, 80.0]
        data = {
            "AAPL": create_st_data("AAPL", closes_buy),
            "MSFT": create_st_data("MSFT", closes_sell),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [100.0] * 11 + [float("nan")]
        data = {"AAPL": create_st_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_indicator(self) -> None:
        """Test generate_signals skips when an interior close is NaN (NaN ATR/supertrend)."""
        # A NaN inside the lookback window makes ATR/supertrend NaN at the last bar.
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [100.0, 100.0, float("nan"), 100.0, 100.0, 100.0]
        data = {"AAPL": create_st_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_calculate_supertrend_up(self) -> None:
        """Test supertrend line is below price (bullish support) after a reversal."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 105.0]
        df = create_st_data("AAPL", closes)
        supertrend, trend = strategy._calculate_supertrend(df)
        assert int(trend.iloc[-1]) == 1
        assert float(supertrend.iloc[-1]) == pytest.approx(95.4)
        assert float(supertrend.iloc[-1]) < float(df["close"].iloc[-1])

    def test_calculate_supertrend_down(self) -> None:
        """Test supertrend line is above price (bearish resistance) after a reversal."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [90.0, 91.0, 92.0, 93.0, 94.0, 95.0, 96.0, 97.0, 98.0, 99.0, 100.0, 80.0]
        df = create_st_data("AAPL", closes)
        supertrend, trend = strategy._calculate_supertrend(df)
        assert int(trend.iloc[-1]) == -1
        assert float(supertrend.iloc[-1]) == pytest.approx(91.6)
        assert float(supertrend.iloc[-1]) > float(df["close"].iloc[-1])

    def test_calculate_supertrend_flat(self) -> None:
        """Test supertrend line stays above price on flat data (bearish resistance)."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        df = create_st_data("AAPL", [100.0] * 15)
        supertrend, trend = strategy._calculate_supertrend(df)
        assert int(trend.iloc[-1]) == -1
        assert float(supertrend.iloc[-1]) == pytest.approx(104.0)
        assert float(supertrend.iloc[-1]) > float(df["close"].iloc[-1])

    def test_calculate_supertrend_duplicate_timestamps(self) -> None:
        """Duplicate timestamps are normalized (last observation kept)."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [100.0 + i * 0.5 for i in range(30)]
        frame = create_st_data("AAPL", closes)
        atr = strategy._calculate_atr(frame, strategy.period)
        pos: int = int(frame.index.get_indexer(pd.Index([atr.first_valid_index()]))[0])
        duplicated: pd.DataFrame = pd.concat(
            [frame.iloc[: pos + 1], frame.iloc[pos : pos + 1], frame.iloc[pos + 1 :]]
        )
        supertrend, trend = strategy._calculate_supertrend(duplicated)
        expected_supertrend, expected_trend = strategy._calculate_supertrend(frame)
        pd.testing.assert_series_equal(supertrend, expected_supertrend, check_freq=False)
        pd.testing.assert_series_equal(trend, expected_trend, check_freq=False)

    def test_generate_signals_duplicate_timestamps(self) -> None:
        """Duplicate timestamps no longer raise and match deduplicated output."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [100.0 + i * 0.5 for i in range(30)]
        frame = create_st_data("AAPL", closes)
        atr = strategy._calculate_atr(frame, strategy.period)
        pos: int = int(frame.index.get_indexer(pd.Index([atr.first_valid_index()]))[0])
        duplicated: pd.DataFrame = pd.concat(
            [frame.iloc[: pos + 1], frame.iloc[pos : pos + 1], frame.iloc[pos + 1 :]]
        )
        expected = strategy.generate_signals({"AAPL": frame})
        actual = strategy.generate_signals({"AAPL": duplicated})
        assert len(actual) == len(expected)
        for got, want in zip(actual, expected):
            assert got == want

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 105.0]
        data = {"AAPL": create_st_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with the default (10, 3.0) parameters."""
        # 21 bars is above min_required = period + 2 = 12; steady trend -> no signal.
        strategy = SuperTrendStrategy()
        closes = [100.0 + i * 0.5 for i in range(21)]
        data = {"AAPL": create_st_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when a required column is missing."""
        # SuperTrend reads ``close``/``high``/``low``; a missing column raises KeyError.
        strategy = SuperTrendStrategy(period=5, multiplier=2.0)
        df = pd.DataFrame(
            {"volume": [1.0] * 10},
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
