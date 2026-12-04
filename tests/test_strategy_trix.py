"""Tests for TrixStrategy."""

from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import TrixStrategy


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


def create_flat_then_jump_data(symbol: str, days: int = 5, jump_to: float = 101.0) -> pd.DataFrame:
    """Flat prices then a jump on the last bar (TRIX crosses above zero)."""
    closes = [100.0] * (days - 1) + [jump_to]
    return create_ohlc_from_closes(symbol, closes)


def create_flat_then_drop_data(symbol: str, days: int = 5, drop_to: float = 100.0) -> pd.DataFrame:
    """Flat prices then a drop on the last bar (TRIX crosses below zero)."""
    closes = [100.0] * (days - 2) + [101.0, drop_to]
    return create_ohlc_from_closes(symbol, closes)


def create_steady_rise_data(symbol: str, days: int = 80, step: float = 0.5) -> pd.DataFrame:
    """Steadily rising prices (TRIX stays positive, no cross at the end)."""
    closes = [100.0 + i * step for i in range(days)]
    return create_ohlc_from_closes(symbol, closes)


class TestTrixStrategy:
    """Tests for TrixStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = TrixStrategy(period=14, name="Test_TRIX")
        assert strategy.name == "Test_TRIX"
        assert strategy.period == 14
        assert strategy.parameters == {"period": 14}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = TrixStrategy()
        assert strategy.period == 14
        assert strategy.name == "TRIX"

    def test_validate_parameters(self) -> None:
        """Test parameter validation."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            TrixStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            TrixStrategy(period=-5)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient history (< period * 3 + 2)."""
        strategy = TrixStrategy(period=14)
        # min_history = 14 * 3 + 2 = 44
        data = {"AAPL": create_steady_rise_data("AAPL", days=10)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects a TRIX cross above zero (buy signal)."""
        strategy = TrixStrategy(period=1)
        data = {"AAPL": create_flat_then_jump_data("AAPL", days=5, jump_to=101.0)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price is not None
        assert signal.timestamp is not None
        assert signal.metadata.get("signal_type") == "trix_cross_above_zero"
        assert signal.metadata.get("period") == 1
        assert "trix" in signal.metadata

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects a TRIX cross below zero (sell signal)."""
        strategy = TrixStrategy(period=1)
        data = {"AAPL": create_flat_then_drop_data("AAPL", days=5, drop_to=100.0)}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.price is not None
        assert signal.timestamp is not None
        assert signal.metadata.get("signal_type") == "trix_cross_below_zero"

    def test_generate_signals_no_cross(self) -> None:
        """Test generate_signals produces no signal when there is no zero cross."""
        strategy = TrixStrategy(period=14)
        data = {"AAPL": create_steady_rise_data("AAPL", days=80)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals with multiple symbols."""
        strategy = TrixStrategy(period=1)
        data = {
            "AAPL": create_flat_then_jump_data("AAPL", days=5, jump_to=101.0),
            "MSFT": create_flat_then_drop_data("MSFT", days=5, drop_to=100.0),
        }
        signals = strategy.generate_signals(data)
        actions = {s.symbol: s.action for s in signals}
        assert actions == {"AAPL": "buy", "MSFT": "sell"}

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = TrixStrategy(period=14)
        df = create_steady_rise_data("AAPL", days=50).copy()
        df.iloc[-1, df.columns.get_loc("close")] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_zero_price(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = TrixStrategy(period=14)
        closes = [100.0] * 49 + [0.0]
        data = {"AAPL": create_ohlc_from_closes("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_calculate_trix_period_one(self) -> None:
        """With period=1 the EMA is the identity, so TRIX is the percent change."""
        strategy = TrixStrategy(period=1)
        df = pd.DataFrame({"close": [100.0, 110.0, 121.0]})
        trix = strategy._calculate_trix(df)
        assert pd.isna(trix.iloc[0])
        assert trix.iloc[1] == pytest.approx(10.0)
        assert trix.iloc[2] == pytest.approx(10.0)

    def test_calculate_trix_flat(self) -> None:
        """Flat prices produce a zero TRIX after the initial NaN."""
        strategy = TrixStrategy(period=14)
        df = pd.DataFrame({"close": [100.0] * 60})
        trix = strategy._calculate_trix(df)
        assert pd.isna(trix.iloc[0])
        assert (trix.dropna() == 0.0).all()

    def test_calculate_trix_rising(self) -> None:
        """Steadily rising prices produce a positive TRIX reading."""
        strategy = TrixStrategy(period=14)
        df = pd.DataFrame({"close": [100.0 + i * 0.5 for i in range(80)]})
        trix = strategy._calculate_trix(df)
        assert trix.iloc[-1] > 0.0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
