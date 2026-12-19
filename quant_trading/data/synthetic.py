"""Synthetic data generation for testing and offline examples.

This module generates deterministic, seeded OHLCV price data for any set of
symbols. It is primarily used for unit tests and offline demos where live
market data is unavailable, but it also powers the
:class:`~quant_trading.data.providers.DataProvider` implementation
:class:`SyntheticDataProvider`.

Examples:
    >>> from quant_trading.data.synthetic import create_synthetic_data
    >>> data = create_synthetic_data(["AAPL"], days=10, seed=42)
    >>> "AAPL" in data
    True
    >>> list(data["AAPL"].columns)
    ['open', 'high', 'low', 'close', 'volume']
    >>> len(data["AAPL"])
    10
    >>> from quant_trading.data.synthetic import create_synthetic_provider
    >>> provider = create_synthetic_provider(["AAPL"], days=5)
    >>> result = provider.fetch(["AAPL"])
    >>> result.is_success
    True
    >>> "AAPL" in result.data
    True

"""

import numbers
from datetime import datetime

import numpy as np
import pandas as pd

from quant_trading.data.providers import DataProvider, FetchResult, MarketData

DEFAULT_SEED = 42

# Fixed reference timestamp stamped on every ``MarketData`` served by
# :class:`SyntheticDataProvider`. Synthetic data is deterministic and replayable;
# using ``datetime.now()`` here would make ``FetchResult``/``MarketData`` differ
# across calls, breaking equality assertions and serialization round-trips. A
# constant keeps provider output stable for a given symbol set/window.
SYNTHETIC_FETCHED_AT = datetime(2024, 1, 1)

# Fixed reference end date used when ``create_synthetic_data`` /
# ``create_synthetic_provider`` are called without an explicit ``end_date``.
# Synthetic data is deterministic and replayable; defaulting to
# ``datetime.now()`` would make two identical calls produce different date
# indexes, breaking reproducibility for a fixed seed. A constant keeps output
# stable across calls.
DEFAULT_END_DATE = datetime(2024, 1, 1)


def _validate_synthetic_days(days: int) -> None:
    """Reject a non-positive or non-integer number of days.

    Args:
        days: Number of days to validate.

    Returns:
        None.

    Raises:
        ValueError: When ``days`` is not an integer or is below 1.

    Examples:
        >>> _validate_synthetic_days(10)
        >>> _validate_synthetic_days(1)
    """
    if isinstance(days, bool) or not isinstance(days, numbers.Integral) or days < 1:
        raise ValueError(f"invalid days: the value must be an integer of at least 1 (got {days})")


def _validate_synthetic_seed(seed: int) -> None:
    """Reject a non-integer or out-of-range random seed.

    The seed is passed straight through to ``numpy.random.seed``, which only
    accepts values in ``[0, 2**32 - 1]``; anything larger crashes late inside
    numpy instead of failing fast with a clear error.

    Args:
        seed: Random seed to validate.

    Returns:
        None.

    Raises:
        ValueError: When ``seed`` is not an integer, is negative, or is above
            ``2**32 - 1``.

    Examples:
        >>> _validate_synthetic_seed(42)
        >>> _validate_synthetic_seed(0)
        >>> _validate_synthetic_seed(None)
        >>> _validate_synthetic_seed(2**32 - 1)
        >>> _validate_synthetic_seed(2**32)
        Traceback (most recent call last):
          ...
        ValueError: invalid seed: the value must be an integer between 0 and 4294967295 (got 4294967296)
    """
    MAX_SEED = 2**32 - 1
    if seed is None:
        return
    if (
        isinstance(seed, bool)
        or not isinstance(seed, numbers.Integral)
        or not (0 <= seed <= MAX_SEED)
    ):
        raise ValueError(
            f"invalid seed: the value must be an integer between 0 and {MAX_SEED} (got {seed})"
        )


def create_synthetic_data(
    symbols: list[str],
    days: int = 100,
    seed: int = DEFAULT_SEED,
    end_date: datetime | None = None,
) -> dict[str, pd.DataFrame]:
    """Create deterministic synthetic price data (seeded random walk).

    Each symbol is generated independently as a geometric random walk with
    a small positive drift. The open/high/low columns are jittered around the
    close, and volume is drawn from a uniform range. The high and low columns
    are clamped so the full OHLC invariant holds on every row
    (``high >= max(open, close)`` and ``low <= min(open, close)``); without
    this, independent jittering can yield ``high < open`` or ``low > open``,
    which violates the assumptions of range-based indicators. A local
    ``numpy.random.RandomState`` is seeded from ``seed``, so calling this
    function twice with the same arguments produces identical output without
    mutating numpy's global random state (which would otherwise make unrelated
    code that relies on the global RNG order-dependent).

    Args:
        symbols: List of symbol names to generate.
        days: Number of days of data to generate per symbol.
        seed: Random seed for reproducibility. Defaults to 42.
        end_date: End date for the data range. Defaults to :data:`DEFAULT_END_DATE`.

    Returns:
        Dictionary mapping each symbol to a :class:`pandas.DataFrame` indexed
        by calendar day with ``open``, ``high``, ``low``, ``close``, and
        ``volume`` columns.

    Examples:
        >>> from quant_trading.data.synthetic import create_synthetic_data
        >>> data = create_synthetic_data(["AAPL"], days=5, seed=42)
        >>> "AAPL" in data
        True
        >>> len(data["AAPL"])
        5
        >>> list(data["AAPL"].columns)
        ['open', 'high', 'low', 'close', 'volume']
        >>> data2 = create_synthetic_data(["AAPL"], days=5, seed=42)
        >>> float(data["AAPL"]["close"].iloc[0]) == float(data2["AAPL"]["close"].iloc[0])
        True

    """
    _validate_synthetic_days(days)
    _validate_synthetic_seed(seed)
    rng = np.random.RandomState(seed)
    end = end_date or DEFAULT_END_DATE
    dates = pd.date_range(end=end, periods=days, freq="D")
    data = {}

    for symbol in symbols:
        returns = rng.normal(0.0005, 0.02, days)
        prices = 100 * np.exp(np.cumsum(returns))

        open_ = prices * (1 + rng.uniform(-0.005, 0.005, days))
        high = prices * (1 + rng.uniform(0, 0.01, days))
        low = prices * (1 - rng.uniform(0, 0.01, days))
        high = np.maximum(high, np.maximum(open_, prices))
        low = np.minimum(low, np.minimum(open_, prices))

        df = pd.DataFrame(
            {
                "open": open_,
                "high": high,
                "low": low,
                "close": prices,
                "volume": rng.randint(1000000, 10000000, days),
            },
            index=dates,
        )

        data[symbol] = df

    return data


class SyntheticDataProvider(DataProvider):
    """Data provider serving pre-generated synthetic data.

    Wraps a symbol-keyed mapping of :class:`pandas.DataFrame` objects (as
    produced by :func:`create_synthetic_data`) behind the
    :class:`~quant_trading.data.providers.DataProvider` interface. Symbols
    not present in the mapping are reported as missing rather than erroring.

    Attributes:
        _data: Symbol-keyed OHLCV DataFrames.
        _name: Provider identifier.

    Examples:
        >>> from quant_trading.data.synthetic import create_synthetic_provider
        >>> provider = create_synthetic_provider(["AAPL"], days=5)
        >>> provider.name
        'synthetic'
        >>> result = provider.fetch(["AAPL"])
        >>> result.is_success
        True
        >>> result = provider.fetch(["MISSING"])
        >>> result.has_missing
        True

    """

    def __init__(self, data: dict[str, pd.DataFrame], name: str = "synthetic") -> None:
        """Initialize the provider with pre-generated data.

        Args:
            data: Symbol-keyed OHLCV DataFrames to serve.
            name: Provider identifier. Defaults to ``"synthetic"``.

        Examples:
            >>> from quant_trading.data.synthetic import SyntheticDataProvider, create_synthetic_data
            >>> provider = SyntheticDataProvider(create_synthetic_data(["AAPL"], days=5, seed=42))
            >>> provider.name
            'synthetic'

        """
        self._data = data
        self._name = name

    @property
    def name(self) -> str:
        """Return the provider name.

        Returns:
            The provider identifier set at construction time.

        Examples:
            >>> from quant_trading.data.synthetic import SyntheticDataProvider, create_synthetic_data
            >>> provider = SyntheticDataProvider(create_synthetic_data(["AAPL"], days=5, seed=42), name="custom")
            >>> provider.name
            'custom'

        """
        return self._name

    def fetch(
        self,
        symbols: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
        interval: str = "1d",
    ) -> FetchResult:
        """Fetch synthetic data for the requested symbols.

        Each requested symbol is looked up in the internal data map. When the
        symbol is present, its DataFrame is filtered to the requested
        ``[start, end]`` window and wrapped in a :class:`MarketData` object.
        Unknown symbols are appended to the result's ``missing`` list.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval (ignored; synthetic data is daily).

        Returns:
            A :class:`FetchResult` with successful data and missing symbols.

        Examples:
            >>> from quant_trading.data.synthetic import create_synthetic_provider
            >>> provider = create_synthetic_provider(["AAPL"], days=5)
            >>> result = provider.fetch(["AAPL"])
            >>> result.is_success
            True
            >>> "AAPL" in result.data
            True

        """
        result = FetchResult()
        for symbol in symbols:
            if symbol in self._data:
                df = self._data[symbol]
                if start is not None:
                    df = df[df.index >= start]
                if end is not None:
                    df = df[df.index <= end]
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=SYNTHETIC_FETCHED_AT,
                )
            else:
                result.missing.append(symbol)
        return result

    def fetch_latest(self, symbols: list[str]) -> FetchResult:
        """Fetch the latest synthetic data for the requested symbols.

        Returns only the newest bar per symbol, consistent with the
        :meth:`DataProvider.fetch_latest` contract (latest bar without pulling a
        full history window) and with :class:`LazySyntheticProvider.fetch_latest`.
        The previous behaviour delegated to :meth:`fetch` with no date window and
        returned every generated bar.

        Args:
            symbols: Tickers to fetch.

        Returns:
            A :class:`FetchResult` with successful data and missing symbols.

        Examples:
            >>> from quant_trading.data.synthetic import create_synthetic_provider
            >>> provider = create_synthetic_provider(["AAPL"], days=5)
            >>> result = provider.fetch_latest(["AAPL"])
            >>> result.is_success
            True
            >>> len(result.data["AAPL"].data)
            1

        """
        result = FetchResult()
        for symbol in symbols:
            frame = self._data.get(symbol)
            if frame is None or frame.empty:
                result.missing.append(symbol)
                continue
            result.data[symbol] = MarketData(
                symbol=symbol,
                data=frame.iloc[[-1]],
                source=self.name,
                fetched_at=SYNTHETIC_FETCHED_AT,
            )
        return result


def create_synthetic_provider(
    symbols: list[str],
    days: int = 100,
    seed: int = DEFAULT_SEED,
    end_date: datetime | None = None,
) -> SyntheticDataProvider:
    """Create a :class:`SyntheticDataProvider` with freshly generated data.

    Convenience wrapper around :func:`create_synthetic_data` that returns a
    ready-to-use provider.

    Args:
        symbols: Tickers to generate data for.
        days: Number of days of data to generate per symbol.
        seed: Random seed for reproducibility. Defaults to 42.
        end_date: End date for the data range. Defaults to :data:`DEFAULT_END_DATE`.

    Returns:
        A :class:`SyntheticDataProvider` serving the generated data.

    Examples:
        >>> from quant_trading.data.synthetic import create_synthetic_provider
        >>> provider = create_synthetic_provider(["AAPL", "MSFT"], days=5)
        >>> provider.name
        'synthetic'
        >>> result = provider.fetch(["AAPL", "MSFT"])
        >>> result.is_success
        True

    """
    data = create_synthetic_data(symbols, days=days, seed=seed, end_date=end_date)
    return SyntheticDataProvider(data)


__all__ = [
    "SyntheticDataProvider",
    "create_synthetic_data",
    "create_synthetic_provider",
]
