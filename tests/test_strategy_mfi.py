"""Tests for MoneyFlowIndexStrategy."""

from typing import cast

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import MoneyFlowIndexStrategy


def create_mfi_data(
    symbol: str,
    bars: list[tuple[float, float, float]],
    volume: float = 1_000_000.0,
) -> pd.DataFrame:
    """Create deterministic OHLCV data for MFI tests.

    Each bar is a ``(close, high, low)`` tuple; volume is constant so MFI is
    driven purely by the close's position within the high/low range and the
    direction of the close relative to the prior close.
    """
    close = [bar[0] for bar in bars]
    high = [bar[1] for bar in bars]
    low = [bar[2] for bar in bars]
    dates = pd.date_range("2023-01-01", periods=len(bars), freq="D")
    frame = pd.DataFrame(
        {
            "open": close,
            "high": high,
            "low": low,
            "close": close,
            "volume": np.full(len(bars), volume),
        },
        index=dates,
    )
    return cast(pd.DataFrame, frame)


def create_flat_mfi_data(
    symbol: str,
    days: int = 50,
    price: float = 100.0,
    volume: float = 1_000_000.0,
) -> pd.DataFrame:
    """Create flat OHLCV data (no variation) for MFI tests."""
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
    result: pd.DataFrame = df
    return result


class TestMoneyFlowIndexStrategy:
    """Tests for MoneyFlowIndexStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = MoneyFlowIndexStrategy(period=20, name="Test_MFI")
        assert strategy.name == "Test_MFI"
        assert strategy.period == 20
        assert strategy.parameters == {"period": 20}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = MoneyFlowIndexStrategy()
        assert strategy.period == 14
        assert strategy.name == "Money_Flow_Index"
        assert strategy.parameters == {"period": 14}

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on period <= 0."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            MoneyFlowIndexStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            MoneyFlowIndexStrategy(period=-5)
        with pytest.raises(ValueError, match="the value must be positive"):
            MoneyFlowIndexStrategy(period=float("nan"))  # type: ignore[arg-type]

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric, non-finite values are rejected."""
        for bad in [True, False, "14", None, float("nan"), float("inf"), float("-inf")]:
            with pytest.raises(ValueError, match="invalid period: the value must be positive"):
                MoneyFlowIndexStrategy(period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_positive_period(self) -> None:
        """Test that a positive integer period is accepted."""
        strategy = MoneyFlowIndexStrategy(period=14)
        assert strategy.period == 14

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 1."""
        # period=5 -> needs at least 6 bars; 5 is insufficient.
        strategy = MoneyFlowIndexStrategy(period=5)
        bars = [(100.0, 101.0, 100.0)] * 5
        data = {"AAPL": create_mfi_data("AAPL", bars)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects MFI crossing above 50 (buy signal)."""
        strategy = MoneyFlowIndexStrategy(period=5)
        # 4 down-sell bars then 3 up-buy bars: last 5-bar window pushes MFI
        # from below 50 to above 50.
        down = lambda c: (c, c + 2.0, c)
        up = lambda c: (c, c, c - 2.0)
        bars = [down(100), down(98), down(96), down(94), up(96), up(98), up(100)]
        signals = strategy.generate_signals({"AAPL": create_mfi_data("AAPL", bars)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1.0)
        assert signal.metadata.get("signal_type") == "mfi_cross_above_50"
        assert signal.metadata["mfi"] == pytest.approx(290.06622516556286)
        assert signal.metadata["period"] == 5

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects MFI crossing below 50 (sell signal)."""
        strategy = MoneyFlowIndexStrategy(period=5)
        # 4 up-buy bars then 3 down-sell bars: last 5-bar window pushes MFI
        # from above 50 to below 50.
        down = lambda c: (c, c + 2.0, c)
        up = lambda c: (c, c, c - 2.0)
        bars = [up(100), up(102), up(104), up(106), down(104), down(102), down(100)]
        signals = strategy.generate_signals({"AAPL": create_mfi_data("AAPL", bars)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1.0)
        assert signal.metadata.get("signal_type") == "mfi_cross_below_50"
        assert signal.metadata["mfi"] == pytest.approx(-210.06711409395984)
        assert signal.metadata["period"] == 5

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when MFI stays on same side of 50."""
        strategy = MoneyFlowIndexStrategy(period=5)
        down = lambda c: (c, c + 2.0, c)
        bars = [down(100), down(98), down(96), down(94), down(92), down(90)]
        signals = strategy.generate_signals({"AAPL": create_mfi_data("AAPL", bars)})
        assert signals == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = MoneyFlowIndexStrategy(period=14)
        data = {"AAPL": create_flat_mfi_data("AAPL", days=50)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = MoneyFlowIndexStrategy(period=5)
        down = lambda c: (c, c + 2.0, c)
        up = lambda c: (c, c, c - 2.0)
        buy_bars = [down(100), down(98), down(96), down(94), up(96), up(98), up(100)]
        sell_bars = [up(100), up(102), up(104), up(106), down(104), down(102), down(100)]
        data = {
            "AAPL": create_mfi_data("AAPL", buy_bars),
            "MSFT": create_mfi_data("MSFT", sell_bars),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_missing_high_column_raises(self) -> None:
        """Test generate_signals raises KeyError when high column is missing."""
        strategy = MoneyFlowIndexStrategy(period=14)
        bars = [(100.0, 101.0, 100.0)] * 15
        df = create_mfi_data("AAPL", bars).drop(columns=["high"])
        with pytest.raises(KeyError, match="high"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_low_column_raises(self) -> None:
        """Test generate_signals raises KeyError when low column is missing."""
        strategy = MoneyFlowIndexStrategy(period=14)
        bars = [(100.0, 101.0, 100.0)] * 15
        df = create_mfi_data("AAPL", bars).drop(columns=["low"])
        with pytest.raises(KeyError, match="low"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when close column is missing."""
        strategy = MoneyFlowIndexStrategy(period=14)
        bars = [(100.0, 101.0, 100.0)] * 15
        df = create_mfi_data("AAPL", bars).drop(columns=["close"])
        with pytest.raises(KeyError, match="close"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_volume_column_raises(self) -> None:
        """Test generate_signals raises KeyError when volume column is missing."""
        strategy = MoneyFlowIndexStrategy(period=14)
        bars = [(100.0, 101.0, 100.0)] * 15
        df = create_mfi_data("AAPL", bars).drop(columns=["volume"])
        with pytest.raises(KeyError, match="volume"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = MoneyFlowIndexStrategy(period=5)
        down = lambda c: (c, c + 2.0, c)
        up = lambda c: (c, c, c - 2.0)
        bars = [
            down(100),
            down(98),
            down(96),
            down(94),
            up(96),
            up(98),
            (float("nan"), 100.0, 98.0),
        ]
        assert strategy.generate_signals({"AAPL": create_mfi_data("AAPL", bars)}) == []

    def test_generate_signals_skips_zero_last_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = MoneyFlowIndexStrategy(period=5)
        down = lambda c: (c, c + 2.0, c)
        up = lambda c: (c, c, c - 2.0)
        bars = [
            down(100),
            down(98),
            down(96),
            down(94),
            up(96),
            up(98),
            (0.0, 100.0, 98.0),
        ]
        assert strategy.generate_signals({"AAPL": create_mfi_data("AAPL", bars)}) == []

    def test_generate_signals_skips_nan_mfi(self) -> None:
        """Test generate_signals skips when MFI calculation produces NaN."""
        strategy = MoneyFlowIndexStrategy(period=5)
        down = lambda c: (c, c + 2.0, c)
        up = lambda c: (c, c, c - 2.0)
        # Last bar has high == low (zero range) -> money flow multiplier NaN -> MFI NaN.
        bars = [down(100), down(98), down(96), down(94), up(96), (100.0, 100.0, 100.0)]
        assert strategy.generate_signals({"AAPL": create_mfi_data("AAPL", bars)}) == []

    def test_calculate_mfi(self) -> None:
        """Test the internal MFI calculation."""
        strategy = MoneyFlowIndexStrategy(period=5)
        down = lambda c: (c, c + 2.0, c)
        up = lambda c: (c, c, c - 2.0)
        bars = [down(100), down(98), down(96), down(94), up(96), up(98), up(100)]
        df = create_mfi_data("AAPL", bars)
        mfi = strategy._calculate_mfi(df)
        assert len(mfi) == 7
        # Last bar MFI is positive buying pressure.
        assert mfi.iloc[-1] > 50

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is calculated correctly (bounded 0-1)."""
        strategy = MoneyFlowIndexStrategy(period=5)
        down = lambda c: (c, c + 2.0, c)
        up = lambda c: (c, c, c - 2.0)
        bars = [down(100), down(98), down(96), down(94), up(96), up(98), up(100)]
        signals = strategy.generate_signals({"AAPL": create_mfi_data("AAPL", bars)})
        if signals:
            assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with custom larger period."""
        strategy = MoneyFlowIndexStrategy(period=20)
        # Need at least 21 bars for period=20.
        bars = [(100.0, 101.0, 100.0)] * 21
        signals = strategy.generate_signals({"AAPL": create_mfi_data("AAPL", bars)})
        assert isinstance(signals, list)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
