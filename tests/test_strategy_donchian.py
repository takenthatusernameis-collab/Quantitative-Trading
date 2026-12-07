"""Tests for DonchianChannelStrategy."""

import pytest

from quant_trading.strategies.examples import DonchianChannelStrategy
from tests.test_helpers import ohlcv_from_closes


class TestDonchianChannelStrategy:
    """Tests for DonchianChannelStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10, name="Test_Donchian")
        assert strategy.name == "Test_Donchian"
        assert strategy.period == 20
        assert strategy.exit_period == 10
        assert strategy.parameters["period"] == 20
        assert strategy.parameters["exit_period"] == 10

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = DonchianChannelStrategy()
        assert strategy.period == 20
        assert strategy.exit_period == 20  # defaults to period
        assert strategy.name == "Donchian_Channel"

    def test_default_exit_period_equals_period(self) -> None:
        """Test default exit_period equals period when not specified."""
        strategy = DonchianChannelStrategy(period=20, name="Test_DC")
        assert strategy.exit_period == 20
        assert strategy.parameters["exit_period"] is None

    def test_validate_parameters(self) -> None:
        """Test parameter validation."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            DonchianChannelStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            DonchianChannelStrategy(period=-5)
        with pytest.raises(ValueError, match="invalid exit_period: the value must be positive"):
            DonchianChannelStrategy(period=20, exit_period=0)
        with pytest.raises(ValueError, match="invalid exit_period: the value must be positive"):
            DonchianChannelStrategy(period=20, exit_period=-3)

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with insufficient data."""
        strategy = DonchianChannelStrategy(period=20)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 15, high_factor=1.001, low_factor=0.999, volume=1_000_000.0
            )
        }  # Less than period
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_upper_breakout(self) -> None:
        """Test generate_signals detects upper channel breakout (buy signal)."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        # Flat range, then a final close well above the prior 20-bar high
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL",
                [100.0] * 40 + [110.0],
                high_factor=1.001,
                low_factor=0.999,
                volume=1_000_000.0,
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(110.0)
        assert signal.timestamp is not None
        assert signal.metadata["signal_type"] == "upper_breakout"
        assert signal.metadata["upper_band"] == pytest.approx(100.0 * 1.001)
        assert signal.metadata["lower_band"] == pytest.approx(100.0 * 0.999)
        assert signal.metadata["middle_band"] == pytest.approx(100.0)
        assert signal.metadata["exit_upper"] == pytest.approx(100.0 * 1.001)
        assert signal.metadata["exit_lower"] == pytest.approx(100.0 * 0.999)

    def test_generate_signals_lower_breakdown(self) -> None:
        """Test generate_signals detects lower channel breakdown (sell signal)."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL",
                [100.0] * 40 + [90.0],
                high_factor=1.001,
                low_factor=0.999,
                volume=1_000_000.0,
            )
        }
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(1.0)
        assert signal.price == pytest.approx(90.0)
        assert signal.metadata["signal_type"] == "lower_breakdown"
        assert signal.metadata["upper_band"] == pytest.approx(100.0 * 1.001)
        assert signal.metadata["lower_band"] == pytest.approx(100.0 * 0.999)

    def test_generate_signals_in_range_no_signals(self) -> None:
        """Test generate_signals returns no signals while price stays in channel."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [100.0] * 41, high_factor=1.001, low_factor=0.999, volume=1_000_000.0
            )
        }
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals with multiple symbols."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL",
                [100.0] * 40 + [110.0],
                high_factor=1.001,
                low_factor=0.999,
                volume=1_000_000.0,
            ),
            "MSFT": ohlcv_from_closes(
                "MSFT",
                [100.0] * 40 + [90.0],
                high_factor=1.001,
                low_factor=0.999,
                volume=1_000_000.0,
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_exit_long_middle_band(self) -> None:
        """Test generate_signals exits long when price crosses below middle band."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        # Prior close above the middle band, final close below it but above
        # the exit channel lower band
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL",
                [100.0] * 39 + [101.0, 100.2],
                high_factor=1.001,
                low_factor=0.999,
                volume=1_000_000.0,
            )
        }
        from quant_trading.strategies.base import Position

        strategy.update_positions({"AAPL": Position(symbol="AAPL", quantity=100, avg_price=100.0)})
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "middle_band_exit_long"

    def test_generate_signals_exit_long_exit_channel(self) -> None:
        """Test generate_signals exits long when price breaks exit channel."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        # A dip inside the 20-bar window but outside the 10-bar exit window,
        # then a close below the exit channel lower band
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL",
                [100.0] * 20 + [98.0] * 10 + [100.0] * 9 + [99.0, 98.5],
                high_factor=1.001,
                low_factor=0.999,
                volume=1_000_000.0,
            )
        }
        from quant_trading.strategies.base import Position

        strategy.update_positions({"AAPL": Position(symbol="AAPL", quantity=100, avg_price=100.0)})
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "exit_channel_breakdown"

    def test_generate_signals_exit_short_middle_band(self) -> None:
        """Test generate_signals exits short when price crosses above middle band."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL",
                [100.0] * 39 + [99.0, 100.05],
                high_factor=1.001,
                low_factor=0.999,
                volume=1_000_000.0,
            )
        }
        from quant_trading.strategies.base import Position

        strategy.update_positions({"AAPL": Position(symbol="AAPL", quantity=-100, avg_price=100.0)})
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "middle_band_exit_short"

    def test_generate_signals_exit_short_exit_channel(self) -> None:
        """Test generate_signals exits short when price breaks exit channel."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL",
                [100.0] * 20 + [102.0] * 10 + [100.0] * 9 + [101.5, 102.0],
                high_factor=1.001,
                low_factor=0.999,
                volume=1_000_000.0,
            )
        }
        from quant_trading.strategies.base import Position

        strategy.update_positions({"AAPL": Position(symbol="AAPL", quantity=-100, avg_price=100.0)})
        signals = strategy.generate_signals(data)

        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert 0.0 <= signal.strength <= 1.0
        assert signal.metadata["signal_type"] == "exit_channel_breakout"

    def test_generate_signals_no_exit_without_position(self) -> None:
        """Test that no exit signals are generated without a position."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL",
                [100.0] * 40 + [110.0],
                high_factor=1.001,
                low_factor=0.999,
                volume=1_000_000.0,
            )
        }
        signals = strategy.generate_signals(data)

        # Entry signal fires, but no exit signals without a position
        assert len(signals) == 1
        assert signals[0].metadata["signal_type"] == "upper_breakout"
        assert all("exit" not in s.metadata["signal_type"] for s in signals)

    def test_generate_signals_exit_long_no_exit(self) -> None:
        """With a long position, no exit when price stays inside channels."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL",
                [100.0] * 40 + [100.5, 101.0],
                high_factor=1.001,
                low_factor=0.999,
                volume=1_000_000.0,
            )
        }
        from quant_trading.strategies.base import Position

        strategy.update_positions({"AAPL": Position(symbol="AAPL", quantity=100, avg_price=100.0)})
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_exit_short_no_exit(self) -> None:
        """With a short position, no exit when price stays inside channels."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL",
                [100.0] * 40 + [99.5, 99.0],
                high_factor=1.001,
                low_factor=0.999,
                volume=1_000_000.0,
            )
        }
        from quant_trading.strategies.base import Position

        strategy.update_positions({"AAPL": Position(symbol="AAPL", quantity=-100, avg_price=100.0)})
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_skips_nan_values(self) -> None:
        """NaN channel values on the last bar are skipped."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL",
                [100.0] * 40 + [101.0],
                high_factor=1.001,
                low_factor=0.999,
                volume=1_000_000.0,
            )
        }
        df = data["AAPL"]
        col_idx = df.columns.get_loc("close")
        assert isinstance(col_idx, int)
        df.iat[-1, col_idx] = float("nan")
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_zero_upper_band(self) -> None:
        """A zero upper band is skipped to avoid division by zero."""
        strategy = DonchianChannelStrategy(period=20, exit_period=10)
        # All-zero highs/lows produce zero bands; last bar must not divide by zero.
        data = {
            "AAPL": ohlcv_from_closes(
                "AAPL", [0.0] * 40 + [0.0], high_factor=1.001, low_factor=0.999, volume=1_000_000.0
            )
        }
        assert strategy.generate_signals(data) == []

    def test_exit_period_different_from_period(self) -> None:
        """Test that exit_period can be different from period."""
        strategy = DonchianChannelStrategy(period=30, exit_period=10)
        assert strategy.period == 30
        assert strategy.exit_period == 10
        assert strategy.parameters["period"] == 30
        assert strategy.parameters["exit_period"] == 10

    def test_parameters_dict(self) -> None:
        """Test that parameters dict contains both period and exit_period."""
        strategy = DonchianChannelStrategy(period=15, exit_period=5)
        assert strategy.parameters == {"period": 15, "exit_period": 5}

    def test_parameters_dict_default_exit(self) -> None:
        """Test that parameters dict has exit_period=None when defaulted."""
        strategy = DonchianChannelStrategy(period=15)
        assert strategy.parameters == {"period": 15, "exit_period": None}


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
