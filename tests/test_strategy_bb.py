"""Tests for BollingerBandsStrategy."""

import math
import statistics

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import BollingerBandsStrategy
from tests.test_helpers import assert_signals_equivalent, close_only


class TestBollingerBandsStrategy:
    """Tests for BollingerBandsStrategy."""

    def test_initialization(self) -> None:
        """Test strategy initialization with custom parameters."""
        strategy = BollingerBandsStrategy(period=10, std_dev=1.5, name="Test_BB")
        assert strategy.name == "Test_BB"
        assert strategy.period == 10
        assert strategy.std_dev == 1.5
        assert strategy.parameters == {"period": 10, "std_dev": 1.5}

    def test_defaults(self) -> None:
        """Test default parameter values."""
        strategy = BollingerBandsStrategy()
        assert strategy.period == 20
        assert strategy.std_dev == 2.0
        assert strategy.name == "Bollinger_Bands"
        assert strategy.parameters == {"period": 20, "std_dev": 2.0}

    def test_validate_parameters(self) -> None:
        """Test parameter validation rejects non-positive period and std_dev."""
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            BollingerBandsStrategy(period=0)
        with pytest.raises(ValueError, match="invalid period: the value must be positive"):
            BollingerBandsStrategy(period=-5)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            BollingerBandsStrategy(std_dev=0)
        with pytest.raises(ValueError, match="invalid std_dev: the value must be positive"):
            BollingerBandsStrategy(std_dev=-2.0)

    def test_validate_parameters_rejects_bool_non_numeric_non_finite(self) -> None:
        """Test that booleans, non-numeric and non-finite values are rejected."""
        for bad in (True, False, "5", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                BollingerBandsStrategy(period=bad)  # type: ignore[arg-type]
        for bad in (True, False, "2.0", None, float("nan"), float("inf")):
            with pytest.raises(ValueError):
                BollingerBandsStrategy(std_dev=bad)  # type: ignore[arg-type]

    def test_validate_parameters_accepts_valid_values(self) -> None:
        """Test that valid period and std_dev values are accepted."""
        strategy = BollingerBandsStrategy(period=5, std_dev=1.5)
        assert strategy.period == 5
        assert strategy.std_dev == 1.5

    def test_generate_signals_insufficient_data(self) -> None:
        """Test generate_signals with fewer bars than period."""
        # period=5 requires at least 5 bars; 4 is insufficient.
        strategy = BollingerBandsStrategy(period=5)
        data = {"AAPL": close_only("AAPL", [100.0] * 4)}
        assert strategy.generate_signals(data) == []

    def test_repeated_same_length_calls_match_fresh_recompute(self) -> None:
        """Repeated calls with unchanged data use the fast path and match a fresh strategy."""
        strategy = BollingerBandsStrategy(period=20, std_dev=2.0)
        closes = [100.0] * 20 + [90.0]
        data = {"AAPL": close_only("AAPL", closes)}

        first = strategy.generate_signals(data)
        assert len(first) == 1
        assert first[0].action == "buy"

        for _ in range(3):
            assert_signals_equivalent(strategy.generate_signals(data), first)

    def test_same_length_replay_with_mutated_values_matches_fresh_recompute(self) -> None:
        """A same-length replay must recompute from the current data, not stale state."""
        strategy = BollingerBandsStrategy(period=20, std_dev=2.0)
        closes = [100.0] * 20 + [90.0]
        data = {"AAPL": close_only("AAPL", closes)}
        strategy.generate_signals(data)

        mutated_closes = list(closes)
        mutated_closes[15] = 130.0
        mutated_closes[0] = float("nan")
        mutated = {"AAPL": close_only("AAPL", mutated_closes)}
        expected = BollingerBandsStrategy(period=20, std_dev=2.0).generate_signals(mutated)

        assert_signals_equivalent(strategy.generate_signals(mutated), expected)

    def test_repeated_calls_at_minimum_length_match_fresh_recompute(self) -> None:
        """The same-length fast path handles n == period."""
        strategy = BollingerBandsStrategy(period=4, std_dev=2.0)
        data = {"AAPL": close_only("AAPL", [10.0, 11.0, 12.0, 13.0])}

        strategy.generate_signals(data)
        expected = BollingerBandsStrategy(period=4, std_dev=2.0).generate_signals(data)

        assert_signals_equivalent(strategy.generate_signals(data), expected)

    def test_period_one_repeated_same_length_matches_fresh_recompute(self) -> None:
        """period=1 keeps NaN bands on repeated same-length calls."""
        strategy = BollingerBandsStrategy(period=1)
        data = {"AAPL": close_only("AAPL", [1.0, 2.0, 3.0])}

        strategy.generate_signals(data)
        expected = BollingerBandsStrategy(period=1).generate_signals(data)

        assert_signals_equivalent(strategy.generate_signals(data), expected)

    def test_constant_large_offset_window_has_zero_variance(self) -> None:
        """A constant window with a large offset has zero variance, not NaN.

        The stable two-pass calculation preserves that result at large offsets
        (where the old one-pass sum-of-squares formula could lose precision).
        """
        strategy = BollingerBandsStrategy(period=5)
        sma, std, last_closes, s_sum, s_sumsq = strategy._bb_last_window(pd.Series([1e12] * 10))

        assert sma == pytest.approx(1e12)
        assert std == 0.0
        assert last_closes == [1e12] * 5
        assert s_sum == pytest.approx(5e12)
        assert s_sumsq == pytest.approx(5e24)

    def test_large_offset_small_variance_uses_stable_std(self) -> None:
        """Large price offsets must not lose variance to cancellation.

        The previous one-pass sum-of-squares formula returned std=0 for a
        linearly rising window around 1e6 with 0.001 steps; the stable
        two-pass calculation must match pandas.
        """
        closes = [1_000_000.0 + i * 0.001 for i in range(25)]
        strategy = BollingerBandsStrategy(period=5)
        _, std, _, _, _ = strategy._bb_last_window(pd.Series(closes))
        expected = float(pd.Series(closes[-5:]).std())
        assert std == pytest.approx(expected, rel=1e-12, abs=1e-15)
        assert std > 0.0

    def test_large_offset_bands_match_pandas(self) -> None:
        """Strategy bands for large offsets with small moves must match pandas."""
        closes = [10_000_000.0 + i * 0.001 for i in range(40)]
        data = {"AAPL": close_only("AAPL", closes)}
        strategy = BollingerBandsStrategy(period=20, std_dev=2.0)
        signals = strategy.generate_signals(data)
        assert signals
        signal = signals[-1]
        window = pd.Series(closes[-20:])
        sma = float(window.mean())
        std = float(window.std())
        assert signal.metadata["sma"] == pytest.approx(sma, rel=1e-12)
        assert signal.metadata["upper_band"] == pytest.approx(sma + 2.0 * std, rel=1e-12)
        assert signal.metadata["lower_band"] == pytest.approx(sma - 2.0 * std, rel=1e-12)

    def test_fast_path_large_offset_matches_pandas_and_cold(self) -> None:
        """The stateful fast path must match cold recompute and pandas at large offsets.

        Repeated same-length calls take the fast path, which recomputes from the
        final window. With a large price offset and tiny moves, that path must not
        reintroduce one-pass cancellation or use stale cached sums: its last-bar
        bands must equal a fresh cold-path strategy and an independent pandas
        rolling computation, and it must produce the same signals as the cold path.
        """
        closes = [10_000_000.0 + i * 0.001 for i in range(40)]
        data = {"AAPL": close_only("AAPL", closes)}
        strategy = BollingerBandsStrategy(period=20, std_dev=2.0)

        cold = strategy.generate_signals(data)
        fast = strategy.generate_signals(data)  # fast path: same length as cached
        fresh = BollingerBandsStrategy(period=20, std_dev=2.0).generate_signals(data)

        assert cold and fast and fresh
        assert_signals_equivalent(fast, fresh)
        assert_signals_equivalent(cold, fresh)

        window = pd.Series(closes[-20:])
        sma = float(window.mean())
        std = float(window.std())
        signal = fast[-1]
        assert signal.timestamp == data["AAPL"].index[-1]
        assert signal.metadata["sma"] == pytest.approx(sma, rel=1e-12)
        assert signal.metadata["upper_band"] == pytest.approx(sma + 2.0 * std, rel=1e-12)
        assert signal.metadata["lower_band"] == pytest.approx(sma - 2.0 * std, rel=1e-12)

    def test_large_offset_window_mean_is_not_rounded_to_price_level(self) -> None:
        """The window mean must not round to a price level when the variance is tiny.

        With a large offset and a window spanning only adjacent floats, the
        naive mean can round to the upper float and inflate the variance by
        orders of magnitude. Shifting by the first close and averaging the
        exact differences must reproduce the high-precision std of the input
        floats.
        """
        base = 1_724_569_703.7273173
        upper = math.nextafter(base, math.inf)
        closes = [base] + [upper] * 20
        strategy = BollingerBandsStrategy(period=21)
        _, std, _, _, _ = strategy._bb_last_window(pd.Series(closes))
        assert std < 1e-6
        assert std == pytest.approx(float(statistics.stdev(closes)), rel=1e-12, abs=0.0)

    def test_large_offset_translation_preserves_signals(self) -> None:
        """A constant price shift must not change signals or bands (offset-adjusted).

        Regression guard for catastrophic cancellation in one-pass variance:
        with a large offset and tiny moves, the old formula collapsed the
        standard deviation to zero and flattened the bands, even though the
        strategy is translation-invariant. The fixed two-pass calculation must
        produce identical actions/strengths and bands shifted by the offset.
        """
        rng = np.random.default_rng(7)
        closes = 100.0 + np.cumsum(rng.normal(0.0, 1e-3, 80))
        offset = 1e6
        shifted = [float(price) + offset for price in closes]

        strategy = BollingerBandsStrategy(period=20, std_dev=2.0)
        base_signals = strategy.generate_signals({"AAPL": close_only("AAPL", closes)})
        shifted_signals = strategy.generate_signals({"AAPL": close_only("AAPL", shifted)})

        assert base_signals
        assert len(base_signals) == len(shifted_signals)
        for original, moved in zip(base_signals, shifted_signals):
            assert original.symbol == moved.symbol
            assert original.timestamp == moved.timestamp
            assert original.action == moved.action
            assert moved.price is not None
            assert original.price is not None
            assert moved.price == pytest.approx(original.price + offset, rel=0, abs=1e-6)
            # Strength is intentionally not compared: it divides the band offset
            # by the band level, so it is scale-dependent by construction while
            # the bands themselves are translation-invariant.
            for key in ("sma", "upper_band", "lower_band"):
                assert moved.metadata[key] == pytest.approx(
                    original.metadata[key] + offset, rel=0, abs=1e-6
                )

    def test_generate_signals_buy_touch(self) -> None:
        """Test generate_signals detects a touch of the lower Bollinger band (buy)."""
        # Five flat bars at 100 then a drop to 96 -> price touches lower band.
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, 96.0]
        data = {"AAPL": close_only("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.price == pytest.approx(96.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.49604999253712234)
        assert signal.metadata["signal_type"] == "lower_band_touch"
        assert signal.metadata["sma"] == pytest.approx(99.2)
        assert signal.metadata["lower_band"] == pytest.approx(95.62229123600034)
        assert signal.metadata["upper_band"] == pytest.approx(102.77770876399967)
        assert "crossover_type" not in signal.metadata

    def test_generate_signals_sell_touch(self) -> None:
        """Test generate_signals detects a touch of the upper Bollinger band (sell)."""
        # Five flat bars at 100 then a rise to 102 -> price touches upper band.
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, 102.0]
        data = {"AAPL": close_only("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.symbol == "AAPL"
        assert signal.action == "sell"
        assert signal.price == pytest.approx(102.0)
        assert signal.timestamp is not None
        assert signal.strength == pytest.approx(0.4981519082179563)
        assert signal.metadata["signal_type"] == "upper_band_touch"
        assert signal.metadata["sma"] == pytest.approx(100.4)
        assert signal.metadata["upper_band"] == pytest.approx(102.18885438199983)
        assert signal.metadata["lower_band"] == pytest.approx(98.61114561800018)
        assert "crossover_type" not in signal.metadata

    def test_generate_signals_no_crossover(self) -> None:
        """Test generate_signals emits nothing when price stays within the bands."""
        # Steady uptrend keeps price between the bands with no touch.
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        closes = [100.0 + i * 0.5 for i in range(10)]
        data = {"AAPL": close_only("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_flat_touches_lower_band(self) -> None:
        """Test flat data produces a single buy (price equals lower band when std=0)."""
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        data = {"AAPL": close_only("AAPL", [100.0] * 12)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.price == pytest.approx(100.0)
        assert signal.strength == pytest.approx(0.5)

    def test_generate_signals_multiple_symbols(self) -> None:
        """Test generate_signals evaluates each symbol independently."""
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        closes_buy = [100.0, 100.0, 100.0, 100.0, 100.0, 96.0]
        closes_sell = [100.0, 100.0, 100.0, 100.0, 100.0, 102.0]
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
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, float("nan")]
        data = {"AAPL": close_only("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_skips_nan_indicator(self) -> None:
        """Test generate_signals skips when an interior close is NaN (NaN band)."""
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        # A NaN inside the lookback window makes the band NaN at the last bar.
        closes = [100.0, 100.0, float("nan"), 100.0, 100.0, 100.0]
        data = {"AAPL": close_only("AAPL", closes)}
        assert strategy.generate_signals(data) == []

    def test_generate_signals_strength_calculation(self) -> None:
        """Test that signal strength is bounded 0-1."""
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, 96.0]
        data = {"AAPL": close_only("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        assert 0.0 <= signals[0].strength <= 1.0

    def test_generate_signals_with_larger_period(self) -> None:
        """Test generate_signals with the default (20, 2.0) parameters."""
        strategy = BollingerBandsStrategy()
        # 21 bars is above period=20; steady trend -> no band touch.
        closes = [100.0 + i * 0.5 for i in range(21)]
        data = {"AAPL": close_only("AAPL", closes)}
        signals = strategy.generate_signals(data)
        assert signals == []

    def test_generate_signals_missing_close_column_raises(self) -> None:
        """Test generate_signals raises KeyError when the close column is missing."""
        strategy = BollingerBandsStrategy(period=5, std_dev=2.0)
        df = pd.DataFrame(
            {"volume": [1.0] * 10},
            index=pd.date_range("2023-01-01", periods=10, freq="D"),
        )
        with pytest.raises(KeyError):
            strategy.generate_signals({"AAPL": df})


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
