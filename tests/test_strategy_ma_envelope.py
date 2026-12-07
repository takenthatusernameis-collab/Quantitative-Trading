"""Tests for MovingAverageEnvelopeStrategy."""

import pytest

from quant_trading.strategies.examples import MovingAverageEnvelopeStrategy
from tests.test_helpers import ohlcv_from_closes


class TestMovingAverageEnvelopeStrategy:
    """Tests for MovingAverageEnvelopeStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = MovingAverageEnvelopeStrategy(period=10, percentage=5.0, name="Test_MA_Env")
        assert strategy.name == "Test_MA_Env"
        assert strategy.period == 10
        assert strategy.percentage == 5.0
        assert strategy.parameters == {"period": 10, "percentage": 5.0}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = MovingAverageEnvelopeStrategy()
        assert strategy.period == 20
        assert strategy.percentage == 2.5
        assert strategy.name == "MA_Envelope"
        assert strategy.parameters == {"period": 20, "percentage": 2.5}

    def test_validate_parameters(self) -> None:
        """Test parameter validation raises on non-positive period or percentage."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            MovingAverageEnvelopeStrategy(period=0, percentage=2.5)
        with pytest.raises(ValueError, match="invalid percentage: the value must be positive"):
            MovingAverageEnvelopeStrategy(period=20, percentage=0)
        with pytest.raises(ValueError, match="invalid percentage: the value must be positive"):
            MovingAverageEnvelopeStrategy(period=20, percentage=-1.0)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "20", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                MovingAverageEnvelopeStrategy(period=bad, percentage=2.5)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                MovingAverageEnvelopeStrategy(period=20, percentage=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_periods(self) -> None:
        """Test that a valid positive period and percentage are accepted."""
        strategy = MovingAverageEnvelopeStrategy(period=5, percentage=1.0)
        assert strategy.period == 5
        assert strategy.percentage == 1.0

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 1."""
        # period=20 -> needs at least 21 bars; 20 is insufficient.
        strategy = MovingAverageEnvelopeStrategy()
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 20, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects price crossing below lower envelope (buy)."""
        strategy = MovingAverageEnvelopeStrategy()
        # 20 flat bars at 100 establish SMA=100, lower=97.5.
        # The 21st bar drops to 97.0, crossing below the updated lower envelope (97.35).
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 20 + [97.0], high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(97.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.5051282051282051)
        assert signal.metadata["signal_type"] == "lower_envelope_cross"
        assert signal.metadata["sma"] == pytest.approx(99.85)
        assert signal.metadata["upper_band"] == pytest.approx(102.34624999999998)
        assert signal.metadata["lower_band"] == pytest.approx(97.35374999999999)
        assert signal.metadata["period"] == 20
        assert signal.metadata["percentage"] == 2.5

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects price crossing above upper envelope (sell)."""
        strategy = MovingAverageEnvelopeStrategy()
        # 20 flat bars at 100 establish SMA=100, upper=102.5.
        # The 21st bar rises to 103.0, crossing above the updated upper envelope (102.65).
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 20 + [103.0], high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(103.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.5048780487804879)
        assert signal.metadata["signal_type"] == "upper_envelope_cross"
        assert signal.metadata["sma"] == pytest.approx(100.15)
        assert signal.metadata["upper_band"] == pytest.approx(102.65375)
        assert signal.metadata["lower_band"] == pytest.approx(97.64625000000001)
        assert signal.metadata["period"] == 20
        assert signal.metadata["percentage"] == 2.5

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no fresh cross hits the last bar."""
        # A steady linear rise keeps price within the expanding envelopes;
        # the final bar is not a fresh crossover.
        strategy = MovingAverageEnvelopeStrategy()
        closes = [100.0 + i for i in range(30)]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = MovingAverageEnvelopeStrategy()
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 30, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = MovingAverageEnvelopeStrategy()
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 20 + [97.0], high_factor=1.0, low_factor=1.0, volume=1000.0
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT", [100.0] * 20 + [103.0], high_factor=1.0, low_factor=1.0, volume=1000.0
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = MovingAverageEnvelopeStrategy()
        df = ohlcv_from_closes(
            "AAPL", [100.0] * 20 + [97.0], high_factor=1.0, low_factor=1.0, volume=1000.0
        ).drop(columns=["close"])
        with pytest.raises(KeyError, match="close"):
            strategy.generate_signals({"AAPL": df})

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = MovingAverageEnvelopeStrategy()
        closes = [100.0] * 20 + [float("nan")]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_last_close(self) -> None:
        """Test generate_signals skips when the last close is zero."""
        strategy = MovingAverageEnvelopeStrategy()
        closes = [100.0] * 20 + [0.0]
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", closes, high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = MovingAverageEnvelopeStrategy()
        # Deep buy cross to exercise upper bound of strength
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 20 + [50.0], high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with custom larger period and percentage."""
        strategy = MovingAverageEnvelopeStrategy(period=10, percentage=5.0)
        # Need at least 11 bars for period=10.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 10 + [90.0], high_factor=1.0, low_factor=1.0, volume=1000.0
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert signals[0].action == "buy"
        assert signals[0].metadata["signal_type"] == "lower_envelope_cross"
        assert signals[0].metadata["sma"] == pytest.approx(99.0)
        assert signals[0].metadata["upper_band"] == pytest.approx(103.95)
        assert signals[0].metadata["lower_band"] == pytest.approx(94.05)
        assert signals[0].metadata["period"] == 10
        assert signals[0].metadata["percentage"] == 5.0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
