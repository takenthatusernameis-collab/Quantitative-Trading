"""Tests for the VWAP Bands strategy."""

from typing import cast

import pandas as pd
import pytest

from quant_trading.strategies.examples import VWAPBandsStrategy


def create_vwap_bands_data(
    symbol: str,
    closes: list[float],
    highs: list[float] | None = None,
    lows: list[float] | None = None,
    volumes: list[float] | None = None,
) -> pd.DataFrame:
    """Create deterministic OHLCV data for VWAP Bands tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    if highs is None:
        highs = [c + 1.0 for c in closes]
    if lows is None:
        lows = [c - 1.0 for c in closes]
    if volumes is None:
        volumes = [1000000.0] * len(closes)
    frame = pd.DataFrame(
        {"close": closes, "high": highs, "low": lows, "volume": volumes}, index=dates
    )
    return cast(pd.DataFrame, frame)


def _buy_cross_closes() -> list[float]:
    """Close series whose price crosses below the lower VWAP band on the last bar.

    Uses 50 bars of constant price (zero variance, bands = VWAP) followed by
    a sharp drop. This creates a clean crossover: prev_price >= prev_lower (=VWAP)
    and current_price < current_lower (band widens after the drop).
    """
    return [100.0] * 50 + [90.0]


def _sell_cross_closes() -> list[float]:
    """Close series whose price crosses above the upper VWAP band on the last bar.

    Uses 50 bars of constant price (zero variance, bands = VWAP) followed by
    a sharp rise. This creates a clean crossover: prev_price <= prev_upper (=VWAP)
    and current_price > current_upper (band widens after the rise).
    """
    return [100.0] * 50 + [110.0]


class TestVWAPBandsStrategy:
    """Tests for the VWAP Bands strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = VWAPBandsStrategy(period=30, std_dev=2.5, name="Test_VWAP_Bands")
        assert strategy.name == "Test_VWAP_Bands"
        assert strategy.period == 30
        assert strategy.std_dev == 2.5
        assert strategy.parameters == {"period": 30, "std_dev": 2.5}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = VWAPBandsStrategy()
        assert strategy.period == 20
        assert strategy.std_dev == 2.0
        assert strategy.name == "VWAP_Bands"
        assert strategy.parameters == {"period": 20, "std_dev": 2.0}

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive values."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            VWAPBandsStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            VWAPBandsStrategy(period=-5)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            VWAPBandsStrategy(std_dev=0)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            VWAPBandsStrategy(std_dev=-1.0)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "20", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                VWAPBandsStrategy(period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                VWAPBandsStrategy(std_dev=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid parameter values are accepted."""
        strategy = VWAPBandsStrategy(period=10, std_dev=1.5)
        assert strategy.period == 10
        assert strategy.std_dev == 1.5

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 1."""
        strategy = VWAPBandsStrategy()
        # min_required = period + 1 = 21; 20 bars is insufficient.
        data = {"AAPL": create_vwap_bands_data("AAPL", [100.0] * 20)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects price crossing below lower band (buy)."""
        strategy = VWAPBandsStrategy()
        data = {"AAPL": create_vwap_bands_data("AAPL", _buy_cross_closes())}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "lower_band_cross"
        assert "vwap" in signal.metadata
        assert "upper_band" in signal.metadata
        assert "lower_band" in signal.metadata

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects price crossing above upper band (sell)."""
        strategy = VWAPBandsStrategy()
        data = {"AAPL": create_vwap_bands_data("AAPL", _sell_cross_closes())}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "upper_band_cross"
        assert "vwap" in signal.metadata
        assert "upper_band" in signal.metadata
        assert "lower_band" in signal.metadata

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing on flat data (price stays within bands)."""
        strategy = VWAPBandsStrategy()
        # Steady prices keep price near VWAP, well within bands
        data = {"AAPL": create_vwap_bands_data("AAPL", [100.0 + i * 0.01 for i in range(50)])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = VWAPBandsStrategy()
        data = {
            "AAPL": create_vwap_bands_data("AAPL", _buy_cross_closes()),
            "MSFT": create_vwap_bands_data("MSFT", _sell_cross_closes()),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = VWAPBandsStrategy()
        closes = _buy_cross_closes()[:-1] + [float("nan")]
        data = {"AAPL": create_vwap_bands_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_price(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = VWAPBandsStrategy()
        closes = _buy_cross_closes()[:-1] + [0.0]
        data = {"AAPL": create_vwap_bands_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_missing_required_columns_skips(self) -> None:
        """Test generate_signals skips a symbol missing required OHLCV columns."""
        strategy = VWAPBandsStrategy()
        df = pd.DataFrame(
            {"close": [100.0] * 30},
            index=pd.date_range("2023-01-01", periods=30, freq="D"),
        )
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_strength_bounded(self) -> None:
        """Test that signal strength is bounded within [0, 1]."""
        strategy = VWAPBandsStrategy()
        data = {"AAPL": create_vwap_bands_data("AAPL", _buy_cross_closes())}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_default_parameters(self) -> None:
        """Test generate_signals runs with the default (20, 2.0) parameters."""
        strategy = VWAPBandsStrategy()
        # 50 bars is above min_required = 21; a steady series emits no cross.
        data = {"AAPL": create_vwap_bands_data("AAPL", [100.0 + i * 0.05 for i in range(50)])}
        assert strategy.generate_signals(data) == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
