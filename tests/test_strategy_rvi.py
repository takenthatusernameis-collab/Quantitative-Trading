"""Tests for RelativeVigorIndexStrategy."""

from collections.abc import Sequence

import pandas as pd
import pytest

from quant_trading.strategies.examples import RelativeVigorIndexStrategy


def create_rvi_data(
    symbol: str,
    closes: Sequence[float],
    opens: Sequence[float] | None = None,
    highs: Sequence[float] | None = None,
    lows: Sequence[float] | None = None,
) -> pd.DataFrame:
    """Create deterministic OHLC data for Relative Vigor Index tests.

    By default ``open == close`` (flat RVI), with a constant high/low range so
    the RVI is driven by the close-to-open relationship.
    """
    n = len(closes)
    if opens is None:
        opens = list(closes)
    if highs is None:
        highs = [c + 1.0 for c in closes]
    if lows is None:
        lows = [c - 1.0 for c in closes]
    dates = pd.date_range("2023-01-01", periods=n, freq="D")
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": list(opens),
            "high": list(highs),
            "low": list(lows),
            "close": list(closes),
        },
        index=dates,
    )


class TestRelativeVigorIndexStrategy:
    """Tests for RelativeVigorIndexStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = RelativeVigorIndexStrategy(period=10, name="Test_RVI")
        assert strategy.name == "Test_RVI"
        assert strategy.period == 10
        assert strategy.parameters == {"period": 10}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = RelativeVigorIndexStrategy()
        assert strategy.period == 10
        assert strategy.name == "Relative_Vigor_Index"
        assert strategy.parameters == {"period": 10}

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive periods."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            RelativeVigorIndexStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            RelativeVigorIndexStrategy(period=-5)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                RelativeVigorIndexStrategy(period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_positive_period(self) -> None:
        """Test that a positive period is accepted."""
        strategy = RelativeVigorIndexStrategy(period=5)
        assert strategy.period == 5

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 3."""
        # period=10 -> needs at least 13 bars; 12 is insufficient.
        strategy = RelativeVigorIndexStrategy(period=10)
        data = {"AAPL": create_rvi_data("AAPL", [100.0] * 12)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects RVI crossing above its signal line (buy)."""
        strategy = RelativeVigorIndexStrategy(period=4)
        # 12 flat bars keep RVI at 0; the final bullish bar lifts RVI above its
        # lagging signal line on the last bar only.
        data = {
            "AAPL": create_rvi_data(
                "AAPL",
                [100.0] * 12 + [102.0],
                opens=[100.0] * 13,
                highs=[102.0] * 13,
                lows=[100.0] * 13,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(102.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.5173611111111112)
        assert signal.metadata["signal_type"] == "bullish_cross"
        assert signal.metadata["rvi"] == pytest.approx(0.041666666666666664)
        assert signal.metadata["signal_line"] == pytest.approx(0.006944444444444444)
        assert signal.metadata["period"] == 4

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects RVI crossing below its signal line (sell)."""
        strategy = RelativeVigorIndexStrategy(period=4)
        # 12 flat bars keep RVI at 0; the final bearish bar drops RVI below its
        # lagging signal line on the last bar only.
        data = {
            "AAPL": create_rvi_data(
                "AAPL",
                [100.0] * 12 + [98.0],
                opens=[100.0] * 13,
                highs=[102.0] * 13,
                lows=[100.0] * 13,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(98.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.5173611111111112)
        assert signal.metadata["signal_type"] == "bearish_cross"
        assert signal.metadata["rvi"] == pytest.approx(-0.041666666666666664)
        assert signal.metadata["signal_line"] == pytest.approx(-0.006944444444444444)
        assert signal.metadata["period"] == 4

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when RVI never crosses its signal."""
        # A steady uptrend keeps RVI and its signal line roughly flat/parallel,
        # so no fresh crossover lands on the last bar.
        strategy = RelativeVigorIndexStrategy(period=4)
        closes = [100.0 + i * 0.5 for i in range(13)]
        opens = [c - 0.2 for c in closes]
        highs = [c + 0.3 for c in closes]
        lows = [o - 0.3 for o in opens]
        data = {"AAPL": create_rvi_data("AAPL", closes, opens=opens, highs=highs, lows=lows)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data (RVI is zero)."""
        strategy = RelativeVigorIndexStrategy(period=4)
        data = {"AAPL": create_rvi_data("AAPL", [100.0] * 30)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = RelativeVigorIndexStrategy(period=4)
        data = {
            "AAPL": create_rvi_data(
                "AAPL",
                [100.0] * 12 + [102.0],
                opens=[100.0] * 13,
                highs=[102.0] * 13,
                lows=[100.0] * 13,
            ),
            "MSFT": create_rvi_data(
                "MSFT",
                [100.0] * 12 + [98.0],
                opens=[100.0] * 13,
                highs=[102.0] * 13,
                lows=[100.0] * 13,
            ),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = RelativeVigorIndexStrategy(period=4)
        closes = [100.0] * 12 + [float("nan")]
        df = create_rvi_data("AAPL", closes)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_nan_rvi(self) -> None:
        """Test generate_signals skips when the last RVI value is NaN."""
        strategy = RelativeVigorIndexStrategy(period=4)
        # A valid last close but a NaN open makes the final RVI NaN.
        closes = [100.0] * 12 + [102.0]
        opens = [100.0] * 12 + [float("nan")]
        df = create_rvi_data("AAPL", closes, opens=opens)
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_calculate_rvi_up(self) -> None:
        """Test RVI is positive on a bullish bar."""
        strategy = RelativeVigorIndexStrategy(period=4)
        df = create_rvi_data(
            "AAPL",
            [100.0] * 12 + [102.0],
            opens=[100.0] * 13,
            highs=[102.0] * 13,
            lows=[100.0] * 13,
        )
        rvi, _ = strategy._calculate_rvi(df)
        assert rvi.iloc[-1] == pytest.approx(0.041666666666666664)
        assert rvi.iloc[-1] > 0

    def test_calculate_rvi_down(self) -> None:
        """Test RVI is negative on a bearish bar."""
        strategy = RelativeVigorIndexStrategy(period=4)
        df = create_rvi_data(
            "AAPL",
            [100.0] * 12 + [98.0],
            opens=[100.0] * 13,
            highs=[102.0] * 13,
            lows=[100.0] * 13,
        )
        rvi, _ = strategy._calculate_rvi(df)
        assert rvi.iloc[-1] == pytest.approx(-0.041666666666666664)
        assert rvi.iloc[-1] < 0

    def test_calculate_rvi_flat(self) -> None:
        """Test RVI is zero on flat data."""
        strategy = RelativeVigorIndexStrategy(period=4)
        rvi, _ = strategy._calculate_rvi(create_rvi_data("AAPL", [100.0] * 30))
        assert rvi.iloc[-1] == 0.0
        assert rvi.iloc[-2] == 0.0

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = RelativeVigorIndexStrategy(period=4)
        data = {
            "AAPL": create_rvi_data(
                "AAPL",
                [100.0] * 12 + [102.0],
                opens=[100.0] * 13,
                highs=[102.0] * 13,
                lows=[100.0] * 13,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with a custom larger period (period=7)."""
        strategy = RelativeVigorIndexStrategy(period=7)
        # 16 flat bars keep RVI at 0; the final bullish bar flips RVI above its
        # signal line on the last bar only.
        data = {
            "AAPL": create_rvi_data(
                "AAPL",
                [100.0] * 16 + [103.0],
                opens=[100.0] * 17,
                highs=[102.0] * 17,
                lows=[100.0] * 17,
            )
        }
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["signal_type"] == "bullish_cross"
        assert signal.metadata["rvi"] == pytest.approx(0.03571428571428571)
        assert signal.metadata["signal_line"] == pytest.approx(0.005952380952380952)
        assert signal.metadata["period"] == 7
        assert signal.strength == pytest.approx(0.5148809523809523)

    def test_generate_signals_missing_open_column_skips(self) -> None:
        """Test generate_signals silently skips when the open column is missing.

        Unlike some strategies, RVI does not raise on missing required columns;
        it skips the symbol instead.
        """
        strategy = RelativeVigorIndexStrategy(period=4)
        df = create_rvi_data("AAPL", [100.0] * 13).drop(columns=["open"])
        assert strategy.generate_signals({"AAPL": df}) == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
