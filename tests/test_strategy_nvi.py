"""Tests for NegativeVolumeIndexStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import NegativeVolumeIndexStrategy


def create_nvi_data(
    symbol: str,
    closes: list[float],
    volumes: list[float],
) -> pd.DataFrame:
    """Create deterministic OHLCV data for NVI tests.

    NVI only updates on bars where volume strictly decreases, so tests drive
    the indicator purely through the ``closes``/``volumes`` sequences. ``open``,
    ``high`` and ``low`` mirror ``close`` because NVI ignores them.
    """
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": closes,
            "high": closes,
            "low": closes,
            "close": closes,
            "volume": volumes,
        },
        index=dates,
    )


def create_flat_nvi_data(
    symbol: str,
    days: int = 50,
    price: float = 100.0,
    volume: float = 1_000_000.0,
) -> pd.DataFrame:
    """Create flat OHLCV data (no variation) for NVI tests."""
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
    return df  # type: ignore[no-any-return]


class TestNegativeVolumeIndexStrategy:
    """Tests for NegativeVolumeIndexStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = NegativeVolumeIndexStrategy(period=20, name="Test_NVI")
        assert strategy.name == "Test_NVI"
        assert strategy.period == 20
        assert strategy.parameters == {"period": 20}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = NegativeVolumeIndexStrategy()
        assert strategy.period == 255
        assert strategy.name == "Negative_Volume_Index"
        assert strategy.parameters == {"period": 255}

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on period <= 0."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            NegativeVolumeIndexStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            NegativeVolumeIndexStrategy(period=-5)
        with pytest.raises(ValueError, match="the value must be positive"):
            NegativeVolumeIndexStrategy(period=float("nan"))  # type: ignore[arg-type]

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric, non-finite values are rejected."""
        for bad in [True, False, "14", None, float("nan"), float("inf"), float("-inf")]:
            with pytest.raises(ValueError, match="invalid period: the value must be positive"):
                NegativeVolumeIndexStrategy(period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_positive_period(self) -> None:
        """Test that a positive integer period is accepted."""
        strategy = NegativeVolumeIndexStrategy(period=14)
        assert strategy.period == 14

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        # period=5 -> needs at least 7 bars; 6 is insufficient.
        strategy = NegativeVolumeIndexStrategy(period=5)
        closes = [100.0] * 6
        volumes = [1000.0] * 6
        data = {"AAPL": create_nvi_data("AAPL", closes, volumes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects NVI crossing above its EMA (buy)."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        # 6 flat bars keep NVI == EMA == 1000; a final down-volume up bar
        # pushes NVI (1100) above the EMA (1033.33) -> buy.
        closes = [100.0] * 6 + [110.0]
        volumes = [1000.0] * 6 + [500.0]
        signals = strategy.generate_signals({"AAPL": create_nvi_data("AAPL", closes, volumes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(110.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.03125)
        assert signal.metadata["nvi"] == pytest.approx(1100.0)
        assert signal.metadata["ema"] == pytest.approx(1033.3333333333335)

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects NVI crossing below its EMA (sell)."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        # 6 flat bars, an up down-volume bar (NVI above EMA), then a down
        # down-volume bar that pulls NVI (1000) below the EMA (1022.22) -> sell.
        closes = [100.0] * 6 + [110.0, 100.0]
        volumes = [1000.0] * 6 + [900.0, 800.0]
        signals = strategy.generate_signals({"AAPL": create_nvi_data("AAPL", closes, volumes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.010989010989010343)
        assert signal.metadata["nvi"] == pytest.approx(1000.0)
        assert signal.metadata["ema"] == pytest.approx(1022.2222222222224)

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when NVI never crosses its EMA."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        # Non-decreasing volume keeps NVI flat at 1000 == EMA -> no fresh cross.
        closes = [100.0] * 10
        volumes = [float(1000 + i) for i in range(10)]
        signals = strategy.generate_signals({"AAPL": create_nvi_data("AAPL", closes, volumes)})
        assert signals == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = NegativeVolumeIndexStrategy(period=14)
        data = {"AAPL": create_flat_nvi_data("AAPL", days=50)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        buy_closes = [100.0] * 6 + [110.0]
        buy_volumes = [1000.0] * 6 + [500.0]
        sell_closes = [100.0] * 6 + [110.0, 100.0]
        sell_volumes = [1000.0] * 6 + [900.0, 800.0]
        data = {
            "AAPL": create_nvi_data("AAPL", buy_closes, buy_volumes),
            "MSFT": create_nvi_data("MSFT", sell_closes, sell_volumes),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when close column is missing."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        closes = [100.0] * 8
        volumes = [1000.0] * 8
        df = create_nvi_data("AAPL", closes, volumes).drop(columns=["close"])
        with pytest.raises(KeyError, match="close"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_volume_column_raises(self) -> None:
        """Test generate_signals raises KeyError when volume column is missing."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        closes = [100.0] * 8
        volumes = [1000.0] * 8
        df = create_nvi_data("AAPL", closes, volumes).drop(columns=["volume"])
        with pytest.raises(KeyError, match="volume"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        closes = [100.0] * 6 + [110.0, float("nan")]
        volumes = [1000.0] * 6 + [900.0, 800.0]
        assert strategy.generate_signals({"AAPL": create_nvi_data("AAPL", closes, volumes)}) == []

    def test_generate_signals_skips_zero_last_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        closes = [100.0] * 6 + [110.0, 0.0]
        volumes = [1000.0] * 6 + [900.0, 800.0]
        assert strategy.generate_signals({"AAPL": create_nvi_data("AAPL", closes, volumes)}) == []

    def test_generate_signals_skips_nan_nvi(self) -> None:
        """Test generate_signals skips when NVI calculation produces NaN."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        # NaN in the second-to-last close makes the last NVI value NaN while the
        # last close itself stays valid, exercising the NaN-NVI skip branch.
        closes = [100.0] * 6 + [float("nan"), 100.0]
        volumes = [1000.0] * 6 + [900.0, 800.0]
        df = create_nvi_data("AAPL", closes, volumes)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_calculate_nvi_up(self) -> None:
        """Test NVI rises on a down-volume up bar."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        df = create_nvi_data("AAPL", [100.0, 110.0], [1000.0, 500.0])
        nvi = strategy._calculate_nvi(df)
        assert len(nvi) == 2
        assert nvi.iloc[0] == pytest.approx(1000.0)
        assert nvi.iloc[-1] == pytest.approx(1100.0)

    def test_calculate_nvi_volume_increase_unchanged(self) -> None:
        """Test NVI is unchanged when volume increases."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        df = create_nvi_data("AAPL", [100.0, 110.0], [500.0, 1000.0])
        nvi = strategy._calculate_nvi(df)
        assert nvi.iloc[-1] == pytest.approx(1000.0)

    def test_calculate_nvi_down(self) -> None:
        """Test NVI falls on a down-volume down bar."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        df = create_nvi_data("AAPL", [100.0, 90.0], [1000.0, 500.0])
        nvi = strategy._calculate_nvi(df)
        assert nvi.iloc[-1] == pytest.approx(900.0)

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is calculated correctly (bounded 0-1)."""
        strategy = NegativeVolumeIndexStrategy(period=5)
        closes = [100.0] * 6 + [110.0]
        volumes = [1000.0] * 6 + [500.0]
        signals = strategy.generate_signals({"AAPL": create_nvi_data("AAPL", closes, volumes)})
        if signals:
            assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with custom larger period."""
        strategy = NegativeVolumeIndexStrategy(period=20)
        # Need at least 22 bars for period=20.
        closes = [100.0] * 22
        volumes = [1000.0] * 22
        signals = strategy.generate_signals({"AAPL": create_nvi_data("AAPL", closes, volumes)})
        assert isinstance(signals, list)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
