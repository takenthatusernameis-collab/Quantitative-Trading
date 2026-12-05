"""Tests for TrueStrengthIndexStrategy."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import TrueStrengthIndexStrategy


def create_tsi_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic close-only data for True Strength Index tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return pd.DataFrame({"close": list(closes)}, index=dates)  # type: ignore[no-any-return]


class TestTrueStrengthIndexStrategy:
    """Tests for TrueStrengthIndexStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = TrueStrengthIndexStrategy(
            long_period=25, short_period=13, signal_period=13, name="Test_TSI"
        )
        assert strategy.name == "Test_TSI"
        assert strategy.long_period == 25
        assert strategy.short_period == 13
        assert strategy.signal_period == 13
        assert strategy.parameters == {
            "long_period": 25,
            "short_period": 13,
            "signal_period": 13,
        }

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = TrueStrengthIndexStrategy()
        assert strategy.long_period == 25
        assert strategy.short_period == 13
        assert strategy.signal_period == 13
        assert strategy.name == "True_Strength_Index"
        assert strategy.parameters == {
            "long_period": 25,
            "short_period": 13,
            "signal_period": 13,
        }

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive periods."""
        with pytest.raises(ValueError, match="the value must be positive"):
            TrueStrengthIndexStrategy(long_period=0)
        with pytest.raises(ValueError, match="the value must be positive"):
            TrueStrengthIndexStrategy(short_period=-5)
        with pytest.raises(ValueError, match="the value must be positive"):
            TrueStrengthIndexStrategy(signal_period=0)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                TrueStrengthIndexStrategy(long_period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_positive_period(self) -> None:
        """Test that positive periods are accepted."""
        strategy = TrueStrengthIndexStrategy(long_period=5, short_period=3, signal_period=2)
        assert strategy.long_period == 5
        assert strategy.short_period == 3
        assert strategy.signal_period == 2

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than short + long + signal."""
        # short=2 + long=3 + signal=2 = 7 bars minimum; 6 is insufficient.
        strategy = TrueStrengthIndexStrategy(short_period=2, long_period=3, signal_period=2)
        data = {"AAPL": create_tsi_data("AAPL", [100.0] * 6)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects TSI crossing above its signal line (buy)."""
        strategy = TrueStrengthIndexStrategy(short_period=2, long_period=3, signal_period=2)
        # Six falling bars saturate TSI at -100; a final sharp rise lifts TSI
        # above its lagging signal line on the last bar only.
        closes = [100.0 - i * 0.5 for i in range(6)] + [105.0]
        data = {"AAPL": create_tsi_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(105.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1.0)
        assert signal.metadata["signal_type"] == "bullish_cross"
        assert signal.metadata["tsi"] == pytest.approx(76.47058823529412)
        assert signal.metadata["signal_line"] == pytest.approx(17.647058823529406)
        assert signal.metadata["long_period"] == 3
        assert signal.metadata["short_period"] == 2
        assert signal.metadata["signal_period"] == 2

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects TSI crossing below its signal line (sell)."""
        strategy = TrueStrengthIndexStrategy(short_period=2, long_period=3, signal_period=2)
        # Six rising bars saturate TSI at +100; a final sharp drop pushes TSI
        # below its lagging signal line on the last bar only.
        closes = [100.0 + i * 0.5 for i in range(6)] + [95.0]
        data = {"AAPL": create_tsi_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(95.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(1.0)
        assert signal.metadata["signal_type"] == "bearish_cross"
        assert signal.metadata["tsi"] == pytest.approx(-76.47058823529412)
        assert signal.metadata["signal_line"] == pytest.approx(-17.647058823529406)
        assert signal.metadata["long_period"] == 3
        assert signal.metadata["short_period"] == 2
        assert signal.metadata["signal_period"] == 2

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when TSI never crosses its signal."""
        # A steady uptrend keeps TSI and its signal line saturated at +100, so
        # no fresh crossover lands on the last bar.
        strategy = TrueStrengthIndexStrategy(short_period=2, long_period=3, signal_period=2)
        closes = [100.0 + i * 0.1 for i in range(12)]
        data = {"AAPL": create_tsi_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data (TSI is NaN)."""
        strategy = TrueStrengthIndexStrategy(short_period=2, long_period=3, signal_period=2)
        data = {"AAPL": create_tsi_data("AAPL", [100.0] * 30)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = TrueStrengthIndexStrategy(short_period=2, long_period=3, signal_period=2)
        data = {
            "AAPL": create_tsi_data("AAPL", [100.0 - i * 0.5 for i in range(6)] + [105.0]),
            "MSFT": create_tsi_data("MSFT", [100.0 + i * 0.5 for i in range(6)] + [95.0]),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = TrueStrengthIndexStrategy(short_period=2, long_period=3, signal_period=2)
        closes = [100.0 - i * 0.5 for i in range(5)] + [100.0, float("nan")]
        df = create_tsi_data("AAPL", closes)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_tsi(self) -> None:
        """Test generate_signals skips when the last TSI value is NaN."""
        strategy = TrueStrengthIndexStrategy(short_period=2, long_period=3, signal_period=2)
        # Flat data has zero momentum, so TSI is NaN while the last close is valid.
        df = create_tsi_data("AAPL", [100.0] * 30)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_calculate_tsi_up(self) -> None:
        """Test TSI is positive on a momentum reversal to the upside."""
        strategy = TrueStrengthIndexStrategy(short_period=2, long_period=3, signal_period=2)
        closes = [100.0 - i * 0.5 for i in range(6)] + [105.0]
        df = create_tsi_data("AAPL", closes)
        tsi, _ = strategy._calculate_tsi(df)
        assert tsi.iloc[-1] == pytest.approx(76.47058823529412)
        assert tsi.iloc[-1] > 0

    def test_calculate_tsi_down(self) -> None:
        """Test TSI is negative on a momentum reversal to the downside."""
        strategy = TrueStrengthIndexStrategy(short_period=2, long_period=3, signal_period=2)
        closes = [100.0 + i * 0.5 for i in range(6)] + [95.0]
        df = create_tsi_data("AAPL", closes)
        tsi, _ = strategy._calculate_tsi(df)
        assert tsi.iloc[-1] == pytest.approx(-76.47058823529412)
        assert tsi.iloc[-1] < 0

    def test_calculate_tsi_flat(self) -> None:
        """Test TSI is NaN on flat data (zero-momentum denominator)."""
        strategy = TrueStrengthIndexStrategy(short_period=2, long_period=3, signal_period=2)
        tsi, _ = strategy._calculate_tsi(create_tsi_data("AAPL", [100.0] * 30))
        assert pd.isna(tsi.iloc[-1])

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = TrueStrengthIndexStrategy(short_period=2, long_period=3, signal_period=2)
        closes = [100.0 - i * 0.5 for i in range(6)] + [105.0]
        data = {"AAPL": create_tsi_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with custom larger periods (short=5, long=10, signal=5)."""
        strategy = TrueStrengthIndexStrategy(short_period=5, long_period=10, signal_period=5)
        # min_history = 20; 19 falling bars then a rise -> bullish cross on last bar.
        closes = [100.0 - i * 0.3 for i in range(19)] + [110.0]
        data = {"AAPL": create_tsi_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["signal_type"] == "bullish_cross"
        assert signal.metadata["tsi"] == pytest.approx(53.6159600997506)
        assert signal.metadata["signal_line"] == pytest.approx(-48.794679966749804)
        assert signal.metadata["long_period"] == 10
        assert signal.metadata["short_period"] == 5
        assert signal.metadata["signal_period"] == 5
        assert signal.strength == pytest.approx(1.0)

    def test_generate_signals_missing_close_column_skips(self) -> None:
        """Test generate_signals silently skips when the close column is missing.

        TSI does not raise on missing required columns; it skips the symbol
        instead.
        """
        strategy = TrueStrengthIndexStrategy(short_period=2, long_period=3, signal_period=2)
        df = create_tsi_data("AAPL", [100.0] * 10).drop(columns=["close"])
        assert strategy.generate_signals({"AAPL": df}) == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
