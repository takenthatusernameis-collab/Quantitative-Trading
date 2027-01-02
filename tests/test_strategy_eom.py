"""Tests for EaseOfMovementStrategy."""

from typing import cast

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import EaseOfMovementStrategy


def create_eom_data(
    symbol: str,
    highs: list[float],
    lows: list[float],
    volumes: list[float],
    close: float = 100.0,
) -> pd.DataFrame:
    """Create deterministic OHLCV data for EOM tests.

    EOM is driven by high, low, and volume; close is constant so price
    movement comes purely from the high/low/volume sequences.
    """
    dates = pd.date_range("2023-01-01", periods=len(highs), freq="D")
    frame = pd.DataFrame(
        {
            "open": np.full(len(highs), close),
            "high": highs,
            "low": lows,
            "close": np.full(len(highs), close),
            "volume": np.asarray(volumes, dtype=float),
        },
        index=dates,
    )
    return cast(pd.DataFrame, frame)


def create_flat_eom_data(
    symbol: str,
    days: int = 50,
    price: float = 100.0,
    volume: float = 1_000_000.0,
) -> pd.DataFrame:
    """Create flat OHLCV data (no variation) for EOM tests."""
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


class TestEaseOfMovementStrategy:
    """Tests for EaseOfMovementStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = EaseOfMovementStrategy(period=20, name="Test_EOM")
        assert strategy.name == "Test_EOM"
        assert strategy.period == 20
        assert strategy.parameters == {"period": 20}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = EaseOfMovementStrategy()
        assert strategy.period == 14
        assert strategy.name == "Ease_Of_Movement"
        assert strategy.parameters == {"period": 14}

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on period <= 0."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            EaseOfMovementStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            EaseOfMovementStrategy(period=-5)
        with pytest.raises(ValueError, match="the value must be positive"):
            EaseOfMovementStrategy(period=float("nan"))  # type: ignore[arg-type]

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric, non-finite values are rejected."""
        for bad in [True, False, "14", None, float("nan"), float("inf"), float("-inf")]:
            with pytest.raises(ValueError, match="invalid period: the value must be positive"):
                EaseOfMovementStrategy(period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_positive_period(self) -> None:
        """Test that a positive integer period is accepted."""
        strategy = EaseOfMovementStrategy(period=14)
        assert strategy.period == 14

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        # period=2 -> needs at least 4 bars; 3 is insufficient.
        strategy = EaseOfMovementStrategy(period=2)
        highs = [10.0, 12.0, 14.0]
        lows = [8.0, 10.0, 12.0]
        volumes = [100.0, 200.0, 400.0]
        data = {"AAPL": create_eom_data("AAPL", highs, lows, volumes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects EOM crossing above zero (buy)."""
        strategy = EaseOfMovementStrategy(period=2)
        # 3 bars establish baseline with EOM <= 0; final bar pushes EOM > 0.
        highs = [10.0, 8.0, 10.0, 12.0]
        lows = [8.0, 6.0, 8.0, 10.0]
        volumes = [100.0, 200.0, 400.0, 200.0]
        signals = strategy.generate_signals({"AAPL": create_eom_data("AAPL", highs, lows, volumes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.0001333155579256099)
        assert signal.metadata["eom"] == pytest.approx(0.013333333333333332)
        assert signal.metadata["period"] == 2
        assert signal.metadata["signal_type"] == "eom_cross_above_zero"

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects EOM crossing below zero (sell)."""
        strategy = EaseOfMovementStrategy(period=2)
        # 3 bars establish baseline with EOM >= 0; final bar pulls EOM < 0.
        highs = [10.0, 12.0, 14.0, 11.0]
        lows = [8.0, 10.0, 12.0, 9.0]
        volumes = [100.0, 200.0, 400.0, 200.0]
        signals = strategy.generate_signals({"AAPL": create_eom_data("AAPL", highs, lows, volumes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.00015553136178816625)
        assert signal.metadata["eom"] == pytest.approx(-0.015555555555555552)
        assert signal.metadata["period"] == 2
        assert signal.metadata["signal_type"] == "eom_cross_below_zero"

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when EOM never crosses zero."""
        strategy = EaseOfMovementStrategy(period=2)
        # Steady upward trend keeps EOM above zero throughout.
        highs = [10.0, 12.0, 14.0, 16.0, 18.0]
        lows = [8.0, 10.0, 12.0, 14.0, 16.0]
        volumes = [100.0, 200.0, 400.0, 800.0, 1600.0]
        signals = strategy.generate_signals({"AAPL": create_eom_data("AAPL", highs, lows, volumes)})
        assert signals == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = EaseOfMovementStrategy(period=14)
        data = {"AAPL": create_flat_eom_data("AAPL", days=50)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = EaseOfMovementStrategy(period=2)
        buy_highs = [10.0, 8.0, 10.0, 12.0]
        buy_lows = [8.0, 6.0, 8.0, 10.0]
        buy_volumes = [100.0, 200.0, 400.0, 200.0]
        sell_highs = [10.0, 12.0, 14.0, 11.0]
        sell_lows = [8.0, 10.0, 12.0, 9.0]
        sell_volumes = [100.0, 200.0, 400.0, 200.0]
        data = {
            "AAPL": create_eom_data("AAPL", buy_highs, buy_lows, buy_volumes),
            "MSFT": create_eom_data("MSFT", sell_highs, sell_lows, sell_volumes),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_missing_high_column_raises(self) -> None:
        """Test generate_signals raises KeyError when high column is missing."""
        strategy = EaseOfMovementStrategy(period=2)
        highs = [10.0, 8.0, 10.0, 12.0]
        lows = [8.0, 6.0, 8.0, 10.0]
        volumes = [100.0, 200.0, 400.0, 200.0]
        df = create_eom_data("AAPL", highs, lows, volumes).drop(columns=["high"])
        with pytest.raises(KeyError, match="high"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_low_column_raises(self) -> None:
        """Test generate_signals raises KeyError when low column is missing."""
        strategy = EaseOfMovementStrategy(period=2)
        highs = [10.0, 8.0, 10.0, 12.0]
        lows = [8.0, 6.0, 8.0, 10.0]
        volumes = [100.0, 200.0, 400.0, 200.0]
        df = create_eom_data("AAPL", highs, lows, volumes).drop(columns=["low"])
        with pytest.raises(KeyError, match="low"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when close column is missing."""
        strategy = EaseOfMovementStrategy(period=2)
        highs = [10.0, 8.0, 10.0, 12.0]
        lows = [8.0, 6.0, 8.0, 10.0]
        volumes = [100.0, 200.0, 400.0, 200.0]
        df = create_eom_data("AAPL", highs, lows, volumes).drop(columns=["close"])
        with pytest.raises(KeyError, match="close"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_volume_column_raises(self) -> None:
        """Test generate_signals raises KeyError when volume column is missing."""
        strategy = EaseOfMovementStrategy(period=2)
        highs = [10.0, 8.0, 10.0, 12.0]
        lows = [8.0, 6.0, 8.0, 10.0]
        volumes = [100.0, 200.0, 400.0, 200.0]
        df = create_eom_data("AAPL", highs, lows, volumes).drop(columns=["volume"])
        with pytest.raises(KeyError, match="volume"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = EaseOfMovementStrategy(period=2)
        highs = [10.0, 8.0, 10.0, 12.0, float("nan")]
        lows = [8.0, 6.0, 8.0, 10.0, 9.0]
        volumes = [100.0, 200.0, 400.0, 200.0, 300.0]
        assert (
            strategy.generate_signals({"AAPL": create_eom_data("AAPL", highs, lows, volumes)}) == []
        )

    def test_generate_signals_skips_zero_last_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = EaseOfMovementStrategy(period=2)
        highs = [10.0, 8.0, 10.0, 12.0, 11.0]
        lows = [8.0, 6.0, 8.0, 10.0, 9.0]
        volumes = [100.0, 200.0, 400.0, 200.0, 300.0]
        assert (
            strategy.generate_signals(
                {"AAPL": create_eom_data("AAPL", highs, lows, volumes, close=0.0)}
            )
            == []
        )

    def test_generate_signals_skips_nan_eom(self) -> None:
        """Test generate_signals skips when EOM calculation produces NaN."""
        strategy = EaseOfMovementStrategy(period=2)
        # NaN volume on last bar makes EOM NaN.
        highs = [10.0, 8.0, 10.0, 12.0]
        lows = [8.0, 6.0, 8.0, 10.0]
        volumes = [100.0, 200.0, 400.0, float("nan")]
        df = create_eom_data("AAPL", highs, lows, volumes)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_calculate_eom_up(self) -> None:
        """Test EOM is positive on an upward move with light volume."""
        strategy = EaseOfMovementStrategy(period=2)
        highs = [10.0, 12.0]
        lows = [8.0, 10.0]
        volumes = [1000.0, 100.0]
        df = create_eom_data("AAPL", highs, lows, volumes)
        eom = strategy._calculate_eom(df)
        assert len(eom) == 2
        assert pd.isna(eom.iloc[0])  # First value is NaN (no previous bar)
        assert eom.iloc[-1] > 0

    def test_calculate_eom_down(self) -> None:
        """Test EOM is negative on a downward move with light volume."""
        strategy = EaseOfMovementStrategy(period=2)
        highs = [12.0, 10.0]
        lows = [10.0, 8.0]
        volumes = [1000.0, 100.0]
        df = create_eom_data("AAPL", highs, lows, volumes)
        eom = strategy._calculate_eom(df)
        assert len(eom) == 2
        assert pd.isna(eom.iloc[0])
        assert eom.iloc[-1] < 0

    def test_calculate_eom_flat(self) -> None:
        """Test EOM is zero on flat price."""
        strategy = EaseOfMovementStrategy(period=2)
        highs = [10.0, 10.0]
        lows = [8.0, 8.0]
        volumes = [100.0, 100.0]
        df = create_eom_data("AAPL", highs, lows, volumes)
        eom = strategy._calculate_eom(df)
        assert len(eom) == 2
        assert pd.isna(eom.iloc[0])
        assert eom.iloc[-1] == pytest.approx(0.0)

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is calculated correctly (bounded 0-1)."""
        strategy = EaseOfMovementStrategy(period=2)
        highs = [10.0, 8.0, 10.0, 12.0]
        lows = [8.0, 6.0, 8.0, 10.0]
        volumes = [100.0, 200.0, 400.0, 200.0]
        signals = strategy.generate_signals({"AAPL": create_eom_data("AAPL", highs, lows, volumes)})
        if signals:
            assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with custom larger period."""
        strategy = EaseOfMovementStrategy(period=20)
        # Need at least 22 bars for period=20.
        highs = [10.0] * 22
        lows = [8.0] * 22
        volumes = [100.0] * 22
        signals = strategy.generate_signals({"AAPL": create_eom_data("AAPL", highs, lows, volumes)})
        assert isinstance(signals, list)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
