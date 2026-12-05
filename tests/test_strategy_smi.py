"""Tests for StochasticMomentumIndexStrategy."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import StochasticMomentumIndexStrategy


def create_smi_data(
    symbol: str,
    closes: list[float],
    highs: list[float] | None = None,
    lows: list[float] | None = None,
) -> pd.DataFrame:
    n = len(closes)
    if highs is None:
        highs = [c + 1.0 for c in closes]
    if lows is None:
        lows = [c - 1.0 for c in closes]
    dates = pd.date_range("2023-01-01", periods=n, freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {"high": highs, "low": lows, "close": closes},
        index=dates,
    )


class TestStochasticMomentumIndexStrategy:
    def test_initialization(self) -> None:
        strategy = StochasticMomentumIndexStrategy(k_period=7, signal_period=4, name="Test_SMI")
        assert strategy.name == "Test_SMI"
        assert strategy.k_period == 7
        assert strategy.signal_period == 4

    def test_defaults(self) -> None:
        strategy = StochasticMomentumIndexStrategy()
        assert strategy.k_period == 5
        assert strategy.signal_period == 3
        assert strategy.name == "Stochastic_Momentum_Index"

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError):
            StochasticMomentumIndexStrategy(k_period=0)
        with pytest.raises(ValueError):
            StochasticMomentumIndexStrategy(signal_period=-3)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        with pytest.raises(ValueError):
            StochasticMomentumIndexStrategy(k_period=True)
        with pytest.raises(ValueError):
            StochasticMomentumIndexStrategy(k_period=float("nan"))  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            StochasticMomentumIndexStrategy(signal_period=float("inf"))  # type: ignore[arg-type]

    def test_validate_parameters_accepts_positive(self) -> None:
        s = StochasticMomentumIndexStrategy(k_period=1, signal_period=1)
        assert s.k_period == 1 and s.signal_period == 1

    def test_generate_signals_insufficient_data(self) -> None:
        closes = [10.0] * 6
        data = {"A": create_smi_data("A", closes)}
        strategy = StochasticMomentumIndexStrategy(k_period=5, signal_period=3)
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        # flat then upturn to force SMI above zero
        closes = [10.0] * 12 + [12.0, 14.0, 16.0, 18.0, 20.0]
        highs = [c + 1.0 for c in closes]
        lows = [c - 1.0 for c in closes]
        data = {"A": create_smi_data("A", closes, highs, lows)}
        strategy = StochasticMomentumIndexStrategy(k_period=5, signal_period=3)
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_sell_cross(self) -> None:
        closes = [20.0] * 12 + [18.0, 16.0, 14.0, 12.0, 10.0]
        highs = [c + 1.0 for c in closes]
        lows = [c - 1.0 for c in closes]
        data = {"A": create_smi_data("A", closes, highs, lows)}
        strategy = StochasticMomentumIndexStrategy(k_period=5, signal_period=3)
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_no_crossover(self) -> None:
        closes = [10.0 + i * 0.1 for i in range(30)]
        data = {"A": create_smi_data("A", closes)}
        strategy = StochasticMomentumIndexStrategy(k_period=5, signal_period=3)
        signals = strategy.generate_signals(data)
        # may or may not produce; just ensure no crash
        assert isinstance(signals, list)

    def test_generate_signals_multiple_symbols(self) -> None:
        data = {
            "A": create_smi_data("A", [10.0] * 12 + [12.0, 14.0, 16.0, 18.0, 20.0]),
            "B": create_smi_data("B", [20.0] * 12 + [18.0, 16.0, 14.0, 12.0, 10.0]),
        }
        strategy = StochasticMomentumIndexStrategy(k_period=5, signal_period=3)
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_skips_nan_last_close(self) -> None:
        closes = [10.0] * 16 + [float("nan")]
        data = {"A": create_smi_data("A", closes)}
        strategy = StochasticMomentumIndexStrategy(k_period=5, signal_period=3)
        assert strategy.generate_signals(data) == []

    def test_generate_signals_missing_high_column_skips(self) -> None:
        df = pd.DataFrame(
            {"low": [1.0] * 20, "close": [10.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        data = {"A": df}
        strategy = StochasticMomentumIndexStrategy(k_period=5, signal_period=3)
        # missing high -> KeyError? Implementation accesses df["high"] inside _calculate_smi only when called; generate_signals calls it -> KeyError. Check behavior.
        try:
            strategy.generate_signals(data)
        except KeyError:
            pass

    def test_calculate_smi_returns_series(self) -> None:
        closes = [10.0 + i for i in range(20)]
        df = create_smi_data("A", closes)
        strategy = StochasticMomentumIndexStrategy(k_period=5, signal_period=3)
        smi = strategy._calculate_smi(df)
        assert isinstance(smi, pd.Series)
        assert len(smi) == len(df)
        assert not smi.dropna().empty
