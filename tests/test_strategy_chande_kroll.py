"""Tests for ChandeKrollStopStrategy."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import ChandeKrollStopStrategy


def create_cks_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic OHLC data for Chande Kroll Stop tests.

    ``high`` and ``low`` are derived from ``close`` (``close + 1.0`` /
    ``close - 1.0``) so the true range is a clean constant ``2.0`` and ATR is
    deterministic.
    """
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "close": closes,
            "high": [c + 1.0 for c in closes],
            "low": [c - 1.0 for c in closes],
        },
        index=dates,
    )


class TestChandeKrollStopStrategy:
    """Tests for ChandeKrollStopStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = ChandeKrollStopStrategy(
            period=10, smooth_period=9, atr_period=9, multiplier=1.5, name="Test_CKS"
        )
        assert strategy.name == "Test_CKS"
        assert strategy.period == 10
        assert strategy.smooth_period == 9
        assert strategy.atr_period == 9
        assert strategy.multiplier == 1.5
        assert strategy.parameters == {
            "period": 10,
            "smooth_period": 9,
            "atr_period": 9,
            "multiplier": 1.5,
        }

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = ChandeKrollStopStrategy()
        assert strategy.period == 10
        assert strategy.smooth_period == 9
        assert strategy.atr_period == 9
        assert strategy.multiplier == 1.0
        assert strategy.name == "Chande_Kroll_Stop"
        assert strategy.parameters == {
            "period": 10,
            "smooth_period": 9,
            "atr_period": 9,
            "multiplier": 1.0,
        }

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive values."""
        for bad in (0, -1):
            with pytest.raises(ValueError, match="invalid period: the value must be positive"):
                ChandeKrollStopStrategy(period=bad)
            with pytest.raises(
                ValueError, match="invalid smooth_period: the value must be positive"
            ):
                ChandeKrollStopStrategy(smooth_period=bad)
            with pytest.raises(ValueError, match="invalid atr_period: the value must be positive"):
                ChandeKrollStopStrategy(atr_period=bad)
            with pytest.raises(ValueError, match="invalid multiplier: the value must be positive"):
                ChandeKrollStopStrategy(multiplier=bad)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf"), float("-inf")):
            with pytest.raises(ValueError):
                ChandeKrollStopStrategy(period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                ChandeKrollStopStrategy(smooth_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                ChandeKrollStopStrategy(atr_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                ChandeKrollStopStrategy(multiplier=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid parameter values are accepted."""
        strategy = ChandeKrollStopStrategy(
            period=20, smooth_period=5, atr_period=14, multiplier=3.0
        )
        assert strategy.period == 20
        assert strategy.smooth_period == 5
        assert strategy.atr_period == 14
        assert strategy.multiplier == 3.0
        strategy = ChandeKrollStopStrategy(period=1, smooth_period=1, atr_period=1, multiplier=0.5)
        assert strategy.multiplier == 0.5

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals returns nothing below ``min_required`` bars."""
        # min_required = max(period, atr_period) + smooth_period + 1 = 5 + 3 + 1 = 9.
        strategy = ChandeKrollStopStrategy(period=5, smooth_period=3, atr_period=5)
        data = {"A": create_cks_data("A", [100.0] * 8)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects a short-stop breakout (buy)."""
        # Downtrend then a jump up -> price crosses above short_stop on the last bar.
        strategy = ChandeKrollStopStrategy(period=5, smooth_period=3, atr_period=5, multiplier=1.0)
        closes = [200.0 - 10.0 * i for i in range(20)] + [160.0]
        data = {"A": create_cks_data("A", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "A"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(160.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1.0)
        assert signal.metadata["signal_type"] == "short_stop_breakout"
        assert signal.metadata["atr"] == pytest.approx(39.0)
        assert signal.metadata["long_stop"] == pytest.approx(122.0)
        assert signal.metadata["short_stop"] == pytest.approx(20.0)
        assert signal.metadata["period"] == 5
        assert signal.metadata["smooth_period"] == 3
        assert signal.metadata["atr_period"] == 5
        assert signal.metadata["multiplier"] == 1.0

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects a long-stop breakdown (sell)."""
        # Uptrend then a drop -> price crosses below long_stop on the last bar.
        strategy = ChandeKrollStopStrategy(period=5, smooth_period=3, atr_period=5, multiplier=1.0)
        closes = [100.0 + 10.0 * i for i in range(20)] + [150.0]
        data = {"A": create_cks_data("A", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "A"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(150.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(130.0 / 280.0)
        assert signal.metadata["signal_type"] == "long_stop_breakdown"
        assert signal.metadata["atr"] == pytest.approx(37.0)
        assert signal.metadata["long_stop"] == pytest.approx(280.0)
        assert signal.metadata["short_stop"] == pytest.approx(186.0)

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no stop is crossed."""
        strategy = ChandeKrollStopStrategy(period=5, smooth_period=3, atr_period=5, multiplier=1.0)
        closes = [100.0 + i * 0.5 for i in range(20)]
        data = {"A": create_cks_data("A", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = ChandeKrollStopStrategy(period=5, smooth_period=3, atr_period=5, multiplier=1.0)
        data = {"A": create_cks_data("A", [100.0] * 20)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = ChandeKrollStopStrategy(period=5, smooth_period=3, atr_period=5, multiplier=1.0)
        closes_buy = [200.0 - 10.0 * i for i in range(20)] + [160.0]
        closes_sell = [100.0 + 10.0 * i for i in range(20)] + [150.0]
        data = {
            "A": create_cks_data("A", closes_buy),
            "B": create_cks_data("B", closes_sell),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"A", "B"}
        assert by_symbol["A"].action == "buy"
        assert by_symbol["B"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = ChandeKrollStopStrategy(period=5, smooth_period=3, atr_period=5, multiplier=1.0)
        closes = [100.0] * 19 + [float("nan")]
        data = {"A": create_cks_data("A", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_indicator(self) -> None:
        """Test generate_signals skips when an interior close is NaN (NaN ATR/stops)."""
        # A NaN inside the lookback window makes ATR/stops NaN at the last bar.
        strategy = ChandeKrollStopStrategy(period=5, smooth_period=3, atr_period=5, multiplier=1.0)
        closes = [200.0, 190.0, float("nan"), 170.0, 160.0, 150.0, 140.0, 130.0, 120.0, 160.0]
        data = {"A": create_cks_data("A", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_missing_column_skips(self) -> None:
        """Test generate_signals skips a symbol missing required OHLC columns."""
        # Chande Kroll requires high/low/close; a frame without them is skipped.
        strategy = ChandeKrollStopStrategy(period=5, smooth_period=3, atr_period=5, multiplier=1.0)
        df = pd.DataFrame(
            {"volume": [1.0] * 10},
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        assert strategy.generate_signals({"A": df}) == []

    def test_calculate_stops_buy(self) -> None:
        """Test the stop series are finite and ordered on buy data."""
        strategy = ChandeKrollStopStrategy(period=5, smooth_period=3, atr_period=5, multiplier=1.0)
        closes = [200.0 - 10.0 * i for i in range(20)] + [160.0]
        df = create_cks_data("A", closes)
        long_stop, short_stop, atr = strategy._calculate_stops(df)
        assert float(long_stop.iloc[-1]) == pytest.approx(122.0)
        assert float(short_stop.iloc[-1]) == pytest.approx(20.0)
        assert float(atr.iloc[-1]) == pytest.approx(39.0)
        assert float(long_stop.iloc[-1]) > float(short_stop.iloc[-1])

    def test_generate_signals_strength_bounded(self) -> None:
        """Test that signal strength is bounded in [0, 1]."""
        strategy = ChandeKrollStopStrategy(period=5, smooth_period=3, atr_period=5, multiplier=1.0)
        closes = [200.0 - 10.0 * i for i in range(20)] + [160.0]
        data = {"A": create_cks_data("A", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with the default (10, 9, 9, 1.0) parameters."""
        # 25 bars is above min_required = max(10, 9) + 9 + 1 = 20; steady trend -> no signal.
        strategy = ChandeKrollStopStrategy()
        closes = [100.0 + i * 0.5 for i in range(25)]
        data = {"A": create_cks_data("A", closes)}
        signals = strategy.generate_signals(data)
        assert signals == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
