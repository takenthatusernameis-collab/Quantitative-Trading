"""Tests for IchimokuCloudStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import IchimokuCloudStrategy


def create_ichimoku_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic OHLC data from explicit close prices.

    High/low carry a small 0.1% wick so high >= close >= low holds.
    Explicit closes make Tenkan/Kijun crossover scenarios reproducible.
    """
    close = np.asarray(closes, dtype=float)
    dates = pd.date_range("2023-01-01", periods=len(close), freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": close,
            "high": close * 1.001,
            "low": close * 0.999,
            "close": close,
            "volume": np.full(len(close), 1_000_000),
        },
        index=dates,
    )


def create_flat_ichimoku_data(symbol: str, days: int = 50, price: float = 100.0) -> pd.DataFrame:
    """Create flat price data (no variation)."""
    dates = pd.date_range("2023-01-01", periods=days, freq="D")
    df = pd.DataFrame(
        {
            "open": np.full(days, price),
            "high": np.full(days, price),
            "low": np.full(days, price),
            "close": np.full(days, price),
            "volume": np.full(days, 1_000_000),
        },
        index=dates,
    )
    return df  # type: ignore[no-any-return]


class TestIchimokuCloudStrategy:
    """Tests for IchimokuCloudStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = IchimokuCloudStrategy(
            tenkan_period=12,
            kijun_period=26,
            senkou_b_period=52,
            name="Test_Ichimoku",
        )
        assert strategy.name == "Test_Ichimoku"
        assert strategy.tenkan_period == 12
        assert strategy.kijun_period == 26
        assert strategy.senkou_b_period == 52
        assert strategy.parameters == {
            "tenkan_period": 12,
            "kijun_period": 26,
            "senkou_b_period": 52,
        }

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = IchimokuCloudStrategy()
        assert strategy.tenkan_period == 9
        assert strategy.kijun_period == 26
        assert strategy.senkou_b_period == 52
        assert strategy.name == "Ichimoku_Cloud"

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on non-positive periods."""
        with pytest.raises(ValueError, match="invalid tenkan_period: the value must be positive"):
            IchimokuCloudStrategy(tenkan_period=0)
        with pytest.raises(ValueError, match="invalid kijun_period: the value must be positive"):
            IchimokuCloudStrategy(tenkan_period=9, kijun_period=0)
        with pytest.raises(ValueError, match="invalid senkou_b_period: the value must be positive"):
            IchimokuCloudStrategy(tenkan_period=9, kijun_period=26, senkou_b_period=-3)
        with pytest.raises(ValueError, match="the value must be positive"):
            IchimokuCloudStrategy(tenkan_period=float("nan"))  # type: ignore[arg-type]

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient history (< min_required)."""
        # min_required = max(senkou_b_period, kijun_period) + kijun_period = 7 + 5 = 12
        strategy = IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7)
        data = {"AAPL": create_ichimoku_data("AAPL", [100.0] * 10)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_bullish_crossover(self) -> None:
        """Test generate_signals detects a bullish Tenkan/Kijun crossover above the cloud."""
        strategy = IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7)
        closes = [100.0] * 20 + [110.0, 120.0, 130.0]
        signals = strategy.generate_signals({"AAPL": create_ichimoku_data("AAPL", closes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(130.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("signal_type") == "tenkan_kijun_bullish_crossover"
        for key in (
            "tenkan_sen",
            "kijun_sen",
            "senkou_span_a",
            "senkou_span_b",
            "cloud_top",
            "cloud_bottom",
        ):
            assert key in signal.metadata

    def test_generate_signals_bearish_crossover(self) -> None:
        """Test generate_signals detects a bearish Tenkan/Kijun crossover below the cloud."""
        strategy = IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7)
        closes = [100.0] * 20 + [90.0, 80.0, 70.0]
        signals = strategy.generate_signals({"AAPL": create_ichimoku_data("AAPL", closes)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(70.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("signal_type") == "tenkan_kijun_bearish_crossover"
        for key in (
            "tenkan_sen",
            "kijun_sen",
            "senkou_span_a",
            "senkou_span_b",
            "cloud_top",
            "cloud_bottom",
        ):
            assert key in signal.metadata

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when Tenkan stays above Kijun (steady rise)."""
        strategy = IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7)
        closes = [100.0] * 20 + [110.0, 120.0, 130.0, 140.0, 150.0, 160.0]
        signals = strategy.generate_signals({"AAPL": create_ichimoku_data("AAPL", closes)})
        assert signals == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7)
        data = {"AAPL": create_flat_ichimoku_data("AAPL", days=50)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7)
        data = {
            "AAPL": create_ichimoku_data("AAPL", [100.0] * 20 + [110.0, 120.0, 130.0]),
            "MSFT": create_ichimoku_data("MSFT", [100.0] * 20 + [90.0, 80.0, 70.0]),
        }
        signals = strategy.generate_signals(data)
        symbols = {s.symbol for s in signals}
        assert symbols.issubset({"AAPL", "MSFT"})
        actions = {s.action for s in signals}
        assert actions.issubset({"buy", "sell"})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7)
        closes = [100.0] * 20 + [110.0, 120.0, 130.0]
        df = create_ichimoku_data("AAPL", closes)
        col_idx = df.columns.get_loc("close")
        assert isinstance(col_idx, int)
        df.iat[-1, col_idx] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_high_low(self) -> None:
        """Test generate_signals skips when high/low produce NaN indicator values."""
        strategy = IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7)
        closes = [100.0] * 20 + [110.0, 120.0, 130.0]
        df = create_ichimoku_data("AAPL", closes)
        high_idx = df.columns.get_loc("high")
        low_idx = df.columns.get_loc("low")
        assert isinstance(high_idx, int) and isinstance(low_idx, int)
        df.iloc[-2, high_idx] = np.nan
        df.iloc[-1, high_idx] = np.nan
        df.iloc[-2, low_idx] = np.nan
        df.iloc[-1, low_idx] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_zero_kijun(self) -> None:
        """Test generate_signals skips when Kijun-sen is zero (avoid division by zero)."""
        strategy = IchimokuCloudStrategy(tenkan_period=3, kijun_period=5, senkou_b_period=7)
        data = {"AAPL": create_ichimoku_data("AAPL", [0.0] * 30 + [0.0])}
        assert strategy.generate_signals(data) == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
