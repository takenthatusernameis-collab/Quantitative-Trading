"""Tests for VolumeRateOfChangeStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import VolumeRateOfChangeStrategy


def create_vroc_data(
    symbol: str,
    closes: list[float],
    volumes: list[float],
) -> pd.DataFrame:
    """Create deterministic OHLCV data for VROC tests.

    VROC is derived purely from the ``volume`` column, so tests drive the
    indicator through the ``volumes`` sequence while ``close`` is only used for
    the emitted signal price. ``open``, ``high`` and ``low`` mirror ``close``
    because VROC ignores them.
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


def create_flat_vroc_data(
    symbol: str,
    days: int = 50,
    price: float = 100.0,
    volume: float = 1_000_000.0,
) -> pd.DataFrame:
    """Create flat OHLCV data (no variation) for VROC tests."""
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


class TestVolumeRateOfChangeStrategy:
    """Tests for VolumeRateOfChangeStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = VolumeRateOfChangeStrategy(period=20, name="Test_VROC")
        assert strategy.name == "Test_VROC"
        assert strategy.period == 20
        assert strategy.parameters == {"period": 20}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = VolumeRateOfChangeStrategy()
        assert strategy.period == 14
        assert strategy.name == "Volume_Rate_Of_Change"
        assert strategy.parameters == {"period": 14}

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on period <= 0."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            VolumeRateOfChangeStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            VolumeRateOfChangeStrategy(period=-5)
        with pytest.raises(ValueError, match="the value must be positive"):
            VolumeRateOfChangeStrategy(period=float("nan"))  # type: ignore[arg-type]

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric, non-finite values are rejected."""
        for bad in [True, False, "14", None, float("nan"), float("inf"), float("-inf")]:
            with pytest.raises(ValueError, match="invalid period: the value must be positive"):
                VolumeRateOfChangeStrategy(period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_positive_period(self) -> None:
        """Test that a positive integer period is accepted."""
        strategy = VolumeRateOfChangeStrategy(period=14)
        assert strategy.period == 14

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        # period=12 -> needs at least 14 bars; 13 is insufficient.
        strategy = VolumeRateOfChangeStrategy(period=12)
        closes = [100.0] * 13
        volumes = [1000.0] * 13
        data = {"AAPL": create_vroc_data("AAPL", closes, volumes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects VROC crossing above zero (buy)."""
        strategy = VolumeRateOfChangeStrategy(period=2)
        # Volumes [100, 100, 100, 200] give VROC [nan, nan, 0, 100]; the final
        # bar crosses above zero -> buy at the last close (110).
        closes = [100.0, 100.0, 100.0, 110.0]
        volumes = [100.0, 100.0, 100.0, 200.0]
        signals = strategy.generate_signals({"AAPL": create_vroc_data("AAPL", closes, volumes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(110.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.5)
        assert signal.metadata["vroc"] == pytest.approx(100.0)
        assert signal.metadata["period"] == 2
        assert signal.metadata["signal_type"] == "vroc_cross_above_zero"

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects VROC crossing below zero (sell)."""
        strategy = VolumeRateOfChangeStrategy(period=2)
        # Volumes [100, 100, 200, 50] give VROC [nan, nan, 100, -50]; the final
        # bar crosses below zero -> sell.
        closes = [100.0] * 4
        volumes = [100.0, 100.0, 200.0, 50.0]
        signals = strategy.generate_signals({"AAPL": create_vroc_data("AAPL", closes, volumes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(100.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.3333333333333333)
        assert signal.metadata["vroc"] == pytest.approx(-50.0)
        assert signal.metadata["period"] == 2
        assert signal.metadata["signal_type"] == "vroc_cross_below_zero"

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when VROC never crosses zero."""
        strategy = VolumeRateOfChangeStrategy(period=2)
        # Steadily rising volume keeps VROC strictly positive -> no fresh cross.
        closes = [100.0] * 5
        volumes = [100.0, 110.0, 120.0, 130.0, 140.0]
        signals = strategy.generate_signals({"AAPL": create_vroc_data("AAPL", closes, volumes)})
        assert signals == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = VolumeRateOfChangeStrategy(period=14)
        data = {"AAPL": create_flat_vroc_data("AAPL", days=50)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = VolumeRateOfChangeStrategy(period=2)
        buy_closes = [100.0, 100.0, 100.0, 110.0]
        buy_volumes = [100.0, 100.0, 100.0, 200.0]
        sell_closes = [100.0] * 4
        sell_volumes = [100.0, 100.0, 200.0, 50.0]
        data = {
            "AAPL": create_vroc_data("AAPL", buy_closes, buy_volumes),
            "MSFT": create_vroc_data("MSFT", sell_closes, sell_volumes),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when close column is missing."""
        strategy = VolumeRateOfChangeStrategy(period=2)
        closes = [100.0] * 4
        volumes = [100.0, 100.0, 100.0, 200.0]
        df = create_vroc_data("AAPL", closes, volumes).drop(columns=["close"])
        with pytest.raises(KeyError, match="close"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_volume_column_raises(self) -> None:
        """Test generate_signals raises KeyError when volume column is missing."""
        strategy = VolumeRateOfChangeStrategy(period=2)
        closes = [100.0] * 4
        volumes = [100.0, 100.0, 100.0, 200.0]
        df = create_vroc_data("AAPL", closes, volumes).drop(columns=["volume"])
        with pytest.raises(KeyError, match="volume"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = VolumeRateOfChangeStrategy(period=2)
        closes = [100.0, 100.0, 100.0, float("nan")]
        volumes = [100.0, 100.0, 100.0, 200.0]
        assert strategy.generate_signals({"AAPL": create_vroc_data("AAPL", closes, volumes)}) == []

    def test_generate_signals_skips_zero_last_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = VolumeRateOfChangeStrategy(period=2)
        closes = [100.0, 100.0, 100.0, 0.0]
        volumes = [100.0, 100.0, 100.0, 200.0]
        assert strategy.generate_signals({"AAPL": create_vroc_data("AAPL", closes, volumes)}) == []

    def test_generate_signals_skips_nan_vroc(self) -> None:
        """Test generate_signals skips when VROC calculation produces NaN."""
        strategy = VolumeRateOfChangeStrategy(period=2)
        # NaN in the volume two bars back makes the last VROC value NaN while the
        # last close stays valid, exercising the NaN-VROC skip branch.
        closes = [100.0] * 4
        volumes = [100.0, float("nan"), 200.0, 300.0]
        df = create_vroc_data("AAPL", closes, volumes)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_calculate_vroc_up(self) -> None:
        """Test VROC is positive when volume expands."""
        strategy = VolumeRateOfChangeStrategy(period=1)
        df = create_vroc_data("AAPL", [100.0, 150.0], [100.0, 150.0])
        vroc = strategy._calculate_vroc(df)
        assert len(vroc) == 2
        assert vroc.iloc[0] != vroc.iloc[0]  # first value is NaN (no prior bar)
        assert vroc.iloc[-1] == pytest.approx(50.0)

    def test_calculate_vroc_down(self) -> None:
        """Test VROC is negative when volume contracts."""
        strategy = VolumeRateOfChangeStrategy(period=1)
        df = create_vroc_data("AAPL", [100.0, 100.0], [100.0, 50.0])
        vroc = strategy._calculate_vroc(df)
        assert vroc.iloc[-1] == pytest.approx(-50.0)

    def test_calculate_vroc_flat(self) -> None:
        """Test VROC is zero when volume is unchanged."""
        strategy = VolumeRateOfChangeStrategy(period=1)
        df = create_vroc_data("AAPL", [100.0, 100.0], [100.0, 100.0])
        vroc = strategy._calculate_vroc(df)
        assert vroc.iloc[-1] == pytest.approx(0.0)

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is calculated correctly (bounded 0-1)."""
        strategy = VolumeRateOfChangeStrategy(period=2)
        closes = [100.0, 100.0, 100.0, 110.0]
        volumes = [100.0, 100.0, 100.0, 200.0]
        signals = strategy.generate_signals({"AAPL": create_vroc_data("AAPL", closes, volumes)})
        if signals:
            assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with custom larger period."""
        strategy = VolumeRateOfChangeStrategy(period=5)
        # Need at least 7 bars for period=5.
        closes = [100.0] * 7
        volumes = [1000.0] * 7
        signals = strategy.generate_signals({"AAPL": create_vroc_data("AAPL", closes, volumes)})
        assert isinstance(signals, list)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
