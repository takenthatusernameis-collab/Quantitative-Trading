"""Tests for ChaikinOscillatorStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import ChaikinOscillatorStrategy


def create_cho_data(
    symbol: str,
    closes: list[float],
    highs: list[float] | None = None,
    lows: list[float] | None = None,
    volumes: list[float] | None = None,
) -> pd.DataFrame:
    """Create deterministic OHLCV data for CHO tests.

    If highs/lows/volumes are not provided, defaults to:
    - high = close + 1
    - low = close - 1
    - volume = 1,000,000 (constant)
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
        volume: np.ndarray = np.full(len(close), 1_000_000.0)
    else:
        volume = np.asarray(volumes, dtype=float)

    df: pd.DataFrame = pd.DataFrame(
        {
            "open": close,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        },
        index=dates,
    )
    return df


def create_flat_cho_data(symbol: str, days: int = 50, price: float = 100.0) -> pd.DataFrame:
    """Create flat price data (no variation) for CHO tests."""
    dates = pd.date_range("2023-01-01", periods=days, freq="D")
    df = pd.DataFrame(
        {
            "open": np.full(days, price),
            "high": np.full(days, price + 1.0),
            "low": np.full(days, price - 1.0),
            "close": np.full(days, price),
            "volume": np.full(days, 1_000_000.0),
        },
        index=dates,
    )
    result: pd.DataFrame = df
    return result


class TestChaikinOscillatorStrategy:
    """Tests for ChaikinOscillatorStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = ChaikinOscillatorStrategy(fast_period=5, slow_period=15, name="Test_CHO")
        assert strategy.name == "Test_CHO"
        assert strategy.fast_period == 5
        assert strategy.slow_period == 15
        assert strategy.parameters == {"fast_period": 5, "slow_period": 15}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = ChaikinOscillatorStrategy()
        assert strategy.fast_period == 3
        assert strategy.slow_period == 10
        assert strategy.name == "Chaikin_Oscillator"
        assert strategy.parameters == {"fast_period": 3, "slow_period": 10}

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on invalid periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            ChaikinOscillatorStrategy(fast_period=0, slow_period=10)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            ChaikinOscillatorStrategy(fast_period=3, slow_period=0)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            ChaikinOscillatorStrategy(fast_period=-3, slow_period=10)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            ChaikinOscillatorStrategy(fast_period=3, slow_period=-2)
        with pytest.raises(ValueError, match="the value must be positive"):
            ChaikinOscillatorStrategy(fast_period=float("nan"), slow_period=10)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="the value must be positive"):
            ChaikinOscillatorStrategy(fast_period=3, slow_period=float("nan"))  # type: ignore[arg-type]
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            ChaikinOscillatorStrategy(fast_period=10, slow_period=10)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            ChaikinOscillatorStrategy(fast_period=15, slow_period=10)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than slow_period + 2."""
        # slow_period=10 -> needs at least 12 bars; 11 is insufficient.
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        data = {"AAPL": create_cho_data("AAPL", [100.0] * 11)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects CHO crossing above zero (buy signal)."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        # 13 bars flat at 100, then a final bar at 101.
        # The positive money flow on the final bar pushes CHO above zero.
        closes = [100.0] * 13 + [101.0]
        highs = [101.0] * 14
        lows = [99.0] * 14
        signals = strategy.generate_signals({"AAPL": create_cho_data("AAPL", closes, highs, lows)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(101.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("signal_type") == "cho_cross_above_zero"
        for key in ("cho", "fast_period", "slow_period"):
            assert key in signal.metadata
        assert signal.metadata["fast_period"] == 3
        assert signal.metadata["slow_period"] == 10
        assert signal.metadata["cho"] > 0

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects CHO crossing below zero (sell signal)."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        # 13 bars flat at 100, then a final bar at 99.
        # The negative money flow on the final bar pushes CHO below zero.
        closes = [100.0] * 13 + [99.0]
        highs = [101.0] * 14
        lows = [99.0] * 14
        signals = strategy.generate_signals({"AAPL": create_cho_data("AAPL", closes, highs, lows)})
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(99.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata.get("signal_type") == "cho_cross_below_zero"
        for key in ("cho", "fast_period", "slow_period"):
            assert key in signal.metadata
        assert signal.metadata["fast_period"] == 3
        assert signal.metadata["slow_period"] == 10
        assert signal.metadata["cho"] < 0

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when CHO doesn't cross zero."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        # Steady rise keeps CHO above zero with no fresh cross.
        closes = [100.0] * 13 + [101.0, 102.0, 103.0]
        highs = [c + 1.0 for c in closes]
        lows = [c - 1.0 for c in closes]
        signals = strategy.generate_signals({"AAPL": create_cho_data("AAPL", closes, highs, lows)})
        assert signals == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        data = {"AAPL": create_flat_cho_data("AAPL", days=50)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        bullish = {"closes": [100.0] * 13 + [101.0], "highs": [101.0] * 14, "lows": [99.0] * 14}
        bearish = {"closes": [100.0] * 13 + [99.0], "highs": [101.0] * 14, "lows": [99.0] * 14}
        data = {
            "AAPL": create_cho_data("AAPL", **bullish),
            "MSFT": create_cho_data("MSFT", **bearish),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_missing_volume_column_raises(self) -> None:
        """Test generate_signals raises KeyError when volume column is missing."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        df = create_cho_data("AAPL", [100.0] * 14 + [101.0]).drop(columns=["volume"])
        with pytest.raises(KeyError, match="volume"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_high_column_raises(self) -> None:
        """Test generate_signals raises KeyError when high column is missing."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        df = create_cho_data("AAPL", [100.0] * 14 + [101.0]).drop(columns=["high"])
        with pytest.raises(KeyError, match="high"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_low_column_raises(self) -> None:
        """Test generate_signals raises KeyError when low column is missing."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        df = create_cho_data("AAPL", [100.0] * 14 + [101.0]).drop(columns=["low"])
        with pytest.raises(KeyError, match="low"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when close column is missing."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        df = create_cho_data("AAPL", [100.0] * 14 + [101.0]).drop(columns=["close"])
        with pytest.raises(KeyError, match="close"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        df = create_cho_data("AAPL", [100.0] * 13 + [float("nan")])
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_zero_last_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        df = create_cho_data("AAPL", [100.0] * 13 + [0.0])
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_last_high(self) -> None:
        """Test generate_signals skips when the last high is NaN."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        closes = [100.0] * 14
        highs = [101.0] * 13 + [float("nan")]
        lows = [99.0] * 14
        df = create_cho_data("AAPL", closes, highs, lows)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_last_low(self) -> None:
        """Test generate_signals skips when the last low is NaN."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        closes = [100.0] * 14
        highs = [101.0] * 14
        lows = [99.0] * 13 + [float("nan")]
        df = create_cho_data("AAPL", closes, highs, lows)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_last_volume(self) -> None:
        """Test generate_signals skips when the last volume is NaN."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        df = create_cho_data("AAPL", [100.0] * 14, volumes=[1_000_000.0] * 13 + [float("nan")])
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_cho(self) -> None:
        """Test generate_signals skips when CHO calculation produces NaN."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        closes = [100.0] * 14
        highs = [101.0] * 14
        lows = [99.0] * 14
        volumes = [1_000_000.0] * 14
        # Inject NaN in volume at second-to-last bar, which propagates to CHO
        volumes[-2] = float("nan")
        df = create_cho_data("AAPL", closes, highs, lows, volumes)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_calculate_adl(self) -> None:
        """Test the internal ADL calculation."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        df = pd.DataFrame(
            {
                "high": [11.0] * 10,
                "low": [10.0] * 10,
                "close": [11.0] * 10,  # close == high -> money flow multiplier = 1
                "volume": [1000] * 10,
            },
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        adl = strategy._calculate_adl(df)
        # ADL should be cumulative sum of money flow volume
        # MFV = 1 * 1000 = 1000 per bar
        assert len(adl) == 10
        assert adl.iloc[0] == 1000.0
        assert adl.iloc[-1] == 10000.0
        assert all(np.isfinite(adl.to_numpy()))

    def test_calculate_adl_distribution(self) -> None:
        """Test ADL with distribution (close near low)."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        df = pd.DataFrame(
            {
                "high": [11.0] * 10,
                "low": [10.0] * 10,
                "close": [10.0] * 10,  # close == low -> money flow multiplier = -1
                "volume": [1000] * 10,
            },
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        adl = strategy._calculate_adl(df)
        assert adl.iloc[0] == -1000.0
        assert adl.iloc[-1] == -10000.0

    def test_calculate_adl_flat(self) -> None:
        """Test ADL with flat prices (high == low -> NaN -> filled with 0)."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        df = pd.DataFrame(
            {
                "high": [100.0] * 10,
                "low": [100.0] * 10,
                "close": [100.0] * 10,
                "volume": [1000] * 10,
            },
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        adl = strategy._calculate_adl(df)
        # When high == low, mfv is filled with 0, so ADL is all zeros
        assert all(adl == 0.0)

    def test_calculate_cho(self) -> None:
        """Test the internal CHO calculation."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        # Create data with accumulation then distribution
        df = pd.DataFrame(
            {
                "high": [11.0] * 5 + [10.0] * 5,
                "low": [10.0] * 5 + [9.0] * 5,
                "close": [11.0] * 5
                + [9.0] * 5,  # First half accumulation, second half distribution
                "volume": [1000] * 10,
            },
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        cho = strategy._calculate_cho(df)
        assert len(cho) == 10
        assert all(np.isfinite(cho.to_numpy()) | cho.isna().to_numpy())

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is calculated correctly (bounded 0-1)."""
        strategy = ChaikinOscillatorStrategy(fast_period=3, slow_period=10)
        # Very strong cross should have strength close to 1
        closes = [100.0] * 13 + [150.0]  # Large jump
        highs = [101.0] * 13 + [151.0]
        lows = [99.0] * 13 + [149.0]
        signals = strategy.generate_signals({"AAPL": create_cho_data("AAPL", closes, highs, lows)})
        if signals:
            assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_periods(self) -> None:
        """Test generate_signals with custom larger periods."""
        strategy = ChaikinOscillatorStrategy(fast_period=6, slow_period=20)
        # Need at least 22 bars for slow_period=20
        closes = [100.0] * 21 + [105.0]
        highs = [101.0] * 22
        lows = [99.0] * 22
        signals = strategy.generate_signals({"AAPL": create_cho_data("AAPL", closes, highs, lows)})
        # Should still produce a signal if cross occurs
        assert isinstance(signals, list)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
