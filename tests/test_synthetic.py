"""Deterministic tests for synthetic data generation.

Covers :func:`quant_trading.data.synthetic.create_synthetic_data` and
:class:`quant_trading.data.synthetic.SyntheticDataProvider`.
"""

from datetime import datetime
from typing import cast

import numpy as np
import pandas as pd

from quant_trading.data.synthetic import (
    DEFAULT_END_DATE,
    DEFAULT_SEED,
    SYNTHETIC_FETCHED_AT,
    SyntheticDataProvider,
    create_synthetic_data,
    create_synthetic_provider,
)


def test_create_synthetic_data_structure() -> None:
    """Returned frames have OHLCV columns, a DatetimeIndex, and the requested length."""
    data = create_synthetic_data(["AAPL"], days=10, seed=DEFAULT_SEED)

    assert set(data.keys()) == {"AAPL"}
    df = data["AAPL"]
    assert isinstance(df.index, pd.DatetimeIndex)
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]
    assert len(df) == 10
    assert df.index.freqstr == "D"


def test_create_synthetic_data_is_reproducible() -> None:
    """Same arguments produce byte-identical output."""
    end = datetime(2026, 6, 1)
    first = create_synthetic_data(["AAPL", "MSFT"], days=25, seed=7, end_date=end)
    second = create_synthetic_data(["AAPL", "MSFT"], days=25, seed=7, end_date=end)

    for symbol in first:
        pd.testing.assert_frame_equal(first[symbol], second[symbol])


def test_create_synthetic_data_default_end_date_is_deterministic() -> None:
    """Identical calls without ``end_date`` produce identical frames, indexes included.

    The default end date must be fixed, not ``datetime.now()``, so two calls with
    the same seed yield the same date index as well as the same prices.
    """
    first = create_synthetic_data(["AAPL", "MSFT"], days=25, seed=7)
    second = create_synthetic_data(["AAPL", "MSFT"], days=25, seed=7)

    for symbol in first:
        pd.testing.assert_frame_equal(first[symbol], second[symbol])


def test_create_synthetic_data_default_end_date_is_fixed() -> None:
    """The default end date is a fixed reference, never the wall clock."""
    data = create_synthetic_data(["AAPL"], days=10, seed=1)
    assert data["AAPL"].index.max() <= pd.Timestamp(DEFAULT_END_DATE)


def test_create_synthetic_data_seed_changes_output() -> None:
    """Different seeds produce different close series."""
    first = create_synthetic_data(["AAPL"], days=50, seed=1)["AAPL"]["close"]
    second = create_synthetic_data(["AAPL"], days=50, seed=2)["AAPL"]["close"]

    assert not first.equals(second)


def test_create_synthetic_data_leaves_global_rng_untouched() -> None:
    """Generation must not mutate numpy's global random state.

    The generator seeds a local ``RandomState`` rather than the legacy global
    RNG, so unrelated code that relies on ``np.random`` keeps its stream. This
    guards against order-dependent non-determinism where generating synthetic
    data would silently reseed the process-wide RNG.
    """
    np.random.seed(1234)
    expected = np.random.random(4)

    np.random.seed(1234)
    create_synthetic_data(["AAPL", "MSFT"], days=15, seed=99)
    actual = np.random.random(4)

    np.testing.assert_array_equal(actual, expected)


def test_create_synthetic_data_ohlc_invariants() -> None:
    """Full OHLC invariant holds on every row; volume is positive and bounded.

    Checks ``low <= min(open, close)`` and ``high >= max(open, close)`` in
    addition to ``low <= close <= high``. Independent jittering of open/high/low
    around the close can otherwise produce ``high < open`` or ``low > open``,
    which breaks range-based indicators.
    """
    data = create_synthetic_data(["AAPL", "MSFT"], days=30, seed=3)

    for df in data.values():
        assert (df["low"] <= df["close"]).all()
        assert (df["close"] <= df["high"]).all()
        assert (df["high"] >= df[["open", "close"]].max(axis=1)).all()
        assert (df["low"] <= df[["open", "close"]].min(axis=1)).all()
        assert (df["volume"] > 0).all()
        assert (df["volume"] <= 10_000_000).all()


def test_create_synthetic_data_end_date_window() -> None:
    """end_date bounds the generated range; last index <= end_date."""
    end = datetime(2026, 1, 15)
    data = create_synthetic_data(["AAPL"], days=40, seed=42, end_date=end)

    df = data["AAPL"]
    assert df.index.max() <= pd.Timestamp(end)
    assert len(df) == 40


def test_create_synthetic_provider_fetch_window() -> None:
    """Provider.fetch filters by start/end window."""
    data = create_synthetic_data(["AAPL"], days=30, seed=11, end_date=datetime(2026, 2, 1))
    provider = SyntheticDataProvider(data)

    start = datetime(2026, 1, 10)
    end = datetime(2026, 1, 20)
    result = provider.fetch(["AAPL"], start=start, end=end)

    assert "AAPL" in result.data
    assert not result.missing
    df = result.data["AAPL"].data
    assert df.index.min() >= pd.Timestamp(start)
    assert df.index.max() <= pd.Timestamp(end)


def test_create_synthetic_provider_missing_symbol() -> None:
    """Unknown symbols are reported missing and data stays empty."""
    provider = SyntheticDataProvider(create_synthetic_data(["AAPL"], days=10, seed=1))
    result = provider.fetch(["UNKNOWN", "AAPL"])

    assert "UNKNOWN" in result.missing
    assert "AAPL" in result.data
    assert not result.is_success


def test_create_synthetic_provider_convenience_wrapper() -> None:
    """create_synthetic_provider builds a usable provider with the default name."""
    provider = create_synthetic_provider(["AAPL", "MSFT"], days=20, seed=99)

    assert provider.name == "synthetic"
    result = provider.fetch(["AAPL", "MSFT"])
    assert "AAPL" in result.data
    assert "MSFT" in result.data
    assert not result.missing
    assert not result.errors


def test_synthetic_provider_fetch_latest() -> None:
    """fetch_latest returns only the newest bar per symbol (not the full window)."""
    provider = create_synthetic_provider(["AAPL"], days=10)
    result = provider.fetch_latest(["AAPL"])
    assert result.is_success
    assert "AAPL" in result.data
    assert not result.missing
    assert not result.errors
    frame = result.data["AAPL"].data
    assert len(frame) == 1
    assert frame.index[0] == provider._data["AAPL"].index[-1]


def test_synthetic_provider_fetch_latest_multiple_symbols() -> None:
    """fetch_latest returns the newest bar for each requested symbol."""
    provider = create_synthetic_provider(["AAPL", "MSFT"], days=10, seed=7)
    result = provider.fetch_latest(["AAPL", "MSFT"])
    assert result.is_success
    assert set(result.data) == {"AAPL", "MSFT"}
    assert not result.missing
    assert len(result.data["AAPL"].data) == 1
    assert len(result.data["MSFT"].data) == 1


def test_synthetic_provider_fetch_latest_unknown_symbol_missing() -> None:
    """fetch_latest reports symbols with no data as missing instead of erroring."""
    provider = create_synthetic_provider(["AAPL"], days=10)
    result = provider.fetch_latest(["AAPL", "UNKNOWN"])
    assert not result.errors
    assert "AAPL" in result.data
    assert len(result.data["AAPL"].data) == 1
    assert "UNKNOWN" in result.missing
    # A partially-complete fetch is not a full success (missing is non-empty).
    assert not result.is_success


def test_synthetic_provider_fetch_is_deterministic() -> None:
    """Repeated fetches produce identical results, including fetched_at."""
    provider = create_synthetic_provider(["AAPL", "MSFT"], days=20, seed=5)
    first = provider.fetch(["AAPL", "MSFT"])
    second = provider.fetch(["AAPL", "MSFT"])
    assert first.to_dict() == second.to_dict()
    for md in first.data.values():
        assert md.fetched_at == SYNTHETIC_FETCHED_AT


def test_default_seed_constant() -> None:
    """DEFAULT_SEED is the documented default of 42."""
    assert DEFAULT_SEED == 42


def test_create_synthetic_data_rejects_invalid_days() -> None:
    """Zero, negative, and non-integer days raise a clear ValueError."""
    for days in (0, -1, -5, 1.5, "10", True, None):
        try:
            create_synthetic_data(["AAPL"], days=cast(int, days))
        except ValueError:
            continue
        raise AssertionError(f"days={days!r} did not raise ValueError")


def test_create_synthetic_data_accepts_valid_days() -> None:
    """Positive integer days construct without error."""
    data = create_synthetic_data(["AAPL"], days=1, seed=1)
    assert len(data["AAPL"]) == 1


def test_create_synthetic_data_rejects_invalid_seed() -> None:
    """Negative, non-integer, and out-of-range seeds raise a clear ValueError."""
    for seed in (-1, -5, 1.5, "42", True, 2**32, 2**32 + 5, 10**10):
        try:
            create_synthetic_data(["AAPL"], days=5, seed=cast(int, seed))
        except ValueError:
            continue
        raise AssertionError(f"seed={seed!r} did not raise ValueError")


def test_create_synthetic_data_accepts_valid_seed_boundary() -> None:
    """Zero and the largest valid seed (2**32 - 1) construct without error."""
    for seed in (0, 2**32 - 1):
        data = create_synthetic_data(["AAPL"], days=5, seed=seed)
        assert len(data["AAPL"]) == 5


def test_create_synthetic_provider_rejects_invalid_days() -> None:
    """The convenience wrapper propagates the days validation."""
    try:
        create_synthetic_provider(["AAPL"], days=0)
    except ValueError:
        return
    raise AssertionError("days=0 did not raise ValueError")


def test_synthetic_provider_fetch_accepts_any_interval() -> None:
    """fetch accepts interval strings and returns unchanged daily data.

    Synthetic data is daily only; ``interval`` is accepted for API compatibility
    but ignored (synthetic.SyntheticDataProvider.fetch documents this). No
    interval triggers resampling, an error, or a missing symbol, and the
    returned frames are identical to the default ``1d`` fetch.
    """
    provider = create_synthetic_provider(["AAPL", "MSFT"], days=20, seed=3)
    baseline = provider.fetch(["AAPL", "MSFT"])
    intervals = ("1d", "1h", "5m", "15m", "1wk", "monthly_adjusted", "quote", "fx_daily")
    for interval in intervals:
        result = provider.fetch(["AAPL", "MSFT"], interval=interval)
        assert result.is_success
        assert not result.missing
        assert not result.errors
        assert set(result.data) == {"AAPL", "MSFT"}
        for symbol in ("AAPL", "MSFT"):
            pd.testing.assert_frame_equal(result.data[symbol].data, baseline.data[symbol].data)


def test_synthetic_provider_fetch_interval_with_window() -> None:
    """start/end filtering still applies when an interval is supplied."""
    data = create_synthetic_data(["AAPL"], days=30, seed=11, end_date=datetime(2026, 2, 1))
    provider = SyntheticDataProvider(data)
    start = datetime(2026, 1, 10)
    end = datetime(2026, 1, 20)
    result = provider.fetch(["AAPL"], start=start, end=end, interval="1h")

    assert result.is_success
    assert not result.missing
    df = result.data["AAPL"].data
    assert df.index.min() >= pd.Timestamp(start)
    assert df.index.max() <= pd.Timestamp(end)
