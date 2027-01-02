"""Equivalence and robustness tests for KaufmanEfficiencyRatioStrategy._calculate_ker.

The numpy fast path in ``quant_trading/strategies/examples.py`` must match the
pandas reference formula

    ker = abs(close - close.shift(period)) /
          close.diff().abs().rolling(window=period).sum()

with ``path == 0`` treated as ``0`` and non-finite results treated as NaN, on
the repo's KER fixtures, degenerate inputs, and nullable/extension dtypes.
"""

from typing import Any

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import KaufmanEfficiencyRatioStrategy
from tests.test_helpers import close_only, ohlcv_from_closes

KER_KEY = "Kaufman_Efficiency_Ratio"


def _reference_ker(close: pd.Series, period: int) -> pd.Series:
    """Pandas reference implementation of the KER formula."""
    net = (close - close.shift(period)).abs()
    path = close.diff().abs().rolling(window=period).sum()
    ker = net / path
    ker = ker.mask(path == 0, 0.0)
    result: pd.Series = ker.replace([np.inf, -np.inf], np.nan)
    return result


def _assert_ker_equals_reference(
    strategy: KaufmanEfficiencyRatioStrategy, df: pd.DataFrame
) -> None:
    """Assert the fast path matches the pandas reference within atol=1e-12, rtol=0."""
    got = strategy._calculate_ker(df)
    want = _reference_ker(df["close"], strategy.period)
    assert got.index.equals(want.index)
    assert got.isna().equals(want.isna()), f"\ngot={got}\nwant={want}"
    assert np.allclose(
        got.to_numpy(dtype="float64", na_value=np.nan),
        want.to_numpy(dtype="float64", na_value=np.nan),
        atol=1e-12,
        rtol=0,
        equal_nan=True,
    )


def _normalize_signals(signals: list[Any]) -> list[tuple]:
    """Return a comparable, tolerance-friendly representation of a signal list."""
    out: list[tuple] = []
    for s in signals:
        meta = dict(s.metadata or {})
        ker = meta.pop("ker", None)
        out.append(
            (
                s.symbol,
                s.action,
                s.strength,
                s.price,
                s.timestamp,
                tuple(sorted(meta.items())),
                None if ker is None else round(float(ker), 12),
            )
        )
    return out


class TestKERReferenceEquivalence:
    """The numpy fast path must reproduce the pandas reference formula."""

    def test_monotonic_uptrend_matches_reference(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        closes = [100.0, 101.0, 102.0, 103.0, 104.0, 105.0]
        _assert_ker_equals_reference(strategy, close_only("AAPL", closes))

    def test_choppy_series_matches_reference(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=4)
        closes = [100.0, 99.0, 101.0, 98.0, 102.0, 97.0, 103.0, 96.0]
        _assert_ker_equals_reference(strategy, close_only("AAPL", closes))

    def test_flat_series_matches_reference(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        _assert_ker_equals_reference(strategy, close_only("AAPL", [5.0] * 20))

    def test_single_direction_move_matches_reference(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=5)
        closes = [100.0, 100.0, 100.0, 100.0, 100.0, 110.0]
        _assert_ker_equals_reference(strategy, close_only("AAPL", closes))

    def test_period_1_matches_reference(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=1)
        closes = [100.0, 101.0, 99.0, 102.0, 98.0]
        _assert_ker_equals_reference(strategy, close_only("AAPL", closes))

    def test_short_frame_below_period_matches_reference(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=10)
        _assert_ker_equals_reference(strategy, close_only("AAPL", [100.0 + i for i in range(5)]))

    def test_nan_inputs_match_reference(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        closes = [1.0, 2.0, 3.0, float("nan"), 5.0, 6.0, 7.0]
        _assert_ker_equals_reference(strategy, close_only("AAPL", closes))

    def test_all_nan_inputs_match_reference(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        _assert_ker_equals_reference(strategy, close_only("AAPL", [float("nan")] * 8))

    def test_inf_inputs_match_reference(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        closes = [1.0, 2.0, 3.0, float("inf"), 5.0]
        _assert_ker_equals_reference(strategy, close_only("AAPL", closes))

    def test_negative_inf_inputs_match_reference(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        closes = [1.0, 2.0, 3.0, float("-inf"), 5.0]
        _assert_ker_equals_reference(strategy, close_only("AAPL", closes))

    def test_custom_index_matches_reference(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        closes = [100.0, 101.0, 102.0, 100.0, 110.0, 108.0, 109.0]
        dates = pd.date_range(start="2023-03-10", periods=len(closes), freq="D")
        df = pd.DataFrame({"close": closes}, index=dates)
        _assert_ker_equals_reference(strategy, df)

    def test_zero_denominator_is_zero_not_nan(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        # Flat windows give path == 0 and must map to 0.0 (not NaN).
        closes = [100.0, 100.0, 100.0, 100.0, 110.0, 110.0, 110.0]
        ker = strategy._calculate_ker(close_only("AAPL", closes))
        ref = _reference_ker(close_only("AAPL", closes)["close"], 3).to_numpy(
            dtype="float64", na_value=np.nan
        )
        got_values = ker.to_numpy(dtype="float64", na_value=np.nan)
        zero_path = ref == 0.0
        assert np.any(zero_path)
        assert np.all(got_values[zero_path] == 0.0)

    def test_nullable_float64_dtype_matches_reference(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        closes = pd.array([100.0, 101.0, 102.0, 100.0, 110.0, 108.0], dtype="Float64")
        df = pd.DataFrame({"close": closes})
        _assert_ker_equals_reference(strategy, df)

    def test_nullable_with_na_matches_reference(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        closes = pd.array([100.0, None, 102.0, 100.0, 110.0, 108.0], dtype="Float64")
        df = pd.DataFrame({"close": closes})
        _assert_ker_equals_reference(strategy, df)

    def test_large_series_matches_reference(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=20)
        rng = np.random.default_rng(42)
        closes = 100.0 + np.cumsum(rng.normal(0.0, 1.0, size=252))
        _assert_ker_equals_reference(strategy, close_only("AAPL", closes.tolist()))


class TestKERSignalEquivalence:
    """generate_signals must emit identical signal lists under the fast path."""

    def test_buy_cross_signal_matches_pandas_path(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        closes = [100.0, 100.0, 100.0, 100.0, 110.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "buy"
        assert signal.metadata["signal_type"] == "ker_cross_above_entry"
        assert signal.metadata["ker"] == pytest.approx(1.0, abs=1e-12)
        assert signal.strength == 1.0

    def test_sell_cross_signal_matches_pandas_path(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        closes = [100.0, 100.0, 100.0, 110.0, 100.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        signals = strategy.generate_signals(data)
        assert len(signals) == 1
        signal = signals[0]
        assert signal.action == "sell"
        assert signal.metadata["signal_type"] == "ker_cross_below_exit"
        assert signal.metadata["ker"] == pytest.approx(0.0, abs=1e-12)

    def test_multi_symbol_identical_to_reference(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        data = {
            "AAPL": ohlcv_from_closes("AAPL", [100.0, 100.0, 100.0, 100.0, 110.0]),
            "MSFT": ohlcv_from_closes("MSFT", [100.0, 100.0, 100.0, 110.0, 100.0]),
        }
        signals = strategy.generate_signals(data)
        assert {s.symbol for s in signals} == {"AAPL", "MSFT"}
        assert {s.symbol: s.action for s in signals} == {"AAPL": "buy", "MSFT": "sell"}

    def test_no_cross_no_signal(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0] * 5)}
        assert strategy.generate_signals(data) == []

    def test_insufficient_data_no_signal(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        data = {"AAPL": ohlcv_from_closes("AAPL", [100.0, 101.0, 102.0, 103.0])}
        assert strategy.generate_signals(data) == []

    def test_nan_last_close_skipped(self) -> None:
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        df = ohlcv_from_closes(
            "AAPL",
            [100.0, 100.0, 100.0, 100.0, np.nan],
            high_factor=1.001,
            low_factor=0.999,
        )
        assert strategy.generate_signals({"AAPL": df}) == []

    def test_generate_signals_skips_when_ker_is_nan(self) -> None:
        """An internal NaN leaves the final KER undefined, so no signal fires."""
        strategy = KaufmanEfficiencyRatioStrategy(period=3)
        closes = [100.0, 100.0, 100.0, 100.0, 110.0, float("nan"), 105.0]
        data = {"AAPL": ohlcv_from_closes("AAPL", closes, high_factor=1.001, low_factor=0.999)}
        assert strategy.generate_signals(data) == []

    def test_invalid_exit_threshold_not_below_entry_raises(self) -> None:
        with pytest.raises(ValueError, match="invalid exit_threshold"):
            KaufmanEfficiencyRatioStrategy(period=3, entry_threshold=0.2, exit_threshold=0.2)
