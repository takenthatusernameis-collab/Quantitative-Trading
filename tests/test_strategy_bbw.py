"""Tests for the Bollinger Band Width strategy."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import BollingerBandWidthStrategy


def create_bbw_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic close data for Bollinger Band Width tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return pd.DataFrame({"close": closes}, index=dates)  # type: ignore[no-any-return]


def _buy_cross_closes() -> list[float]:
    """Close series whose BBW crosses below the low threshold on the last bar."""
    return [10.0, 20.0, 10.0, 20.0, 10.0, 10.0, 10.0, 10.0]


def _sell_cross_closes() -> list[float]:
    """Close series whose BBW crosses above the high threshold on the last bar."""
    return [10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 100.0]


class TestBollingerBandWidthStrategy:
    """Tests for the Bollinger Band Width strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = BollingerBandWidthStrategy(
            period=10,
            std_dev=1.5,
            low_threshold=0.02,
            high_threshold=0.25,
            name="Test_BBW",
        )
        assert strategy.name == "Test_BBW"
        assert strategy.period == 10
        assert strategy.std_dev == 1.5
        assert strategy.low_threshold == 0.02
        assert strategy.high_threshold == 0.25
        assert strategy.parameters == {
            "period": 10,
            "std_dev": 1.5,
            "low_threshold": 0.02,
            "high_threshold": 0.25,
        }

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = BollingerBandWidthStrategy()
        assert strategy.period == 20
        assert strategy.std_dev == 2.0
        assert strategy.low_threshold == 0.05
        assert strategy.high_threshold == 0.15
        assert strategy.name == "BBW"
        assert strategy.parameters == {
            "period": 20,
            "std_dev": 2.0,
            "low_threshold": 0.05,
            "high_threshold": 0.15,
        }

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects out-of-range values."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            BollingerBandWidthStrategy(period=0)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            BollingerBandWidthStrategy(std_dev=-1.0)
        with pytest.raises(
            ValueError, match="invalid low_threshold: the value must be non-negative"
        ):
            BollingerBandWidthStrategy(low_threshold=-0.1)
        with pytest.raises(ValueError, match="invalid high_threshold: the value must be positive"):
            BollingerBandWidthStrategy(high_threshold=0.0)
        with pytest.raises(
            ValueError,
            match="invalid low_threshold: the value must be less than high_threshold",
        ):
            BollingerBandWidthStrategy(low_threshold=0.2, high_threshold=0.1)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                BollingerBandWidthStrategy(period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                BollingerBandWidthStrategy(std_dev=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                BollingerBandWidthStrategy(low_threshold=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                BollingerBandWidthStrategy(high_threshold=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid parameter values are accepted."""
        strategy = BollingerBandWidthStrategy(
            period=5, std_dev=1.0, low_threshold=0.0, high_threshold=1.0
        )
        assert strategy.period == 5
        assert strategy.std_dev == 1.0
        assert strategy.low_threshold == 0.0
        assert strategy.high_threshold == 1.0

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        strategy = BollingerBandWidthStrategy(period=4)
        # min_required = 4 + 2 = 6; 5 bars is insufficient.
        data = {"AAPL": create_bbw_data("AAPL", [10.0] * 5)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects BBW crossing below the low threshold (buy)."""
        strategy = BollingerBandWidthStrategy(
            period=4, std_dev=2.0, low_threshold=0.05, high_threshold=0.5
        )
        data = {"AAPL": create_bbw_data("AAPL", _buy_cross_closes())}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "bbw_below_low_threshold"
        assert "bbw" in signal.metadata

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects BBW crossing above the high threshold (sell)."""
        strategy = BollingerBandWidthStrategy(
            period=4, std_dev=2.0, low_threshold=0.05, high_threshold=0.5
        )
        data = {"AAPL": create_bbw_data("AAPL", _sell_cross_closes())}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "bbw_above_high_threshold"
        assert "bbw" in signal.metadata

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing on flat data (BBW stays at zero)."""
        strategy = BollingerBandWidthStrategy()
        data = {"AAPL": create_bbw_data("AAPL", [100.0] * 60)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = BollingerBandWidthStrategy(
            period=4, std_dev=2.0, low_threshold=0.05, high_threshold=0.5
        )
        data = {
            "AAPL": create_bbw_data("AAPL", _buy_cross_closes()),
            "MSFT": create_bbw_data("MSFT", _sell_cross_closes()),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = BollingerBandWidthStrategy(
            period=4, std_dev=2.0, low_threshold=0.05, high_threshold=0.5
        )
        closes = _buy_cross_closes()[:-1] + [float("nan")]
        data = {"AAPL": create_bbw_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_price(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = BollingerBandWidthStrategy(
            period=4, std_dev=2.0, low_threshold=0.05, high_threshold=0.5
        )
        closes = _buy_cross_closes()[:-1] + [0.0]
        data = {"AAPL": create_bbw_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_missing_close_column_skips(self) -> None:
        """Test generate_signals skips a symbol whose close column is missing."""
        strategy = BollingerBandWidthStrategy()
        df = pd.DataFrame(
            {"volume": [1000.0] * 40},
            index=pd.date_range("2023-01-01", periods=40, freq="D"),
        )
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_strength_bounded(self) -> None:
        """Test that signal strength is bounded within [0, 1]."""
        strategy = BollingerBandWidthStrategy(
            period=4, std_dev=2.0, low_threshold=0.05, high_threshold=0.5
        )
        data = {"AAPL": create_bbw_data("AAPL", _buy_cross_closes())}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_default_parameters(self) -> None:
        """Test generate_signals runs with the default (20, 2.0, 0.05, 0.15) parameters."""
        strategy = BollingerBandWidthStrategy()
        # 40 bars is above min_required = 22; a steady series emits no cross.
        data = {"AAPL": create_bbw_data("AAPL", [100.0 + i * 0.01 for i in range(40)])}
        assert strategy.generate_signals(data) == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
