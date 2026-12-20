"""Tests for ADXStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import ADXStrategy
from tests.test_helpers import ohlcv_from_closes_absolute


def create_trending_data(symbol: str, days: int = 60) -> pd.DataFrame:
    """Create data with a strong uptrend (highs/lows rising)."""
    close = 100.0 + np.arange(days) * 1.5
    return ohlcv_from_closes_absolute(
        symbol,
        close,
        volume=1_000_000.0,
        high_offset=1.0,
        low_offset=1.0,
    )


class TestADXStrategy:
    """Tests for ADXStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = ADXStrategy(period=10, threshold=20.0, name="Test_ADX")
        assert strategy.name == "Test_ADX"
        assert strategy.period == 10
        assert strategy.threshold == 20.0
        assert strategy.parameters == {"period": 10, "threshold": 20.0}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = ADXStrategy()
        assert strategy.name == "ADX"
        assert strategy.period == 14
        assert strategy.threshold == 25.0

    def test_validate_parameters(self) -> None:
        """Test parameter validation."""
        with pytest.raises(ValueError, match="invalid period"):
            ADXStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period"):
            ADXStrategy(period=-1)
        with pytest.raises(ValueError, match="invalid threshold"):
            ADXStrategy(threshold=0.0)
        with pytest.raises(ValueError, match="invalid threshold"):
            ADXStrategy(threshold=100.0)
        with pytest.raises(ValueError, match="invalid threshold"):
            ADXStrategy(threshold=-5.0)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient history."""
        strategy = ADXStrategy(period=14)
        data = {"AAPL": create_trending_data("AAPL", days=10)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when last close is NaN."""
        strategy = ADXStrategy(period=14, threshold=1.0)
        df = create_trending_data("AAPL", days=40).copy()
        df.loc[df.index[-1], "close"] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_trending_buy(self) -> None:
        """Test generate_signals emits a buy on a strong uptrend."""
        strategy = ADXStrategy(period=14, threshold=1.0)
        data = {"AAPL": create_trending_data("AAPL", days=40)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.timestamp is not None
        assert signal.metadata.get("signal_type") == "bullish_trend"

    def test_calculate_adx_finite(self) -> None:
        """Test _calculate_adx returns finite values for trending data."""
        strategy = ADXStrategy(period=14)
        df = create_trending_data("AAPL", days=40)
        adx, plus_di, minus_di = strategy._calculate_adx(df["high"], df["low"], df["close"])
        assert adx.iloc[-1] is not None
        assert np.isfinite(adx.iloc[-1])
        assert np.isfinite(plus_di.iloc[-1])
        assert np.isfinite(minus_di.iloc[-1])

    def test_calculate_adx_duplicate_timestamps(self) -> None:
        """Duplicate timestamps are normalized (last observation kept)."""
        strategy = ADXStrategy(period=14)
        df = create_trending_data("AAPL", days=60)
        pos = 30
        duplicated = pd.concat(
            [df.iloc[: pos + 1], df.iloc[[pos]], df.iloc[pos + 1 :]]
        ).sort_index()
        expected = strategy._calculate_adx(df["high"], df["low"], df["close"])
        actual = strategy._calculate_adx(duplicated["high"], duplicated["low"], duplicated["close"])
        for got, want in zip(actual, expected):
            pd.testing.assert_series_equal(got, want, check_freq=False)

    def test_generate_signals_duplicate_timestamps(self) -> None:
        """Duplicate timestamps no longer silently change the signal."""
        strategy = ADXStrategy(period=14, threshold=1.0)
        df = create_trending_data("AAPL", days=60)
        pos = 30
        duplicated = pd.concat(
            [df.iloc[: pos + 1], df.iloc[[pos]], df.iloc[pos + 1 :]]
        ).sort_index()
        expected = strategy.generate_signals({"AAPL": df})
        actual = strategy.generate_signals({"AAPL": duplicated})
        assert actual == expected


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
