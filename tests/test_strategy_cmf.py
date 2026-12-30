"""Tests for ChaikinMoneyFlowStrategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import ChaikinMoneyFlowStrategy


def create_cmf_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic OHLCV data for CMF tests."""
    close = np.asarray(closes, dtype=float)
    highs = np.full(len(close), 105.0)
    lows = np.full(len(close), 95.0)
    dates = pd.date_range("2023-01-01", periods=len(close), freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": close,
            "high": highs,
            "low": lows,
            "close": close,
            "volume": np.full(len(close), 1000.0),
        },
        index=dates,
    )


class TestChaikinMoneyFlowStrategy:
    def test_initialization(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=5, name="Test_CMF")
        assert strategy.name == "Test_CMF"
        assert strategy.period == 5
        assert strategy.parameters == {"period": 5}

    def test_defaults(self) -> None:
        strategy = ChaikinMoneyFlowStrategy()
        assert strategy.period == 20
        assert strategy.name == "Chaikin_Money_Flow"
        assert strategy.parameters == {"period": 20}

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ChaikinMoneyFlowStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ChaikinMoneyFlowStrategy(period=-5)
        with pytest.raises(ValueError, match="the value must be positive"):
            ChaikinMoneyFlowStrategy(period=float("nan"))  # type: ignore[arg-type]

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        for bad in (True, False, "5", None, float("inf")):
            with pytest.raises(ValueError):
                ChaikinMoneyFlowStrategy(period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_positive_period(self) -> None:
        s = ChaikinMoneyFlowStrategy(period=3)
        assert s.period == 3

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=5)
        data = {"AAPL": create_cmf_data("AAPL", [96.0] * 5)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=2)
        data = {"AAPL": create_cmf_data("AAPL", [96.0, 96.0, 104.0, 104.0])}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["signal_type"] == "cmf_cross_above_zero"
        assert signals[0].metadata["cmf"] == pytest.approx(0.8)
        assert signals[0].strength == pytest.approx(1.0)

    def test_generate_signals_sell_cross(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=2)
        data = {"AAPL": create_cmf_data("AAPL", [104.0, 104.0, 96.0, 96.0])}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "sell"
        assert signals[0].metadata["signal_type"] == "cmf_cross_below_zero"
        assert signals[0].metadata["cmf"] == pytest.approx(-0.8)
        assert signals[0].strength == pytest.approx(1.0)

    def test_generate_signals_no_crossover(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=2)
        data = {"AAPL": create_cmf_data("AAPL", [96.0, 97.0, 98.0, 99.0])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=2)
        data = {"AAPL": create_cmf_data("AAPL", [100.0, 100.0, 100.0, 100.0])}
        # high/low fixed 105/95 -> multiplier 0, cmf 0, no strict cross
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=2)
        data = {
            "AAPL": create_cmf_data("AAPL", [96.0, 96.0, 104.0, 104.0]),
            "MSFT": create_cmf_data("MSFT", [104.0, 104.0, 96.0, 96.0]),
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 2

    def test_generate_signals_missing_high_column_raises(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=2)
        df = create_cmf_data("AAPL", [96.0, 96.0, 104.0, 104.0]).drop(columns=["high"])
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_low_column_raises(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=2)
        df = create_cmf_data("AAPL", [96.0, 96.0, 104.0, 104.0]).drop(columns=["low"])
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_close_column_raises(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=2)
        df = create_cmf_data("AAPL", [96.0, 96.0, 104.0, 104.0]).drop(columns=["close"])
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_missing_volume_column_raises(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=2)
        df = create_cmf_data("AAPL", [96.0, 96.0, 104.0, 104.0]).drop(columns=["volume"])
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=2)
        df = create_cmf_data("AAPL", [96.0, 96.0, 104.0, float("nan")])
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_zero_last_close(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=2)
        df = create_cmf_data("AAPL", [96.0, 96.0, 104.0, 0.0])
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_cmf(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=2)
        df = create_cmf_data("AAPL", [96.0, 96.0, 104.0, 104.0])
        df.loc[df.index[-1], "high"] = np.nan
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_calculate_cmf(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=2)
        df = create_cmf_data("AAPL", [96.0, 96.0, 104.0, 104.0])
        cmf = strategy._calculate_cmf(df)
        assert cmf.iloc[-1] == pytest.approx(0.8)

    def test_generate_signals_strength_calculation(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=2)
        data = {"AAPL": create_cmf_data("AAPL", [96.0, 96.0, 104.0, 104.0])}
        signals = strategy.generate_signals(data)
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        strategy = ChaikinMoneyFlowStrategy(period=3)
        data = {"AAPL": create_cmf_data("AAPL", [96.0, 96.0, 96.0, 104.0, 104.0])}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
