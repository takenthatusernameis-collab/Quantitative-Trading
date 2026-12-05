"""Tests for MovingAverageCrossover (ma) strategy."""

import pandas as pd
import pytest

from quant_trading.strategies.examples import MovingAverageCrossover


def create_ma_data(symbol: str, closes: list[float]) -> pd.DataFrame:
    """Create deterministic close data for MA crossover tests."""
    dates = pd.date_range("2023-01-01", periods=len(closes), freq="D")
    return pd.DataFrame({"close": closes}, index=dates)  # type: ignore[no-any-return]


class TestMovingAverageCrossover:
    """Tests for MovingAverageCrossover."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = MovingAverageCrossover(fast_period=5, slow_period=20, name="Test_MA")
        assert strategy.name == "Test_MA"
        assert strategy.fast_period == 5
        assert strategy.slow_period == 20
        assert strategy.parameters == {"fast_period": 5, "slow_period": 20}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = MovingAverageCrossover()
        assert strategy.fast_period == 10
        assert strategy.slow_period == 30
        assert strategy.name == "MA_Crossover"
        assert strategy.parameters == {"fast_period": 10, "slow_period": 30}

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive periods."""
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            MovingAverageCrossover(fast_period=0)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            MovingAverageCrossover(fast_period=-3)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            MovingAverageCrossover(slow_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            MovingAverageCrossover(slow_period=-1)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                MovingAverageCrossover(fast_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                MovingAverageCrossover(slow_period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_fast_must_be_less_than_slow(self) -> None:
        """Test that fast_period must be strictly less than slow_period."""
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            MovingAverageCrossover(fast_period=30, slow_period=26)
        with pytest.raises(
            ValueError, match="invalid fast_period: the value must be less than slow_period"
        ):
            MovingAverageCrossover(fast_period=26, slow_period=26)

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid periods are accepted."""
        strategy = MovingAverageCrossover(fast_period=5, slow_period=20)
        assert strategy.fast_period == 5
        assert strategy.slow_period == 20

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than slow_period."""
        strategy = MovingAverageCrossover(fast_period=2, slow_period=4)
        data = {"AAPL": create_ma_data("AAPL", [1.0, 2.0, 3.0])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects a golden cross (buy)."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        closes = [
            100.0,
            99.0,
            98.0,
            97.0,
            96.0,
            95.0,
            94.0,
            93.0,
            92.0,
            91.0,
            90.0,
            105.0,
        ]
        data = {"AAPL": create_ma_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(105.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.12031139419674372)
        assert signal.metadata["crossover_type"] == "golden_cross"
        assert signal.metadata["fast_ma"] == pytest.approx(95.33333333333333)
        assert signal.metadata["slow_ma"] == pytest.approx(94.2)

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects a death cross (sell)."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        closes = [
            90.0,
            91.0,
            92.0,
            93.0,
            94.0,
            95.0,
            96.0,
            97.0,
            98.0,
            99.0,
            100.0,
            85.0,
        ]
        data = {"AAPL": create_ma_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(85.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.11830201809324904)
        assert signal.metadata["crossover_type"] == "death_cross"
        assert signal.metadata["fast_ma"] == pytest.approx(94.66666666666667)
        assert signal.metadata["slow_ma"] == pytest.approx(95.8)

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no crossover occurs."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        closes = [100.0 + i for i in range(12)]
        data = {"AAPL": create_ma_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        data = {"AAPL": create_ma_data("AAPL", [100.0] * 12)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        closes_buy = [
            100.0,
            99.0,
            98.0,
            97.0,
            96.0,
            95.0,
            94.0,
            93.0,
            92.0,
            91.0,
            90.0,
            105.0,
        ]
        closes_sell = [
            90.0,
            91.0,
            92.0,
            93.0,
            94.0,
            95.0,
            96.0,
            97.0,
            98.0,
            99.0,
            100.0,
            85.0,
        ]
        data = {
            "AAPL": create_ma_data("AAPL", closes_buy),
            "MSFT": create_ma_data("MSFT", closes_sell),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        closes = [100.0] * 11 + [float("nan")]
        data = {"AAPL": create_ma_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_indicator(self) -> None:
        """Test generate_signals skips when an interior close is NaN (NaN MA prev)."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        closes = [100.0] * 10 + [float("nan"), 100.0]
        data = {"AAPL": create_ma_data("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_incremental_update_path(self) -> None:
        """Test the incremental update branch agrees with a full recompute."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        prices = [10.0, 10.0, 10.0, 10.0, 10.0, 15.0]

        first = strategy.generate_signals({"AAPL": create_ma_data("AAPL", prices[:5])})
        assert first == []
        assert strategy._ma_state["AAPL"]["n"] == 5

        second = strategy.generate_signals({"AAPL": create_ma_data("AAPL", prices[:6])})
        assert strategy._ma_state["AAPL"]["n"] == 6
        assert len(second) == 1
        assert second[0].action == "buy"
        assert second[0].strength == pytest.approx(0.6060606060606055)

        fresh = MovingAverageCrossover(fast_period=3, slow_period=5)
        expected = fresh.generate_signals({"AAPL": create_ma_data("AAPL", prices[:6])})
        assert [(sig.action, pytest.approx(sig.strength)) for sig in second] == [
            (sig.action, pytest.approx(sig.strength)) for sig in expected
        ]

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        closes = [
            100.0,
            99.0,
            98.0,
            97.0,
            96.0,
            95.0,
            94.0,
            93.0,
            92.0,
            91.0,
            90.0,
            105.0,
        ]
        data = {"AAPL": create_ma_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with the default (10, 30) periods."""
        strategy = MovingAverageCrossover()
        # 40 bars is above min_required = 30; steady trend -> no signal.
        closes = [100.0 + i * 0.5 for i in range(40)]
        data = {"AAPL": create_ma_data("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = MovingAverageCrossover(fast_period=3, slow_period=5)
        df = pd.DataFrame(
            {"volume": [1_000_000.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
