"""Tests for MACDStrategy."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import MACDStrategy


def create_macd_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic close data for MACD tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return pd.DataFrame({"close": closes}, index=dates)  # type: ignore[no-any-return]


class TestMACDStrategy:
    """Tests for MACDStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = MACDStrategy(
            fast_period=5, slow_period=13, signal_period=4, use_zero_line=True, name="Test_MACD"
        )
        assert strategy.name == "Test_MACD"
        assert strategy.fast_period == 5
        assert strategy.slow_period == 13
        assert strategy.signal_period == 4
        assert strategy.use_zero_line is True
        assert strategy.parameters == {
            "fast_period": 5,
            "slow_period": 13,
            "signal_period": 4,
            "use_zero_line": True,
        }

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = MACDStrategy()
        assert strategy.fast_period == 12
        assert strategy.slow_period == 26
        assert strategy.signal_period == 9
        assert strategy.use_zero_line is False
        assert strategy.name == "MACD"
        assert strategy.parameters == {
            "fast_period": 12,
            "slow_period": 26,
            "signal_period": 9,
            "use_zero_line": False,
        }

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            MACDStrategy(fast_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            MACDStrategy(slow_period=0)
        with pytest.raises(ValueError, match="invalid signal_period: the value must be positive"):
            MACDStrategy(signal_period=0)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            MACDStrategy(fast_period=-3)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                MACDStrategy(fast_period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_fast_must_be_less_than_slow(self) -> None:
        """Test that fast_period must be strictly less than slow_period."""
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            MACDStrategy(fast_period=30, slow_period=26)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            MACDStrategy(fast_period=26, slow_period=26)

    def test_validate_parameters_accepts_valid_periods(self) -> None:
        """Test that valid periods are accepted."""
        strategy = MACDStrategy(fast_period=5, slow_period=10, signal_period=3)
        assert strategy.fast_period == 5
        assert strategy.slow_period == 10
        assert strategy.signal_period == 3

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than slow_period + signal_period + 2."""
        # fast=2, slow=4, signal=2 -> min_required = 4 + 2 + 2 = 8; 7 is insufficient.
        strategy = MACDStrategy(fast_period=2, slow_period=4, signal_period=2)
        data = {"AAPL": create_macd_data("AAPL", [100.0] * 7)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects a bullish MACD/signal crossover (buy)."""
        strategy = MACDStrategy(fast_period=2, slow_period=4, signal_period=2)
        # Downtrend then a single up bar -> MACD crosses above signal on the last bar.
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 91.0]
        data = {"AAPL": create_macd_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(91.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.7751519451113353)
        assert signal.metadata["crossover_type"] == "bullish"
        assert signal.metadata["macd"] == pytest.approx(-0.46122753334128674)
        assert signal.metadata["signal"] == pytest.approx(-0.6363092654116737)
        assert signal.metadata["histogram"] == pytest.approx(0.1750817320703869)
        assert "zero_line" not in signal.metadata

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects a bearish MACD/signal crossover (sell)."""
        strategy = MACDStrategy(fast_period=2, slow_period=4, signal_period=2)
        # Uptrend then a single down bar -> MACD crosses below signal on the last bar.
        closes = [
            100.0,
            101.0,
            102.0,
            103.0,
            104.0,
            105.0,
            106.0,
            107.0,
            108.0,
            109.0,
            110.0,
            109.0,
        ]
        data = {"AAPL": create_macd_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(109.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.7751519451113386)
        assert signal.metadata["crossover_type"] == "bearish"
        assert signal.metadata["macd"] == pytest.approx(0.46122753334128674)
        assert signal.metadata["signal"] == pytest.approx(0.6363092654116765)
        assert signal.metadata["histogram"] == pytest.approx(-0.1750817320703898)
        assert "zero_line" not in signal.metadata

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no crossover occurs."""
        strategy = MACDStrategy(fast_period=2, slow_period=4, signal_period=2)
        # Steady uptrend keeps MACD and signal parallel with no crossover.
        closes = [100.0 + i for i in range(12)]
        data = {"AAPL": create_macd_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data (MACD=signal=0)."""
        strategy = MACDStrategy(fast_period=2, slow_period=4, signal_period=2)
        data = {"AAPL": create_macd_data("AAPL", [100.0] * 12)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = MACDStrategy(fast_period=2, slow_period=4, signal_period=2)
        closes_buy = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 91.0]
        closes_sell = [
            100.0,
            101.0,
            102.0,
            103.0,
            104.0,
            105.0,
            106.0,
            107.0,
            108.0,
            109.0,
            110.0,
            109.0,
        ]
        data = {
            "AAPL": create_macd_data("AAPL", closes_buy),
            "MSFT": create_macd_data("MSFT", closes_sell),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = MACDStrategy(fast_period=2, slow_period=4, signal_period=2)
        closes = [100.0] * 11 + [float("nan")]
        data = {"AAPL": create_macd_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_indicator(self) -> None:
        """Test generate_signals skips when an interior close is NaN (NaN MACD prev)."""
        strategy = MACDStrategy(fast_period=2, slow_period=4, signal_period=2)
        # A NaN in the penultimate close makes the previous MACD/signal NaN.
        closes = [100.0] * 10 + [float("nan"), 100.0]
        data = {"AAPL": create_macd_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_calculate_macd_up(self) -> None:
        """Test MACD line is positive on rising closes."""
        strategy = MACDStrategy(fast_period=2, slow_period=4, signal_period=2)
        df = create_macd_data("AAPL", [100.0, 101.0, 102.0, 103.0])
        macd, signal, hist = strategy._calculate_macd(df["close"])
        assert macd.iloc[-1] == pytest.approx(0.6945185185184926)
        assert signal.iloc[-1] == pytest.approx(0.5973333333333138)
        assert hist.iloc[-1] == pytest.approx(0.09718518518517871)

    def test_calculate_macd_down(self) -> None:
        """Test MACD line is negative on falling closes."""
        strategy = MACDStrategy(fast_period=2, slow_period=4, signal_period=2)
        df = create_macd_data("AAPL", [100.0, 99.0, 98.0, 97.0])
        macd, signal, hist = strategy._calculate_macd(df["close"])
        assert macd.iloc[-1] == pytest.approx(-0.6945185185185068)
        assert signal.iloc[-1] == pytest.approx(-0.5973333333333202)
        assert hist.iloc[-1] == pytest.approx(-0.0971851851851866)

    def test_calculate_macd_flat(self) -> None:
        """Test MACD line is zero on flat closes."""
        strategy = MACDStrategy(fast_period=2, slow_period=4, signal_period=2)
        df = create_macd_data("AAPL", [100.0, 100.0, 100.0, 100.0])
        macd, signal, hist = strategy._calculate_macd(df["close"])
        assert macd.iloc[-1] == pytest.approx(0.0)
        assert signal.iloc[-1] == pytest.approx(0.0)
        assert hist.iloc[-1] == pytest.approx(0.0)

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = MACDStrategy(fast_period=2, slow_period=4, signal_period=2)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 91.0]
        data = {"AAPL": create_macd_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with the default (12, 26, 9) periods."""
        strategy = MACDStrategy()
        # 40 bars is above min_required = 26 + 9 + 2 = 37; steady trend -> no signal.
        closes = [100.0 + i * 0.5 for i in range(40)]
        data = {"AAPL": create_macd_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_zero_line_bullish(self) -> None:
        """Test use_zero_line emits a buy when MACD crosses zero (no signal cross)."""
        strategy = MACDStrategy(fast_period=2, slow_period=4, signal_period=2, use_zero_line=True)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 96.0, 97.0]
        data = {"AAPL": create_macd_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.strength == pytest.approx(0.5745218315459981)
        assert signal.metadata["crossover_type"] == "zero_line_bullish"
        assert signal.metadata["macd"] == pytest.approx(0.07287288742568876)
        assert signal.metadata["signal"] == pytest.approx(-0.1327269438195453)
        assert signal.metadata["histogram"] == pytest.approx(0.20559983124523407)

    def test_generate_signals_zero_line_bearish(self) -> None:
        """Test use_zero_line emits a sell when MACD crosses zero (no signal cross)."""
        strategy = MACDStrategy(fast_period=2, slow_period=4, signal_period=2, use_zero_line=True)
        closes = [100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 104.0, 103.0]
        data = {"AAPL": create_macd_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "sell"
        assert signal.strength == pytest.approx(0.574521831545994)
        assert signal.metadata["crossover_type"] == "zero_line_bearish"
        assert signal.metadata["macd"] == pytest.approx(-0.07287288742568876)
        assert signal.metadata["signal"] == pytest.approx(0.1327269438195473)
        assert signal.metadata["histogram"] == pytest.approx(-0.20559983124523606)

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = MACDStrategy(fast_period=2, slow_period=4, signal_period=2)
        df = pd.DataFrame(
            {"volume": [1_000_000.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
