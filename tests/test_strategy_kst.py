"""Tests for KSTStrategy."""

from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import KSTStrategy


def create_ohlc_from_closes(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Build an OHLCV frame from a close-price series."""
    days = len(closes)
    dates = pd.date_range(end=datetime.now(), periods=days, freq="D")
    prices = np.asarray(closes, dtype=float)
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": prices,
            "high": prices * 1.01,
            "low": prices * 0.99,
            "close": prices,
            "volume": np.full(days, 1_000_000),
        },
        index=dates,
    )


class TestKSTStrategy:
    """Tests for KSTStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = KSTStrategy(signal_period=5, name="Test_KST")
        assert strategy.name == "Test_KST"
        assert strategy.signal_period == 5
        assert strategy.parameters == {"signal_period": 5}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = KSTStrategy()
        assert strategy.signal_period == 9
        assert strategy.parameters == {"signal_period": 9}

    def test_validate_parameters(self) -> None:
        """Test parameter validation."""
        with pytest.raises(ValueError):
            KSTStrategy(signal_period=0)

    def test_generate_signals_insufficient_data(self) -> None:
        """Returns empty list when data is insufficient."""
        closes = [100.0 + i * 0.5 for i in range(30)]
        df = create_ohlc_from_closes("A", closes)
        strategy = KSTStrategy()
        assert strategy.generate_signals({"A": df}) == []

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Skips symbol when last close is NaN."""
        closes = [100.0 + i * 0.5 for i in range(60)]
        closes[-1] = float("nan")
        df = create_ohlc_from_closes("A", closes)
        strategy = KSTStrategy()
        assert strategy.generate_signals({"A": df}) == []

    def test_generate_signals_skips_missing_close(self) -> None:
        """Skips symbol when close column is missing."""
        df = pd.DataFrame(
            {"open": [1.0] * 60}, index=pd.date_range("2023-01-01", periods=60, freq="D")
        )
        strategy = KSTStrategy()
        assert strategy.generate_signals({"A": df}) == []

    def test_calculate_kst_returns_series(self) -> None:
        """Internal calculation returns two series."""
        closes = [100.0 + i * 0.5 for i in range(60)]
        df = create_ohlc_from_closes("A", closes)
        kst, signal = KSTStrategy(signal_period=9)._calculate_kst(df)
        assert len(kst) == len(df)
        assert len(signal) == len(df)
        assert not pd.isna(kst.iloc[-1])

    def test_multiple_symbols(self) -> None:
        """Independent evaluation per symbol."""
        closes = [100.0 + i * 0.5 for i in range(60)]
        data = {
            "A": create_ohlc_from_closes("A", closes),
            "B": create_ohlc_from_closes("B", closes),
        }
        strategy = KSTStrategy()
        # Should not raise
        strategy.generate_signals(data)
