"""Finnhub data provider implementation.

This module provides :class:`FinnhubProvider` which fetches market data from
the Finnhub REST API. Supports stocks, forex, and crypto data with
configurable caching and rate limiting.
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


class FinnhubProvider(DataProvider):
    """Finnhub data provider backed by the Finnhub REST API.

    Supports fetching OHLCV candles for stocks, forex, and crypto.
    Responses are normalized into :class:`MarketData` DataFrames and cached
    on disk as pickle files when ``cache_dir`` is configured.

    Attributes:
        BASE_URL: Base URL for Finnhub API requests.
        _api_key: API key used for requests.
        _cache_dir: Directory used for on-disk cache files.
        _cache_ttl: Time-to-live for cached results.
        _timeout: HTTP request timeout in seconds.
        _rate_limit: Minimum time between requests in seconds.
        _last_request_time: Timestamp of last request for rate limiting.

    Examples:
        >>> from quant_trading.data.finnhub_provider import FinnhubProvider
        >>> provider = FinnhubProvider(api_key="demo", cache_dir="/tmp/fh_cache")
        >>> provider.name
        'finnhub'
    """

    BASE_URL = "https://finnhub.io/api/v1"

    # Supported interval mappings to Finnhub resolutions
    INTERVAL_MAP: ClassVar[dict[str, str]] = {
        "1m": "1",
        "5m": "5",
        "15m": "15",
        "30m": "30",
        "1h": "60",
        "1d": "D",
        "1w": "W",
        "1mo": "M",
    }

    # Asset class prefixes for Finnhub symbols
    STOCK_PREFIX = ""
    FOREX_PREFIX = "OANDA:"
    CRYPTO_PREFIX = "BINANCE:"

    def __init__(
        self,
        api_key: str | None = None,
        cache_dir: str = "./data/cache",
        cache_ttl_hours: float = 24.0,
        timeout: float = 30.0,
        rate_limit: float = 1.0,  # Free tier: 60 calls/minute
    ) -> None:
        """Initialize the Finnhub provider.

        Args:
            api_key: Finnhub API key. Required for authenticated requests.
                Free tier available at https://finnhub.io/
            cache_dir: Directory for on-disk cache files. Created if missing.
            cache_ttl_hours: Age (in hours) after which cached results expire.
            timeout: HTTP request timeout in seconds.
            rate_limit: Minimum time between requests in seconds (default 1.0s
                for 60 req/min free tier limit).

        Returns:
            None.

        Examples:
            >>> FinnhubProvider(api_key="test", cache_dir="/tmp/fh_init").name
            'finnhub'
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
            The string ``"finnhub"``.

        Examples:
            >>> FinnhubProvider(api_key="test", cache_dir="").name
            'finnhub'
        """
        return "finnhub"

    def _resolve_symbol(self, symbol: str) -> str:
        """Resolve a symbol to its Finnhub ticker format.

        Args:
            symbol: Input symbol (e.g., "AAPL", "USD/EUR", "BTC/USDT").

        Returns:
            Finnhub-formatted ticker (e.g., "AAPL", "OANDA:USDEUR", "BINANCE:BTCUSDT").

        Examples:
            >>> FinnhubProvider(api_key="test")._resolve_symbol("AAPL")
            'AAPL'
            >>> FinnhubProvider(api_key="test")._resolve_symbol("USD/EUR")
            'OANDA:USDEUR'
            >>> FinnhubProvider(api_key="test")._resolve_symbol("BTC/USDT")
            'BINANCE:BTCUSDT'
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

    def _build_candle_params(
        self,
        symbol: str,
        resolution: str,
        start: datetime | None,
        end: datetime | None,
    ) -> dict[str, str]:
        """Build query parameters for the candle endpoint.

        Args:
            symbol: Finnhub-formatted ticker symbol.
            resolution: Candle resolution (1, 5, 15, 30, 60, D, W, M).
            start: Optional start date.
            end: Optional end date.

        Returns:
            Dict of query parameters for the Finnhub API.

        Examples:
            >>> provider = FinnhubProvider(api_key="test")
            >>> params = provider._build_candle_params("AAPL", "D", None, None)
            >>> params["token"]
            'test'
        """
        params = {"symbol": symbol, "resolution": resolution}
        if self._api_key:
            params["token"] = self._api_key
        if start:
            params["from"] = str(int(start.timestamp()))
        if end:
            params["to"] = str(int(end.timestamp()))
        return params

    def _build_candle_url(self) -> str:
        """Build the candle endpoint URL.

        Returns:
            Full URL for the candle endpoint.

        Examples:
            >>> provider = FinnhubProvider(api_key="test")
            >>> provider._build_candle_url()
            'https://finnhub.io/api/v1/stock/candle'
        """
        return f"{self.BASE_URL}/stock/candle"

    def _rate_limit_wait(self) -> None:
        """Enforce rate limiting between requests.

        Examples:
            >>> provider = FinnhubProvider(api_key="test", rate_limit=0.0)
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
            their Finnhub format and sanitized for filesystem compatibility.

        Examples:
            >>> FinnhubProvider(api_key="test", cache_dir="/tmp/fh_cache")._cache_key(["B", "A"], None, None, "1d")
            'finnhub_A,B_none_none_1d.pkl'
            >>> FinnhubProvider(api_key="test", cache_dir="/tmp/fh_cache")._cache_key(["BTC/USDT"], None, None, "1d")
            'finnhub_BINANCE:BTCUSDT_none_none_1d.pkl'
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
            >>> FinnhubProvider(api_key="test", cache_dir="/tmp/fh_cache")._cache_path("k.pkl")
            '/tmp/fh_cache/k.pkl'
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
            >>> FinnhubProvider(api_key="test", cache_dir="/tmp/fh_cache")._is_cache_valid("/nonexistent/cache.pkl")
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
            >>> FinnhubProvider(api_key="test", cache_dir="/tmp/fh_cache")._load_cache("/nonexistent/cache.pkl") is None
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
            >>> FinnhubProvider(api_key="test", cache_dir="/tmp/fh_cache")._save_cache("/nonexistent/dir/cache.pkl", FetchResult()) is None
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
            >>> from quant_trading.data.finnhub_provider import FinnhubProvider
            >>> FinnhubProvider._request_key(["MSFT", "AAPL"], datetime(2024, 1, 1), datetime(2024, 1, 15), "1d")
            'AAPL,MSFT|2024-01-01T00:00:00|2024-01-15T00:00:00|1d'
        """
        symbols_str = ",".join(sorted(symbols))
        start_str = start.isoformat() if start else "none"
        end_str = end.isoformat() if end else "none"
        return f"{symbols_str}|{start_str}|{end_str}|{interval}"

    def _parse_candle_response(self, response: dict[str, Any], symbol: str) -> pd.DataFrame | None:
        """Parse Finnhub candle response into a standardized DataFrame.

        Args:
            response: Raw JSON response from Finnhub candle endpoint.
            symbol: Original symbol requested.

        Returns:
            DataFrame with OHLCV columns indexed by timestamp, or None if no data.

        Examples:
            >>> provider = FinnhubProvider(api_key="test")
            >>> response = {"s": "ok", "t": [1705320000], "o": [185.0], "h": [187.5], "l": [184.0], "c": [186.0], "v": [50000000]}
            >>> df = provider._parse_candle_response(response, "AAPL")
            >>> df is not None
            True
            >>> list(df.columns)
            ['open', 'high', 'low', 'close', 'volume']
        """
        if response.get("s") != "ok" or "t" not in response:
            return None

        timestamps = response.get("t", [])
        if not timestamps:
            return None

        records: list[dict[str, Any]] = []
        for i, ts in enumerate(timestamps):
            records.append(
                {
                    "timestamp": datetime.fromtimestamp(ts),
                    "open": response.get("o", [])[i] if i < len(response.get("o", [])) else None,
                    "high": response.get("h", [])[i] if i < len(response.get("h", [])) else None,
                    "low": response.get("l", [])[i] if i < len(response.get("l", [])) else None,
                    "close": response.get("c", [])[i] if i < len(response.get("c", [])) else None,
                    "volume": response.get("v", [])[i] if i < len(response.get("v", [])) else None,
                }
            )

        df = pd.DataFrame(records)
        if df.empty:
            return None

        df = df.set_index("timestamp")
        df.index = pd.to_datetime(df.index)
        result_df: pd.DataFrame = df[["open", "high", "low", "close", "volume"]]
        return result_df

    def fetch(
        self,
        symbols: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
        interval: str = "1d",
    ) -> FetchResult:
        """Fetch OHLCV candles for one or more symbols from Finnhub.

        Each symbol is fetched via the Finnhub stock/candle endpoint.
        Symbols that return no data are recorded in :attr:`FetchResult.missing`;
        symbols whose fetch raises are recorded in :attr:`FetchResult.errors`.
        Results are cached on disk when ``cache_dir`` is configured.

        Args:
            symbols: Tickers to fetch (e.g., "AAPL", "USD/EUR", "BTC/USDT").
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval (e.g., "1m", "5m", "1h", "1d", "1w", "1mo").

        Returns:
            A :class:`FetchResult` containing successful data, hard errors,
            and symbols that returned no data.

        Examples:
            >>> provider = FinnhubProvider(api_key="demo", cache_dir="/tmp/fh_fetch")
            >>> result = provider.fetch(["AAPL"], start=datetime(2024,1,1), end=datetime(2024,1,31))  # doctest: +SKIP
            >>> isinstance(result, FetchResult)  # doctest: +SKIP
            True
        """
        if not self._api_key:
            result = FetchResult()
            for symbol in symbols:
                result.errors[symbol] = ValueError("Finnhub API key is required")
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

        resolution = self.INTERVAL_MAP.get(interval, "D")
        fetch_result = FetchResult()

        for symbol in symbols:
            try:
                finnhub_symbol = self._resolve_symbol(symbol)
                url = self._build_candle_url()
                params = self._build_candle_params(finnhub_symbol, resolution, start, end)

                self._rate_limit_wait()
                response = requests.get(url, params=params, timeout=self._timeout)
                response.raise_for_status()
                data = response.json()

                df = self._parse_candle_response(data, symbol)
                if df is None or df.empty:
                    logger.warning("No data found for %s: %s", symbol, data.get("s", "unknown"))
                    fetch_result.missing.append(symbol)
                    continue

                fetch_result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata={
                        "finnhub_symbol": finnhub_symbol,
                        "interval": interval,
                        "resolution": resolution,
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
            >>> provider = FinnhubProvider(api_key="demo", cache_dir="/tmp/fh_latest")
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

    def get_quote(self, symbol: str) -> dict[str, Any] | None:
        """Fetch real-time quote for a symbol.

        Args:
            symbol: Ticker symbol (e.g., "AAPL").

        Returns:
            Dictionary with quote data (current price, change, etc.), or None if not found.

        Examples:
            >>> provider = FinnhubProvider(api_key="demo")
            >>> quote = provider.get_quote("AAPL")  # doctest: +SKIP
            >>> isinstance(quote, dict) or quote is None  # doctest: +SKIP
            True
        """
        if not self._api_key:
            return None

        finnhub_symbol = self._resolve_symbol(symbol)
        url = f"{self.BASE_URL}/quote"
        params = {"symbol": finnhub_symbol, "token": self._api_key}

        try:
            self._rate_limit_wait()
            response = requests.get(url, params=params, timeout=self._timeout)
            response.raise_for_status()
            data: dict[str, Any] = response.json()
            return data
        except (
            ValueError,
            RuntimeError,
            KeyError,
            OSError,
            ConnectionError,
            TimeoutError,
            requests.RequestException,
        ) as e:
            logger.error("Error fetching quote for %s: %s", symbol, e)
            return None

    def get_company_profile(self, symbol: str) -> dict[str, Any] | None:
        """Fetch company profile for a symbol.

        Args:
            symbol: Ticker symbol (e.g., "AAPL").

        Returns:
            Dictionary with company profile data, or None if not found.

        Examples:
            >>> provider = FinnhubProvider(api_key="demo")
            >>> profile = provider.get_company_profile("AAPL")  # doctest: +SKIP
            >>> isinstance(profile, dict) or profile is None  # doctest: +SKIP
            True
        """
        if not self._api_key:
            return None

        finnhub_symbol = self._resolve_symbol(symbol)
        url = f"{self.BASE_URL}/stock/profile2"
        params = {"symbol": finnhub_symbol, "token": self._api_key}

        try:
            self._rate_limit_wait()
            response = requests.get(url, params=params, timeout=self._timeout)
            response.raise_for_status()
            data: dict[str, Any] = response.json()
            return data
        except (
            ValueError,
            RuntimeError,
            KeyError,
            OSError,
            ConnectionError,
            TimeoutError,
            requests.RequestException,
        ) as e:
            logger.error("Error fetching company profile for %s: %s", symbol, e)
            return None


def create_finnhub_provider(
    api_key: str | None = None,
    cache_dir: str = "./data/cache",
    cache_ttl_hours: float = 24.0,
    timeout: float = 30.0,
    rate_limit: float = 1.0,
) -> FinnhubProvider:
    """Convenience function to create a :class:`FinnhubProvider`.

    Args:
        api_key: Finnhub API key.
        cache_dir: Directory for on-disk cache files.
        cache_ttl_hours: Age (in hours) after which cached results expire.
        timeout: HTTP request timeout in seconds.
        rate_limit: Minimum time between requests in seconds.

    Returns:
        A configured :class:`FinnhubProvider` instance.

    Examples:
        >>> from quant_trading.data.finnhub_provider import create_finnhub_provider
        >>> provider = create_finnhub_provider(api_key="test")
        >>> provider.name
        'finnhub'
    """
    return FinnhubProvider(
        api_key=api_key,
        cache_dir=cache_dir,
        cache_ttl_hours=cache_ttl_hours,
        timeout=timeout,
        rate_limit=rate_limit,
    )


__all__ = [
    "FinnhubProvider",
    "create_finnhub_provider",
]
