"""Tests for CCIStrategy."""

from typing import cast

import pandas as pd
import pytest

from quant_trading.strategies.examples import CCIStrategy


def create_cci_data(
    symbol: str, closes: list[float], high_mult: float = 1.01, low_mult: float = 0.99
) -> pd.DataFrame:
    """Create deterministic OHLC data for CCI tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    frame = pd.DataFrame(
        {
            "high": [c * high_mult for c in closes],
            "low": [c * low_mult for c in closes],
            "close": closes,
        },
        index=dates,
    )
    return cast(pd.DataFrame, frame)


class TestCCIStrategy:
    """Tests for CCIStrategy."""

    def test_initialization(self) -> None:
        strategy = CCIStrategy(period=5, threshold=50.0, name="Test_CCI")
        assert strategy.name == "Test_CCI"
        assert strategy.period == 5
        assert strategy.threshold == 50.0
        assert strategy.parameters == {"period": 5, "threshold": 50.0}

    def test_defaults(self) -> None:
        strategy = CCIStrategy()
        assert strategy.period == 20
        assert strategy.threshold == 100.0
        assert strategy.name == "CCI"
        assert strategy.parameters == {"period": 20, "threshold": 100.0}

    def test_validate_parameters(self) -> None:
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            CCIStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            CCIStrategy(period=-5)
        with pytest.raises(ValueError, match="invalid threshold: the value must be positive"):
            CCIStrategy(threshold=0)
        with pytest.raises(ValueError, match="invalid threshold: the value must be positive"):
            CCIStrategy(threshold=-1.0)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                CCIStrategy(period=bad)  # type: ignore[arg-type]
        for bad in (True, False, "100", None, float("nan"), float("inf"), float("-inf"), 0, -1.0):
            with pytest.raises((TypeError, ValueError)):
                CCIStrategy(threshold=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        strategy = CCIStrategy(period=5, threshold=50.0)
        assert strategy.period == 5
        assert strategy.threshold == 50.0
        strategy = CCIStrategy(period=20, threshold=200.0)
        assert strategy.period == 20
        assert strategy.threshold == 200.0

    def test_generate_signals_insufficient_data(self) -> None:
        strategy = CCIStrategy(period=5, threshold=100.0)
        data = {"AAPL": create_cci_data("AAPL", [100.0] * 4)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy(self) -> None:
        strategy = CCIStrategy(period=5, threshold=100.0)
        closes = [100.0] * 6 + [200.0]
        data = {"AAPL": create_cci_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(200.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.6666666666666669)
        assert signal.metadata["signal_type"] == "bullish"
        assert signal.metadata["cci"] == pytest.approx(166.66666666666669)
        assert signal.metadata["period"] == 5
        assert signal.metadata["threshold"] == 100.0

    def test_generate_signals_sell(self) -> None:
        strategy = CCIStrategy(period=5, threshold=100.0)
        closes = [100.0] * 6 + [10.0]
        data = {"AAPL": create_cci_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(10.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.6666666666666665)
        assert signal.metadata["signal_type"] == "bearish"
        assert signal.metadata["cci"] == pytest.approx(-166.66666666666666)
        assert signal.metadata["period"] == 5
        assert signal.metadata["threshold"] == 100.0

    def test_generate_signals_no_signal(self) -> None:
        strategy = CCIStrategy(period=5, threshold=100.0)
        closes = [100.0] * 12
        data = {"AAPL": create_cci_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        strategy = CCIStrategy(period=5, threshold=100.0)
        data = {
            "AAPL": create_cci_data("AAPL", [100.0] * 6 + [200.0]),
            "MSFT": create_cci_data("MSFT", [100.0] * 6 + [10.0]),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        strategy = CCIStrategy(period=5, threshold=100.0)
        closes = [100.0] * 6 + [float("nan")]
        data = {"AAPL": create_cci_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_bounded(self) -> None:
        strategy = CCIStrategy(period=5, threshold=100.0)
        closes = [100.0] * 6 + [200.0]
        data = {"AAPL": create_cci_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        strategy = CCIStrategy()
        closes = [100.0] * 25
        data = {"AAPL": create_cci_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_missing_column_raises(self) -> None:
        strategy = CCIStrategy(period=5, threshold=100.0)
        df = pd.DataFrame(
            {"close": [100.0] * 10}, index=pd.date_range("2023-01-01", periods=10, freq="D")
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
