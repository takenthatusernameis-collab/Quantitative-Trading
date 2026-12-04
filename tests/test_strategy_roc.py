"""Tests for RateOfChangeStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import RateOfChangeStrategy


def create_roc_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic close data for ROC tests."""
    close = np.asarray(closes, dtype=float)
    dates = pd.date_range("2023-01-01", periods=len(close), freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": close,
            "high": [c + 1 for c in close],
            "low": [c - 1 for c in close],
            "close": close,
            "volume": np.full(len(close), 1000.0),
        },
        index=dates,
    )


class TestRateOfChangeStrategy:
    def test_initialization(self) -> None:
        strategy = RateOfChangeStrategy(period=5, name="Test_ROC")
        assert strategy.name == "Test_ROC"
        assert strategy.period == 5
        assert strategy.parameters == {"period": 5}

    def test_defaults(self) -> None:
        strategy = RateOfChangeStrategy()
        assert strategy.period == 12
        assert strategy.name == "Rate_Of_Change"
        assert strategy.parameters == {"period": 12}

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            RateOfChangeStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            RateOfChangeStrategy(period=-5)
        with pytest.raises(ValueError, match="the value must be positive"):
            RateOfChangeStrategy(period=float("nan"))  # type: ignore[arg-type]

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = RateOfChangeStrategy(period=12)
        data = {"AAPL": create_roc_data("AAPL", [100.0] * 13)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        strategy = RateOfChangeStrategy(period=2)
        close = [100.0, 100.0, 90.0, 110.0]
        data = {"AAPL": create_roc_data("AAPL", close)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["signal_type"] == "roc_cross_above_zero"

    def test_generate_signals_sell_cross(self) -> None:
        strategy = RateOfChangeStrategy(period=2)
        close = [100.0, 100.0, 110.0, 90.0]
        data = {"AAPL": create_roc_data("AAPL", close)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["signal_type"] == "roc_cross_below_zero"

    def test_generate_signals_no_crossover(self) -> None:
        strategy = RateOfChangeStrategy(period=2)
        close = [100.0, 101.0, 102.0, 103.0]
        data = {"AAPL": create_roc_data("AAPL", close)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        strategy = RateOfChangeStrategy(period=2)
        data = {
            "AAPL": create_roc_data("AAPL", [100.0, 100.0, 90.0, 110.0]),
            "MSFT": create_roc_data("MSFT", [100.0, 100.0, 110.0, 90.0]),
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 2

    def test_generate_signals_missing_close_column_raises(self) -> None:
        strategy = RateOfChangeStrategy(period=2)
        df = pd.DataFrame(
            {"open": [1.0, 2.0, 3.0, 4.0]}, index=pd.date_range("2023-01-01", periods=4)
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        strategy = RateOfChangeStrategy(period=2)
        close = [100.0, 100.0, 90.0, float("nan")]
        data = {"AAPL": create_roc_data("AAPL", close)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_last_close(self) -> None:
        strategy = RateOfChangeStrategy(period=2)
        close = [100.0, 100.0, 90.0, 0.0]
        data = {"AAPL": create_roc_data("AAPL", close)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_roc(self) -> None:
        strategy = RateOfChangeStrategy(period=2)
        close = [100.0, 100.0, float("nan"), 110.0]
        data = {"AAPL": create_roc_data("AAPL", close)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_calculation(self) -> None:
        strategy = RateOfChangeStrategy(period=2)
        close = [100.0, 100.0, 90.0, 110.0]
        data = {"AAPL": create_roc_data("AAPL", close)}
        signals = strategy.generate_signals(data)
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        strategy = RateOfChangeStrategy(period=5)
        close = [100.0] * 6 + [90.0, 110.0]
        data = {"AAPL": create_roc_data("AAPL", close)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)
