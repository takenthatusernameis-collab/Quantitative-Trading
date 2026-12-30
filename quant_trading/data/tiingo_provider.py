"""Tiingo data provider implementation.

This module provides :class:`TiingoProvider` which fetches market data from
the Tiingo REST API. Supports stocks, ETFs, crypto, and forex data with
configurable caching and rate limiting.
"""

import os
import pickle
import time
from datetime import datetime, timedelta
from typing import ClassVar

import pandas as pd
import requests

from quant_trading.utils.logging import get_logger

from .providers import DataProvider, FetchResult, MarketData, _latest_only

logger = get_logger(__name__)


class TiingoProvider(DataProvider):
    """Tiingo data provider backed by the Tiingo REST API.

    Supports fetching OHLCV data for stocks, ETFs, crypto, and forex.
    Responses are normalized into :class:`MarketData` DataFrames and cached
    on disk as pickle files when ``cache_dir`` is configured.

    Attributes:
        BASE_URL: Base URL for Tiingo API requests.
        _api_key: API key used for requests.
        _cache_dir: Directory used for on-disk cache files.
        _cache_ttl: Time-to-live for cached results.
        _timeout: HTTP request timeout in seconds.
        _rate_limit: Minimum time between requests in seconds.
        _last_request_time: Timestamp of last request for rate limiting.

    Examples:
        >>> from quant_trading.data.tiingo_provider import TiingoProvider
        >>> provider = TiingoProvider(api_key="demo", cache_dir="/tmp/tiingo_cache")
        >>> provider.name
        'tiingo'
    """

    BASE_URL = "https://api.tiingo.com"

    # Supported interval mappings to Tiingo frequencies
    INTERVAL_MAP: ClassVar[dict[str, str]] = {
        "1m": "1min",
        "5m": "5min",
        "15m": "15min",
        "30m": "30min",
        "1h": "1hour",
        "1d": "daily",
        "1w": "weekly",
        "1mo": "monthly",
    }

    # Asset class endpoints
    STOCK_ENDPOINT = "/tiingo/daily"
    CRYPTO_ENDPOINT = "/tiingo/crypto"
    FOREX_ENDPOINT = "/tiingo/fx"

    def __init__(
        self,
        api_key: str | None = None,
        cache_dir: str = "./data/cache",
        cache_ttl_hours: float = 24.0,
        timeout: float = 30.0,
        rate_limit: float = 1.0,  # Free tier: ~60 calls/minute
    ) -> None:
        """Initialize the Tiingo provider.

        Args:
            api_key: Tiingo API key. Required for authenticated requests.
                Free tier available at https://api.tiingo.com/
            cache_dir: Directory for on-disk cache files. Created if missing.
            cache_ttl_hours: Age (in hours) after which cached results expire.
            timeout: HTTP request timeout in seconds.
            rate_limit: Minimum time between requests in seconds (default 1.0s
                for ~60 req/min free tier limit).

        Returns:
            None.

        Examples:
            >>> TiingoProvider(api_key="test", cache_dir="/tmp/ti_init").name
            'tiingo'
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
            The string ``"tiingo"``.

        Examples:
            >>> TiingoProvider(api_key="test", cache_dir="").name
            'tiingo'
        """
        return "tiingo"

    def _resolve_symbol(self, symbol: str) -> tuple[str, str]:
        """Resolve a symbol to its Tiingo ticker format and endpoint.

        Args:
            symbol: Input symbol (e.g., "AAPL", "BTC/USD", "EUR/USD").

        Returns:
            Tuple of (formatted_ticker, endpoint). The endpoint is one of
            "stock", "crypto", or "forex".

        Examples:
            >>> TiingoProvider(api_key="test")._resolve_symbol("AAPL")
            ('AAPL', 'stock')
            >>> TiingoProvider(api_key="test")._resolve_symbol("BTC/USD")
            ('btcusd', 'crypto')
            >>> TiingoProvider(api_key="test")._resolve_symbol("EUR/USD")
            ('eurusd', 'forex')
        """
        symbol = symbol.upper()
        if "/" in symbol:
            base, quote = symbol.split("/", 1)
            # Check for known crypto symbols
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
                "ATOM",
                "ETC",
                "XLM",
                "ALGO",
                "VET",
                "FIL",
                "THETA",
                "TRX",
            }
            if base in crypto_symbols or quote in crypto_symbols:
                return f"{base.lower()}{quote.lower()}", "crypto"
            # Check for forex
            forex_symbols = {"USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD"}
            if base in forex_symbols and quote in forex_symbols:
                return f"{base.lower()}{quote.lower()}", "forex"
            # Default to crypto for other pairs
            return f"{base.lower()}{quote.lower()}", "crypto"
        return symbol, "stock"

    def _build_headers(self) -> dict[str, str]:
        """Build headers for Tiingo API requests.

        Returns:
            Dict of headers including Authorization if API key is available.

        Examples:
            >>> provider = TiingoProvider(api_key="test")
            >>> headers = provider._build_headers()
            >>> headers["Authorization"]
            'Token test'
        """
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Token {self._api_key}"
        return headers

    def _build_price_params(
        self,
        start: datetime | None,
        end: datetime | None,
        frequency: str,
    ) -> dict[str, str]:
        """Build query parameters for the price endpoint.

        Args:
            start: Optional start date.
            end: Optional end date.
            frequency: Resample frequency (e.g., "daily", "1hour").

        Returns:
            Dict of query parameters for the Tiingo API.

        Examples:
            >>> from datetime import datetime
            >>> provider = TiingoProvider()
            >>> params = provider._build_price_params(datetime(2024, 1, 1), datetime(2024, 1, 31), "daily")
            >>> params["resampleFreq"]
            'daily'
            >>> params["startDate"]
            '2024-01-01'
        """
        params = {"resampleFreq": frequency}
        if start:
            params["startDate"] = start.strftime("%Y-%m-%d")
        if end:
            params["endDate"] = end.strftime("%Y-%m-%d")
        return params

    def _build_crypto_price_params(
        self,
        start: datetime | None,
        end: datetime | None,
        frequency: str,
    ) -> dict[str, str]:
        """Build query parameters for the crypto price endpoint.

        Args:
            start: Optional start date.
            end: Optional end date.
            frequency: Resample frequency (e.g., "1min", "1hour", "1day").

        Returns:
            Dict of query parameters for the Tiingo API.

        Examples:
            >>> from datetime import datetime
            >>> provider = TiingoProvider()
            >>> params = provider._build_crypto_price_params(datetime(2024, 1, 1), datetime(2024, 1, 31), "1hour")
            >>> params["resampleFreq"]
            '1hour'
            >>> params["startDate"]
            '2024-01-01'
        """
        params = {"resampleFreq": frequency}
        if start:
            params["startDate"] = start.strftime("%Y-%m-%d")
        if end:
            params["endDate"] = end.strftime("%Y-%m-%d")
        return params

    def _build_forex_price_params(
        self,
        start: datetime | None,
        end: datetime | None,
        frequency: str,
    ) -> dict[str, str]:
        """Build query parameters for the forex price endpoint.

        Args:
            start: Optional start date.
            end: Optional end date.
            frequency: Resample frequency (e.g., "1min", "1hour", "1day").

        Returns:
            Dict of query parameters for the Tiingo API.

        Examples:
            >>> from datetime import datetime
            >>> provider = TiingoProvider()
            >>> params = provider._build_forex_price_params(datetime(2024, 1, 1), datetime(2024, 1, 31), "1day")
            >>> params["resampleFreq"]
            '1day'
            >>> params["startDate"]
            '2024-01-01'
        """
        params = {"resampleFreq": frequency}
        if start:
            params["startDate"] = start.strftime("%Y-%m-%d")
        if end:
            params["endDate"] = end.strftime("%Y-%m-%d")
        return params

    def _rate_limit_wait(self) -> None:
        """Enforce rate limiting between requests.

        Examples:
            >>> import time
            >>> provider = TiingoProvider(rate_limit=0.01)
            >>> t0 = time.time()
            >>> provider._rate_limit_wait()
            >>> provider._rate_limit_wait()
            >>> elapsed = time.time() - t0
            >>> elapsed >= 0.01
            True
        """
        elapsed = time.time() - self._last_request_time
        if elapsed < self._rate_limit:
            time.sleep(self._rate_limit - elapsed)
        self._last_request_time = time.time()

    def _get_cache_path(
        self, symbol: str, interval: str, start: datetime | None, end: datetime | None
    ) -> str:
        """Generate a cache file path for a request.

        Args:
            symbol: Ticker symbol.
            interval: Bar interval.
            start: Optional start date.
            end: Optional end date.

        Returns:
            Full path to the cache file.

        Examples:
            >>> from datetime import datetime
            >>> provider = TiingoProvider(cache_dir="/tmp/cache")
            >>> path = provider._get_cache_path("AAPL", "1d", datetime(2024, 1, 1), datetime(2024, 1, 31))
            >>> "AAPL_1d_20240101_20240131.pkl" in path
            True
            >>> "/tmp/cache" in path
            True
        """
        start_str = start.strftime("%Y%m%d") if start else "none"
        end_str = end.strftime("%Y%m%d") if end else "none"
        safe_symbol = symbol.replace("/", "_").replace(":", "_")
        filename = f"{safe_symbol}_{interval}_{start_str}_{end_str}.pkl"
        return os.path.join(self._cache_dir, filename)

    def _load_cache(self, cache_path: str) -> FetchResult | None:
        """Load cached result if it exists and is fresh.

        Args:
            cache_path: Path to the cache file.

        Returns:
            Cached :class:`FetchResult` if valid, else ``None``.

        Examples:
            >>> import tempfile, pickle
            >>> from quant_trading.data.providers import FetchResult
            >>> with tempfile.TemporaryDirectory() as tmpdir:
            ...     path = f"{tmpdir}/test.pkl"
            ...     result = FetchResult()
            ...     with open(path, "wb") as f:
            ...         pickle.dump(result, f)
            ...     provider = TiingoProvider(cache_dir=tmpdir)
            ...     loaded = provider._load_cache(path)
            ...     loaded.is_success
            True
        """
        if not self._cache_dir or not os.path.exists(cache_path):
            return None
        try:
            stat = os.stat(cache_path)
            age = datetime.now() - datetime.fromtimestamp(stat.st_mtime)
            if age > self._cache_ttl:
                return None
            with open(cache_path, "rb") as f:
                cached: FetchResult = pickle.load(f)
                return cached
        except (OSError, pickle.PickleError, EOFError):
            return None

    def _save_cache(self, cache_path: str, result: FetchResult) -> None:
        """Save result to cache.

        Args:
            cache_path: Path to the cache file.
            result: :class:`FetchResult` to cache.

        Returns:
            None.

        Examples:
            >>> import tempfile, os
            >>> from quant_trading.data.providers import FetchResult
            >>> with tempfile.TemporaryDirectory() as tmpdir:
            ...     path = f"{tmpdir}/test.pkl"
            ...     result = FetchResult()
            ...     provider = TiingoProvider(cache_dir=tmpdir)
            ...     provider._save_cache(path, result)
            ...     os.path.exists(path)
            True
        """
        if not self._cache_dir:
            return
        try:
            with open(cache_path, "wb") as f:
                pickle.dump(result, f)
        except (OSError, pickle.PickleError):
            logger.warning("Failed to write cache to %s", cache_path)

    def _fetch_stock_prices(
        self,
        ticker: str,
        start: datetime | None,
        end: datetime | None,
        frequency: str,
    ) -> FetchResult:
        """Fetch stock/ETF prices from Tiingo.

        Args:
            ticker: Stock ticker symbol.
            start: Optional start date.
            end: Optional end date.
            frequency: Resample frequency.

        Returns:
            :class:`FetchResult` containing the fetched data or errors.

        Examples:
            >>> provider = TiingoProvider(api_key="test")
            >>> result = provider._fetch_stock_prices("AAPL", None, None, "daily")
            >>> result.has_errors or result.has_missing or result.is_success
            True
        """
        url = f"{self.BASE_URL}{self.STOCK_ENDPOINT}/{ticker}/prices"
        params = self._build_price_params(start, end, frequency)
        headers = self._build_headers()

        self._rate_limit_wait()
        try:
            response = requests.get(url, params=params, headers=headers, timeout=self._timeout)
            response.raise_for_status()
        except requests.RequestException as e:
            return FetchResult(errors={ticker: e})

        data = response.json()
        if not data:
            return FetchResult(missing=[ticker])

        df = pd.DataFrame(data)
        # Tiingo returns: date, open, high, low, close, volume, adjOpen, adjHigh, adjLow, adjClose, adjVolume, divCash, splitFactor
        # Keep only the adjusted columns and rename them
        df = df[["date", "adjOpen", "adjHigh", "adjLow", "adjClose", "adjVolume"]].rename(
            columns={
                "date": "timestamp",
                "adjOpen": "open",
                "adjHigh": "high",
                "adjLow": "low",
                "adjClose": "close",
                "adjVolume": "volume",
            }
        )
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df = df.set_index("timestamp")

        market_data = MarketData(
            symbol=ticker,
            data=df,
            source=self.name,
            fetched_at=datetime.now(),
        )
        return FetchResult(data={ticker: market_data})

    def _fetch_crypto_prices(
        self,
        ticker: str,
        start: datetime | None,
        end: datetime | None,
        frequency: str,
    ) -> FetchResult:
        """Fetch crypto prices from Tiingo.

        Args:
            ticker: Crypto ticker (e.g., "btcusd").
            start: Optional start date.
            end: Optional end date.
            frequency: Resample frequency.

        Returns:
            :class:`FetchResult` containing the fetched data or errors.

        Examples:
            >>> provider = TiingoProvider(api_key="test")
            >>> result = provider._fetch_crypto_prices("btcusd", None, None, "1day")
            >>> result.has_errors or result.has_missing or result.is_success
            True
        """
        # Tiingo crypto endpoint: /tiingo/crypto/prices?tickers=btcusd
        url = f"{self.BASE_URL}{self.CRYPTO_ENDPOINT}/prices"
        params = self._build_crypto_price_params(start, end, frequency)
        params["tickers"] = ticker
        headers = self._build_headers()

        self._rate_limit_wait()
        try:
            response = requests.get(url, params=params, headers=headers, timeout=self._timeout)
            response.raise_for_status()
        except requests.RequestException as e:
            return FetchResult(errors={ticker: e})

        data = response.json()
        if not data or not data[0].get("priceData"):
            return FetchResult(missing=[ticker])

        price_data = data[0]["priceData"]
        if not price_data:
            return FetchResult(missing=[ticker])

        df = pd.DataFrame(price_data)
        # Tiingo crypto returns: date, open, high, low, close, volume, bidPrice, bidSize, askPrice, askSize
        df = df.rename(columns={"date": "timestamp"})
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df = df.set_index("timestamp")
        df = df[["open", "high", "low", "close", "volume"]]

        market_data = MarketData(
            symbol=ticker,
            data=df,
            source=self.name,
            fetched_at=datetime.now(),
        )
        return FetchResult(data={ticker: market_data})

    def _fetch_forex_prices(
        self,
        ticker: str,
        start: datetime | None,
        end: datetime | None,
        frequency: str,
    ) -> FetchResult:
        """Fetch forex prices from Tiingo.

        Args:
            ticker: Forex ticker (e.g., "eurusd").
            start: Optional start date.
            end: Optional end date.
            frequency: Resample frequency.

        Returns:
            :class:`FetchResult` containing the fetched data or errors.

        Examples:
            >>> provider = TiingoProvider(api_key="test")
            >>> result = provider._fetch_forex_prices("eurusd", None, None, "1day")
            >>> result.has_errors or result.has_missing or result.is_success
            True
        """
        url = f"{self.BASE_URL}{self.FOREX_ENDPOINT}/prices"
        params = self._build_forex_price_params(start, end, frequency)
        params["tickers"] = ticker
        headers = self._build_headers()

        self._rate_limit_wait()
        try:
            response = requests.get(url, params=params, headers=headers, timeout=self._timeout)
            response.raise_for_status()
        except requests.RequestException as e:
            return FetchResult(errors={ticker: e})

        data = response.json()
        if not data or not data[0].get("priceData"):
            return FetchResult(missing=[ticker])

        price_data = data[0]["priceData"]
        if not price_data:
            return FetchResult(missing=[ticker])

        df = pd.DataFrame(price_data)
        df = df.rename(columns={"date": "timestamp"})
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df = df.set_index("timestamp")
        df = df[["open", "high", "low", "close", "volume"]]

        market_data = MarketData(
            symbol=ticker,
            data=df,
            source=self.name,
            fetched_at=datetime.now(),
        )
        return FetchResult(data={ticker: market_data})

    def fetch(
        self,
        symbols: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
        interval: str = "1d",
    ) -> FetchResult:
        """Fetch market data for given symbols.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval (e.g. ``"1d"``, ``"1h"``).

        Returns:
            A :class:`FetchResult` containing successful data, hard errors,
            and symbols that returned no data.

        Examples:
            >>> import tempfile
            >>> from quant_trading.data.tiingo_provider import TiingoProvider
            >>> with tempfile.TemporaryDirectory() as cache_dir:
            ...     provider = TiingoProvider(api_key="demo", cache_dir=cache_dir)
            ...     result = provider.fetch(["AAPL"])
            ...     result.is_success or result.has_errors or result.has_missing
            True
        """
        frequency = self.INTERVAL_MAP.get(interval, "daily")
        combined_data: dict[str, MarketData] = {}
        combined_errors: dict[str, Exception] = {}
        combined_missing: list[str] = []

        for symbol in symbols:
            cache_path = self._get_cache_path(symbol, interval, start, end)
            cached = self._load_cache(cache_path)
            if cached is not None:
                combined_data.update(cached.data)
                combined_errors.update(cached.errors)
                combined_missing.extend(cached.missing)
                continue

            ticker, asset_class = self._resolve_symbol(symbol)
            if asset_class == "stock":
                result = self._fetch_stock_prices(ticker, start, end, frequency)
            elif asset_class == "crypto":
                result = self._fetch_crypto_prices(ticker, start, end, frequency)
            elif asset_class == "forex":
                result = self._fetch_forex_prices(ticker, start, end, frequency)
            else:
                result = FetchResult(
                    errors={symbol: ValueError(f"Unknown asset class: {asset_class}")}
                )

            combined_data.update(result.data)
            combined_errors.update(result.errors)
            combined_missing.extend(result.missing)

            if result.is_success and cache_path:
                self._save_cache(cache_path, result)

        return FetchResult(data=combined_data, errors=combined_errors, missing=combined_missing)

    def fetch_latest(self, symbols: list[str]) -> FetchResult:
        """Fetch the latest available market data for given symbols.

        Args:
            symbols: Tickers to fetch.

        Returns:
            A :class:`FetchResult` containing successful data, hard errors,
            and symbols that returned no data. Only the newest bar per symbol
            is returned (not the full window).

        Examples:
            >>> from quant_trading.data.tiingo_provider import TiingoProvider
            >>> provider = TiingoProvider(api_key="demo")
            >>> result = provider.fetch_latest(["AAPL"])
            >>> result.is_success or result.has_errors or result.has_missing
            True
        """
        end = datetime.now()
        start = end - timedelta(days=5)
        result = self.fetch(symbols, start=start, end=end, interval="1d")

        # Return only the newest bar per symbol, consistent with the
        # DataProvider.fetch_latest contract (latest bar without pulling a
        # full history window).
        return _latest_only(result)


def create_tiingo_provider(
    api_key: str | None = None,
    cache_dir: str = "./data/cache",
    cache_ttl_hours: float = 24.0,
    timeout: float = 30.0,
    rate_limit: float = 1.0,
) -> TiingoProvider:
    """Convenience function to create a :class:`TiingoProvider`.

    Args:
        api_key: Tiingo API key.
        cache_dir: Directory for on-disk cache files.
        cache_ttl_hours: Age (in hours) after which cached results expire.
        timeout: HTTP request timeout in seconds.
        rate_limit: Minimum time between requests in seconds.

    Returns:
        A configured :class:`TiingoProvider` instance.

    Examples:
        >>> from quant_trading.data.tiingo_provider import create_tiingo_provider
        >>> provider = create_tiingo_provider(api_key="test")
        >>> provider.name
        'tiingo'
    """
    return TiingoProvider(
        api_key=api_key,
        cache_dir=cache_dir,
        cache_ttl_hours=cache_ttl_hours,
        timeout=timeout,
        rate_limit=rate_limit,
    )


__all__ = [
    "TiingoProvider",
    "create_tiingo_provider",
]
