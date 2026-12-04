"""Tests for HullMovingAverageStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import HullMovingAverageStrategy


def create_hma_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic close/volume data from explicit close prices.

    The close is the only varying column; high/low equal the close and volume
    is held constant. Explicit closes make HMA crossover scenarios
    reproducible.
    """
    close = np.asarray(closes, dtype=float)
    dates = pd.date_range("2023-01-01", periods=len(close), freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": np.full(len(close), 1_000_000.0),
        },
        index=dates,
    )


def create_flat_hma_data(symbol: str, days: int = 50, price: float = 100.0) -> pd.DataFrame:
    """Create flat price data (no variation)."""
    dates = pd.date_range("2023-01-01", periods=days, freq="D")
    df = pd.DataFrame(
        {
            "open": np.full(days, price),
            "high": np.full(days, price),
            "low": np.full(days, price),
            "close": np.full(days, price),
            "volume": np.full(days, 1_000_000.0),
        },
        index=dates,
    )
    return df  # type: ignore[no-any-return]


class TestHullMovingAverageStrategy:
    """Tests for HullMovingAverageStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = HullMovingAverageStrategy(period=20, name="Test_HMA")
        assert strategy.name == "Test_HMA"
        assert strategy.period == 20
        assert strategy.parameters == {"period": 20}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = HullMovingAverageStrategy()
        assert strategy.period == 16
        assert strategy.name == "Hull_Moving_Average"
        assert strategy.parameters == {"period": 16}

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on period < 2."""
        with pytest.raises(ValueError, match="invalid period: the value must be at least 2"):
            HullMovingAverageStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be at least 2"):
            HullMovingAverageStrategy(period=1)
        with pytest.raises(ValueError, match="invalid period: the value must be at least 2"):
            HullMovingAverageStrategy(period=-5)
        with pytest.raises(ValueError, match="the value must be at least 2"):
            HullMovingAverageStrategy(period=float("nan"))  # type: ignore[arg-type]

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        # period=16 -> needs at least 18 bars; 17 is insufficient.
        strategy = HullMovingAverageStrategy(period=16)
        data = {"AAPL": create_hma_data("AAPL", [100.0] * 17)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_bullish_crossover(self) -> None:
        """Test generate_signals detects a close crossing above the HMA (buy)."""
        strategy = HullMovingAverageStrategy(period=16)
        # 20 flat bars keep the HMA at 100; the final bar jumps to 160,
        # pushing the close above the HMA on the last bar only.
        closes = [100.0] * 20 + [160.0]
        signals = strategy.generate_signals({"AAPL": create_hma_data("AAPL", closes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(160.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("signal_type") == "hma_bullish_crossover"
        for key in ("hma", "hma_prev", "period", "close"):
            assert key in signal.metadata
        assert signal.metadata["hma_prev"] == pytest.approx(100.0)
        assert signal.metadata["close"] == pytest.approx(160.0)

    def test_generate_signals_bearish_crossover(self) -> None:
        """Test generate_signals detects a close crossing below the HMA (sell)."""
        strategy = HullMovingAverageStrategy(period=16)
        closes = [100.0] * 20 + [40.0]
        signals = strategy.generate_signals({"AAPL": create_hma_data("AAPL", closes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(40.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("signal_type") == "hma_bearish_crossover"
        for key in ("hma", "hma_prev", "period", "close"):
            assert key in signal.metadata
        assert signal.metadata["hma_prev"] == pytest.approx(100.0)
        assert signal.metadata["close"] == pytest.approx(40.0)

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when close stays above the HMA."""
        strategy = HullMovingAverageStrategy(period=16)
        # A steady rise keeps the close above the HMA with no fresh cross.
        closes = [100.0] * 20 + [110.0, 120.0, 130.0, 140.0, 150.0, 160.0]
        signals = strategy.generate_signals({"AAPL": create_hma_data("AAPL", closes)})
        assert signals == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = HullMovingAverageStrategy(period=16)
        data = {"AAPL": create_flat_hma_data("AAPL", days=50)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = HullMovingAverageStrategy(period=16)
        data = {
            "AAPL": create_hma_data("AAPL", [100.0] * 20 + [160.0]),
            "MSFT": create_hma_data("MSFT", [100.0] * 20 + [40.0]),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = HullMovingAverageStrategy(period=16)
        closes = [100.0] * 21 + [float("nan")]
        assert strategy.generate_signals({"AAPL": create_hma_data("AAPL", closes)}) == []

    def test_generate_signals_skips_nan_hma(self) -> None:
        """Test generate_signals skips when HMA values are NaN."""
        strategy = HullMovingAverageStrategy(period=16)
        closes = [100.0] * 22
        closes[-2] = float("nan")
        assert strategy.generate_signals({"AAPL": create_hma_data("AAPL", closes)}) == []

    def test_generate_signals_skips_zero_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = HullMovingAverageStrategy(period=16)
        closes = [100.0] * 20 + [0.0]
        assert strategy.generate_signals({"AAPL": create_hma_data("AAPL", closes)}) == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
