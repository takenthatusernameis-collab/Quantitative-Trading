"""Tests for DetrendedPriceOscillatorStrategy."""

import pytest

from quant_trading.strategies.examples import DetrendedPriceOscillatorStrategy
from tests.test_helpers import ohlcv_from_closes


class TestDetrendedPriceOscillatorStrategy:
    def test_initialization(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=20, name="Test_DPO")
        assert strategy.name == "Test_DPO"
        assert strategy.period == 20
        assert strategy.parameters == {"period": 20}

    def test_defaults(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy()
        assert strategy.period == 20
        assert strategy.name == "Detrended_Price_Oscillator"
        assert strategy.parameters == {"period": 20}

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            DetrendedPriceOscillatorStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            DetrendedPriceOscillatorStrategy(period=-5)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                DetrendedPriceOscillatorStrategy(period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_positive_period(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=5)
        assert strategy.period == 5

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=20)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 20, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=2)
        closes = [100.0] * 7 + [110.0]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["signal_type"] == "dpo_cross_above_zero"

    def test_generate_signals_sell_cross(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=2)
        closes = [100.0] * 7 + [90.0]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["signal_type"] == "dpo_cross_below_zero"

    def test_generate_signals_no_crossover(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=2)
        closes = [100.0 + i for i in range(10)]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        # may or may not signal; just ensure no crash and list
        assert isinstance(strategy.generate_signals(data), list)

    def test_generate_signals_flat_no_signal(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=2)
        closes = [100.0] * 10
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=2)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 7 + [110.0], high_factor=1.0, low_factor=1.0, volume=1000.0
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT", [100.0] * 7 + [90.0], high_factor=1.0, low_factor=1.0, volume=1000.0
            ),
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 2

    def test_generate_signals_missing_close_column_raises(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=2)
        df = ohlcv_from_closes(
            "AAPL", [100.0] * 8, high_factor=1.0, low_factor=1.0, volume=1000.0
        ).drop(columns=["close"])
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=2)
        closes = [100.0] * 7 + [float("nan")]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_dpo(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=20)
        closes = [100 + i * 0.5 for i in range(80)]
        closes[-2] = float("nan")
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_calculate_dpo_up(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=2)
        closes = [100.0] * 7 + [110.0]
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0)
        dpo = strategy._calculate(df)
        assert dpo.iloc[-1] > 0

    def test_calculate_dpo_down(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=2)
        closes = [100.0] * 7 + [90.0]
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0)
        dpo = strategy._calculate(df)
        assert dpo.iloc[-1] < 0

    def test_calculate_dpo_flat(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=2)
        closes = [100.0] * 10
        df = ohlcv_from_closes("AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0)
        dpo = strategy._calculate(df)
        assert dpo.iloc[-1] == 0.0

    def test_generate_signals_strength_calculation(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=2)
        closes = [100.0] * 7 + [110.0]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        strategy = DetrendedPriceOscillatorStrategy(period=5)
        closes = [100.0] * 20 + [110.0]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        assert isinstance(strategy.generate_signals(data), list)
