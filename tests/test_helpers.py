"""Shared deterministic test-data generators for strategy tests.

Centralizes the OHLCV / close-only frame builders that were previously
duplicated across many per-strategy test modules. Generators default to a
fixed start date so the data they produce is deterministic across runs.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import cast

import numpy as np
import pandas as pd
import pytest
from numpy.typing import NDArray

from quant_trading.strategies.base import Signal


def _make_dates(
    periods: int,
    *,
    start: str | None = "2023-01-01",
    end: str | None = None,
    freq: str = "D",
) -> pd.DatetimeIndex:
    """Create a date range from start or end with fixed periods."""
    if end is not None and start is None:
        return pd.date_range(end=end, periods=periods, freq=freq)
    return pd.date_range(start=start or "2023-01-01", periods=periods, freq=freq)


def close_only(
    symbol: str,
    closes: Sequence[float] | np.ndarray,
    *,
    start: str | None = "2023-01-01",
    end: str | None = None,
    freq: str = "D",
) -> pd.DataFrame:
    """Build a close-only frame from a close-price series."""
    values: NDArray[np.float64] = np.asarray(closes, dtype=float)
    dates = _make_dates(len(values), start=start, end=end, freq=freq)
    return cast(
        pd.DataFrame,
        pd.DataFrame(
            {"close": values},
            index=dates,
        ),
    )


def assert_signals_equivalent(
    actual: Sequence[Signal],
    expected: Sequence[Signal],
) -> None:
    """Assert two signal lists describe the same trades.

    Floats are compared with :meth:`pytest.approx` because a fast path may
    recompute a window sum with a different floating-point summation order
    than the rolling reference implementation.
    """
    assert len(actual) == len(expected)
    for got, want in zip(actual, expected):
        assert got.symbol == want.symbol
        assert got.action == want.action
        assert got.price == pytest.approx(want.price)
        assert got.strength == pytest.approx(want.strength)
        assert got.timestamp == want.timestamp
        assert got.metadata.keys() == want.metadata.keys()
        for key, want_value in want.metadata.items():
            got_value = got.metadata[key]
            if isinstance(want_value, (float, np.floating)):
                assert got_value == pytest.approx(want_value)
            else:
                assert got_value == want_value


def ohlcv_from_closes(
    symbol: str,
    closes: Sequence[float] | np.ndarray,
    *,
    start: str | None = "2023-01-01",
    end: str | None = None,
    freq: str = "D",
    volume: float = 1_000_000.0,
    high_factor: float = 1.01,
    low_factor: float = 0.99,
    open_factor: float = 1.0,
) -> pd.DataFrame:
    """Build an OHLCV frame from a close-price series.

    By default creates high/low with small fixed percentage wicks around close.
    Open equals close by default (open_factor=1.0).
    """
    values: NDArray[np.float64] = np.asarray(closes, dtype=float)
    days = len(values)
    dates = _make_dates(days, start=start, end=end, freq=freq)
    return cast(
        pd.DataFrame,
        pd.DataFrame(
            {
                "open": values * open_factor,
                "high": values * high_factor,
                "low": values * low_factor,
                "close": values,
                "volume": (
                    np.asarray(volume, dtype=float)
                    if not isinstance(volume, (int, float, np.integer, np.floating))
                    else np.full(days, volume)
                ),
            },
            index=dates,
        ),
    )


def ohlcv_from_closes_absolute(
    symbol: str,
    closes: Sequence[float] | np.ndarray,
    *,
    start: str | None = "2023-01-01",
    end: str | None = None,
    freq: str = "D",
    volume: float = 1_000_000.0,
    high_offset: float = 1.0,
    low_offset: float = 1.0,
    open_factor: float = 1.0,
) -> pd.DataFrame:
    """Build an OHLCV frame from a close-price series using absolute offsets.

    Unlike ohlcv_from_closes which uses multiplicative factors, this uses
    additive offsets for high/low (e.g., high = close + high_offset).
    Open equals close by default (open_factor=1.0).
    """
    values: NDArray[np.float64] = np.asarray(closes, dtype=float)
    days = len(values)
    dates = _make_dates(days, start=start, end=end, freq=freq)
    return cast(
        pd.DataFrame,
        pd.DataFrame(
            {
                "open": values * open_factor,
                "high": values + high_offset,
                "low": values - low_offset,
                "close": values,
                "volume": (
                    np.asarray(volume, dtype=float)
                    if not isinstance(volume, (int, float, np.integer, np.floating))
                    else np.full(days, volume)
                ),
            },
            index=dates,
        ),
    )


def flat_data(
    symbol: str,
    days: int = 50,
    price: float = 100.0,
    *,
    start: str | None = "2023-01-01",
    end: str | None = None,
    freq: str = "D",
    volume: float = 1_000_000.0,
) -> pd.DataFrame:
    """Create flat price data (no variation)."""
    dates = _make_dates(days, start=start, end=end, freq=freq)
    fill: NDArray[np.float64] = np.full(days, price)
    return cast(
        pd.DataFrame,
        pd.DataFrame(
            {
                "open": fill,
                "high": fill,
                "low": fill,
                "close": fill,
                "volume": (
                    np.asarray(volume, dtype=float)
                    if not isinstance(volume, (int, float, np.integer, np.floating))
                    else np.full(days, volume)
                ),
            },
            index=dates,
        ),
    )


def ohlcv_with_volume(
    symbol: str,
    closes: Sequence[float] | np.ndarray,
    volumes: Sequence[float] | np.ndarray,
    *,
    start: str | None = "2023-01-01",
    end: str | None = None,
    freq: str = "D",
    high_factor: float = 1.0,
    low_factor: float = 1.0,
    open_factor: float = 1.0,
) -> pd.DataFrame:
    """Build an OHLCV frame from close-price and volume series.

    By default high=low=close (no wicks). Use high_factor/low_factor to
    add multiplicative wicks (e.g., high_factor=1.01 means high=close*1.01).
    Open equals close by default (open_factor=1.0).
    """
    close_vals: NDArray[np.float64] = np.asarray(closes, dtype=float)
    vol_vals: NDArray[np.float64] = np.asarray(volumes, dtype=float)
    assert len(close_vals) == len(vol_vals), "closes and volumes must have same length"
    days = len(close_vals)
    dates = _make_dates(days, start=start, end=end, freq=freq)
    return cast(
        pd.DataFrame,
        pd.DataFrame(
            {
                "open": close_vals * open_factor,
                "high": close_vals * high_factor,
                "low": close_vals * low_factor,
                "close": close_vals,
                "volume": vol_vals,
            },
            index=dates,
        ),
    )


def ohlcv_with_volume_absolute(
    symbol: str,
    closes: Sequence[float] | np.ndarray,
    volumes: Sequence[float] | np.ndarray,
    *,
    start: str | None = "2023-01-01",
    end: str | None = None,
    freq: str = "D",
    high_offset: float = 0.0,
    low_offset: float = 0.0,
    open_factor: float = 1.0,
) -> pd.DataFrame:
    """Build an OHLCV frame from close-price and volume series using absolute offsets.

    By default high=low=close. Use high_offset/low_offset to add additive wicks
    (e.g., high_offset=1.0 means high=close+1.0).
    Open equals close by default (open_factor=1.0).
    """
    close_vals: NDArray[np.float64] = np.asarray(closes, dtype=float)
    vol_vals: NDArray[np.float64] = np.asarray(volumes, dtype=float)
    assert len(close_vals) == len(vol_vals), "closes and volumes must have same length"
    days = len(close_vals)
    dates = _make_dates(days, start=start, end=end, freq=freq)
    return cast(
        pd.DataFrame,
        pd.DataFrame(
            {
                "open": close_vals * open_factor,
                "high": close_vals + high_offset,
                "low": close_vals - low_offset,
                "close": close_vals,
                "volume": vol_vals,
            },
            index=dates,
        ),
    )


def hlcv_from_data(
    symbol: str,
    high: Sequence[float] | np.ndarray,
    low: Sequence[float] | np.ndarray,
    close: Sequence[float] | np.ndarray,
    volumes: Sequence[float] | np.ndarray | None = None,
    *,
    start: str | None = "2023-01-01",
    end: str | None = None,
    freq: str = "D",
    volume: float = 1_000_000.0,
) -> pd.DataFrame:
    """Build a frame with high, low, close, and optional volume (open=close).

    Useful for indicators that only need high/low/close (e.g., Vortex, CVI).
    """
    high_vals: NDArray[np.float64] = np.asarray(high, dtype=float)
    low_vals: NDArray[np.float64] = np.asarray(low, dtype=float)
    close_vals: NDArray[np.float64] = np.asarray(close, dtype=float)
    days = len(close_vals)
    assert len(high_vals) == days and len(low_vals) == days, "high/low/close must have same length"
    dates = _make_dates(days, start=start, end=end, freq=freq)
    data = {
        "open": close_vals,
        "high": high_vals,
        "low": low_vals,
        "close": close_vals,
    }
    if volumes is not None:
        vol_vals: NDArray[np.float64] = np.asarray(volumes, dtype=float)
        assert len(vol_vals) == days, "volumes must have same length as close"
        data["volume"] = vol_vals
    else:
        data["volume"] = np.full(days, volume)
    return cast(pd.DataFrame, pd.DataFrame(data, index=dates))


def hlc_from_data(
    symbol: str,
    high: Sequence[float] | np.ndarray,
    low: Sequence[float] | np.ndarray,
    close: Sequence[float] | np.ndarray,
    *,
    start: str | None = "2023-01-01",
    end: str | None = None,
    freq: str = "D",
) -> pd.DataFrame:
    """Build a frame with only high, low, close (open=close, no volume)."""
    high_vals: NDArray[np.float64] = np.asarray(high, dtype=float)
    low_vals: NDArray[np.float64] = np.asarray(low, dtype=float)
    close_vals: NDArray[np.float64] = np.asarray(close, dtype=float)
    days = len(close_vals)
    assert len(high_vals) == days and len(low_vals) == days, "high/low/close must have same length"
    dates = _make_dates(days, start=start, end=end, freq=freq)
    return cast(
        pd.DataFrame,
        pd.DataFrame(
            {
                "open": close_vals,
                "high": high_vals,
                "low": low_vals,
                "close": close_vals,
            },
            index=dates,
        ),
    )


def close_volume_from_data(
    symbol: str,
    close: Sequence[float] | np.ndarray,
    volume: Sequence[float] | np.ndarray,
    *,
    start: str | None = "2023-01-01",
    end: str | None = None,
    freq: str = "D",
) -> pd.DataFrame:
    """Build a frame with only close and volume (open=close, high=low=close)."""
    close_vals: NDArray[np.float64] = np.asarray(close, dtype=float)
    vol_vals: NDArray[np.float64] = np.asarray(volume, dtype=float)
    days = len(close_vals)
    assert len(vol_vals) == days, "close and volume must have same length"
    dates = _make_dates(days, start=start, end=end, freq=freq)
    return cast(
        pd.DataFrame,
        pd.DataFrame(
            {
                "open": close_vals,
                "high": close_vals,
                "low": close_vals,
                "close": close_vals,
                "volume": vol_vals,
            },
            index=dates,
        ),
    )


def ohlc_from_data(
    symbol: str,
    open_: Sequence[float] | np.ndarray,
    high: Sequence[float] | np.ndarray,
    low: Sequence[float] | np.ndarray,
    close: Sequence[float] | np.ndarray,
    *,
    start: str | None = "2023-01-01",
    end: str | None = None,
    freq: str = "D",
    volume: float | Sequence[float] | np.ndarray = 1_000_000.0,
) -> pd.DataFrame:
    """Build a frame with open, high, low, close and optional volume."""
    open_vals: NDArray[np.float64] = np.asarray(open_, dtype=float)
    high_vals: NDArray[np.float64] = np.asarray(high, dtype=float)
    low_vals: NDArray[np.float64] = np.asarray(low, dtype=float)
    close_vals: NDArray[np.float64] = np.asarray(close, dtype=float)
    days = len(close_vals)
    assert (
        len(open_vals) == days and len(high_vals) == days and len(low_vals) == days
    ), "all series must have same length"
    dates = _make_dates(days, start=start, end=end, freq=freq)
    return cast(
        pd.DataFrame,
        pd.DataFrame(
            {
                "open": open_vals,
                "high": high_vals,
                "low": low_vals,
                "close": close_vals,
                "volume": (
                    np.asarray(volume, dtype=float)
                    if not isinstance(volume, (int, float, np.integer, np.floating))
                    else np.full(days, volume)
                ),
            },
            index=dates,
        ),
    )
