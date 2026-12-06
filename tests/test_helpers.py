"""Shared deterministic test-data generators for strategy tests.

Centralizes the OHLCV / close-only frame builders that were previously
duplicated across many per-strategy test modules. Generators default to a
fixed start date so the data they produce is deterministic across runs.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def close_only(
    symbol: str,
    closes: list[float] | np.ndarray,
    *,
    start: str = "2023-01-01",
    freq: str = "D",
) -> pd.DataFrame:
    """Build a close-only frame from a close-price series."""
    values = np.asarray(closes, dtype=float)
    dates = pd.date_range(start=start, periods=len(values), freq=freq)
    return pd.DataFrame(  # type: ignore[no-any-return]
        {"close": values},
        index=dates,
    )


def ohlcv_from_closes(
    symbol: str,
    closes: list[float] | np.ndarray,
    *,
    start: str = "2023-01-01",
    freq: str = "D",
    volume: float = 1_000_000.0,
    high_factor: float = 1.01,
    low_factor: float = 0.99,
) -> pd.DataFrame:
    """Build an OHLCV frame from a close-price series.

    By default creates high/low with small fixed percentage wicks around close.
    Open equals close by default.
    """
    values = np.asarray(closes, dtype=float)
    days = len(values)
    dates = pd.date_range(start=start, periods=days, freq=freq)
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": values,
            "high": values * high_factor,
            "low": values * low_factor,
            "close": values,
            "volume": np.full(days, volume),
        },
        index=dates,
    )


def ohlcv_from_closes_absolute(
    symbol: str,
    closes: list[float] | np.ndarray,
    *,
    start: str = "2023-01-01",
    freq: str = "D",
    volume: float = 1_000_000.0,
    high_offset: float = 1.0,
    low_offset: float = 1.0,
) -> pd.DataFrame:
    """Build an OHLCV frame from a close-price series using absolute offsets.

    Unlike ohlcv_from_closes which uses multiplicative factors, this uses
    additive offsets for high/low (e.g., high = close + high_offset).
    Open equals close by default.
    """
    values = np.asarray(closes, dtype=float)
    days = len(values)
    dates = pd.date_range(start=start, periods=days, freq=freq)
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": values,
            "high": values + high_offset,
            "low": values - low_offset,
            "close": values,
            "volume": np.full(days, volume),
        },
        index=dates,
    )


def flat_data(
    symbol: str,
    days: int = 50,
    price: float = 100.0,
    *,
    start: str = "2023-01-01",
    freq: str = "D",
    volume: float = 1_000_000.0,
) -> pd.DataFrame:
    """Create flat price data (no variation)."""
    dates = pd.date_range(start=start, periods=days, freq=freq)
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": np.full(days, price),
            "high": np.full(days, price),
            "low": np.full(days, price),
            "close": np.full(days, price),
            "volume": np.full(days, volume),
        },
        index=dates,
    )


def ohlcv_with_volume(
    symbol: str,
    closes: list[float] | np.ndarray,
    volumes: list[float] | np.ndarray,
    *,
    start: str = "2023-01-01",
    freq: str = "D",
    high_factor: float = 1.0,
    low_factor: float = 1.0,
) -> pd.DataFrame:
    """Build an OHLCV frame from close-price and volume series.

    By default high=low=close (no wicks). Use high_factor/low_factor to
    add multiplicative wicks (e.g., high_factor=1.01 means high=close*1.01).
    Open equals close by default.
    """
    close_vals = np.asarray(closes, dtype=float)
    vol_vals = np.asarray(volumes, dtype=float)
    assert len(close_vals) == len(vol_vals), "closes and volumes must have same length"
    days = len(close_vals)
    dates = pd.date_range(start=start, periods=days, freq=freq)
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": close_vals,
            "high": close_vals * high_factor,
            "low": close_vals * low_factor,
            "close": close_vals,
            "volume": vol_vals,
        },
        index=dates,
    )


def ohlcv_with_volume_absolute(
    symbol: str,
    closes: list[float] | np.ndarray,
    volumes: list[float] | np.ndarray,
    *,
    start: str = "2023-01-01",
    freq: str = "D",
    high_offset: float = 0.0,
    low_offset: float = 0.0,
) -> pd.DataFrame:
    """Build an OHLCV frame from close-price and volume series using absolute offsets.

    By default high=low=close. Use high_offset/low_offset to add additive wicks
    (e.g., high_offset=1.0 means high=close+1.0).
    Open equals close by default.
    """
    close_vals = np.asarray(closes, dtype=float)
    vol_vals = np.asarray(volumes, dtype=float)
    assert len(close_vals) == len(vol_vals), "closes and volumes must have same length"
    days = len(close_vals)
    dates = pd.date_range(start=start, periods=days, freq=freq)
    return pd.DataFrame(  # type: ignore[no-any-return]
        {
            "open": close_vals,
            "high": close_vals + high_offset,
            "low": close_vals - low_offset,
            "close": close_vals,
            "volume": vol_vals,
        },
        index=dates,
    )
