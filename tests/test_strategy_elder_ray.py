"""Tests for ElderRayStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import ElderRayStrategy


def create_elder_ray_data(
    symbol: str,
    closes: list[float],
    highs: list[float] | None = None,
    lows: list[float] | None = None,
    volumes: list[float] | None = None,
) -> pd.DataFrame:
    """Create deterministic OHLCV data for Elder Ray tests.

    If highs/lows/volumes are not provided, defaults to:
    - high = close + 1
    - low = close - 1
    - volume = 1,000 (constant)
    """
    close = np.asarray(closes, dtype=float)
    dates = pd.date_range("2023-01-01", periods=len(close), freq="D")

    if highs is None:
        high = close + 1.0
    else:
        high = np.asarray(highs, dtype=float)
    if lows is None:
        low = close - 1.0
    else:
        low = np.asarray(lows, dtype=float)
    if volumes is None:
        volume = np.full(len(close), 1000.0)
    else:
        volume = np.asarray(volumes, dtype=float)

    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": close,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        },
        index=dates,
    )


def create_flat_elder_ray_data(symbol: str, days: int = 50, price: float = 100.0) -> pd.DataFrame:
    """Create flat price data (no variation) for Elder Ray tests."""
    dates = pd.date_range("2023-01-01", periods=days, freq="D")
    df = pd.DataFrame(
        {
            "open": np.full(days, price),
            "high": np.full(days, price),
            "low": np.full(days, price),
            "close": np.full(days, price),
            "volume": np.full(days, 1000.0),
        },
        index=dates,
    )
    return df  # type: ignore[no-any-return]


class TestElderRayStrategy:
    """Tests for ElderRayStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = ElderRayStrategy(period=20, name="Test_ElderRay")
        assert strategy.name == "Test_ElderRay"
        assert strategy.period == 20
        assert strategy.parameters == {"period": 20}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = ElderRayStrategy()
        assert strategy.period == 13
        assert strategy.name == "Elder_Ray"
        assert strategy.parameters == {"period": 13}

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on period <= 0."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ElderRayStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ElderRayStrategy(period=-5)
        with pytest.raises(ValueError, match="the value must be positive"):
            ElderRayStrategy(period=float("nan"))  # type: ignore[arg-type]

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        # period=13 -> needs at least 15 bars; 14 is insufficient.
        strategy = ElderRayStrategy(period=13)
        data = {"AAPL": create_elder_ray_data("AAPL", [100.0] * 14)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects Bull Power crossing above zero (buy signal)."""
        strategy = ElderRayStrategy(period=2)
        # Flat at 100 for three bars (Bull Power == 0), then a spike pushes
        # Bull Power above zero on the last bar.
        closes = [100.0, 100.0, 100.0, 101.0]
        highs = [100.0, 100.0, 100.0, 103.0]
        lows = [99.0, 99.0, 99.0, 100.0]
        signals = strategy.generate_signals(
            {"AAPL": create_elder_ray_data("AAPL", closes, highs, lows)}
        )
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(101.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("signal_type") == "elder_ray_bull_cross"
        for key in ("bull_power", "period"):
            assert key in signal.metadata
        assert signal.metadata["period"] == 2
        assert signal.metadata["bull_power"] == pytest.approx(103.0 - 100.6667, rel=1e-3)

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects Bear Power crossing below zero (sell signal)."""
        strategy = ElderRayStrategy(period=2)
        # Flat at 100 for three bars (Bear Power == 0), then a drop pushes
        # Bear Power below zero on the last bar.
        closes = [100.0, 100.0, 100.0, 99.0]
        highs = [101.0, 101.0, 101.0, 100.0]
        lows = [100.0, 100.0, 100.0, 98.0]
        signals = strategy.generate_signals(
            {"AAPL": create_elder_ray_data("AAPL", closes, highs, lows)}
        )
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(99.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("signal_type") == "elder_ray_bear_cross"
        for key in ("bear_power", "period"):
            assert key in signal.metadata
        assert signal.metadata["period"] == 2
        assert signal.metadata["bear_power"] == pytest.approx(98.0 - 99.3333, rel=1e-3)

    def test_generate_signals_default_period_buy(self) -> None:
        """Test buy signal with default period=13."""
        strategy = ElderRayStrategy()
        # 14 flat bars keep Bull Power at zero, then a spike crosses above zero.
        closes = [100.0] * 14 + [104.0]
        highs = [100.0] * 14 + [105.0]
        lows = [100.0] * 14 + [100.0]
        signals = strategy.generate_signals(
            {"AAPL": create_elder_ray_data("AAPL", closes, highs, lows)}
        )
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["signal_type"] == "elder_ray_bull_cross"
        assert signal.metadata["period"] == 13
        assert signal.metadata["bull_power"] > 0

    def test_generate_signals_default_period_sell(self) -> None:
        """Test sell signal with default period=13."""
        strategy = ElderRayStrategy()
        # 14 flat bars keep Bear Power at zero while Bull Power stays positive,
        # then a drop pushes Bear Power below zero without a Bull Power cross.
        closes = [100.0] * 14 + [96.0]
        highs = [101.0] * 14 + [100.0]
        lows = [100.0] * 14 + [93.0]
        signals = strategy.generate_signals(
            {"AAPL": create_elder_ray_data("AAPL", closes, highs, lows)}
        )
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "sell"
        assert signal.metadata["signal_type"] == "elder_ray_bear_cross"
        assert signal.metadata["period"] == 13
        assert signal.metadata["bear_power"] < 0

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when neither power crosses zero."""
        strategy = ElderRayStrategy(period=2)
        # Steady rise keeps Bull Power positive with no fresh cross.
        closes = [100.0, 101.0, 102.0, 103.0]
        highs = [101.0, 102.0, 103.0, 104.0]
        lows = [99.0, 100.0, 101.0, 102.0]
        signals = strategy.generate_signals(
            {"AAPL": create_elder_ray_data("AAPL", closes, highs, lows)}
        )
        assert signals == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = ElderRayStrategy(period=13)
        data = {"AAPL": create_flat_elder_ray_data("AAPL", days=50)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = ElderRayStrategy(period=2)
        bullish = {
            "closes": [100.0, 100.0, 100.0, 101.0],
            "highs": [100.0, 100.0, 100.0, 103.0],
            "lows": [99.0, 99.0, 99.0, 100.0],
        }
        bearish = {
            "closes": [100.0, 100.0, 100.0, 99.0],
            "highs": [101.0, 101.0, 101.0, 100.0],
            "lows": [100.0, 100.0, 100.0, 98.0],
        }
        data = {
            "AAPL": create_elder_ray_data("AAPL", **bullish),
            "MSFT": create_elder_ray_data("MSFT", **bearish),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when close column is missing."""
        strategy = ElderRayStrategy(period=13)
        df = create_elder_ray_data("AAPL", [100.0] * 15).drop(columns=["close"])
        with pytest.raises(KeyError, match="close"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_high_column_raises(self) -> None:
        """Test generate_signals raises KeyError when high column is missing."""
        strategy = ElderRayStrategy(period=13)
        df = create_elder_ray_data("AAPL", [100.0] * 15).drop(columns=["high"])
        with pytest.raises(KeyError, match="high"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_low_column_raises(self) -> None:
        """Test generate_signals raises KeyError when low column is missing."""
        strategy = ElderRayStrategy(period=13)
        df = create_elder_ray_data("AAPL", [100.0] * 15).drop(columns=["low"])
        with pytest.raises(KeyError, match="low"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = ElderRayStrategy(period=2)
        closes = [100.0, 100.0, 100.0, float("nan")]
        highs = [100.0, 100.0, 100.0, 103.0]
        lows = [99.0, 99.0, 99.0, 100.0]
        assert (
            strategy.generate_signals({"AAPL": create_elder_ray_data("AAPL", closes, highs, lows)})
            == []
        )

    def test_generate_signals_skips_zero_last_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = ElderRayStrategy(period=2)
        closes = [100.0, 100.0, 100.0, 0.0]
        highs = [100.0, 100.0, 100.0, 103.0]
        lows = [99.0, 99.0, 99.0, 100.0]
        assert (
            strategy.generate_signals({"AAPL": create_elder_ray_data("AAPL", closes, highs, lows)})
            == []
        )

    def test_generate_signals_skips_nan_bull_bear(self) -> None:
        """Test generate_signals skips when Bull/Bear Power is NaN."""
        strategy = ElderRayStrategy(period=2)
        closes = [100.0] * 4
        highs = [100.0, 100.0, 100.0, float("nan")]
        lows = [99.0, 99.0, float("nan"), 100.0]
        assert (
            strategy.generate_signals({"AAPL": create_elder_ray_data("AAPL", closes, highs, lows)})
            == []
        )

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is calculated correctly (bounded 0-1)."""
        strategy = ElderRayStrategy(period=2)
        closes = [100.0, 100.0, 100.0, 101.0]
        highs = [100.0, 100.0, 100.0, 200.0]
        lows = [99.0, 99.0, 99.0, 100.0]
        signals = strategy.generate_signals(
            {"AAPL": create_elder_ray_data("AAPL", closes, highs, lows)}
        )
        if signals:
            assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with custom larger period."""
        strategy = ElderRayStrategy(period=20)
        # Need at least 22 bars for period=20.
        closes = [100.0] * 21 + [105.0]
        highs = [100.0] * 21 + [110.0]
        lows = [100.0] * 21 + [100.0]
        signals = strategy.generate_signals(
            {"AAPL": create_elder_ray_data("AAPL", closes, highs, lows)}
        )
        assert isinstance(signals, list)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
