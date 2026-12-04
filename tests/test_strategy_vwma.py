"""Tests for VolumeWeightedMovingAverageCrossover."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import VolumeWeightedMovingAverageCrossover


def create_vwma_data(
    symbol: str, closes: list[float], volumes: list[float] | None = None
) -> pd.DataFrame:
    """Create deterministic close/volume data for VWMA crossover tests.

    Volume defaults to a constant 1,000,000 so the VWMA reduces to a simple
    moving average unless a test supplies explicit per-bar volumes.
    """
    close = np.asarray(closes, dtype=float)
    dates = pd.date_range("2023-01-01", periods=len(close), freq="D")
    if volumes is None:
        volumes_list = np.full(len(close), 1_000_000.0)
    else:
        volumes_list = np.asarray(volumes, dtype=float)
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": volumes_list,
        },
        index=dates,
    )


def create_flat_vwma_data(
    symbol: str, days: int = 50, price: float = 100.0, volume: float = 1_000_000.0
) -> pd.DataFrame:
    """Create flat price/volume data (no variation)."""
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


class TestVolumeWeightedMovingAverageCrossover:
    """Tests for VolumeWeightedMovingAverageCrossover."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = VolumeWeightedMovingAverageCrossover(
            fast_period=5, slow_period=20, name="Test_VWMA"
        )
        assert strategy.name == "Test_VWMA"
        assert strategy.fast_period == 5
        assert strategy.slow_period == 20
        assert strategy.parameters == {"fast_period": 5, "slow_period": 20}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = VolumeWeightedMovingAverageCrossover()
        assert strategy.fast_period == 10
        assert strategy.slow_period == 30
        assert strategy.name == "VWMA_Crossover"
        assert strategy.parameters == {"fast_period": 10, "slow_period": 30}

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on invalid periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            VolumeWeightedMovingAverageCrossover(fast_period=0, slow_period=10)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=0)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            VolumeWeightedMovingAverageCrossover(fast_period=-3, slow_period=10)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=-2)
        with pytest.raises(ValueError, match="the value must be positive"):
            VolumeWeightedMovingAverageCrossover(fast_period=float("nan"), slow_period=10)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="the value must be positive"):
            VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=float("nan"))  # type: ignore[arg-type]
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            VolumeWeightedMovingAverageCrossover(fast_period=10, slow_period=10)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            VolumeWeightedMovingAverageCrossover(fast_period=15, slow_period=10)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than slow_period + 1."""
        # slow_period=10 -> needs at least 11 bars; 10 is insufficient.
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=10)
        data = {"AAPL": create_vwma_data("AAPL", [100.0] * 10)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_golden_cross(self) -> None:
        """Test generate_signals detects a fast VWMA crossing above the slow VWMA (buy)."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=10)
        # 15 bars at 100, then 5 bars at 50, then a final bar at 300.
        # The fast VWMA (5) responds quickly to the 300, crossing above the slow VWMA (10).
        closes = [100.0] * 15 + [50.0] * 5 + [300.0]
        signals = strategy.generate_signals({"AAPL": create_vwma_data("AAPL", closes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(300.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("crossover_type") == "golden_cross"
        for key in ("fast_vwma", "slow_vwma"):
            assert key in signal.metadata
        # Fast VWMA: last 5 bars are [50, 50, 50, 50, 300] = 500/5 = 100
        # Slow VWMA: last 10 bars are [50, 50, 50, 50, 50, 50, 50, 50, 50, 300] = 750/10 = 75... wait let me recalc
        # Actually the strategy uses volume-weighted, but with constant volume it's just SMA
        # For slow_period=10, the last 10 closes are 8*50 + 2*300? No, the last 10 closes are:
        # positions: -10:-1 = 50,50,50,50,50,50,50,50,50,300 -> sum=750, mean=75
        # For fast_period=5, the last 5 closes are: 50,50,50,50,300 -> sum=500, mean=100
        # So fast=100, slow=75. But the test in test_strategies_examples.py expects fast=100, slow=95.
        # Let me check again: the closes array has 15 + 5 + 1 = 21 elements
        # Last 10: indices 11-20 = 50,50,50,50,50,50,50,50,50,300 (8 fifties? no, 9 fifties + 300)
        # Wait: 15 bars of 100, then 5 bars of 50, then 1 bar of 300 = 21 bars
        # Last 10: indices 11-20 (0-indexed) = 5 bars of 50 + 1 bar of 300 + 4 bars of 100? No.
        # Let's count: 0-14 are 100s (15 bars), 15-19 are 50s (5 bars), 20 is 300 (1 bar)
        # Last 10 (indices 11-20): 11,12,13,14 = 100 (4 bars); 15,16,17,18,19 = 50 (5 bars); 20 = 300
        # Sum = 4*100 + 5*50 + 300 = 400 + 250 + 300 = 950; mean = 95
        # Last 5 (indices 16-20): 16,17,18,19 = 50 (4 bars); 20 = 300 -> sum = 500; mean = 100
        assert signal.metadata["fast_vwma"] == pytest.approx(100.0)
        assert signal.metadata["slow_vwma"] == pytest.approx(95.0)

    def test_generate_signals_death_cross(self) -> None:
        """Test generate_signals detects a fast VWMA crossing below the slow VWMA (sell)."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=10)
        # 15 bars at 100, then 20 bars at 200, then a final bar at 1.
        # The fast VWMA (5) drops quickly on the 1, crossing below the slow VWMA (10).
        closes = [100.0] * 15 + [200.0] * 20 + [1.0]
        signals = strategy.generate_signals({"AAPL": create_vwma_data("AAPL", closes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(1.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("crossover_type") == "death_cross"
        for key in ("fast_vwma", "slow_vwma"):
            assert key in signal.metadata
        # Total bars = 15 + 20 + 1 = 36
        # Last 10 (indices 26-35): 15-19 are 100? Let me recount.
        # 0-14: 100 (15 bars), 15-34: 200 (20 bars), 35: 1
        # Last 10 (indices 26-35): 26,27,28,29,30,31,32,33,34 = 200 (9 bars), 35 = 1
        # Sum = 9*200 + 1 = 1801; mean = 180.1
        # Last 5 (indices 31-35): 31,32,33,34 = 200 (4 bars), 35 = 1
        # Sum = 800 + 1 = 801; mean = 160.2
        assert signal.metadata["fast_vwma"] == pytest.approx(160.2)
        assert signal.metadata["slow_vwma"] == pytest.approx(180.1)

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when VWMAs don't cross."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=10)
        # A steady rise keeps the fast VWMA above the slow VWMA with no fresh cross.
        closes = [100.0] * 15 + [110.0, 120.0, 130.0, 140.0, 150.0, 160.0]
        signals = strategy.generate_signals({"AAPL": create_vwma_data("AAPL", closes)})
        assert signals == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=10)
        data = {"AAPL": create_flat_vwma_data("AAPL", days=50)}
        assert strategy.generate_signals(data) == []

    def test_vwma_uses_volume_weights(self) -> None:
        """Test that VWMA values reflect volume weighting, not a simple average."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        # Close: [100, 100, 50, 300], Volume: [1, 1, 1, 10]
        # Fast VWMA (2): last 2 bars: (50*1 + 300*10) / (1 + 10) = 3050/11
        # Slow VWMA (3): last 3 bars: (100*1 + 50*1 + 300*10) / (1 + 1 + 10) = 3150/12
        closes = [100.0, 100.0, 50.0, 300.0]
        volumes = [1.0, 1.0, 1.0, 10.0]
        signals = strategy.generate_signals({"AAPL": create_vwma_data("AAPL", closes, volumes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["fast_vwma"] == pytest.approx(3050.0 / 11.0)
        assert signal.metadata["slow_vwma"] == pytest.approx(3150.0 / 12.0)

    def test_zero_volume_is_skipped(self) -> None:
        """Test that a zero-volume window cannot produce a VWMA and yields no signal."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        data = {"AAPL": create_vwma_data("AAPL", [100.0] * 20, [0.0] * 20)}
        assert strategy.generate_signals(data) == []

    def test_nan_last_close_is_skipped(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        closes = [100.0] * 19 + [float("nan")]
        assert strategy.generate_signals({"AAPL": create_vwma_data("AAPL", closes)}) == []

    def test_nan_last_volume_is_skipped(self) -> None:
        """Test generate_signals skips when the last volume is NaN."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        closes = [100.0] * 20
        volumes = [1_000_000.0] * 19 + [float("nan")]
        assert strategy.generate_signals({"AAPL": create_vwma_data("AAPL", closes, volumes)}) == []

    def test_nan_intermediate_close_is_skipped(self) -> None:
        """Test generate_signals skips when an intermediate close produces NaN VWMA."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        closes = [100.0] * 21
        closes[-2] = float("nan")
        assert strategy.generate_signals({"AAPL": create_vwma_data("AAPL", closes)}) == []

    def test_nan_intermediate_volume_is_skipped(self) -> None:
        """Test generate_signals skips when an intermediate volume produces NaN VWMA."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        closes = [100.0] * 21
        volumes = [1_000_000.0] * 21
        volumes[-2] = float("nan")
        assert strategy.generate_signals({"AAPL": create_vwma_data("AAPL", closes, volumes)}) == []

    def test_zero_close_produces_signal(self) -> None:
        """Test generate_signals produces a signal when the last close is zero (death cross)."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        # With constant volume, VWMA = SMA. A drop to zero creates a death cross.
        closes = [100.0] * 20 + [0.0]
        signals = strategy.generate_signals({"AAPL": create_vwma_data("AAPL", closes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(0.0)
        assert signal.metadata.get("crossover_type") == "death_cross"

    def test_missing_columns_are_skipped(self) -> None:
        """Test that a frame without close or volume columns cannot produce signals."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=2, slow_period=3)
        data = {"AAPL": pd.DataFrame({"close": [1.0, 2.0, 3.0, 4.0]})}
        assert strategy.generate_signals(data) == []
        data = {"AAPL": pd.DataFrame({"volume": [1.0, 2.0, 3.0, 4.0]})}
        assert strategy.generate_signals(data) == []
        data = {"AAPL": pd.DataFrame({"open": [1.0, 2.0, 3.0, 4.0]})}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = VolumeWeightedMovingAverageCrossover(fast_period=5, slow_period=10)
        bullish = [100.0] * 15 + [50.0] * 5 + [300.0]
        bearish = [100.0] * 15 + [200.0] * 20 + [1.0]
        data = {
            "AAPL": create_vwma_data("AAPL", bullish),
            "MSFT": create_vwma_data("MSFT", bearish),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
