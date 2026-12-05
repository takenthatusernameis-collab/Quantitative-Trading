"""Tests for BollingerBandsStrategy."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import BollingerBandsStrategy


def create_bb_data(
    symbol: str,
    closes: list[float],
) -> pd.DataFrame:
    """Create deterministic close data for Bollinger Bands tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return pd.DataFrame({"close": closes}, index=dates)


class TestBollingerBandsStrategy:
    """Tests for BollingerBandsStrategy."""

    def test_initialization(self) -> None:
        strategy = BollingerBandsStrategy(period=10, std_dev=1.5, name="Test_BB")
        assert strategy.name == "Test_BB"
        assert strategy.period == 10
        assert strategy.std_dev == 1.5
        assert strategy.parameters == {"period": 10, "std_dev": 1.5}

    def test_defaults(self) -> None:
        strategy = BollingerBandsStrategy()
        assert strategy.period == 20
        assert strategy.std_dev == 2.0
        assert strategy.name == "Bollinger_Bands"
        assert strategy.parameters == {"period": 20, "std_dev": 2.0}

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            BollingerBandsStrategy(period=0)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            BollingerBandsStrategy(std_dev=0)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                BollingerBandsStrategy(period=bad)  # type: ignore[arg-type]
        for bad in (True, False, "2.0", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                BollingerBandsStrategy(std_dev=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        strategy = BollingerBandsStrategy(period=5, std_dev=1.5)
        assert strategy.period == 5
        assert strategy.std_dev == 1.5

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = BollingerBandsStrategy(period=5)
        data = {"AAPL": create_bb_data("AAPL", [100.0] * 4)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_touch(self) -> None:
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        data = {"AAPL": create_bb_data("AAPL", [100.0] * 6)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(100.0)
        assert signal.strength == pytest.approx(0.5)

    def test_generate_signals_flat_no_extra(self) -> None:
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        data = {"AAPL": create_bb_data("AAPL", [100.0] * 6)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1

    def test_generate_signals_multiple_symbols(self) -> None:
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        data = {
            "AAPL": create_bb_data("AAPL", [100.0] * 6),
            "MSFT": create_bb_data("MSFT", [100.0] * 6),
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 2

    def test_generate_signals_skips_nan_last_close(self) -> None:
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        data = {"AAPL": create_bb_data("AAPL", [100.0] * 5 + [float("nan")])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_bounded(self) -> None:
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        data = {"AAPL": create_bb_data("AAPL", [100.0] * 6)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        strategy = BollingerBandsStrategy(period=20, std_dev=2.0)
        data = {"AAPL": create_bb_data("AAPL", [100.0] * 21)}
        signals = strategy.generate_signals(data)
        assert isinstance(signals, list)

    def test_generate_signals_missing_close_column_raises(self) -> None:
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        df = pd.DataFrame(
            {"volume": [1.0] * 10},
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
