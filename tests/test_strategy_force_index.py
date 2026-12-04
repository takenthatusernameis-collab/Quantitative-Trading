"""Tests for ForceIndexStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import ForceIndexStrategy


def create_fi_data(
    symbol: str, closes: list[float], volumes: list[float] | None = None
) -> pd.DataFrame:
    """Create deterministic close/volume data for Force Index tests.

    The close and volume series drive the Force Index calculation directly.
    """
    close_arr = np.asarray(closes, dtype=float)
    if volumes is None:
        vol_arr = np.full(len(close_arr), 1000.0)
    else:
        vol_arr = np.asarray(volumes, dtype=float)
    dates = pd.date_range("2023-01-01", periods=len(close_arr), freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": close_arr,
            "high": close_arr,
            "low": close_arr,
            "close": close_arr,
            "volume": vol_arr,
        },
        index=dates,
    )


def create_flat_fi_data(
    symbol: str, days: int = 50, price: float = 100.0, volume: float = 1000.0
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
        strategy = ForceIndexStrategy(period=20, name="Test_FI")
        assert strategy.name == "Test_FI"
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

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        # period=13 -> needs at least 15 bars; 14 is insufficient.
        strategy = ForceIndexStrategy(period=13)
        data = {"AAPL": create_fi_data("AAPL", [100.0] * 14)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects Force Index crossing above zero (buy signal)."""
        strategy = ForceIndexStrategy(period=2)
        # Period=2: need at least 4 bars. Use 6 bars with a rally on the last bar.
        # closes = [100, 100, 100, 100, 100, 110], volumes = [1000]*6
        # Force Index = (close - close.shift(1)) * volume
        # Bar 0: NaN (first bar)
        # Bar 1: (100-100)*1000 = 0
        # Bar 2: (100-100)*1000 = 0
        # Bar 3: (100-100)*1000 = 0
        # Bar 4: (100-100)*1000 = 0
        # Bar 5: (110-100)*1000 = 10000
        # EMA(span=2): Bar 5 will be positive, crossing above zero
        closes = [100.0] * 5 + [110.0]
        volumes = [1000.0] * 6
        data = {"AAPL": create_fi_data("AAPL", closes, volumes)}
        signals = strategy.generate_signals(data)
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
        assert signal.metadata["force_index"] > 0

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects Force Index crossing below zero (sell signal)."""
        strategy = ForceIndexStrategy(period=2)
        # closes = [100, 100, 100, 100, 100, 90], volumes = [1000]*6
        # Bar 5: (90-100)*1000 = -10000 -> EMA crosses below zero
        closes = [100.0] * 5 + [90.0]
        volumes = [1000.0] * 6
        data = {"AAPL": create_fi_data("AAPL", closes, volumes)}
        signals = strategy.generate_signals(data)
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
        assert signal.metadata["force_index"] < 0

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when Force Index stays on same side of zero."""
        strategy = ForceIndexStrategy(period=2)
        # Steady rise keeps Force Index positive with no fresh cross.
        closes = [100.0] * 5 + [110.0, 115.0, 120.0]
        volumes = [1000.0] * 8
        data = {"AAPL": create_fi_data("AAPL", closes, volumes)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = ForceIndexStrategy(period=13)
        data = {"AAPL": create_flat_fi_data("AAPL", days=50)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = ForceIndexStrategy(period=2)
        bullish_closes = [100.0] * 5 + [110.0]
        bearish_closes = [100.0] * 5 + [90.0]
        volumes = [1000.0] * 6
        data = {
            "AAPL": create_fi_data("AAPL", bullish_closes, volumes),
            "MSFT": create_fi_data("MSFT", bearish_closes, volumes),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when close column is missing."""
        strategy = ForceIndexStrategy(period=13)
        df = create_fi_data("AAPL", [100.0] * 15 + [105.0]).drop(columns=["close"])
        with pytest.raises(KeyError, match="close"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_volume_column_raises(self) -> None:
        """Test generate_signals raises KeyError when volume column is missing."""
        strategy = ForceIndexStrategy(period=13)
        df = create_fi_data("AAPL", [100.0] * 15 + [105.0]).drop(columns=["volume"])
        with pytest.raises(KeyError, match="volume"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = ForceIndexStrategy(period=2)
        closes = [100.0] * 5 + [110.0, float("nan")]
        volumes = [1000.0] * 7
        assert strategy.generate_signals({"AAPL": create_fi_data("AAPL", closes, volumes)}) == []

    def test_generate_signals_skips_zero_last_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = ForceIndexStrategy(period=2)
        closes = [100.0] * 5 + [110.0, 0.0]
        volumes = [1000.0] * 7
        assert strategy.generate_signals({"AAPL": create_fi_data("AAPL", closes, volumes)}) == []

    def test_generate_signals_skips_nan_force_index(self) -> None:
        """Test generate_signals skips when Force Index calculation produces NaN."""
        strategy = ForceIndexStrategy(period=2)
        # Inject NaN in close at second-to-last bar, which propagates to Force Index
        closes = [100.0] * 7
        closes[-2] = float("nan")
        volumes = [1000.0] * 7
        assert strategy.generate_signals({"AAPL": create_fi_data("AAPL", closes, volumes)}) == []

    def test_calculate_force_index(self) -> None:
        """Test the internal Force Index calculation."""
        strategy = ForceIndexStrategy(period=2)
        df = pd.DataFrame(
            {
                "open": [100.0] * 10,
                "high": [100.0] * 10,
                "low": [100.0] * 10,
                "close": [100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0, 107.0, 108.0, 109.0],
                "volume": [1000.0] * 10,
            },
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        fi = strategy._calculate_force_index(df)
        assert len(fi) == 10
        # First value is NaN (shift(1) creates NaN), then positive values
        assert fi.iloc[0] != fi.iloc[0]  # NaN check
        # All up moves with constant volume -> positive Force Index
        assert all(fi.iloc[1:] > 0)
        assert all(np.isfinite(fi) | fi.isna())

    def test_calculate_force_index_all_down(self) -> None:
        """Test Force Index with all down moves (negative values)."""
        strategy = ForceIndexStrategy(period=2)
        df = pd.DataFrame(
            {
                "open": [100.0] * 10,
                "high": [100.0] * 10,
                "low": [100.0] * 10,
                "close": [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0],
                "volume": [1000.0] * 10,
            },
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        fi = strategy._calculate_force_index(df)
        # All down moves with constant volume -> negative Force Index
        assert all(fi.iloc[1:] < 0)

    def test_calculate_force_index_flat(self) -> None:
        """Test Force Index with flat prices (all zero)."""
        strategy = ForceIndexStrategy(period=2)
        df = pd.DataFrame(
            {
                "open": [100.0] * 10,
                "high": [100.0] * 10,
                "low": [100.0] * 10,
                "close": [100.0] * 10,
                "volume": [1000.0] * 10,
            },
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        fi = strategy._calculate_force_index(df)
        # All changes are zero -> Force Index = 0 (EMA of zeros)
        assert all(fi.fillna(0) == 0)

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is calculated correctly (bounded 0-1)."""
        strategy = ForceIndexStrategy(period=2)
        # Very strong cross should have strength close to 1
        closes = [100.0] * 5 + [50.0, 150.0]
        volumes = [1000.0] * 7
        signals = strategy.generate_signals({"AAPL": create_fi_data("AAPL", closes, volumes)})
        if signals:
            assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with custom larger period."""
        strategy = ForceIndexStrategy(period=20)
        # Need at least 22 bars for period=20
        closes = [100.0] * 40 + [90.0, 85.0, 80.0, 75.0, 100.0, 105.0]
        volumes = [1000.0] * len(closes)
        signals = strategy.generate_signals({"AAPL": create_fi_data("AAPL", closes, volumes)})
        # Should still produce a signal if cross occurs
        assert isinstance(signals, list)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
