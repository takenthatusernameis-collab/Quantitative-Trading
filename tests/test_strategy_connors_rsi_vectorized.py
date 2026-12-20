"""Equivalence tests for the vectorized Connors RSI helpers.

These tests compare the vectorized ``_calculate_streak`` and
``_calculate_percent_rank`` implementations against slow, explicitly
iterative reference implementations that mirror the pre-vectorization
semantics. Randomized trials exercise varied periods, NaNs, flat days
(ties), and sign changes to confirm the vectorization is a drop-in
replacement with identical output.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant_trading.strategies.examples import ConnorsRSIStrategy


def _reference_streak(close: pd.Series) -> list[float]:
    """Slow reference implementation of the streak calculation."""
    delta = close.diff()
    streak = [0.0] * len(close)
    current_streak = 0
    for i in range(1, len(delta)):
        if pd.isna(delta.iloc[i]):
            streak[i] = 0.0
            current_streak = 0
        elif delta.iloc[i] > 0:
            current_streak = current_streak + 1 if current_streak > 0 else 1
            streak[i] = float(current_streak)
        elif delta.iloc[i] < 0:
            current_streak = current_streak - 1 if current_streak < 0 else -1
            streak[i] = float(current_streak)
        else:
            current_streak = 0
            streak[i] = 0.0
    return streak


def _reference_percent_rank(close: pd.Series, period: int) -> list[float]:
    """Slow reference implementation of the percent rank calculation."""
    returns = close.pct_change()
    percent_rank = [float("nan")] * len(returns)
    for i in range(period, len(returns)):
        window = returns.iloc[i - period : i]
        current_return = returns.iloc[i]
        if pd.isna(current_return) or window.isna().all():
            percent_rank[i] = 50.0
        else:
            valid_window = window.dropna()
            rank = (valid_window <= current_return).sum()
            percent_rank[i] = (rank / len(valid_window)) * 100.0
    return percent_rank


def _make_closes(
    rng: np.random.Generator, length: int, nan_prob: float, tie_prob: float
) -> list[float]:
    closes: list[float] = []
    prev: float | None = None
    for _ in range(length):
        if rng.random() < nan_prob:
            closes.append(float("nan"))
            prev = None
        elif prev is None or rng.random() < tie_prob:
            # Repeat the previous close to create a flat day (delta == 0).
            closes.append(prev if prev is not None else 100.0)
            prev = closes[-1]
        else:
            step = rng.choice([-2.0, -1.0, 1.0, 2.0]) + rng.normal(0, 0.25)
            closes.append(prev + step)
            prev = closes[-1]
    return closes


class TestConnorsRSIVectorizedEquivalence:
    def test_streak_matches_reference_deterministic(self) -> None:
        strategy = ConnorsRSIStrategy(rsi_period=3, streak_period=2, rank_period=10)
        close = pd.Series([100.0, 101.0, 102.0, 103.0, 102.0, 101.0, 100.0, 99.0, 98.0, 98.0, 99.0])
        vectorized = strategy._calculate_streak(close)
        reference = _reference_streak(close)
        assert [round(v, 6) for v in vectorized.tolist()] == [round(v, 6) for v in reference]

    def test_percent_rank_matches_reference_deterministic(self) -> None:
        strategy = ConnorsRSIStrategy(rsi_period=3, streak_period=2, rank_period=5)
        close = pd.Series([100.0, 101.0, 102.0, 103.0, 104.0, 105.0, 106.0, 103.0])
        vectorized = strategy._calculate_percent_rank(close, 5)
        reference = _reference_percent_rank(close, 5)
        assert len(vectorized) == len(reference)
        for v, r in zip(vectorized.tolist(), reference):
            if np.isnan(r):
                assert np.isnan(v)
            else:
                assert abs(v - r) < 1e-9

    @pytest.mark.parametrize("seed", range(10))
    def test_streak_randomized_equivalence(self, seed: int) -> None:
        rng = np.random.default_rng(seed)
        strategy = ConnorsRSIStrategy(rsi_period=3, streak_period=2, rank_period=10)
        for _ in range(25):
            length = int(rng.integers(5, 120))
            closes = _make_closes(rng, length, nan_prob=0.08, tie_prob=0.12)
            close = pd.Series(closes)
            vectorized = strategy._calculate_streak(close)
            reference = _reference_streak(close)
            assert len(vectorized) == len(reference)
            for v, r in zip(vectorized.tolist(), reference):
                assert abs(v - r) < 1e-9, (seed, closes, v, r)

    @pytest.mark.parametrize("seed", range(10))
    def test_percent_rank_randomized_equivalence(self, seed: int) -> None:
        rng = np.random.default_rng(seed)
        strategy = ConnorsRSIStrategy(rsi_period=3, streak_period=2, rank_period=10)
        for _ in range(25):
            length = int(rng.integers(12, 150))
            closes = _make_closes(rng, length, nan_prob=0.08, tie_prob=0.12)
            close = pd.Series(closes)
            period = int(rng.integers(3, min(25, length - 1) + 1))
            vectorized = strategy._calculate_percent_rank(close, period)
            reference = _reference_percent_rank(close, period)
            assert len(vectorized) == len(reference)
            for v, r in zip(vectorized.tolist(), reference):
                if np.isnan(r):
                    assert np.isnan(v), (seed, closes, period, v)
                else:
                    assert abs(v - r) < 1e-9, (seed, closes, period, v, r)

    @pytest.mark.parametrize("seed", range(5))
    def test_crsi_randomized_equivalence(self, seed: int) -> None:
        rng = np.random.default_rng(seed)
        for _ in range(15):
            length = int(rng.integers(60, 200))
            closes = _make_closes(rng, length, nan_prob=0.05, tie_prob=0.1)
            strategy = ConnorsRSIStrategy(
                rsi_period=int(rng.integers(2, 6)),
                streak_period=int(rng.integers(2, 5)),
                rank_period=int(rng.integers(10, 60)),
                oversold=float(rng.integers(10, 30)),
                overbought=float(rng.integers(70, 95)),
            )
            close = pd.Series(closes)
            crsi_vectorized = strategy._calculate_crsi(pd.DataFrame({"close": close}))
            rsi_price = strategy._calculate_rsi(close, strategy.rsi_period)
            streak_ref = pd.Series(_reference_streak(close), index=close.index)
            rsi_streak_ref = strategy._calculate_rsi(streak_ref, strategy.streak_period)
            pr_ref = pd.Series(
                _reference_percent_rank(close, strategy.rank_period),
                index=close.index,
            )
            crsi_ref = (rsi_price + rsi_streak_ref + pr_ref) / 3.0
            np.testing.assert_allclose(
                crsi_vectorized.to_numpy(dtype=float),
                crsi_ref.to_numpy(dtype=float),
                equal_nan=True,
            )
