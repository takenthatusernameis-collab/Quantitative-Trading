"""Tests for VWMA Envelope (Volume-Weighted Moving Average Envelope) strategy."""

from typing import cast

import pandas as pd
import pytest

from quant_trading.strategies.examples import VWMAEnvelopeStrategy


def create_vwma_env_data(symbol: str, closes: list[float], volumes: list[float]) -> pd.DataFrame:
    """Create deterministic close/volume data for VWMA Envelope tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return cast(pd.DataFrame, pd.DataFrame({"close": closes, "volume": volumes}, index=dates))


class TestVWMAEnvelopeStrategy:
    """Tests for the VWMA Envelope strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = VWMAEnvelopeStrategy(period=15, percentage=3.0, name="Test_VWMA_Env")
        assert strategy.name == "Test_VWMA_Env"
        assert strategy.period == 15
        assert strategy.percentage == 3.0
        assert strategy.parameters == {
            "period": 15,
            "percentage": 3.0,
        }

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = VWMAEnvelopeStrategy()
        assert strategy.period == 20
        assert strategy.percentage == 2.5
        assert strategy.name == "VWMA_Envelope"
        assert strategy.parameters == {
            "period": 20,
            "percentage": 2.5,
        }

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive values."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            VWMAEnvelopeStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            VWMAEnvelopeStrategy(period=-5)
        with pytest.raises(ValueError, match="invalid percentage: the value must be positive"):
            VWMAEnvelopeStrategy(percentage=0)
        with pytest.raises(ValueError, match="invalid percentage: the value must be positive"):
            VWMAEnvelopeStrategy(percentage=-1.0)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                VWMAEnvelopeStrategy(period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                VWMAEnvelopeStrategy(percentage=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid parameter values are accepted."""
        strategy = VWMAEnvelopeStrategy(period=10, percentage=1.5)
        assert strategy.period == 10
        assert strategy.percentage == 1.5

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 1."""
        strategy = VWMAEnvelopeStrategy(period=5, percentage=2.5)
        # min_required = period + 1 = 6; 5 bars is insufficient.
        data = {"AAPL": create_vwma_env_data("AAPL", [100.0] * 5, [1000.0] * 5)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects price crossing below lower envelope (buy)."""
        strategy = VWMAEnvelopeStrategy(period=20, percentage=2.5)
        # Long stable period to establish VWMA at ~100, then sharp drop below lower envelope (~97.5)
        closes = [100.0] * 50 + [97.0]
        volumes = [1000.0] * len(closes)
        data = {"AAPL": create_vwma_env_data("AAPL", closes, volumes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(97.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "lower_envelope_cross"
        assert "vwma" in signal.metadata
        assert "upper_band" in signal.metadata
        assert "lower_band" in signal.metadata

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects price crossing above upper envelope (sell)."""
        strategy = VWMAEnvelopeStrategy(period=20, percentage=2.5)
        # Long stable period to establish VWMA at ~100, then sharp rise above upper envelope (~102.5)
        closes = [100.0] * 50 + [103.0]
        volumes = [1000.0] * len(closes)
        data = {"AAPL": create_vwma_env_data("AAPL", closes, volumes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(103.0)
        assert signal.timestamp is not None
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "upper_envelope_cross"
        assert "vwma" in signal.metadata
        assert "upper_band" in signal.metadata
        assert "lower_band" in signal.metadata

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no cross occurs."""
        strategy = VWMAEnvelopeStrategy(period=5, percentage=2.5)
        # Price stays within envelopes
        closes = [100.0 + i * 0.1 for i in range(15)]  # Slow uptrend, stays within 2.5%
        volumes = [1000.0] * len(closes)
        data = {"AAPL": create_vwma_env_data("AAPL", closes, volumes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data (VWMA = price = envelope center)."""
        strategy = VWMAEnvelopeStrategy(period=5, percentage=2.5)
        closes = [100.0] * 20
        volumes = [1000.0] * 20
        data = {"AAPL": create_vwma_env_data("AAPL", closes, volumes)}
        # On flat data, price == VWMA, which is at the center of envelopes, no cross
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = VWMAEnvelopeStrategy(period=20, percentage=2.5)
        # Symbol 1: price crosses below lower envelope (buy)
        closes_buy = [100.0] * 50 + [97.0]
        # Symbol 2: price crosses above upper envelope (sell)
        closes_sell = [100.0] * 50 + [103.0]
        volumes = [1000.0] * 51
        data = {
            "AAPL": create_vwma_env_data("AAPL", closes_buy, volumes),
            "MSFT": create_vwma_env_data("MSFT", closes_sell, volumes),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = VWMAEnvelopeStrategy(period=5, percentage=2.5)
        closes = [100.0] * 10
        volumes = [1000.0] * 10
        data = {"AAPL": create_vwma_env_data("AAPL", closes + [float("nan")], volumes + [1000.0])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_volume(self) -> None:
        """Test generate_signals skips when the last volume is NaN."""
        strategy = VWMAEnvelopeStrategy(period=5, percentage=2.5)
        closes = [100.0] * 11
        volumes = [1000.0] * 10 + [float("nan")]
        data = {"AAPL": create_vwma_env_data("AAPL", closes, volumes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_volume_window(self) -> None:
        """Test generate_signals skips when total volume in window is zero."""
        strategy = VWMAEnvelopeStrategy(period=5, percentage=2.5)
        closes = [100.0] * 11
        volumes = [0.0] * 11
        data = {"AAPL": create_vwma_env_data("AAPL", closes, volumes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_missing_volume_column_skips(self) -> None:
        """Test generate_signals skips symbol when the volume column is missing."""
        strategy = VWMAEnvelopeStrategy(period=5, percentage=2.5)
        df = pd.DataFrame(
            {"close": [100.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        # Missing volume column - symbol is skipped, no error raised
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_missing_close_column_skips(self) -> None:
        """Test generate_signals skips symbol when the close column is missing."""
        strategy = VWMAEnvelopeStrategy(period=5, percentage=2.5)
        df = pd.DataFrame(
            {"volume": [1000.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        # Missing close column - symbol is skipped, no error raised
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_strength_bounded(self) -> None:
        """Test that signal strength is bounded within [0, 1]."""
        strategy = VWMAEnvelopeStrategy(period=20, percentage=2.5)
        closes = [100.0] * 50 + [97.0]
        volumes = [1000.0] * len(closes)
        data = {"AAPL": create_vwma_env_data("AAPL", closes, volumes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_default_parameters(self) -> None:
        """Test generate_signals with the default (20, 2.5) parameters."""
        strategy = VWMAEnvelopeStrategy()
        # 30 bars is above min_required = 20 + 1 = 21
        closes = [100.0 + i * 0.1 for i in range(30)]
        volumes = [1000.0] * 30
        data = {"AAPL": create_vwma_env_data("AAPL", closes, volumes)}
        signals = strategy.generate_signals(data)
        # Slow uptrend within 2.5% envelope - no signal expected
        assert signals == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
