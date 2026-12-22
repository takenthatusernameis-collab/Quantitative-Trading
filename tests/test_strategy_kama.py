"""Tests for KAMA (Kaufman's Adaptive Moving Average) strategy."""

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import KAMA
from tests.test_helpers import close_only


class TestKAMA:
    """Tests for the KAMA strategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = KAMA(period=8, fast_period=3, slow_period=25, name="Test_KAMA")
        assert strategy.name == "Test_KAMA"
        assert strategy.period == 8
        assert strategy.fast_period == 3
        assert strategy.slow_period == 25
        assert strategy.parameters == {
            "period": 8,
            "fast_period": 3,
            "slow_period": 25,
        }

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = KAMA()
        assert strategy.period == 10
        assert strategy.fast_period == 2
        assert strategy.slow_period == 30
        assert strategy.name == "KAMA"
        assert strategy.parameters == {
            "period": 10,
            "fast_period": 2,
            "slow_period": 30,
        }

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive values."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            KAMA(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            KAMA(period=-5)
        with pytest.raises(ValueError, match="invalid fast_period: the value must be positive"):
            KAMA(fast_period=0)
        with pytest.raises(ValueError, match="invalid slow_period: the value must be positive"):
            KAMA(slow_period=0)

    def test_validate_parameters_rejects_fast_greater_than_slow(self) -> None:
        """Test parameter validation rejects inverted fast/slow periods."""
        with pytest.raises(
            ValueError,
            match="invalid fast_period: the value must be less than or equal to slow_period",
        ):
            KAMA(period=5, fast_period=30, slow_period=2)

    def test_validate_parameters_allows_fast_equal_to_slow(self) -> None:
        """Test that equal fast/slow periods are valid and produce a constant smoothing constant."""
        strategy = KAMA(period=5, fast_period=10, slow_period=10)
        assert strategy.fast_period == 10
        assert strategy.slow_period == 10

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                KAMA(period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                KAMA(fast_period=bad)  # type: ignore[arg-type]
            with pytest.raises(ValueError):
                KAMA(slow_period=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid parameter values are accepted."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        assert strategy.period == 5
        assert strategy.fast_period == 2
        assert strategy.slow_period == 30

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period + 2."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        # min_required = period + 2 = 7; 6 bars is insufficient.
        data = {"AAPL": close_only("AAPL", [100.0] * 6)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_buy_cross(self) -> None:
        """Test generate_signals detects price crossing above KAMA (buy)."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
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
            95.0,
        ]
        data = {"AAPL": close_only("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(95.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.8947622461208695)
        assert signal.metadata["signal_type"] == "cross_above_kama"
        assert signal.metadata["kama"] == pytest.approx(91.24975866175174)

    def test_generate_signals_sell_cross(self) -> None:
        """Test generate_signals detects price crossing below KAMA (sell)."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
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
            95.0,
        ]
        data = {"AAPL": close_only("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(95.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.8947622461208695)
        assert signal.metadata["signal_type"] == "cross_below_kama"
        assert signal.metadata["kama"] == pytest.approx(98.75024133824826)

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when no cross occurs."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        # Steady uptrend keeps price above KAMA with no cross at the last bar.
        closes = [100.0 + i for i in range(12)]
        data = {"AAPL": close_only("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_no_signal(self) -> None:
        """Test generate_signals produces no signal on flat data (KAMA is NaN)."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        data = {"AAPL": close_only("AAPL", [100.0] * 20)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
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
            95.0,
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
            95.0,
        ]
        data = {
            "AAPL": close_only("AAPL", closes_buy),
            "MSFT": close_only("MSFT", closes_sell),
        }
        signals = strategy.generate_signals(data)
        by_symbol = {s.symbol: s for s in signals}
        assert set(by_symbol) == {"AAPL", "MSFT"}
        assert by_symbol["AAPL"].action == "buy"
        assert by_symbol["MSFT"].action == "sell"

    def test_generate_signals_skips_nan_last_close(self) -> None:
        """Test generate_signals skips when the last close is NaN."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 95.0]
        data = {"AAPL": close_only("AAPL", closes + [float("nan")])}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_indicator(self) -> None:
        """Test generate_signals skips when an interior NaN poisons KAMA at the last bar."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        # An interior NaKAMA propagates NaN through the efficiency ratio so the
        # final KAMA value is NaN and no signal is emitted.
        closes = [100.0] * 10 + [float("nan"), 100.0]
        data = {"AAPL": close_only("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_calculate_kama_values(self) -> None:
        """Test _calculate_kama returns seeded values with leading NaNs."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 95.0]
        df = close_only("AAPL", closes)
        kama = strategy._calculate_kama(df["close"])
        # First `period` values are NaN; KAMA is seeded at close[period].
        assert kama.iloc[:5].isna().all()
        assert kama.iloc[5] == pytest.approx(95.0)
        assert kama.iloc[6] == pytest.approx(94.55555555555556)
        assert kama.iloc[-1] == pytest.approx(91.24975866175174)

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded within [0, 1]."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        closes = [100.0, 99.0, 98.0, 97.0, 96.0, 95.0, 94.0, 93.0, 92.0, 91.0, 90.0, 95.0]
        data = {"AAPL": close_only("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with the default (10, 2, 30) parameters."""
        strategy = KAMA()
        # 50 bars is above min_required = 10 + 2 = 12; steady trend -> no signal.
        closes = [100.0 + i * 0.5 for i in range(50)]
        data = {"AAPL": close_only("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = KAMA(period=5, fast_period=2, slow_period=30)
        df = pd.DataFrame(
            {"volume": [1_000_000.0] * 20},
            index=pd.date_range("2023-01-01", periods=20, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


def _reference_kama(strategy: KAMA, close: pd.Series) -> pd.Series:
    """Reimplementation of the pre-vectorization recursive loop."""
    period = strategy.period
    fastest = 2.0 / (strategy.fast_period + 1.0)
    slowest = 2.0 / (strategy.slow_period + 1.0)

    close = close.astype(float)
    direction = close.diff(period).abs()
    volatility = close.diff().abs().rolling(window=period, min_periods=period).sum()
    er = direction / volatility
    sc = (er * (fastest - slowest) + slowest) ** 2

    kama = pd.Series(index=close.index, dtype=float)
    kama.iloc[: period + 1] = float("nan")
    if len(close) > period:
        kama.iloc[period] = float(close.iloc[period])
        for i in range(period + 1, len(close)):
            prev_kama = kama.iloc[i - 1]
            current_sc = sc.iloc[i]
            if pd.isna(prev_kama) or pd.isna(current_sc):
                kama.iloc[i] = float("nan")
            else:
                kama.iloc[i] = prev_kama + float(current_sc) * (float(close.iloc[i]) - prev_kama)
    return kama


class TestKAMAReferenceEquivalence:
    """The recursive KAMA loop must stay bit-for-bit equivalent to its reference."""

    @pytest.mark.parametrize(
        ("period", "fast_period", "slow_period"),
        [(1, 1, 2), (2, 2, 30), (5, 2, 30), (10, 2, 30), (20, 5, 50), (60, 10, 100)],
    )
    def test_matches_reference_on_synthetic_series(
        self, period: int, fast_period: int, slow_period: int
    ) -> None:
        rng = np.random.default_rng(20261220)
        strategy = KAMA(period=period, fast_period=fast_period, slow_period=slow_period)
        cases: list[pd.Series] = []
        for length in list(range(40)) + [60, 120, 252]:
            close = pd.Series(rng.normal(100.0, 15.0, length))
            if length and rng.random() < 0.7:
                close.iloc[int(rng.integers(0, length))] = np.nan
            if length and rng.random() < 0.3:
                close.iloc[:] = 100.0
            if length and rng.random() < 0.2:
                close.iloc[int(rng.integers(0, length))] = np.inf
            cases.append(close)

        for close in cases:
            expected = _reference_kama(strategy, close)
            actual = strategy._calculate_kama(close)
            pd.testing.assert_series_equal(actual, expected, check_exact=True)

    def test_matches_reference_with_nullable_float_na(self) -> None:
        strategy = KAMA(period=3, fast_period=2, slow_period=10)
        close = pd.Series([1.0, pd.NA, 3.0, 4.0, pd.NA, 6.0, 7.0], dtype="Float64")
        pd.testing.assert_series_equal(
            strategy._calculate_kama(close),
            _reference_kama(strategy, close),
            check_exact=True,
        )

    def test_matches_reference_with_duplicate_and_unsorted_index(self) -> None:
        strategy = KAMA(period=3, fast_period=2, slow_period=10)
        close = pd.Series(
            [10.0, 11.0, 12.0, 13.0, 14.0, 15.0, 16.0],
            index=[3, 1, 2, 2, 5, 4, 6],
        )
        pd.testing.assert_series_equal(
            strategy._calculate_kama(close),
            _reference_kama(strategy, close),
            check_exact=True,
        )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
