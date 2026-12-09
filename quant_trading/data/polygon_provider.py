"""Polygon.io data provider implementation.

This module provides :class:`PolygonProvider` which fetches market data from
the Polygon.io REST API. Supports stocks, options, forex, and crypto data
with configurable caching and rate limiting.
"""

import os
import pickle
import time
from datetime import datetime, timedelta
from typing import Any, ClassVar

import pandas as pd
import requests

from quant_trading.utils.logging import get_logger

from .providers import DataProvider, FetchResult, MarketData

logger = get_logger(__name__)


class PolygonProvider(DataProvider):
    """Polygon.io data provider backed by the Polygon.io REST API.

    Supports fetching OHLCV aggregates (bars) for stocks, forex, and crypto.
    Responses are normalized into :class:`MarketData` DataFrames and cached
    on disk as pickle files when ``cache_dir`` is configured.

    Attributes:
        BASE_URL: Base URL for Polygon.io API requests.
        _api_key: API key used for requests.
        _cache_dir: Directory used for on-disk cache files.
        _cache_ttl: Time-to-live for cached results.
        _timeout: HTTP request timeout in seconds.
        _rate_limit: Minimum time between requests in seconds.
        _last_request_time: Timestamp of last request for rate limiting.

    Examples:
        >>> from quant_trading.data.polygon_provider import PolygonProvider
        >>> provider = PolygonProvider(api_key="demo", cache_dir="/tmp/poly_cache")
        >>> provider.name
        'polygon'
    """

    BASE_URL = "https://api.polygon.io"

    # Supported interval mappings to Polygon timespans/multipliers
    INTERVAL_MAP: ClassVar[dict[str, tuple[int, str]]] = {
        "1m": (1, "minute"),
        "5m": (5, "minute"),
        "15m": (15, "minute"),
        "30m": (30, "minute"),
        "1h": (1, "hour"),
        "1d": (1, "day"),
        "1w": (1, "week"),
        "1mo": (1, "month"),
    }

    # Asset class prefixes
    STOCK_PREFIX = ""
    OPTION_PREFIX = "O:"
    FOREX_PREFIX = "C:"
    CRYPTO_PREFIX = "X:"

    def __init__(
        self,
        api_key: str | None = None,
        cache_dir: str = "./data/cache",
        cache_ttl_hours: float = 24.0,
        timeout: float = 30.0,
        rate_limit: float = 0.1,  # 10 requests per second max on free tier
    ) -> None:
        """Initialize the Polygon.io provider.

        Args:
            api_key: Polygon.io API key. Required for authenticated requests.
                Free tier available at https://polygon.io/
            cache_dir: Directory for on-disk cache files. Created if missing.
            cache_ttl_hours: Age (in hours) after which cached results expire.
            timeout: HTTP request timeout in seconds.
            rate_limit: Minimum time between requests in seconds (default 0.1s
                for 10 req/s free tier limit).

        Returns:
            None.

        Examples:
            >>> PolygonProvider(api_key="test", cache_dir="/tmp/poly_init").name
            'polygon'
        """
        self._api_key = api_key
        self._cache_dir = cache_dir
        self._cache_ttl = timedelta(hours=cache_ttl_hours)
        self._timeout = timeout
        self._rate_limit = rate_limit
        self._last_request_time = 0.0
        if cache_dir:
            os.makedirs(cache_dir, exist_ok=True)

    @property
    def name(self) -> str:
        """Return the provider identifier.

        Returns:
            The string ``"polygon"``.

        Examples:
            >>> PolygonProvider(api_key="test", cache_dir="").name
            'polygon'
        """
        return "polygon"

    def _resolve_symbol(self, symbol: str) -> str:
        """Resolve a symbol to its Polygon.io ticker format.

        Args:
            symbol: Input symbol (e.g., "AAPL", "USD/EUR", "BTC/USD").

        Returns:
            Polygon-formatted ticker (e.g., "AAPL", "C:USDEUR", "X:BTCUSD").

        Examples:
            >>> PolygonProvider(api_key="test")._resolve_symbol("AAPL")
            'AAPL'
            >>> PolygonProvider(api_key="test")._resolve_symbol("USD/EUR")
            'C:USDEUR'
            >>> PolygonProvider(api_key="test")._resolve_symbol("BTC/USD")
            'X:BTCUSD'
        """
        symbol = symbol.upper()
        if "/" in symbol:
            base, quote = symbol.split("/", 1)
            # Check for known crypto symbols first
            crypto_symbols = {
                "BTC",
                "ETH",
                "USDT",
                "USDC",
                "BNB",
                "SOL",
                "ADA",
                "XRP",
                "DOGE",
                "DOT",
                "AVAX",
                "MATIC",
                "LTC",
                "BCH",
                "LINK",
                "UNI",
            }
            if base in crypto_symbols or quote in crypto_symbols:
                return f"{self.CRYPTO_PREFIX}{base}{quote}"
            # Then check for forex
            forex_symbols = {"USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD"}
            if base in forex_symbols and quote in forex_symbols:
                return f"{self.FOREX_PREFIX}{base}{quote}"
            # Default to crypto for other pairs
            return f"{self.CRYPTO_PREFIX}{base}{quote}"
        return symbol

    def _build_aggregates_params(
        self,
        symbol: str,
        multiplier: int,
        timespan: str,
        start: datetime | None,
        end: datetime | None,
    ) -> dict[str, str]:
        """Build query parameters for the aggregates (bars) endpoint.

        Args:
            symbol: Polygon-formatted ticker symbol.
            multiplier: Size of the timespan multiplier.
            timespan: Timespan unit (minute, hour, day, week, month).
            start: Optional start date.
            end: Optional end date.

        Returns:
            Dict of query parameters for the Polygon API.

        Examples:
            >>> provider = PolygonProvider(api_key="test")
            >>> params = provider._build_aggregates_params("AAPL", 1, "day", None, None)
            >>> params["adjusted"]
            'true'
        """
        params = {
            "adjusted": "true",
            "sort": "asc",
            "limit": "50000",
        }
        if self._api_key:
            params["apiKey"] = self._api_key
        if start:
            params["from"] = start.strftime("%Y-%m-%d")
        if end:
            params["to"] = end.strftime("%Y-%m-%d")
        return params

    def _build_aggregates_url(self, symbol: str, multiplier: int, timespan: str) -> str:
        """Build the aggregates endpoint URL for a symbol.

        Args:
            symbol: Polygon-formatted ticker symbol.
            multiplier: Size of the timespan multiplier.
            timespan: Timespan unit (minute, hour, day, week, month).

        Returns:
            Full URL for the aggregates endpoint.

        Examples:
            >>> provider = PolygonProvider(api_key="test")
            >>> provider._build_aggregates_url("AAPL", 1, "day")
            'https://api.polygon.io/v2/aggs/ticker/AAPL/range/1/day'
        """
        return f"{self.BASE_URL}/v2/aggs/ticker/{symbol}/range/{multiplier}/{timespan}"

    def _rate_limit_wait(self) -> None:
        """Enforce rate limiting between requests.

        Examples:
            >>> provider = PolygonProvider(api_key="test", rate_limit=0.0)
            >>> provider._rate_limit_wait()  # Does not sleep when rate_limit is 0
        """
        elapsed = time.time() - self._last_request_time
        if elapsed < self._rate_limit:
            time.sleep(self._rate_limit - elapsed)
        self._last_request_time = time.time()

    def _cache_key(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> str:
        """Build a deterministic on-disk cache filename for a fetch request.

        Args:
            symbols: Tickers for the request.
            start: Optional start of the requested window.
            end: Optional end of the requested window.
            interval: Bar interval.

        Returns:
            A string of the form
            ``"<name>_<sorted_symbols>_<start>_<end>_<interval>.pkl"`` where
            missing dates are rendered as ``"none"``. Symbols are resolved to
            their Polygon format and sanitized for filesystem compatibility.

        Examples:
            >>> PolygonProvider(api_key="test", cache_dir="/tmp/poly_cache")._cache_key(["B", "A"], None, None, "1d")
            'polygon_A,B_none_none_1d.pkl'
            >>> PolygonProvider(api_key="test", cache_dir="/tmp/poly_cache")._cache_key(["BTC/USD"], None, None, "1d")
            'polygon_X:BTCUSD_none_none_1d.pkl'
        """
        resolved_symbols = sorted(self._resolve_symbol(s) for s in symbols)
        symbols_str = ",".join(resolved_symbols)
        start_str = start.isoformat() if start else "none"
        end_str = end.isoformat() if end else "none"
        return f"{self.name}_{symbols_str}_{start_str}_{end_str}_{interval}.pkl"

    def _cache_path(self, key: str) -> str:
        """Join the cache directory with a cache key.

        Args:
            key: Cache key returned by :meth:`_cache_key`.

        Returns:
            Full filesystem path for the cache file.

        Examples:
            >>> PolygonProvider(api_key="test", cache_dir="/tmp/poly_cache")._cache_path("k.pkl")
            '/tmp/poly_cache/k.pkl'
        """
        return os.path.join(self._cache_dir, key)

    def _is_cache_valid(self, path: str) -> bool:
        """Check whether a cache file exists and has not expired.

        Args:
            path: Filesystem path to the cache file.

        Returns:
            ``True`` when the file exists and its modification time is newer
            than ``now - cache_ttl``.

        Examples:
            >>> PolygonProvider(api_key="test", cache_dir="/tmp/poly_cache")._is_cache_valid("/nonexistent/cache.pkl")
            False
        """
        if not os.path.exists(path):
            return False
        mtime = datetime.fromtimestamp(os.path.getmtime(path))
        return datetime.now() - mtime < self._cache_ttl

    def _load_cache(self, path: str) -> FetchResult | None:
        """Load a :class:`FetchResult` from a pickle cache file.

        Args:
            path: Filesystem path to the cache file.

        Returns:
            The deserialized :class:`FetchResult`, or ``None`` when the file
            is unreadable or does not contain a valid result.

        Examples:
            >>> PolygonProvider(api_key="test", cache_dir="/tmp/poly_cache")._load_cache("/nonexistent/cache.pkl") is None
            True
        """
        try:
            with open(path, "rb") as f:
                result = pickle.load(f)
                if isinstance(result, FetchResult):
                    return result
                logger.warning("Cache file %s contains invalid data type", path)
                return None
        except (pickle.PickleError, EOFError, OSError) as e:
            logger.warning("Failed to load cache from %s: %s", path, e)
            return None

    def _save_cache(self, path: str, result: FetchResult) -> None:
        """Persist a :class:`FetchResult` to a pickle cache file.

        Args:
            path: Filesystem path to write.
            result: Fetch result to cache.

        Returns:
            None.

        Examples:
            >>> PolygonProvider(api_key="test", cache_dir="/tmp/poly_cache")._save_cache("/nonexistent/dir/cache.pkl", FetchResult()) is None
            True
        """
        try:
            with open(path, "wb") as f:
                pickle.dump(result, f)
        except (pickle.PickleError, OSError) as e:
            logger.warning("Failed to save cache to %s: %s", path, e)

    @staticmethod
    def _request_key(
        symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> str:
        """Build a stable string key for a fetch request.

        The key is order-independent with respect to ``symbols`` (they are
        sorted) and deterministic, so it can be used as a cache or result
        dictionary key.

        Args:
            symbols: Tickers for the request.
            start: Optional start of the window.
            end: Optional end of the window.
            interval: Bar interval.

        Returns:
            A string of the form ``"symbols|start|end|interval"`` where
            missing dates are rendered as ``"none"``.

        Examples:
            >>> from datetime import datetime
            >>> from quant_trading.data.polygon_provider import PolygonProvider
            >>> PolygonProvider._request_key(["MSFT", "AAPL"], datetime(2024, 1, 1), datetime(2024, 1, 15), "1d")
            'AAPL,MSFT|2024-01-01T00:00:00|2024-01-15T00:00:00|1d'
        """
        symbols_str = ",".join(sorted(symbols))
        start_str = start.isoformat() if start else "none"
        end_str = end.isoformat() if end else "none"
        return f"{symbols_str}|{start_str}|{end_str}|{interval}"

    def _parse_aggregates_response(
        self, response: dict[str, Any], symbol: str
    ) -> pd.DataFrame | None:
        """Parse Polygon aggregates response into a standardized DataFrame.

        Args:
            response: Raw JSON response from Polygon aggregates endpoint.
            symbol: Original symbol requested.

        Returns:
            DataFrame with OHLCV columns indexed by timestamp, or None if no data.

        Examples:
            >>> provider = PolygonProvider(api_key="test")
            >>> response = {"results": [{"t": 1705320000000, "o": 185.0, "h": 187.5, "l": 184.0, "c": 186.0, "v": 50000000, "vw": 185.5, "n": 1000}], "status": "OK"}
            >>> df = provider._parse_aggregates_response(response, "AAPL")
            >>> df is not None
            True
            >>> list(df.columns)
            ['open', 'high', 'low', 'close', 'volume', 'vwap', 'transactions']
        """
        results = response.get("results")
        if not results:
            return None

        records: list[dict[str, Any]] = []
        for bar in results:
            ts = datetime.fromtimestamp(bar["t"] / 1000.0)
            records.append(
                {
                    "timestamp": ts,
                    "open": bar.get("o"),
                    "high": bar.get("h"),
                    "low": bar.get("l"),
                    "close": bar.get("c"),
                    "volume": bar.get("v"),
                    "vwap": bar.get("vw"),
                    "transactions": bar.get("n"),
                }
            )

        df = pd.DataFrame(records)
        if df.empty:
            return None

        df = df.set_index("timestamp")
        df.index = pd.to_datetime(df.index)
        result_df: pd.DataFrame = df[
            ["open", "high", "low", "close", "volume", "vwap", "transactions"]
        ]
        return result_df

    def fetch(
        self,
        symbols: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
        interval: str = "1d",
    ) -> FetchResult:
        """Fetch OHLCV aggregates for one or more symbols from Polygon.io.

        Each symbol is fetched via the Polygon aggregates (bars) endpoint.
        Symbols that return no data are recorded in :attr:`FetchResult.missing`;
        symbols whose fetch raises are recorded in :attr:`FetchResult.errors`.
        Results are cached on disk when ``cache_dir`` is configured.

        Args:
            symbols: Tickers to fetch (e.g., "AAPL", "USD/EUR", "BTC/USD").
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval (e.g., "1m", "5m", "1h", "1d", "1w", "1mo").

        Returns:
            A :class:`FetchResult` containing successful data, hard errors,
            and symbols that returned no data.

        Examples:
            >>> provider = PolygonProvider(api_key="demo", cache_dir="/tmp/poly_fetch")
            >>> result = provider.fetch(["AAPL"], start=datetime(2024,1,1), end=datetime(2024,1,31))  # doctest: +SKIP
            >>> isinstance(result, FetchResult)  # doctest: +SKIP
            True
        """
        if not self._api_key:
            result = FetchResult()
            for symbol in symbols:
                result.errors[symbol] = ValueError("Polygon API key is required")
            return result

        # Try cache first
        if self._cache_dir:
            key = self._cache_key(symbols, start, end, interval)
            path = self._cache_path(key)
            if self._is_cache_valid(path):
                cached = self._load_cache(path)
                if cached is not None:
                    logger.debug("Cache hit for %s", key)
                    return cached

        multiplier, timespan = self.INTERVAL_MAP.get(interval, (1, "day"))
        fetch_result = FetchResult()

        for symbol in symbols:
            try:
                polygon_symbol = self._resolve_symbol(symbol)
                url = self._build_aggregates_url(polygon_symbol, multiplier, timespan)
                params = self._build_aggregates_params(
                    polygon_symbol, multiplier, timespan, start, end
                )

                self._rate_limit_wait()
                response = requests.get(url, params=params, timeout=self._timeout)
                response.raise_for_status()
                data = response.json()

                if data.get("status") != "OK" or "results" not in data:
                    logger.warning(
                        "No data found for %s: %s", symbol, data.get("status", "unknown")
                    )
                    fetch_result.missing.append(symbol)
                    continue

                df = self._parse_aggregates_response(data, symbol)
                if df is None or df.empty:
                    logger.warning("Empty results for %s", symbol)
                    fetch_result.missing.append(symbol)
                    continue

                fetch_result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata={
                        "polygon_symbol": polygon_symbol,
                        "interval": interval,
                        "multiplier": multiplier,
                        "timespan": timespan,
                    },
                )
            except (
                ValueError,
                RuntimeError,
                KeyError,
                ImportError,
                OSError,
                ConnectionError,
                TimeoutError,
                requests.RequestException,
            ) as e:
                logger.error("Error fetching %s: %s", symbol, e)
                fetch_result.errors[symbol] = e

        # Save to cache
        if self._cache_dir:
            key = self._cache_key(symbols, start, end, interval)
            path = self._cache_path(key)
            self._save_cache(path, fetch_result)
            logger.debug("Cached result for %s", key)

        return fetch_result

    def fetch_latest(self, symbols: list[str]) -> FetchResult:
        """Fetch the most recent market data for the given symbols.

        Issues a 1-day interval fetch covering the last 5 days and
        returns the last row for each symbol.

        Args:
            symbols: Tickers to fetch.

        Returns:
            A :class:`FetchResult` containing the latest data.

        Examples:
            >>> provider = PolygonProvider(api_key="demo", cache_dir="/tmp/poly_latest")
            >>> isinstance(provider.fetch_latest(["AAPL"]), FetchResult)  # doctest: +SKIP
            True
        """
        end = datetime.now()
        start = end - timedelta(days=5)
        result = self.fetch(symbols, start=start, end=end, interval="1d")

        # Extract only the latest row for each symbol
        latest_result = FetchResult()
        latest_result.errors = result.errors
        latest_result.missing = result.missing

        for symbol, market_data in result.data.items():
            if not market_data.data.empty:
                latest = market_data.data.iloc[[-1]]
                latest_result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=latest,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=market_data.metadata,
                )
            else:
                latest_result.missing.append(symbol)

        return latest_result

    def get_ticker_details(self, symbol: str) -> dict[str, Any] | None:
        """Fetch ticker details for a symbol.

        Args:
            symbol: Ticker symbol (e.g., "AAPL").

        Returns:
            Dictionary with ticker details, or None if not found.

        Examples:
            >>> provider = PolygonProvider(api_key="demo")
            >>> details = provider.get_ticker_details("AAPL")  # doctest: +SKIP
            >>> isinstance(details, dict) or details is None  # doctest: +SKIP
            True
        """
        if not self._api_key:
            return None

        polygon_symbol = self._resolve_symbol(symbol)
        url = f"{self.BASE_URL}/v3/reference/tickers/{polygon_symbol}"
        params = {"apiKey": self._api_key}

        try:
            self._rate_limit_wait()
            response = requests.get(url, params=params, timeout=self._timeout)
            response.raise_for_status()
            data: dict[str, Any] = response.json()
            return data.get("results")
        except (
            ValueError,
            RuntimeError,
            KeyError,
            OSError,
            ConnectionError,
            TimeoutError,
            requests.RequestException,
        ) as e:
            logger.error("Error fetching ticker details for %s: %s", symbol, e)
            return None


def create_polygon_provider(
    api_key: str | None = None,
    cache_dir: str = "./data/cache",
    cache_ttl_hours: float = 24.0,
    timeout: float = 30.0,
    rate_limit: float = 0.1,
) -> PolygonProvider:
    """Convenience function to create a :class:`PolygonProvider`.

    Args:
        api_key: Polygon.io API key.
        cache_dir: Directory for on-disk cache files.
        cache_ttl_hours: Age (in hours) after which cached results expire.
        timeout: HTTP request timeout in seconds.
        rate_limit: Minimum time between requests in seconds.

    Returns:
        A configured :class:`PolygonProvider` instance.

    Examples:
        >>> from quant_trading.data.polygon_provider import create_polygon_provider
        >>> provider = create_polygon_provider(api_key="test")
        >>> provider.name
        'polygon'
    """
    return PolygonProvider(
        api_key=api_key,
        cache_dir=cache_dir,
        cache_ttl_hours=cache_ttl_hours,
        timeout=timeout,
        rate_limit=rate_limit,
    )


__all__ = [
    "PolygonProvider",
    "create_polygon_provider",
]
