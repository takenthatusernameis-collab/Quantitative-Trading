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
    """Build an OHLCV frame from a close-price series."""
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
