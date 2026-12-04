"""Tests for WilliamsRStrategy."""

from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import WilliamsRStrategy


def create_williams_r_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic OHLC data for Williams %R tests.

    High and low carry a fixed two-point range around the close.
    """
    close = np.asarray(closes, dtype=float)
    dates = pd.date_range(end=datetime.now(), periods=len(close), freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "high": close + 2.0,
            "low": close - 2.0,
            "close": close,
            "volume": np.full(len(close), 1_000_000),
        },
        index=dates,
    )


def create_oversold_data(symbol: str, period: int = 14) -> pd.DataFrame:
    """Create data that produces an oversold Williams %R reading (< -80)."""
    # First (period-1) bars flat, then a sharp drop pushes %R below -80
    closes = [100.0] * (period - 1) + [108.0, 92.0]
    return create_williams_r_data(symbol, closes)


def create_overbought_data(symbol: str, period: int = 14) -> pd.DataFrame:
    """Create data that produces an overbought Williams %R reading (> -20)."""
    # First (period-1) bars flat, then a sharp rise pushes %R above -20
    closes = [100.0] * (period - 1) + [92.0, 108.0]
    return create_williams_r_data(symbol, closes)


def create_flat_data(symbol: str, days: int = 20, price: float = 100.0) -> pd.DataFrame:
    """Create flat price data (no variation)."""
    dates = pd.date_range("2023-01-01", periods=days, freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": np.full(days, price),
            "high": np.full(days, price),
            "low": np.full(days, price),
            "close": np.full(days, price),
            "volume": np.full(days, 1_000_000),
        },
        index=dates,
    )


def create_middle_data(symbol: str, period: int = 14) -> pd.DataFrame:
    """Create data where Williams %R is between oversold and overbought."""
    closes = [100.0] * period
    return create_williams_r_data(symbol, closes)


class TestWilliamsRStrategy:
    """Tests for WilliamsRStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = WilliamsRStrategy(
            period=14, overbought=-20.0, oversold=-80.0, name="Test_WilliamsR"
        )
        assert strategy.name == "Test_WilliamsR"
        assert strategy.period == 14
        assert strategy.overbought == -20.0
        assert strategy.oversold == -80.0
        assert strategy.parameters == {"period": 14, "overbought": -20.0, "oversold": -80.0}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = WilliamsRStrategy()
        assert strategy.name == "Williams %R"
        assert strategy.period == 14
        assert strategy.overbought == -20.0
        assert strategy.oversold == -80.0

    def test_validate_parameters(self) -> None:
        """Test parameter validation."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            WilliamsRStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            WilliamsRStrategy(period=-14)
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(overbought=float("nan"))
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(overbought=float("inf"))
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(overbought=float("-inf"))
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(oversold=float("nan"))
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(oversold=float("inf"))
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(oversold=float("-inf"))
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(overbought=0.0)
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(overbought=-100.0)
        with pytest.raises(
            ValueError, match="invalid overbought: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(overbought=-150.0)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(oversold=0.0)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be between -100 and 0"
        ):
            WilliamsRStrategy(oversold=-100.0)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be below overbought"
        ):
            WilliamsRStrategy(overbought=-50.0, oversold=-20.0)
        with pytest.raises(
            ValueError, match="invalid oversold: the value must be below overbought"
        ):
            WilliamsRStrategy(overbought=-20.0, oversold=-20.0)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient history (< period)."""
        strategy = WilliamsRStrategy(period=14)
        data = {"AAPL": create_williams_r_data("AAPL", [100.0] * 13)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_oversold_buy(self) -> None:
        """Test generate_signals detects an oversold reading (buy signal)."""
        strategy = WilliamsRStrategy(period=14, overbought=-20.0, oversold=-80.0)
        data = {"AAPL": create_oversold_data("AAPL", period=14)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(92.0)
        assert signal.timestamp is not None
        assert signal.metadata.get("signal_type") == "oversold"
        assert signal.metadata.get("williams_r") == pytest.approx(-90.0)
        assert signal.metadata.get("period") == 14
        assert signal.metadata.get("overbought") == -20.0
        assert signal.metadata.get("oversold") == -80.0

    def test_generate_signals_overbought_sell(self) -> None:
        """Test generate_signals detects an overbought reading (sell signal)."""
        strategy = WilliamsRStrategy(period=14, overbought=-20.0, oversold=-80.0)
        data = {"AAPL": create_overbought_data("AAPL", period=14)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price == pytest.approx(108.0)
        assert signal.timestamp is not None
        assert signal.metadata.get("signal_type") == "overbought"
        assert signal.metadata.get("williams_r") == pytest.approx(-10.0)
        assert signal.metadata.get("period") == 14
        assert signal.metadata.get("overbought") == -20.0
        assert signal.metadata.get("oversold") == -80.0

    def test_generate_signals_no_signal_in_middle(self) -> None:
        """Test generate_signals produces no signal when reading is between bounds."""
        strategy = WilliamsRStrategy(period=14, overbought=-20.0, oversold=-80.0)
        data = {"AAPL": create_middle_data("AAPL", period=14)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals with multiple symbols."""
        strategy = WilliamsRStrategy(period=14, overbought=-20.0, oversold=-80.0)
        data = {
            "AAPL": create_oversold_data("AAPL", period=14),
            "MSFT": create_overbought_data("MSFT", period=14),
        }
        signals = strategy.generate_signals(data)
        symbols = {s.symbol for s in signals}
        assert symbols.issubset({"AAPL", "MSFT"})
        actions = {s.symbol: s.action for s in signals}
        assert actions.get("AAPL") == "buy"
        assert actions.get("MSFT") == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when last close is NaN."""
        strategy = WilliamsRStrategy(period=14, overbought=-20.0, oversold=-80.0)
        df = create_oversold_data("AAPL", period=14).copy()
        df.iloc[-1, df.columns.get_loc("close")] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_in_history(self) -> None:
        """Test generate_signals skips when NaN in history produces NaN Williams %R."""
        strategy = WilliamsRStrategy(period=14, overbought=-20.0, oversold=-80.0)
        df = create_oversold_data("AAPL", period=14).copy()
        # Corrupt the second-to-last bar's high/low to produce NaN Williams %R
        df.iloc[-2, df.columns.get_loc("high")] = np.nan
        df.iloc[-2, df.columns.get_loc("low")] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_calculate_williams_r(self) -> None:
        """Test the Williams %R calculation internally."""
        strategy = WilliamsRStrategy(period=5)
        dates = pd.date_range("2023-01-01", periods=10, freq="D")
        df = pd.DataFrame(
            {
                "high": [10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0, 19.0],
                "low": [8.0, 9.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0],
                "close": [9.0, 10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 18.0],
                "volume": [1000] * 10,
            },
            index=dates,
        )

        williams_r = strategy._calculate_williams_r(df["high"], df["low"], df["close"])

        # First (period-1) values should be NaN (insufficient window)
        for i in range(4):
            assert pd.isna(williams_r.iloc[i])

        # From index 4 onwards, should have finite values
        for i in range(4, 10):
            assert np.isfinite(williams_r.iloc[i])

        # For steadily rising prices, Williams %R should be negative (close near high)
        assert williams_r.iloc[-1] < 0.0

    def test_calculate_williams_r_flat(self) -> None:
        """Test Williams %R with flat prices (all NaN due to zero denominator)."""
        strategy = WilliamsRStrategy(period=5)
        dates = pd.date_range("2023-01-01", periods=10, freq="D")
        df = pd.DataFrame(
            {
                "high": [100.0] * 10,
                "low": [100.0] * 10,
                "close": [100.0] * 10,
                "volume": [1000] * 10,
            },
            index=dates,
        )

        williams_r = strategy._calculate_williams_r(df["high"], df["low"], df["close"])

        # All values should be NaN because high == low (zero denominator)
        for i in range(10):
            assert pd.isna(williams_r.iloc[i])

    def test_calculate_williams_r_oscillating(self) -> None:
        """Test Williams %R with oscillating prices produces varying values."""
        strategy = WilliamsRStrategy(period=10)
        # Create sine wave pattern
        dates = pd.date_range("2023-01-01", periods=60, freq="D")
        median = 100.0 + 10.0 * np.sin(2 * np.pi * np.arange(60) / 20)
        df = pd.DataFrame(
            {
                "high": median + 1.0,
                "low": median - 1.0,
                "close": median,
                "volume": [1000] * 60,
            },
            index=dates,
        )

        williams_r = strategy._calculate_williams_r(df["high"], df["low"], df["close"])

        # Should have finite values after the initial period
        for i in range(10, 60):
            assert np.isfinite(williams_r.iloc[i])

        # Williams %R should oscillate between -100 and 0
        finite_values = williams_r.dropna().to_numpy()
        assert len(finite_values) > 10
        assert np.all(finite_values <= 0.0)
        assert np.all(finite_values >= -100.0)

    def test_strength_calculation_oversold(self) -> None:
        """Test strength calculation for oversold signal."""
        strategy = WilliamsRStrategy(period=14, overbought=-20.0, oversold=-80.0)
        # Create data with very oversold reading
        closes = [100.0] * 13 + [108.0, 80.0]  # Larger drop -> more oversold
        data = {"AAPL": create_williams_r_data("AAPL", closes)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        # Strength should be higher for more oversold reading
        assert signal.strength > 0.1

    def test_strength_calculation_overbought(self) -> None:
        """Test strength calculation for overbought signal."""
        strategy = WilliamsRStrategy(period=14, overbought=-20.0, oversold=-80.0)
        # Create data with very overbought reading
        closes = [100.0] * 13 + [92.0, 120.0]  # Larger rise -> more overbought
        data = {"AAPL": create_williams_r_data("AAPL", closes)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "sell"
        # Strength should be higher for more overbought reading
        assert signal.strength > 0.1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
