"""Tests for VortexStrategy."""

from collections.abc import Sequence
from typing import cast

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import VortexStrategy


def create_vortex_data(symbol: str, rows: Sequence[tuple[float, float, float]]) -> pd.DataFrame:
    """Create deterministic OHLC data for Vortex strategy tests.

    Each row is a ``(high, low, close)`` triple. The volume column is a
    constant so the Vortex indicator is driven purely by the price series.
    """
    dates = pd.date_range("2023-01-01", periods=len(rows), freq="D")
    high = [r[0] for r in rows]
    low = [r[1] for r in rows]
    close = [r[2] for r in rows]
    frame = pd.DataFrame(
        {
            "open": close,
            "high": high,
            "low": low,
            "close": close,
            "volume": [1_000_000] * len(rows),
        },
        index=dates,
    )
    return cast(pd.DataFrame, frame)


class TestVortexStrategy:
    """Tests for VortexStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = VortexStrategy(period=14, name="Test_Vortex")
        assert strategy.name == "Test_Vortex"
        assert strategy.period == 14
        assert strategy.parameters == {"period": 14}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = VortexStrategy()
        assert strategy.period == 14
        assert strategy.name == "Vortex"
        assert strategy.parameters == {"period": 14}

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on non-positive periods."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            VortexStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            VortexStrategy(period=-5)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "14", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                VortexStrategy(period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_positive_period(self) -> None:
        """Test that a positive integer period is accepted."""
        strategy = VortexStrategy(period=5)
        assert strategy.period == 5

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        # period=14 -> needs at least 16 bars; 15 is insufficient.
        strategy = VortexStrategy(period=14)
        data = {"AAPL": create_vortex_data("AAPL", [(10, 8, 9)] * 15)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects VIP+ crossing above VIP- (buy)."""
        strategy = VortexStrategy(period=2)
        # 4 quiet bars keep VIP- above VIP+; the final bar surges high while
        # low stays put, pushing VIP+ to 1.0 and crossing above VIP-.
        data = {
            "AAPL": create_vortex_data(
                "AAPL",
                [(10, 8, 9), (9, 7, 8), (8, 6, 7), (7, 5, 6), (20, 18, 19)],
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(19.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.625)
        assert signal.metadata["signal_type"] == "vortex_up_cross_above_down"
        assert signal.metadata["vip_plus"] == pytest.approx(1.0)
        assert signal.metadata["vip_minus"] == pytest.approx(0.875)
        assert signal.metadata["period"] == 2

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects VIP- crossing above VIP+ (sell)."""
        strategy = VortexStrategy(period=2)
        # 4 rising bars keep VIP+ above VIP-; the final bar plunges low while
        # high stays put, pushing VIP- to 0.733 and crossing above VIP+.
        data = {
            "AAPL": create_vortex_data(
                "AAPL",
                [(10, 8, 9), (12, 10, 11), (14, 12, 13), (16, 14, 15), (17, 5, 11)],
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(11.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.7666666666666666)
        assert signal.metadata["signal_type"] == "vortex_down_cross_above_up"
        assert signal.metadata["vip_plus"] == pytest.approx(0.4666666666666667)
        assert signal.metadata["vip_minus"] == pytest.approx(0.7333333333333333)
        assert signal.metadata["period"] == 2

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when the lines never cross."""
        # A steady decline keeps both lines flat (VIP+ below VIP-), so no
        # fresh crossover hits the last bar.
        strategy = VortexStrategy(period=2)
        data = {
            "AAPL": create_vortex_data(
                "AAPL",
                [(10, 8, 9), (9, 7, 8), (8, 6, 7), (7, 5, 6), (6, 4, 5)],
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data (VIP is NaN)."""
        # high == low == close -> zero true range -> both Vortex lines are NaN.
        strategy = VortexStrategy(period=2)
        data = {"AAPL": create_vortex_data("AAPL", [(10, 10, 10)] * 5)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = VortexStrategy(period=2)
        data = {
            "AAPL": create_vortex_data(
                "AAPL",
                [(10, 8, 9), (9, 7, 8), (8, 6, 7), (7, 5, 6), (20, 18, 19)],
            ),
            "MSFT": create_vortex_data(
                "MSFT",
                [(10, 8, 9), (12, 10, 11), (14, 12, 13), (16, 14, 15), (17, 5, 11)],
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_missing_high_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the high column is missing."""
        strategy = VortexStrategy(period=2)
        rows = [(10, 8, 9), (9, 7, 8), (8, 6, 7), (7, 5, 6), (20, 18, 19)]
        df = create_vortex_data("AAPL", rows).drop(columns=["high"])
        with pytest.raises(KeyError, match="high"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_low_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the low column is missing."""
        strategy = VortexStrategy(period=2)
        rows = [(10, 8, 9), (9, 7, 8), (8, 6, 7), (7, 5, 6), (20, 18, 19)]
        df = create_vortex_data("AAPL", rows).drop(columns=["low"])
        with pytest.raises(KeyError, match="low"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = VortexStrategy(period=2)
        rows = [(10, 8, 9), (9, 7, 8), (8, 6, 7), (7, 5, 6), (20, 18, 19)]
        df = create_vortex_data("AAPL", rows).drop(columns=["close"])
        with pytest.raises(KeyError, match="close"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = VortexStrategy(period=2)
        rows = [(10, 8, 9), (9, 7, 8), (8, 6, 7), (7, 5, 6), (10, 8, float("nan"))]
        data = {"AAPL": create_vortex_data("AAPL", rows)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_last_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = VortexStrategy(period=2)
        rows = [(10, 8, 9), (9, 7, 8), (8, 6, 7), (7, 5, 6), (10, 8, 0.0)]
        data = {"AAPL": create_vortex_data("AAPL", rows)}
        assert strategy.generate_signals(data) == []

    def test_calculate_vortex_up(self) -> None:
        """Test VIP+ exceeds VIP- on an upward surge (buy scenario)."""
        strategy = VortexStrategy(period=2)
        rows = [(10, 8, 9), (9, 7, 8), (8, 6, 7), (7, 5, 6), (20, 18, 19)]
        vip_plus, vip_minus = strategy._calculate_vortex(create_vortex_data("AAPL", rows))
        assert len(vip_plus) == 5
        assert vip_plus.iloc[-1] == pytest.approx(1.0)
        assert vip_minus.iloc[-1] == pytest.approx(0.875)
        assert vip_plus.iloc[-1] > vip_minus.iloc[-1]

    def test_calculate_vortex_down(self) -> None:
        """Test VIP- exceeds VIP+ on a downward plunge (sell scenario)."""
        strategy = VortexStrategy(period=2)
        rows = [(10, 8, 9), (12, 10, 11), (14, 12, 13), (16, 14, 15), (17, 5, 11)]
        vip_plus, vip_minus = strategy._calculate_vortex(create_vortex_data("AAPL", rows))
        assert len(vip_minus) == 5
        assert vip_plus.iloc[-1] == pytest.approx(0.4666666666666667)
        assert vip_minus.iloc[-1] == pytest.approx(0.7333333333333333)
        assert vip_minus.iloc[-1] > vip_plus.iloc[-1]

    def test_calculate_vortex_flat(self) -> None:
        """Test both Vortex lines are NaN on flat data (zero true range)."""
        strategy = VortexStrategy(period=2)
        vip_plus, vip_minus = strategy._calculate_vortex(
            create_vortex_data("AAPL", [(10, 10, 10)] * 5)
        )
        assert np.isnan(vip_plus.iloc[-1])
        assert np.isnan(vip_minus.iloc[-1])

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = VortexStrategy(period=2)
        rows = [(10, 8, 9), (9, 7, 8), (8, 6, 7), (7, 5, 6), (20, 18, 19)]
        signals = strategy.generate_signals({"AAPL": create_vortex_data("AAPL", rows)})
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with a custom larger period (period=3)."""
        strategy = VortexStrategy(period=3)
        # 5 quiet bars keep VIP- above VIP+; the final bar surges to flip VIP+.
        rows = [
            (10, 8, 9),
            (9, 7, 8),
            (8, 6, 7),
            (7, 5, 6),
            (6, 4, 5),
            (30, 18, 19),
        ]
        signals = strategy.generate_signals({"AAPL": create_vortex_data("AAPL", rows)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["signal_type"] == "vortex_up_cross_above_down"
        assert signal.metadata["vip_plus"] == pytest.approx(0.9655172413793104)
        assert signal.metadata["vip_minus"] == pytest.approx(0.6206896551724138)
        assert signal.metadata["period"] == 3
        assert signal.strength == pytest.approx(0.8448275862068966)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
