"""Tests for OBVStrategy."""

from typing import cast

import pandas as pd
import pytest

from quant_trading.strategies.examples import OBVStrategy


def create_obv_data(
    symbol: str,
    closes: list[float],
    volume: float = 1_000_000.0,
) -> pd.DataFrame:
    """Create deterministic close/volume data for OBV tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    frame = pd.DataFrame(
        {
            "close": closes,
            "volume": [volume] * len(closes),
        },
        index=dates,
    )
    return cast(pd.DataFrame, frame)


class TestOBVStrategy:
    """Tests for OBVStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = OBVStrategy(signal_period=10, name="Test_OBV")
        assert strategy.name == "Test_OBV"
        assert strategy.signal_period == 10
        assert strategy.parameters == {"signal_period": 10}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = OBVStrategy()
        assert strategy.signal_period == 20
        assert strategy.name == "OBV"
        assert strategy.parameters == {"signal_period": 20}

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive signal_period."""
        with pytest.raises(ValueError, match="the value must be positive"):
            OBVStrategy(signal_period=0)
        with pytest.raises(ValueError, match="the value must be positive"):
            OBVStrategy(signal_period=-5)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                OBVStrategy(signal_period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_positive_period(self) -> None:
        """Test that a positive signal_period is accepted."""
        strategy = OBVStrategy(signal_period=5)
        assert strategy.signal_period == 5

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than signal_period + 1."""
        # signal_period=5 -> needs at least 6 bars; 5 is insufficient.
        strategy = OBVStrategy(signal_period=5)
        data = {"AAPL": create_obv_data("AAPL", [100.0] * 5)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects OBV crossing above its signal line (buy)."""
        strategy = OBVStrategy(signal_period=5)
        # Pattern: 5 down days then 2 up days -> OBV crosses above signal at last bar
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 96.0, 97.0]
        data = {"AAPL": create_obv_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(97.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.7105263158)
        assert signal.metadata["signal_type"] == "obv_cross_above"
        assert signal.metadata["obv"] == pytest.approx(-3_000_000.0)
        assert signal.metadata["signal_line"] == pytest.approx(-3_800_000.0)
        assert signal.metadata["signal_period"] == 5

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects OBV crossing below its signal line (sell)."""
        strategy = OBVStrategy(signal_period=5)
        # Pattern: 10 up days then sharp down -> OBV crosses below signal at last bar
        closes = [100.0 + i for i in range(10)] + [95.0, 90.0]
        data = {"AAPL": create_obv_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(90.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.6025641026)
        assert signal.metadata["signal_type"] == "obv_cross_below"
        assert signal.metadata["obv"] == pytest.approx(7_000_000.0)
        assert signal.metadata["signal_line"] == pytest.approx(7_800_000.0)
        assert signal.metadata["signal_period"] == 5

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when OBV never crosses its signal line."""
        strategy = OBVStrategy(signal_period=5)
        # Steady uptrend keeps OBV and signal line roughly parallel
        closes = [100.0 + i * 0.5 for i in range(20)]
        data = {"AAPL": create_obv_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data (OBV=0, signal=0)."""
        strategy = OBVStrategy(signal_period=5)
        data = {"AAPL": create_obv_data("AAPL", [100.0] * 30)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = OBVStrategy(signal_period=5)
        # BUY pattern for AAPL: 5 down, 2 up
        closes_buy = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 96.0, 97.0]
        # SELL pattern for MSFT: 10 up, sharp down
        closes_sell = [100.0 + i for i in range(10)] + [95.0, 90.0]
        data = {
            "AAPL": create_obv_data("AAPL", closes_buy),
            "MSFT": create_obv_data("MSFT", closes_sell),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = OBVStrategy(signal_period=5)
        closes = [100.0] * 10 + [float("nan")]
        df = create_obv_data("AAPL", closes)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_obv(self) -> None:
        """Test generate_signals skips when the last OBV value is NaN."""
        strategy = OBVStrategy(signal_period=5)
        # A valid last close but NaN volume makes the final OBV NaN.
        df = pd.DataFrame(
            {"close": [100.0] * 10 + [105.0], "volume": [1_000_000.0] * 10 + [float("nan")]},
            index=pd.date_range("2023-01-01", periods=11, freq="D"),
        )
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_calculate_obv_rising(self) -> None:
        """Test OBV accumulates on rising closes."""
        strategy = OBVStrategy(signal_period=5)
        closes = [100.0, 101.0, 102.0]
        vol = 1_000_000.0
        df = create_obv_data("AAPL", closes, vol)
        obv = strategy._calculate_obv(df["close"], df["volume"])
        assert obv.iloc[0] == 0.0
        assert obv.iloc[1] == vol
        assert obv.iloc[2] == 2 * vol

    def test_calculate_obv_falling(self) -> None:
        """Test OBV decreases on falling closes."""
        strategy = OBVStrategy(signal_period=5)
        closes = [100.0, 99.0, 98.0]
        vol = 1_000_000.0
        df = create_obv_data("AAPL", closes, vol)
        obv = strategy._calculate_obv(df["close"], df["volume"])
        assert obv.iloc[0] == 0.0
        assert obv.iloc[1] == -vol
        assert obv.iloc[2] == -2 * vol

    def test_calculate_obv_flat(self) -> None:
        """Test OBV stays constant on flat closes."""
        strategy = OBVStrategy(signal_period=5)
        closes = [100.0, 100.0, 100.0]
        vol = 1_000_000.0
        df = create_obv_data("AAPL", closes, vol)
        obv = strategy._calculate_obv(df["close"], df["volume"])
        assert obv.iloc[0] == 0.0
        assert obv.iloc[1] == 0.0
        assert obv.iloc[2] == 0.0

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = OBVStrategy(signal_period=5)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 96.0, 97.0]
        data = {"AAPL": create_obv_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with custom larger signal_period (signal_period=20)."""
        strategy = OBVStrategy(signal_period=20)
        # Default period - need at least 21 bars; construct a downtrend then upturn
        closes = [100.0 - i * 0.5 for i in range(20)] + [95.0, 96.0, 97.0]
        data = {"AAPL": create_obv_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        # This specific data may or may not produce a signal; just ensure no crash
        assert isinstance(signals, list)

    def test_generate_signals_missing_close_column_skips(self) -> None:
        """Test generate_signals silently skips when the close column is missing."""
        strategy = OBVStrategy(signal_period=5)
        df = pd.DataFrame(
            {"volume": [1_000_000.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_missing_volume_column_skips(self) -> None:
        """Test generate_signals silently skips when the volume column is missing."""
        strategy = OBVStrategy(signal_period=5)
        df = pd.DataFrame(
            {"close": [100.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        assert strategy.generate_signals({"AAPL": df}) == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
