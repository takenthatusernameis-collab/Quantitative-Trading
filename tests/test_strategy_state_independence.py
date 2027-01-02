"""Regression: every registered strategy must be a pure function of its input.

Signals must not depend on history a strategy was previously fed. A strategy
that caches the previous series and assumes a shorter input is that series minus
one bar (or that a same-length input is an in-place replacement) will diverge
from a fresh computation. This locks in the history-independent behaviour that
the MovingAverageCrossover/BollingerBands incremental ``n-1`` branches violated.

For each seed and strategy the test checks:

1. after processing the full series, a shorter series matches a fresh
   computation on that shorter series (no incremental ``n-1`` assumption);
2. after processing a shorter series, the full series (one appended bar) matches
   a fresh computation on the extended series;
3. after processing a prefix, a same-length series with one bar perturbed matches
   a fresh computation on the perturbed series.
"""

import hashlib

import numpy as np
import pandas as pd
import pytest

from quant_trading.data.synthetic import create_synthetic_data
from quant_trading.strategies.base import Signal
from quant_trading.strategies.factory import create_strategy, get_registry

SEEDS = range(8)
REPLACEMENT_TRIALS = 6
OHLCV_COLUMNS = ("open", "high", "low", "close", "volume")


def _rows(signals: list[Signal]) -> list[tuple]:
    """Return a comparable, hashable representation of a signal list."""
    return [
        (
            signal.symbol,
            signal.action,
            signal.strength,
            None if signal.price is None else float(signal.price),
            tuple(sorted((key, str(value)) for key, value in (signal.metadata or {}).items())),
        )
        for signal in signals
    ]


def _fresh(key: str, df: pd.DataFrame) -> list[Signal]:
    return create_strategy(key).generate_signals({"AAA": df})


def _assert_same(key: str, actual: list[Signal], expected: list[Signal], context: str) -> None:
    assert _rows(actual) == _rows(
        expected
    ), f"{key}: {context}\nactual={_rows(actual)}\nexpected={_rows(expected)}"


def _key_seed(key: str) -> int:
    digest = hashlib.sha256(key.encode()).digest()
    return int.from_bytes(digest[:4], "big")


def _perturb(df: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """Return a copy of a prefix with one OHLCV value scaled by 0.5x-2x."""
    k = int(rng.integers(max(20, len(df) // 2), len(df) + 1))
    modified = df.iloc[:k].copy()
    modified = modified.astype({column: float for column in modified.columns})
    column = rng.choice(OHLCV_COLUMNS)
    row = int(rng.integers(0, k))
    values = modified[column].to_numpy(dtype=float).copy()
    values[row] = rng.uniform(0.5, 2.0) * values[row]
    modified[column] = values
    result: pd.DataFrame = modified
    return result


def _check_history_independence(key: str, df: pd.DataFrame) -> None:
    short = df.iloc[:-1]

    stateful = create_strategy(key)
    stateful.generate_signals({"AAA": df})
    _assert_same(
        key, stateful.generate_signals({"AAA": short}), _fresh(key, short), "full -> shorter"
    )

    stateful = create_strategy(key)
    stateful.generate_signals({"AAA": short})
    _assert_same(
        key, stateful.generate_signals({"AAA": df}), _fresh(key, df), "shorter -> appended"
    )

    rng = np.random.default_rng(_key_seed(key))
    for trial in range(REPLACEMENT_TRIALS):
        modified = _perturb(df, rng)
        stateful = create_strategy(key)
        stateful.generate_signals({"AAA": df.iloc[: len(modified)]})
        _assert_same(
            key,
            stateful.generate_signals({"AAA": modified}),
            _fresh(key, modified),
            f"same-length replacement trial {trial}",
        )


@pytest.mark.parametrize("seed", SEEDS)
def test_all_strategies_are_history_independent(seed: int) -> None:
    df = create_synthetic_data(["AAA"], days=220, seed=seed)["AAA"]
    failures: list[str] = []
    for key in get_registry().primary_keys():
        try:
            _check_history_independence(key, df)
        except AssertionError as exc:
            failures.append(str(exc))
    assert not failures, "\n".join(failures)
