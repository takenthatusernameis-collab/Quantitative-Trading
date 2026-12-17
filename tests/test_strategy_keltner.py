"""Tests for KeltnerChannelStrategy."""

from typing import cast

import pandas as pd
import pytest

from quant_trading.strategies.examples import KeltnerChannelStrategy


def create_kc_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic OHLC data for Keltner Channel tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return cast(
        pd.DataFrame, pd.DataFrame({"close": closes, "high": closes, "low": closes}, index=dates)
    )


class TestKeltnerChannelStrategy:
    """Tests for KeltnerChannelStrategy."""

    def test_initialization(self) -> None:
        strategy = KeltnerChannelStrategy(
            ema_period=5, atr_period=3, multiplier=1.5, name="Test_KC"
        )
        assert strategy.name == "Test_KC"
        assert strategy.ema_period == 5
        assert strategy.atr_period == 3
        assert strategy.multiplier == 1.5
        assert strategy.parameters == {
            "ema_period": 5,
            "atr_period": 3,
            "multiplier": 1.5,
            "use_middle_cross": False,
        }

    def test_defaults(self) -> None:
        strategy = KeltnerChannelStrategy()
        assert strategy.ema_period == 20
        assert strategy.atr_period == 10
        assert strategy.multiplier == 2.0
        assert strategy.name == "Keltner_Channel"
        assert strategy.parameters == {
            "ema_period": 20,
            "atr_period": 10,
            "multiplier": 2.0,
            "use_middle_cross": False,
        }

    def test_validate_parameters(self) -> None:
        for bad in (0, -1):
            with pytest.raises(ValueError, match="invalid ema_period"):
                KeltnerChannelStrategy(ema_period=bad)
            with pytest.raises(ValueError, match="invalid atr_period"):
                KeltnerChannelStrategy(atr_period=bad)
            with pytest.raises(ValueError, match="invalid multiplier"):
                KeltnerChannelStrategy(multiplier=bad)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        for bad in (True, False, "5", None, float("nan"), float("inf"), float("-inf")):
            with pytest.raises(ValueError):
                KeltnerChannelStrategy(ema_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                KeltnerChannelStrategy(atr_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                KeltnerChannelStrategy(multiplier=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        strategy = KeltnerChannelStrategy(ema_period=50, atr_period=20, multiplier=3.0)
        assert strategy.ema_period == 50
        strategy = KeltnerChannelStrategy(ema_period=1, atr_period=1, multiplier=0.5)
        assert strategy.multiplier == 0.5

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = KeltnerChannelStrategy(ema_period=5, atr_period=5)
        data = {"A": create_kc_data("A", [100.0] * 5)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        prices = [100.0] * 15 + [130.0]
        data = {"A": create_kc_data("A", prices)}
        strategy = KeltnerChannelStrategy(ema_period=5, atr_period=5, multiplier=2.0)
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        s = signals[0]
        assert s.action == "buy"
        assert s.price == pytest.approx(130.0)
        assert s.strength == pytest.approx(1.0)
        assert s.metadata["ema"] == pytest.approx(110.0)
        assert s.metadata["upper_channel"] == pytest.approx(122.0)
        assert s.metadata["lower_channel"] == pytest.approx(98.0)
        assert s.metadata["atr"] == pytest.approx(6.0)

    def test_generate_signals_sell_cross(self) -> None:
        prices = [100.0] * 15 + [70.0]
        data = {"A": create_kc_data("A", prices)}
        strategy = KeltnerChannelStrategy(ema_period=5, atr_period=5, multiplier=2.0)
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        s = signals[0]
        assert s.action == "sell"
        assert s.price == pytest.approx(70.0)
        assert s.strength == pytest.approx(1.0)
        assert s.metadata["ema"] == pytest.approx(90.0)
        assert s.metadata["upper_channel"] == pytest.approx(102.0)
        assert s.metadata["lower_channel"] == pytest.approx(78.0)

    def test_generate_signals_no_crossover(self) -> None:
        prices = [100.0] * 20
        data = {"A": create_kc_data("A", prices)}
        strategy = KeltnerChannelStrategy(ema_period=5, atr_period=5, multiplier=2.0)
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        data = {
            "A": create_kc_data("A", [100.0] * 15 + [130.0]),
            "B": create_kc_data("B", [100.0] * 20),
        }
        strategy = KeltnerChannelStrategy(ema_period=5, atr_period=5, multiplier=2.0)
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].symbol == "A"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        prices = [100.0] * 15 + [float("nan")]
        data = {"A": create_kc_data("A", prices)}
        strategy = KeltnerChannelStrategy(ema_period=5, atr_period=5, multiplier=2.0)
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_bounded(self) -> None:
        prices = [100.0] * 15 + [130.0]
        data = {"A": create_kc_data("A", prices)}
        strategy = KeltnerChannelStrategy(ema_period=5, atr_period=5, multiplier=2.0)
        for s in strategy.generate_signals(data):
            assert 0.0 <= s.strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        strategy = KeltnerChannelStrategy(ema_period=20, atr_period=10, multiplier=2.0)
        prices = [100.0] * 30 + [150.0]
        data = {"A": create_kc_data("A", prices)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_missing_close_column_raises(self) -> None:
        dates = pd.date_range("2023-01-01", periods=5, freq="D")
        df = pd.DataFrame({"high": [1.0] * 5, "low": [1.0] * 5}, index=dates)
        strategy = KeltnerChannelStrategy(ema_period=2, atr_period=2, multiplier=2.0)
        with pytest.raises(KeyError):
            strategy.generate_signals({"A": df})
