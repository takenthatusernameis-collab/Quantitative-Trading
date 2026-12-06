"""Tests for the Chaikin Volatility strategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import ChaikinVolatilityStrategy


def create_cvi_data(symbol: str, ranges: list[float], close: float = 100.0) -> pd.DataFrame:
    """Create deterministic OHLCV data from a high-low range series.

    ``close`` is held constant so the emitted signal price is stable, while the
    high/low spread follows ``ranges`` so the Chaikin Volatility series is fully
    determined by the test.
    """
    n = len(ranges)
    dates = pd.date_range("2023-01-01", periods=n, freq="D")
    frame = pd.DataFrame(
        {
            "high": [close + r / 2.0 for r in ranges],
            "low": [close - r / 2.0 for r in ranges],
            "close": [close] * n,
        },
        index=dates,
    )
    return frame  # type: ignore[no-any-return]


def _buy_cross_ranges() -> list[float]:
    """Range series whose CVI crosses above zero on the last bar."""
    return [1.0] * 7 + [3.0]


def _sell_cross_ranges() -> list[float]:
    """Range series whose CVI crosses below zero on the last bar."""
    return [3.0] * 7 + [1.0]


class TestChaikinVolatilityStrategy:
    """Tests for the Chaikin Volatility strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = ChaikinVolatilityStrategy(period=5, change_period=7, name="Test_CVI")
        assert strategy.name == "Test_CVI"
        assert strategy.period == 5
        assert strategy.change_period == 7
        assert strategy.parameters == {"period": 5, "change_period": 7}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = ChaikinVolatilityStrategy()
        assert strategy.period == 10
        assert strategy.change_period == 10
        assert strategy.name == "Chaikin_Volatility"
        assert strategy.parameters == {"period": 10, "change_period": 10}

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive values."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ChaikinVolatilityStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            ChaikinVolatilityStrategy(period=-3)
        with pytest.raises(ValueError, match="invalid change_period: the value must be positive"):
            ChaikinVolatilityStrategy(change_period=0)
        with pytest.raises(ValueError, match="invalid change_period: the value must be positive"):
            ChaikinVolatilityStrategy(change_period=-1)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                ChaikinVolatilityStrategy(period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                ChaikinVolatilityStrategy(change_period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid parameter values are accepted."""
        strategy = ChaikinVolatilityStrategy(period=1, change_period=1)
        assert strategy.period == 1
        assert strategy.change_period == 1

    def test_generate_signals_insufficient_data(self) -> None:
        """No signals when there are fewer bars than period + change_period + 2."""
        strategy = ChaikinVolatilityStrategy(period=4, change_period=4)
        # min_required = 4 + 4 + 2 = 10; 5 bars is insufficient.
        data = {"AAPL": create_cvi_data("AAPL", [1.0] * 5)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """CVI crossing above zero produces a buy signal."""
        strategy = ChaikinVolatilityStrategy(period=2, change_period=2)
        data = {"AAPL": create_cvi_data("AAPL", _buy_cross_ranges())}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "cvi_cross_above_zero"
        assert "cvi" in signal.metadata

    def test_generate_signals_sell_cross(self) -> None:
        """CVI crossing below zero produces a sell signal."""
        strategy = ChaikinVolatilityStrategy(period=2, change_period=2)
        data = {"AAPL": create_cvi_data("AAPL", _sell_cross_ranges())}
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "cvi_cross_below_zero"
        assert "cvi" in signal.metadata

    def test_generate_signals_no_crossover(self) -> None:
        """A constant range keeps CVI at zero, emitting no signal."""
        strategy = ChaikinVolatilityStrategy(period=2, change_period=2)
        data = {"AAPL": create_cvi_data("AAPL", [1.0] * 20)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Each symbol is evaluated independently."""
        strategy = ChaikinVolatilityStrategy(period=2, change_period=2)
        data = {
            "AAPL": create_cvi_data("AAPL", _buy_cross_ranges()),
            "MSFT": create_cvi_data("MSFT", _sell_cross_ranges()),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """A NaN last close is rejected before any signal is derived."""
        strategy = ChaikinVolatilityStrategy(period=2, change_period=2)
        frame = create_cvi_data("AAPL", _buy_cross_ranges())
        frame.iloc[-1, frame.columns.get_loc("close")] = float("nan")  # type: ignore[index]
        assert strategy.generate_signals({"AAPL": frame}) == []

    def test_generate_signals_skips_zero_price(self) -> None:
        """A zero last close is rejected before any signal is derived."""
        strategy = ChaikinVolatilityStrategy(period=2, change_period=2)
        frame = create_cvi_data("AAPL", _buy_cross_ranges())
        frame.iloc[-1, frame.columns.get_loc("close")] = 0.0  # type: ignore[index]
        assert strategy.generate_signals({"AAPL": frame}) == []

    def test_generate_signals_missing_columns_skips(self) -> None:
        """A frame missing high/low/close columns cannot produce signals."""
        strategy = ChaikinVolatilityStrategy()
        idx = pd.date_range("2023-01-01", periods=40, freq="D")
        no_high = pd.DataFrame({"low": [1.0] * 40, "close": [1.0] * 40}, index=idx)
        no_close = pd.DataFrame({"high": [1.0] * 40, "low": [1.0] * 40}, index=idx)
        assert strategy.generate_signals({"AAPL": no_high}) == []
        assert strategy.generate_signals({"AAPL": no_close}) == []

    def test_generate_signals_strength_bounded(self) -> None:
        """Signal strength is bounded within [0, 1]."""
        strategy = ChaikinVolatilityStrategy(period=2, change_period=2)
        data = {"AAPL": create_cvi_data("AAPL", _buy_cross_ranges())}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_default_parameters(self) -> None:
        """generate_signals runs with the default (10, 10) parameters."""
        strategy = ChaikinVolatilityStrategy()
        # 40 bars is above min_required = 22; a steady range emits no cross.
        data = {"AAPL": create_cvi_data("AAPL", [1.0] * 40)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_series_is_finite(self) -> None:
        """A flat (zero-range) series yields no non-finite signal payload."""
        strategy = ChaikinVolatilityStrategy()
        n = 60
        idx = pd.date_range("2023-01-01", periods=n, freq="D")
        flat = pd.DataFrame(
            {"high": [100.0] * n, "low": [100.0] * n, "close": [100.0] * n},
            index=idx,
        )
        signals = strategy.generate_signals({"AAPL": flat})
        for signal in signals:
            assert np.isfinite(signal.strength)
            assert np.isfinite(signal.price)
            assert np.isfinite(signal.metadata["cvi"])

    def test_calculate_cvi_matches_manual_formula(self) -> None:
        """_calculate_cvi matches the documented EMA percentage-change formula."""
        strategy = ChaikinVolatilityStrategy(period=3, change_period=2)
        frame = create_cvi_data("AAPL", [1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
        high = frame["high"]
        low = frame["low"]
        smooth = (high - low).ewm(span=3, adjust=False).mean()
        expected = (smooth - smooth.shift(2)) / smooth.shift(2) * 100.0
        result = strategy._calculate_cvi(frame)
        pd.testing.assert_series_equal(result, expected)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
