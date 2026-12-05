"""Tests for ForceIndexStrategy."""

from collections.abc import Sequence

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import ForceIndexStrategy


def create_force_index_data(
    symbol: str, closes: list[float], volumes: "Sequence[float] | None" = None
) -> pd.DataFrame:
    """Create deterministic close/volume data for Force Index tests."""
    close = np.asarray(closes, dtype=float)
    if volumes is None:
        volumes = [1000.0] * len(close)
    vol = np.asarray(volumes, dtype=float)
    dates = pd.date_range("2023-01-01", periods=len(close), freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": close,
            "high": [c + 1 for c in close],
            "low": [c - 1 for c in close],
            "close": close,
            "volume": vol,
        },
        index=dates,
    )


class TestForceIndexStrategy:
    def test_initialization(self) -> None:
        strategy = ForceIndexStrategy(period=5, name="Test_FI")
        assert strategy.name == "Test_FI"
        assert strategy.period == 5
        assert strategy.parameters == {"period": 5}

    def test_defaults(self) -> None:
        strategy = ForceIndexStrategy()
        assert strategy.period == 13
        assert strategy.name == "Force_Index"
        assert strategy.parameters == {"period": 13}

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ForceIndexStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ForceIndexStrategy(period=-5)
        with pytest.raises(ValueError, match="the value must be positive"):
            ForceIndexStrategy(period=float("nan"))  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        "bad",
        [True, False, "13", None, float("nan"), float("inf"), float("-inf")],
    )
    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self, bad: object) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ForceIndexStrategy(period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_positive_period(self) -> None:
        strategy = ForceIndexStrategy(period=13)
        assert strategy.period == 13

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = ForceIndexStrategy(period=13)
        data = {"AAPL": create_force_index_data("AAPL", [100.0] * 14)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        strategy = ForceIndexStrategy(period=2)
        close = [100.0, 100.0, 100.0, 100.0, 100.0, 110.0]
        volumes = [1000.0] * 6
        data = {"AAPL": create_force_index_data("AAPL", close, volumes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["signal_type"] == "force_index_cross_above_zero"

    def test_generate_signals_sell_cross(self) -> None:
        strategy = ForceIndexStrategy(period=2)
        close = [100.0, 100.0, 100.0, 100.0, 100.0, 90.0]
        volumes = [1000.0] * 6
        data = {"AAPL": create_force_index_data("AAPL", close, volumes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["signal_type"] == "force_index_cross_below_zero"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        strategy = ForceIndexStrategy(period=2)
        closes = [100, 99, 98, 97, 96, 95, 94, 93, 95, float("nan")]
        volumes = [1000] * 10
        data = {"AAPL": create_force_index_data("AAPL", closes, volumes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_prev_force_index(self) -> None:
        strategy = ForceIndexStrategy(period=2)
        closes = [100, float("nan"), 98, 97, 96, 95, 94, 93, 95, 96]
        volumes = [1000] * 10
        data = {"AAPL": create_force_index_data("AAPL", closes, volumes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        strategy = ForceIndexStrategy(period=2)
        data = {
            "AAPL": create_force_index_data("AAPL", [100.0, 100.0, 100.0, 100.0, 100.0, 110.0]),
            "MSFT": create_force_index_data("MSFT", [100.0, 100.0, 100.0, 100.0, 100.0, 90.0]),
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 2

    def test_generate_signals_missing_close_column_raises(self) -> None:
        strategy = ForceIndexStrategy(period=2)
        dates = pd.date_range("2023-01-01", periods=6)
        df = pd.DataFrame({"volume": [1000.0] * 6}, index=dates)
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_volume_column_raises(self) -> None:
        strategy = ForceIndexStrategy(period=2)
        dates = pd.date_range("2023-01-01", periods=6)
        close = [100.0] * 6
        df = pd.DataFrame({"close": close}, index=dates)
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_strength_calculation(self) -> None:
        strategy = ForceIndexStrategy(period=2)
        close = [100.0, 100.0, 100.0, 100.0, 100.0, 110.0]
        volumes = [1000.0] * 6
        data = {"AAPL": create_force_index_data("AAPL", close, volumes)}
        signals = strategy.generate_signals(data)
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        strategy = ForceIndexStrategy(period=5)
        close = [100.0] * 7 + [110.0]
        volumes = [1000.0] * 8
        data = {"AAPL": create_force_index_data("AAPL", close, volumes)}
        assert len(strategy.generate_signals(data)) <= 1
