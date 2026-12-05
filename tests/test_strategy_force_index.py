"""Tests for ForceIndexStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import ForceIndexStrategy


def create_force_index_data(
    symbol: str,
    closes: list[float],
    volumes: list[float] | None = None,
) -> pd.DataFrame:
    """Create deterministic close/volume data for Force Index tests.

    If volumes are not provided, defaults to 1,000,000 constant.
    """
    close = np.asarray(closes, dtype=float)
    dates = pd.date_range("2023-01-01", periods=len(close), freq="D")

    if volumes is None:
        volume = np.full(len(close), 1_000_000.0)
    else:
        volume = np.asarray(volumes, dtype=float)

    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": volume,
        },
        index=dates,
    )


def create_flat_force_index_data(
    symbol: str, days: int = 50, price: float = 100.0, volume: float = 1_000_000.0
) -> pd.DataFrame:
    """Create flat price/volume data (no variation) for Force Index tests."""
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


class TestForceIndexStrategy:
    """Tests for ForceIndexStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = ForceIndexStrategy(period=20, name="Test_ForceIndex")
        assert strategy.name == "Test_ForceIndex"
        assert strategy.period == 20
        assert strategy.parameters == {"period": 20}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = ForceIndexStrategy()
        assert strategy.period == 13
        assert strategy.name == "Force_Index"
        assert strategy.parameters == {"period": 13}

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on period <= 0."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ForceIndexStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ForceIndexStrategy(period=-5)
        with pytest.raises(ValueError, match="the value must be positive"):
            ForceIndexStrategy(period=float("nan"))  # type: ignore[arg-type]

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric, non-finite values are rejected."""
        for bad in [True, False, "13", None, float("nan"), float("inf"), float("-inf")]:
            with pytest.raises(ValueError, match="invalid period: the value must be positive"):
                ForceIndexStrategy(period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_positive_period(self) -> None:
        """Test that a positive integer period is accepted."""
        strategy = ForceIndexStrategy(period=13)
        assert strategy.period == 13

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        # period=13 -> needs at least 15 bars; 14 is insufficient.
        strategy = ForceIndexStrategy(period=13)
        data = {"AAPL": create_force_index_data("AAPL", [100.0] * 14)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects Force Index crossing above zero (buy signal)."""
        strategy = ForceIndexStrategy(period=2)
        # 5 flat bars at 100 (FI = 0), then a jump to 110 with volume -> FI crosses above zero.
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, 110.0]
        volumes = [1000.0] * 6
        signals = strategy.generate_signals(
            {"AAPL": create_force_index_data("AAPL", closes, volumes)}
        )
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(110.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("signal_type") == "force_index_cross_above_zero"
        for key in ("force_index", "period"):
            assert key in signal.metadata
        assert signal.metadata["period"] == 2
        # FI = (110 - 100) * 1000 = 10000; EMA(span=2) of [0,0,0,0,0,10000] -> crosses above 0
        assert signal.metadata["force_index"] > 0

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects Force Index crossing below zero (sell signal)."""
        strategy = ForceIndexStrategy(period=2)
        # 5 flat bars at 100 (FI = 0), then a drop to 90 with volume -> FI crosses below zero.
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, 90.0]
        volumes = [1000.0] * 6
        signals = strategy.generate_signals(
            {"AAPL": create_force_index_data("AAPL", closes, volumes)}
        )
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(90.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("signal_type") == "force_index_cross_below_zero"
        for key in ("force_index", "period"):
            assert key in signal.metadata
        assert signal.metadata["period"] == 2
        # FI = (90 - 100) * 1000 = -10000; EMA(span=2) crosses below 0
        assert signal.metadata["force_index"] < 0

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when FI stays on same side of zero."""
        strategy = ForceIndexStrategy(period=2)
        # Steady rise keeps FI positive with no fresh cross.
        closes = [100.0, 101.0, 102.0, 103.0, 104.0, 105.0]
        volumes = [1000.0] * 6
        signals = strategy.generate_signals(
            {"AAPL": create_force_index_data("AAPL", closes, volumes)}
        )
        assert signals == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = ForceIndexStrategy(period=13)
        data = {"AAPL": create_flat_force_index_data("AAPL", days=50)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = ForceIndexStrategy(period=2)
        bullish_closes = [100.0, 100.0, 100.0, 100.0, 100.0, 110.0]
        bullish_volumes = [1000.0] * 6
        bearish_closes = [100.0, 100.0, 100.0, 100.0, 100.0, 90.0]
        bearish_volumes = [1000.0] * 6
        data = {
            "AAPL": create_force_index_data("AAPL", bullish_closes, bullish_volumes),
            "MSFT": create_force_index_data("MSFT", bearish_closes, bearish_volumes),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when close column is missing."""
        strategy = ForceIndexStrategy(period=13)
        df = create_force_index_data("AAPL", [100.0] * 15).drop(columns=["close"])
        with pytest.raises(KeyError, match="close"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_volume_column_raises(self) -> None:
        """Test generate_signals raises KeyError when volume column is missing."""
        strategy = ForceIndexStrategy(period=13)
        df = create_force_index_data("AAPL", [100.0] * 15).drop(columns=["volume"])
        with pytest.raises(KeyError, match="volume"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = ForceIndexStrategy(period=2)
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, float("nan")]
        volumes = [1000.0] * 6
        assert (
            strategy.generate_signals({"AAPL": create_force_index_data("AAPL", closes, volumes)})
            == []
        )

    def test_generate_signals_skips_zero_last_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = ForceIndexStrategy(period=2)
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, 0.0]
        volumes = [1000.0] * 6
        assert (
            strategy.generate_signals({"AAPL": create_force_index_data("AAPL", closes, volumes)})
            == []
        )

    def test_generate_signals_skips_nan_force_index(self) -> None:
        """Test generate_signals skips when Force Index calculation produces NaN."""
        strategy = ForceIndexStrategy(period=2)
        closes = [100.0] * 6
        volumes = [1000.0, float("nan"), 1000.0, 1000.0, 1000.0, 1000.0]
        # NaN in volume propagates to FI calculation
        assert (
            strategy.generate_signals({"AAPL": create_force_index_data("AAPL", closes, volumes)})
            == []
        )

    def test_calculate_force_index(self) -> None:
        """Test the internal Force Index calculation."""
        strategy = ForceIndexStrategy(period=2)
        df = pd.DataFrame(
            {
                "open": [100.0] * 6,
                "high": [100.0] * 6,
                "low": [100.0] * 6,
                "close": [100.0, 100.0, 100.0, 100.0, 100.0, 110.0],
                "volume": [1000.0] * 6,
            },
            index=pd.date_range("2023-01-01", periods=6, freq="D"),
        )
        fi = strategy._calculate_force_index(df)
        assert len(fi) == 6
        # First value is NaN (no prior close), then 0s, then positive on last bar
        assert np.isnan(fi.iloc[0])
        assert fi.iloc[1] == pytest.approx(0.0)
        assert fi.iloc[2] == pytest.approx(0.0)
        assert fi.iloc[3] == pytest.approx(0.0)
        assert fi.iloc[4] == pytest.approx(0.0)
        # Last bar: (110 - 100) * 1000 = 10000; EMA(span=2) -> 0.666...*10000 = 6666.67
        assert fi.iloc[-1] > 0

    def test_calculate_force_index_all_down(self) -> None:
        """Test Force Index with all down moves (negative FI)."""
        strategy = ForceIndexStrategy(period=2)
        df = pd.DataFrame(
            {
                "open": [100.0] * 6,
                "high": [100.0] * 6,
                "low": [100.0] * 6,
                "close": [100.0, 100.0, 100.0, 100.0, 100.0, 90.0],
                "volume": [1000.0] * 6,
            },
            index=pd.date_range("2023-01-01", periods=6, freq="D"),
        )
        fi = strategy._calculate_force_index(df)
        assert fi.iloc[-1] < 0

    def test_calculate_force_index_flat(self) -> None:
        """Test Force Index with flat prices (all zero FI)."""
        strategy = ForceIndexStrategy(period=2)
        df = pd.DataFrame(
            {
                "open": [100.0] * 6,
                "high": [100.0] * 6,
                "low": [100.0] * 6,
                "close": [100.0] * 6,
                "volume": [1000.0] * 6,
            },
            index=pd.date_range("2023-01-01", periods=6, freq="D"),
        )
        fi = strategy._calculate_force_index(df)
        # All changes are zero -> FI = 0 -> EMA = 0
        assert all(np.isnan(fi) | (fi == 0))

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is calculated correctly (bounded 0-1)."""
        strategy = ForceIndexStrategy(period=2)
        # Very strong cross should have strength close to 1
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, 200.0]
        volumes = [1000000.0] * 6  # Large volume for large FI
        signals = strategy.generate_signals(
            {"AAPL": create_force_index_data("AAPL", closes, volumes)}
        )
        if signals:
            assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with custom larger period."""
        strategy = ForceIndexStrategy(period=20)
        # Need at least 22 bars for period=20.
        closes = [100.0] * 21 + [110.0]
        volumes = [1000.0] * 22
        signals = strategy.generate_signals(
            {"AAPL": create_force_index_data("AAPL", closes, volumes)}
        )
        assert isinstance(signals, list)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
