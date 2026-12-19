"""Yahoo Finance and Alpha Vantage data provider implementations."""

import os
import pickle
from datetime import datetime, timedelta
from typing import Any, ClassVar, cast

import pandas as pd
import requests

from quant_trading.utils.logging import get_logger

from .providers import DataProvider, FetchResult, MarketData, _latest_only

logger = get_logger(__name__)


class YFinanceProvider(DataProvider):
    """Yahoo Finance data provider backed by the ``yfinance`` library.

    Fetches OHLCV history for one or more symbols via ``yfinance.Ticker``
    and caches :class:`FetchResult` objects on disk as pickle files. Cache
    entries are invalidated after ``cache_ttl_hours``. The ``yfinance``
    dependency is imported lazily on first fetch so constructing the
    provider does not require it.

    Attributes:
        _cache_dir: Directory used for on-disk cache files.
        _cache_ttl: Time-to-live for cached results.
        _yf: Lazily imported ``yfinance`` module (``None`` until first use).

    Examples:
        >>> from quant_trading.data.yfinance_provider import YFinanceProvider
        >>> provider = YFinanceProvider(cache_dir="/tmp/yt_cache", cache_ttl_hours=1)
        >>> provider.name
        'yfinance'

    """

    def __init__(
        self,
        cache_dir: str = "./data/cache",
        cache_ttl_hours: float = 24.0,
    ) -> None:
        """Initialize the Yahoo Finance provider.

        Args:
            cache_dir: Directory for on-disk cache files. Created if missing.
            cache_ttl_hours: Age (in hours) after which cached results expire.

        Returns:
            None.

        Examples:
            >>> YFinanceProvider(cache_dir="/tmp/yt_cache_init", cache_ttl_hours=1).name
            'yfinance'

        """
        self._cache_dir = cache_dir
        self._cache_ttl = timedelta(hours=cache_ttl_hours)
        self._yf = None
        if cache_dir:
            os.makedirs(cache_dir, exist_ok=True)

    @property
    def name(self) -> str:
        """Return the provider identifier.

        Returns:
            The string ``"yfinance"``.

        Examples:
            >>> YFinanceProvider(cache_dir="").name
            'yfinance'

        """
        return "yfinance"

    def _get_yf(self) -> Any:
        """Import and cache the ``yfinance`` module on first use.

        Returns:
            The imported ``yfinance`` module.

        Raises:
            ImportError: If ``yfinance`` is not installed.

        """
        if self._yf is None:
            try:
                import yfinance as yf

                self._yf = yf
            except ImportError as err:
                raise ImportError(
                    "yfinance is not installed. Install with: pip install yfinance"
                ) from err
        return self._yf

    def _cache_key(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> str:
        """Build a deterministic on-disk cache filename for a fetch request.

        The filename is order-independent with respect to ``symbols`` (they
        are sorted) and deterministic, so it can be used as a stable cache
        key.

        Args:
            symbols: Tickers for the request.
            start: Optional start of the requested window.
            end: Optional end of the requested window.
            interval: Bar interval.

        Returns:
            A string of the form
            ``"<name>_<sorted_symbols>_<start>_<end>_<interval>.pkl"`` where
            missing dates are rendered as ``"none"``.

        Examples:
            >>> YFinanceProvider(cache_dir="/tmp/yt_cache", cache_ttl_hours=1)._cache_key(["B", "A"], None, None, "1d")
            'yfinance_A,B_none_none_1d.pkl'

        """
        symbols_str = ",".join(sorted(symbols))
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
            >>> YFinanceProvider(cache_dir="/tmp/yt_cache", cache_ttl_hours=1)._cache_path("k.pkl")
            '/tmp/yt_cache/k.pkl'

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
            >>> YFinanceProvider(cache_dir="/tmp/yt_cache", cache_ttl_hours=1)._is_cache_valid("/nonexistent/cache.pkl")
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
            >>> YFinanceProvider(cache_dir="/tmp/yt_cache", cache_ttl_hours=1)._load_cache("/nonexistent/cache.pkl") is None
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
            >>> YFinanceProvider(cache_dir="/tmp/yt_cache", cache_ttl_hours=1)._save_cache("/nonexistent/dir/cache.pkl", FetchResult()) is None
            True

        """
        try:
            with open(path, "wb") as f:
                pickle.dump(result, f)
        except (pickle.PickleError, OSError) as e:
            logger.warning("Failed to save cache to %s: %s", path, e)

    def fetch(
        self,
        symbols: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
        interval: str = "1d",
    ) -> FetchResult:
        """Fetch OHLCV history for one or more symbols from Yahoo Finance.

        Each symbol is fetched via ``yfinance.Ticker``. Symbols that return
        no data are recorded in :attr:`FetchResult.missing`; symbols whose
        fetch raises are recorded in :attr:`FetchResult.errors`. Results are
        cached on disk when ``cache_dir`` is configured.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval (e.g. ``"1d"``, ``"1h"``).

        Returns:
            A :class:`FetchResult` containing successful data, hard errors,
            and symbols that returned no data.

        Examples:
            >>> len(YFinanceProvider(cache_dir="/tmp/yt_fetch_doc", cache_ttl_hours=1).fetch(["AAPL"]).data)  # doctest: +SKIP
            1

        """
        # Try cache first
        if self._cache_dir:
            key = self._cache_key(symbols, start, end, interval)
            path = self._cache_path(key)
            if self._is_cache_valid(path):
                cached = self._load_cache(path)
                if cached is not None:
                    logger.debug("Cache hit for %s", key)
                    return cached
                else:  # pragma: no cover
                    pass

        yf = self._get_yf()
        fetch_result = FetchResult()

        for symbol in symbols:
            try:
                ticker = yf.Ticker(symbol)
                hist = ticker.history(start=start, end=end, interval=interval)

                if hist.empty:
                    logger.warning("No data found for %s", symbol)
                    fetch_result.missing.append(symbol)
                    continue

                # Standardize column names
                hist.columns = [col.lower().replace(" ", "_") for col in hist.columns]

                metadata = {
                    "info": ticker.info,
                    "currency": ticker.info.get("currency", "USD"),
                    "exchange": ticker.info.get("exchange", "UNKNOWN"),
                }

                fetch_result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=hist,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (
                ValueError,
                RuntimeError,
                KeyError,
                ImportError,
                OSError,
                ConnectionError,
                TimeoutError,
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

    def fetch_many(
        self,
        requests: list[dict[str, Any]],
    ) -> dict[str, FetchResult]:
        """Fetch multiple requests using batched multi-ticker downloads.

        Requests sharing the same ``(start, end, interval)`` are grouped and
        served by a single ``yfinance.download`` call (``group_by="ticker"``),
        issuing one HTTP request for the group's symbols instead of N
        per-symbol requests. Each request's result is keyed by
        :meth:`DataProvider._request_key` and the group result is cached on
        disk separately from per-symbol :meth:`fetch` calls.

        Args:
            requests: List of request dicts (each may contain ``symbols``,
                ``start``, ``end``, and ``interval``).

        Returns:
            Mapping of stable request key to :class:`FetchResult`.

        Examples:
            >>> isinstance(YFinanceProvider(cache_dir="/tmp/yt_many_doc", cache_ttl_hours=1).fetch_many([{"symbols": ["AAPL"]}]), dict)  # doctest: +SKIP
            True

        """
        yf = self._get_yf()
        results: dict[str, FetchResult] = {}

        groups: dict[tuple[datetime | None, datetime | None, str], dict[str, list[Any]]] = {}
        order: list[tuple[datetime | None, datetime | None, str]] = []
        for req in requests:
            symbols = req.get("symbols", [])
            start = req.get("start")
            end = req.get("end")
            interval = req.get("interval", "1d")
            range_key = (start, end, interval)
            bucket = groups.get(range_key)
            if bucket is None:
                bucket = {"symbols": [], "reqs": []}
                groups[range_key] = bucket
                order.append(range_key)
            bucket["symbols"].extend(symbols)
            bucket["reqs"].append((symbols, start, end, interval))

        for range_key in order:
            start, end, interval = range_key
            symbols = sorted(set(groups[range_key]["symbols"]))
            group_result = self._fetch_group(yf, symbols, start, end, interval)
            for req_symbols, r_start, r_end, r_interval in groups[range_key]["reqs"]:
                key = self._request_key(req_symbols, r_start, r_end, r_interval)
                results[key] = self._slice_group_result(group_result, req_symbols)

        return results

    def _fetch_group(
        self,
        yf: Any,
        symbols: list[str],
        start: datetime | None,
        end: datetime | None,
        interval: str,
    ) -> FetchResult:
        """Fetch all symbols for one date range with a single download call.

        Issues a single ``yfinance.download`` call for the whole group and
        caches the resulting :class:`FetchResult` on disk separately from
        per-symbol :meth:`fetch` results.

        Args:
            yf: Imported ``yfinance`` module.
            symbols: Tickers to download.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval.

        Returns:
            A :class:`FetchResult` covering the requested symbols.

        """
        if self._cache_dir:
            key = self._group_cache_key(symbols, start, end, interval)
            path = self._cache_path(key)
            if self._is_cache_valid(path):
                cached = self._load_cache(path)
                if cached is not None:
                    logger.debug("Cache hit for %s", key)
                    return cached
                else:  # pragma: no cover
                    pass

        result = FetchResult()
        if symbols:
            try:
                df = yf.download(
                    tickers=symbols,
                    start=start,
                    end=end,
                    interval=interval,
                    group_by="ticker",
                    progress=False,
                )
                result = self._parse_download(df, symbols)
            except (
                ValueError,
                RuntimeError,
                KeyError,
                ImportError,
                OSError,
                ConnectionError,
                TimeoutError,
            ) as e:
                logger.error("Error fetching group %s: %s", symbols, e)
                for symbol in symbols:
                    result.errors[symbol] = e
        else:  # pragma: no cover
            pass

        if self._cache_dir:
            if result.data or result.errors:
                key = self._group_cache_key(symbols, start, end, interval)
                self._save_cache(self._cache_path(key), result)
                logger.debug("Cached group result for %s", key)
            else:  # pragma: no cover
                pass

        return result

    def _parse_download(
        self,
        df: pd.DataFrame | None,
        symbols: list[str],
    ) -> FetchResult:
        """Convert a ``yfinance.download`` (``group_by="ticker"``) result to a :class:`FetchResult`.

        Args:
            df: Raw download result, or ``None``/empty when no data was returned.
            symbols: Tickers that were requested.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        Examples:
            >>> provider = YFinanceProvider(cache_dir="")
            >>> provider._parse_download(None, ["AAPL"]).missing == ["AAPL"]
            True
            >>> idx = pd.date_range("2024-01-01", periods=2, freq="D")
            >>> cols = pd.MultiIndex.from_product([["AAPL", "TSLA"], ["Open", "Close"]])
            >>> df = pd.DataFrame([[1.0, 2.0, 3.0, 4.0], [5.0, 6.0, 7.0, 8.0]], index=idx, columns=cols)
            >>> result = provider._parse_download(df, ["AAPL", "TSLA", "MSFT"])
            >>> result.missing
            ['MSFT']
            >>> sorted(result.data)
            ['AAPL', 'TSLA']
            >>> result.data["AAPL"].data.shape
            (2, 2)

        """
        result = FetchResult()
        if df is None or df.empty or not symbols:
            result.missing.extend(symbols)
            return result

        columns = df.columns
        if isinstance(columns, pd.MultiIndex):
            # yfinance normally returns (ticker, field) columns with
            # group_by="ticker", but some responses swap the levels so fields
            # come first. Pick the level that carries the most requested
            # tickers and normalize so tickers are level 0 before slicing.
            requested = set(symbols)
            level0 = set(columns.get_level_values(0))
            level1 = set(columns.get_level_values(1)) if columns.nlevels > 1 else set()
            swap = len(requested & level1) > len(requested & level0)

            df = df.copy()
            if swap:
                df.columns = columns.swaplevel(0, 1)

            tickers = [str(t) for t in df.columns.get_level_values(0)]
            ticker_set = set(tickers)
            for symbol in symbols:
                if symbol not in ticker_set:
                    result.missing.append(symbol)
                    continue
                hist = cast(pd.DataFrame, df[symbol])
                hist = hist.copy()
                hist.columns = [str(col).lower().replace(" ", "_") for col in hist.columns]
                hist = hist.dropna(how="all")
                if hist.empty:
                    result.missing.append(symbol)
                    continue
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=hist,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata={},
                )
        else:
            hist = df.copy()
            hist.columns = [str(col).lower().replace(" ", "_") for col in hist.columns]
            hist = hist.dropna(how="all")
            if not hist.empty:
                symbol = symbols[0]
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=hist,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata={},
                )
            else:
                result.missing.extend(symbols)
        return result

    def _group_cache_key(
        self,
        symbols: list[str],
        start: datetime | None,
        end: datetime | None,
        interval: str,
    ) -> str:
        """Build a cache filename for a batched group download.

        Distinct from per-symbol cache keys so group results and individual
        ``fetch`` results do not collide.

        Args:
            symbols: Tickers in the group.
            start: Optional start of the requested window.
            end: Optional end of the requested window.
            interval: Bar interval.

        Returns:
            A string of the form
            ``"<name>_group_<sorted_symbols>_<start>_<end>_<interval>.pkl"``
            where missing dates are rendered as ``"none"``.

        Examples:
            >>> YFinanceProvider(cache_dir="/tmp/yt_cache", cache_ttl_hours=1)._group_cache_key(["MSFT", "AAPL"], None, None, "1d")
            'yfinance_group_AAPL,MSFT_none_none_1d.pkl'

        """
        symbols_str = ",".join(sorted(symbols))
        start_str = start.isoformat() if start else "none"
        end_str = end.isoformat() if end else "none"
        return f"{self.name}_group_{symbols_str}_{start_str}_{end_str}_{interval}.pkl"

    def _slice_group_result(
        self,
        group_result: FetchResult,
        symbols: list[str],
    ) -> FetchResult:
        """Pick only the requested symbols out of a group :class:`FetchResult`.

        Args:
            group_result: Full group result returned by :meth:`_fetch_group`.
            symbols: Subset of symbols to keep.

        Returns:
            A new :class:`FetchResult` containing only the requested symbols'
            data/errors, with any absent symbol recorded as missing.

        Examples:
            >>> import pandas as pd
            >>> from quant_trading.data.providers import FetchResult, MarketData
            >>> provider = YFinanceProvider(cache_dir="")
            >>> md = MarketData("AAPL", pd.DataFrame({"close": [1.0]}), "t", pd.Timestamp(0))
            >>> group = FetchResult(data={"AAPL": md}, errors={"MSFT": RuntimeError("boom")})
            >>> sliced = provider._slice_group_result(group, ["AAPL", "MSFT", "GOOG"])
            >>> list(sliced.data)
            ['AAPL']
            >>> list(sliced.errors)
            ['MSFT']
            >>> sliced.missing
            ['GOOG']

        """
        sliced = FetchResult()
        for symbol in symbols:
            if symbol in group_result.data:
                sliced.data[symbol] = group_result.data[symbol]
            elif symbol in group_result.errors:
                sliced.errors[symbol] = group_result.errors[symbol]
            else:
                sliced.missing.append(symbol)
        return sliced

    def fetch_latest(self, symbols: list[str]) -> FetchResult:
        """Fetch the most recent market data for the given symbols.

        Issues a 1-minute interval fetch covering the last two days and
        returns only the newest bar per symbol.

        Args:
            symbols: Tickers to fetch.

        Returns:
            A :class:`FetchResult` containing the latest bar per symbol.

        Examples:
            >>> isinstance(YFinanceProvider(cache_dir="/tmp/yt_latest_doc", cache_ttl_hours=1).fetch_latest(["AAPL"]), FetchResult)  # doctest: +SKIP
            True

        """
        end = datetime.now()
        start = end - timedelta(days=2)
        result = self.fetch(symbols, start=start, end=end, interval="1m")

        # Return only the newest bar per symbol, consistent with the
        # DataProvider.fetch_latest contract (latest bar without pulling a
        # full history window).
        return _latest_only(result)


class AlphaVantageProvider(DataProvider):
    """Alpha Vantage data provider backed by the Alpha Vantage REST API.

    Supports a wide range of endpoints (daily/weekly/monthly time series,
    intraday, real-time quotes, technical indicators, sector performance,
    commodities, economic indicators, FX, crypto, symbol search, and more).
    Responses are normalized into :class:`MarketData` DataFrames and cached
    on disk as pickle files when ``cache_dir`` is configured.

    Attributes:
        BASE_URL: Base URL for Alpha Vantage API requests.
        _api_key: API key used for requests (defaults to ``"demo"``).
        _cache_dir: Directory used for on-disk cache files.
        _cache_ttl: Time-to-live for cached results.
        _timeout: HTTP request timeout in seconds.
        _warn_on_demo: Whether to warn when using the demo key.

    Examples:
        >>> from quant_trading.data.yfinance_provider import AlphaVantageProvider
        >>> provider = AlphaVantageProvider(cache_dir="/tmp/av_cache")
        >>> provider.name
        'alphavantage'

    """

    BASE_URL = "https://www.alphavantage.co/query"

    INTRADAY_INTERVALS: ClassVar[dict[str, str]] = {
        "1m": "1min",
        "5m": "5min",
        "15m": "15min",
        "30m": "30min",
        "1h": "60min",
        "60m": "60min",
    }

    WEEKLY_INTERVALS: ClassVar[set[str]] = {"1w", "weekly", "week"}
    WEEKLY_ADJUSTED_INTERVALS: ClassVar[set[str]] = {"1wa", "weekly_adjusted"}
    MONTHLY_INTERVALS: ClassVar[set[str]] = {"1mo", "monthly", "month"}
    MONTHLY_ADJUSTED_INTERVALS: ClassVar[set[str]] = {"1ma", "monthly_adjusted"}
    QUOTE_INTERVALS: ClassVar[set[str]] = {"quote", "realtime", "rt"}
    MARKET_STATUS_INTERVALS: ClassVar[set[str]] = {"market_status", "marketstatus"}
    FX_DAILY_INTERVALS: ClassVar[set[str]] = {"fx_daily", "fx", "forex_daily"}
    FX_INTRADAY_INTERVALS: ClassVar[set[str]] = {
        "fx_intraday",
        "fx_1m",
        "fx_5m",
        "fx_15m",
        "fx_30m",
        "fx_60m",
    }
    CRYPTO_INTERVALS: ClassVar[set[str]] = {
        "crypto_daily",
        "crypto_weekly",
        "crypto_monthly",
        "crypto_intraday",
    }
    DIGITAL_CURRENCY_INTERVALS: ClassVar[set[str]] = {
        "digital_daily",
        "digital_weekly",
        "digital_monthly",
        "digital_intraday",
    }
    CURRENCY_EXCHANGE_RATE_INTERVALS: ClassVar[set[str]] = {
        "fx_rate",
        "currency_exchange_rate",
        "forex_rate",
    }
    SYMBOL_SEARCH_INTERVALS: ClassVar[set[str]] = {
        "symbol_search",
        "search_symbols",
        "symbol_lookup",
    }
    TECHNICAL_INDICATORS: ClassVar[set[str]] = {
        "sma",
        "ema",
        "rsi",
        "macd",
        "stoch",
        "bbands",
        "adx",
        "cci",
        "roc",
        "willr",
        "mom",
        "trix",
        "obv",
        "ad",
        "adxr",
        "aroondown",
        "aroonup",
        "atr",
        "mfi",
        "ultosc",
        "vwap",
        "plus_di",
        "minus_di",
        "plus_dm",
        "minus_dm",
        "stochf",
        "stochrsi",
        "dx",
        "slowk",
        "slowd",
        "fastk",
        "fastd",
    }
    SECTOR_INTERVALS: ClassVar[set[str]] = {"sector", "sector_performance", "sectors"}
    COMMODITIES_INTERVALS: ClassVar[set[str]] = {
        "wti",
        "brent",
        "natural_gas",
        "copper",
        "aluminum",
        "corn",
        "wheat",
        "cotton",
        "sugar",
        "coffee",
        "all_commodities",
    }
    GOLD_INTERVALS: ClassVar[set[str]] = {"gold", "silver"}
    COMMODITY_FUNCTION_MAP: ClassVar[dict[str, str]] = {
        "wti": "WTI",
        "brent": "BRENT",
        "natural_gas": "NATURAL_GAS",
        "copper": "COPPER",
        "aluminum": "ALUMINUM",
        "corn": "CORN",
        "wheat": "WHEAT",
        "cotton": "COTTON",
        "sugar": "SUGAR",
        "coffee": "COFFEE",
        "all_commodities": "ALL_COMMODITIES",
    }
    ECONOMIC_INDICATORS: ClassVar[set[str]] = {
        "gdp",
        "real_gdp",
        "gdp_per_capita",
        "cpi",
        "inflation",
        "retail_sales",
        "durables",
        "unemployment",
        "nonfarm_payroll",
        "interest_rate",
        "fed_funds_rate",
        "treasury_yield",
        "consumer_sentiment",
    }
    ECONOMIC_FUNCTION_MAP: ClassVar[dict[str, str]] = {
        "gdp": "REAL_GDP",
        "real_gdp": "REAL_GDP",
        "gdp_per_capita": "REAL_GDP_PER_CAPITA",
        "cpi": "CPI",
        "inflation": "INFLATION",
        "retail_sales": "RETAIL_SALES",
        "durables": "DURABLES",
        "unemployment": "UNEMPLOYMENT",
        "nonfarm_payroll": "NONFARM_PAYROLL",
        "interest_rate": "FEDERAL_FUNDS_RATE",
        "fed_funds_rate": "FEDERAL_FUNDS_RATE",
        "treasury_yield": "TREASURY_YIELD",
        "consumer_sentiment": "CONSUMER_SENTIMENT",
    }

    def __init__(
        self,
        api_key: str | None = None,
        cache_dir: str = "./data/cache",
        cache_ttl_hours: float = 24.0,
        timeout: float = 30.0,
        warn_on_demo: bool = True,
    ) -> None:
        """Initialize the Alpha Vantage provider.

        Args:
            api_key: Alpha Vantage API key. Defaults to ``"demo"`` when not
                provided (rate-limited, suitable for testing).
            cache_dir: Directory for on-disk cache files. Created if missing.
            cache_ttl_hours: Age (in hours) after which cached results expire.
            timeout: HTTP request timeout in seconds.
            warn_on_demo: When True and the demo key is used, emit a warning
                about rate limits.

        Returns:
            None.

        Examples:
            >>> AlphaVantageProvider(cache_dir="/tmp/av_cache_init", warn_on_demo=False).name
            'alphavantage'

        """
        self._api_key = api_key or "demo"
        self._cache_dir = cache_dir
        self._cache_ttl = timedelta(hours=cache_ttl_hours)
        self._timeout = timeout
        self._warn_on_demo = warn_on_demo
        if cache_dir:
            os.makedirs(cache_dir, exist_ok=True)
        if self._warn_on_demo and self._api_key == "demo":
            logger.warning(
                "Using Alpha Vantage demo API key. "
                "This key is rate limited (5 calls/min, 500 calls/day). "
                "For production use, get a free API key from https://www.alphavantage.co/support/#api-key"
            )

    @property
    def name(self) -> str:
        """Return the provider identifier.

        Returns:
            The string ``"alphavantage"``.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False).name
            'alphavantage'

        """
        return "alphavantage"

    def _cache_key(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> str:
        """Build a deterministic on-disk cache filename for a fetch request.

        The filename is order-independent with respect to ``symbols`` (they
        are sorted) and deterministic, so it can be used as a stable cache
        key.

        Args:
            symbols: Tickers for the request.
            start: Optional start of the requested window.
            end: Optional end of the requested window.
            interval: Bar interval.

        Returns:
            A string of the form
            ``"<name>_<sorted_symbols>_<start>_<end>_<interval>.pkl"`` where
            missing dates are rendered as ``"none"``.

        Examples:
            >>> AlphaVantageProvider(cache_dir="/tmp/av_cache", warn_on_demo=False)._cache_key(["B", "A"], None, None, "1d")
            'alphavantage_A,B_none_none_1d.pkl'

        """
        symbols_str = ",".join(sorted(symbols))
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
            >>> AlphaVantageProvider(cache_dir="/tmp/av_cache", warn_on_demo=False)._cache_path("k.pkl")
            '/tmp/av_cache/k.pkl'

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
            >>> AlphaVantageProvider(cache_dir="/tmp/av_cache", warn_on_demo=False)._is_cache_valid("/nonexistent/cache.pkl")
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
            >>> AlphaVantageProvider(cache_dir="/tmp/av_cache", warn_on_demo=False)._load_cache("/nonexistent/cache.pkl") is None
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
            >>> AlphaVantageProvider(cache_dir="/tmp/av_cache", warn_on_demo=False)._save_cache("/nonexistent/dir/cache.pkl", FetchResult()) is None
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
            >>> from quant_trading.data.yfinance_provider import AlphaVantageProvider
            >>> AlphaVantageProvider._request_key(["MSFT", "AAPL"], datetime(2024, 1, 1), datetime(2024, 1, 15), "1d")
            'AAPL,MSFT|2024-01-01T00:00:00|2024-01-15T00:00:00|1d'

        """
        symbols_str = ",".join(sorted(symbols))
        start_str = start.isoformat() if start else "none"
        end_str = end.isoformat() if end else "none"
        return f"{symbols_str}|{start_str}|{end_str}|{interval}"

    def _build_daily_params(self, symbol: str) -> dict[str, str]:
        """Build query parameters for the TIME_SERIES_DAILY_ADJUSTED endpoint.

        Args:
            symbol: Ticker symbol to fetch.

        Returns:
            Dict of query parameters for the Alpha Vantage API.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_daily_params("AAPL")
            {'function': 'TIME_SERIES_DAILY_ADJUSTED', 'symbol': 'AAPL', 'apikey': 'demo', 'outputsize': 'full', 'datatype': 'json'}

        """
        return {
            "function": "TIME_SERIES_DAILY_ADJUSTED",
            "symbol": symbol,
            "apikey": self._api_key,
            "outputsize": "full",
            "datatype": "json",
        }

    def _build_batch_params(self, symbols: list[str]) -> dict[str, str]:
        """Build query parameters for the BATCH_STOCK_PRICES endpoint.

        Args:
            symbols: Tickers to fetch real-time quotes for.

        Returns:
            Dict of query parameters for the Alpha Vantage API.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_batch_params(["AAPL", "MSFT"])
            {'function': 'BATCH_STOCK_PRICES', 'symbols': 'AAPL,MSFT', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "BATCH_STOCK_PRICES",
            "symbols": ",".join(symbols),
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_intraday_params(self, symbol: str, interval: str) -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            symbol: Ticker to fetch.
            interval: Intraday interval (e.g. ``"1m"``, ``"5m"``, ``"1h"``).

        Returns:
            Dict of query parameters for the TIME_SERIES_INTRADAY endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_intraday_params("AAPL", "5m")
            {'function': 'TIME_SERIES_INTRADAY', 'symbol': 'AAPL', 'interval': '5min', 'apikey': 'demo', 'outputsize': 'full', 'datatype': 'json'}

        """
        av_interval = self.INTRADAY_INTERVALS.get(interval, interval)
        return {
            "function": "TIME_SERIES_INTRADAY",
            "symbol": symbol,
            "interval": av_interval,
            "apikey": self._api_key,
            "outputsize": "full",
            "datatype": "json",
        }

    def _build_weekly_params(self, symbol: str) -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            symbol: Ticker to fetch.

        Returns:
            Dict of query parameters for the TIME_SERIES_WEEKLY endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_weekly_params("AAPL")
            {'function': 'TIME_SERIES_WEEKLY', 'symbol': 'AAPL', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "TIME_SERIES_WEEKLY",
            "symbol": symbol,
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_weekly_adjusted_params(self, symbol: str) -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            symbol: Ticker to fetch.

        Returns:
            Dict of query parameters for the TIME_SERIES_WEEKLY_ADJUSTED endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_weekly_adjusted_params("AAPL")
            {'function': 'TIME_SERIES_WEEKLY_ADJUSTED', 'symbol': 'AAPL', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "TIME_SERIES_WEEKLY_ADJUSTED",
            "symbol": symbol,
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_monthly_params(self, symbol: str) -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            symbol: Ticker to fetch.

        Returns:
            Dict of query parameters for the TIME_SERIES_MONTHLY endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_monthly_params("AAPL")
            {'function': 'TIME_SERIES_MONTHLY', 'symbol': 'AAPL', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "TIME_SERIES_MONTHLY",
            "symbol": symbol,
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_monthly_adjusted_params(self, symbol: str) -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            symbol: Ticker to fetch.

        Returns:
            Dict of query parameters for the TIME_SERIES_MONTHLY_ADJUSTED endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_monthly_adjusted_params("AAPL")
            {'function': 'TIME_SERIES_MONTHLY_ADJUSTED', 'symbol': 'AAPL', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "TIME_SERIES_MONTHLY_ADJUSTED",
            "symbol": symbol,
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_global_quote_params(self, symbol: str) -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            symbol: Ticker to fetch a real-time quote for.

        Returns:
            Dict of query parameters for the GLOBAL_QUOTE endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_global_quote_params("AAPL")
            {'function': 'GLOBAL_QUOTE', 'symbol': 'AAPL', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "GLOBAL_QUOTE",
            "symbol": symbol,
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_symbol_search_params(self, query: str) -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            query: Search query (company name or ticker symbol fragment).

        Returns:
            Dict of query parameters for the SYMBOL_SEARCH endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_symbol_search_params("AAPL")
            {'function': 'SYMBOL_SEARCH', 'keywords': 'AAPL', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "SYMBOL_SEARCH",
            "keywords": query,
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_market_status_params(self) -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Returns:
            Dict of query parameters for the MARKET_STATUS endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_market_status_params()
            {'function': 'MARKET_STATUS', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "MARKET_STATUS",
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_sector_params(self) -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Returns:
            Dict of query parameters for the SECTOR_PERFORMANCE endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_sector_params()
            {'function': 'SECTOR', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "SECTOR",
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_gold_spot_params(self, symbol: str) -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            symbol: ``"GOLD"``/``"XAU"`` for gold or ``"SILVER"``/``"XAG"`` for silver.

        Returns:
            Dict of query parameters for the GOLD_SILVER_SPOT endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_gold_spot_params("GOLD")
            {'function': 'GOLD_SILVER_SPOT', 'symbol': 'GOLD', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "GOLD_SILVER_SPOT",
            "symbol": symbol,
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_gold_history_params(self, symbol: str, interval: str = "daily") -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            symbol: ``"GOLD"``/``"XAU"`` for gold or ``"SILVER"``/``"XAG"`` for silver.
            interval: ``"daily"``, ``"weekly"``, or ``"monthly"``.

        Returns:
            Dict of query parameters for the GOLD_SILVER_HISTORY endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_gold_history_params("GOLD")
            {'function': 'GOLD_SILVER_HISTORY', 'symbol': 'GOLD', 'interval': 'daily', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "GOLD_SILVER_HISTORY",
            "symbol": symbol,
            "interval": interval,
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_commodity_params(self, function: str, interval: str = "monthly") -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            function: Commodity function name (e.g. ``"WTI"``, ``"BRENT"``, ``"COPPER"``).
            interval: Frequency of the returned time series.

        Returns:
            Dict of query parameters for the commodity endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_commodity_params("WTI")
            {'function': 'WTI', 'apikey': 'demo', 'datatype': 'json', 'interval': 'monthly'}

        """
        params: dict[str, str] = {
            "function": function,
            "apikey": self._api_key,
            "datatype": "json",
        }
        if interval:
            params["interval"] = interval
        else:  # pragma: no cover
            pass
        return params

    def _build_economic_indicator_params(self, function: str, **kwargs: Any) -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            function: Economic indicator function name (e.g. ``"REAL_GDP"``, ``"CPI"``).
            **kwargs: Additional params such as ``interval``/``maturity``.

        Returns:
            Dict of query parameters for the economic indicator endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_economic_indicator_params("REAL_GDP")
            {'function': 'REAL_GDP', 'apikey': 'demo', 'datatype': 'json'}

        """
        params: dict[str, str] = {
            "function": function,
            "apikey": self._api_key,
            "datatype": "json",
        }
        for key, value in kwargs.items():
            if value is not None:
                params[key] = str(value)
        return params

    def _build_fx_daily_params(self, from_symbol: str, to_symbol: str) -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            from_symbol: Currency code to convert from (e.g. ``"USD"``).
            to_symbol: Currency code to convert to (e.g. ``"EUR"``).

        Returns:
            Dict of query parameters for the FX_DAILY endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_fx_daily_params("USD", "EUR")
            {'function': 'FX_DAILY', 'from_symbol': 'USD', 'to_symbol': 'EUR', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "FX_DAILY",
            "from_symbol": from_symbol,
            "to_symbol": to_symbol,
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_fx_intraday_params(
        self, from_symbol: str, to_symbol: str, interval: str
    ) -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            from_symbol: Currency code to convert from.
            to_symbol: Currency code to convert to.
            interval: Intraday interval (e.g. ``"fx_5m"``).

        Returns:
            Dict of query parameters for the FX_INTRADAY endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_fx_intraday_params("USD", "EUR", "fx_5m")
            {'function': 'FX_INTRADAY', 'from_symbol': 'USD', 'to_symbol': 'EUR', 'interval': '5min', 'apikey': 'demo', 'datatype': 'json'}

        """
        av_interval = self.INTRADAY_INTERVALS.get(interval.replace("fx_", ""), interval)
        return {
            "function": "FX_INTRADAY",
            "from_symbol": from_symbol,
            "to_symbol": to_symbol,
            "interval": av_interval,
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_currency_exchange_rate_params(
        self, from_currency: str, to_currency: str
    ) -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            from_currency: Currency code to convert from.
            to_currency: Currency code to convert to.

        Returns:
            Dict of query parameters for the CURRENCY_EXCHANGE_RATE endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_currency_exchange_rate_params("USD", "EUR")
            {'function': 'CURRENCY_EXCHANGE_RATE', 'from_currency': 'USD', 'to_currency': 'EUR', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "CURRENCY_EXCHANGE_RATE",
            "from_currency": from_currency,
            "to_currency": to_currency,
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_crypto_daily_params(self, symbol: str, market: str = "USD") -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            symbol: Cryptocurrency symbol (e.g. ``"BTC"``).
            market: Market/currency code (default ``"USD"``).

        Returns:
            Dict of query parameters for the DIGITAL_CURRENCY_DAILY endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_crypto_daily_params("BTC")
            {'function': 'DIGITAL_CURRENCY_DAILY', 'symbol': 'BTC', 'market': 'USD', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "DIGITAL_CURRENCY_DAILY",
            "symbol": symbol,
            "market": market,
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_crypto_weekly_params(self, symbol: str, market: str = "USD") -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            symbol: Cryptocurrency symbol.
            market: Market/currency code (default ``"USD"``).

        Returns:
            Dict of query parameters for the DIGITAL_CURRENCY_WEEKLY endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_crypto_weekly_params("BTC")
            {'function': 'DIGITAL_CURRENCY_WEEKLY', 'symbol': 'BTC', 'market': 'USD', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "DIGITAL_CURRENCY_WEEKLY",
            "symbol": symbol,
            "market": market,
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_crypto_monthly_params(self, symbol: str, market: str = "USD") -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            symbol: Cryptocurrency symbol.
            market: Market/currency code (default ``"USD"``).

        Returns:
            Dict of query parameters for the DIGITAL_CURRENCY_MONTHLY endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_crypto_monthly_params("BTC")
            {'function': 'DIGITAL_CURRENCY_MONTHLY', 'symbol': 'BTC', 'market': 'USD', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "DIGITAL_CURRENCY_MONTHLY",
            "symbol": symbol,
            "market": market,
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_crypto_intraday_params(
        self, symbol: str, market: str = "USD", interval: str = "5min"
    ) -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            symbol: Cryptocurrency symbol.
            market: Market/currency code (default ``"USD"``).
            interval: Intraday interval (default ``"5min"``).

        Returns:
            Dict of query parameters for the DIGITAL_CURRENCY_INTRADAY endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_crypto_intraday_params("BTC")
            {'function': 'DIGITAL_CURRENCY_INTRADAY', 'symbol': 'BTC', 'market': 'USD', 'interval': '5min', 'apikey': 'demo', 'datatype': 'json'}

        """
        return {
            "function": "DIGITAL_CURRENCY_INTRADAY",
            "symbol": symbol,
            "market": market,
            "interval": interval,
            "apikey": self._api_key,
            "datatype": "json",
        }

    def _build_technical_indicator_params(
        self,
        symbol: str,
        indicator: str = "SMA",
        interval: str = "daily",
        time_period: int = 20,
        series_type: str = "close",
        **kwargs: Any,
    ) -> dict[str, str]:
        """Build query parameters for the Alpha Vantage endpoint.

        Args:
            symbol: Ticker symbol.
            indicator: Indicator name (e.g. ``"SMA"``, ``"RSI"``).
            interval: Time-series resolution (e.g. ``"daily"``, ``"5min"``).
            time_period: Indicator lookback period.
            series_type: Price series type (e.g. ``"close"``).
            **kwargs: Additional indicator-specific parameters.

        Returns:
            Dict of query parameters for the technical indicator endpoint.

        Examples:
            >>> AlphaVantageProvider(cache_dir="", warn_on_demo=False)._build_technical_indicator_params("AAPL")
            {'function': 'SMA', 'symbol': 'AAPL', 'interval': 'daily', 'time_period': '20', 'series_type': 'close', 'apikey': 'demo', 'datatype': 'json'}

        """
        params = {
            "function": indicator.upper(),
            "symbol": symbol,
            "interval": interval,
            "time_period": str(time_period),
            "series_type": series_type,
            "apikey": self._api_key,
            "datatype": "json",
        }
        for k, v in kwargs.items():
            params[k] = str(v)
        return params

    def _parse_intraday_response(
        self, symbol: str, data: dict[str, Any], start: datetime | None, end: datetime | None
    ) -> pd.DataFrame | None:
        """Parse an Alpha Vantage response into a normalized structure.

        Args:
            symbol: Ticker the response applies to.
            data: Raw Alpha Vantage JSON response.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.

        Returns:
            DataFrame indexed by timestamp with OHLCV columns, or ``None`` when no series is present.

        Examples:
            >>> provider = AlphaVantageProvider(cache_dir="", warn_on_demo=False)
            >>> provider._parse_intraday_response("AAPL", {}, None, None) is None
            True
            >>> df = provider._parse_intraday_response("AAPL", {"Time Series (5min)": {"2024-01-05 10:00:00": {"1. open": "150.0", "2. high": "151.0", "3. low": "149.0", "4. close": "150.5", "5. volume": "1000"}}}, None, None)
            >>> list(df.columns)
            ['open', 'high', 'low', 'close', 'volume']
            >>> df.shape
            (1, 5)

        """
        # Find the time series key (e.g., "Time Series (5min)")
        time_series_key = None
        for key in data:
            if key.startswith("Time Series"):
                time_series_key = key
                break

        if not time_series_key:
            return None

        time_series = data.get(time_series_key)
        if not time_series:
            return None

        records = []
        for date_str, values in time_series.items():
            try:
                date = datetime.strptime(date_str, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue

            if start and date < start:
                continue
            if end and date > end:
                continue

            records.append(
                {
                    "date": date,
                    "open": float(values.get("1. open", 0)),
                    "high": float(values.get("2. high", 0)),
                    "low": float(values.get("3. low", 0)),
                    "close": float(values.get("4. close", 0)),
                    "volume": int(values.get("5. volume", 0)),
                }
            )

        if not records:
            return None

        df = pd.DataFrame(records)
        df = df.set_index("date").sort_index()
        new_cols = [col.lower().replace(" ", "_") for col in df.columns]
        df.columns = new_cols
        return cast(pd.DataFrame, df)

    def _parse_daily_response(
        self, symbol: str, data: dict[str, Any], start: datetime | None, end: datetime | None
    ) -> pd.DataFrame | None:
        """Parse an Alpha Vantage response into a normalized structure.

        Args:
            symbol: Ticker the response applies to.
            data: Raw Alpha Vantage JSON response.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.

        Returns:
            DataFrame indexed by date with OHLCV/adjusted columns, or ``None`` when no series is present.

        Examples:
            >>> provider = AlphaVantageProvider(cache_dir="", warn_on_demo=False)
            >>> provider._parse_daily_response("AAPL", {}, None, None) is None
            True
            >>> df = provider._parse_daily_response("AAPL", {"Time Series (Daily)": {"2024-01-05": {"1. open": "100.0", "2. high": "110.0", "3. low": "95.0", "4. close": "105.0", "5. adjusted close": "104.0", "6. volume": "1000", "7. dividend amount": "0.5", "8. split coefficient": "1.0"}}}, None, None)
            >>> list(df.columns)
            ['open', 'high', 'low', 'close', 'adjusted_close', 'volume', 'dividend_amount', 'split_coefficient']
            >>> df.shape
            (1, 8)

        """
        time_series = data.get("Time Series (Daily)")
        if not time_series:
            return None

        records = []
        for date_str, values in time_series.items():
            try:
                date = datetime.strptime(date_str, "%Y-%m-%d")
            except ValueError:
                continue

            if start and date < start:
                continue
            if end and date > end:
                continue

            records.append(
                {
                    "date": date,
                    "open": float(values.get("1. open", 0)),
                    "high": float(values.get("2. high", 0)),
                    "low": float(values.get("3. low", 0)),
                    "close": float(values.get("4. close", 0)),
                    "adjusted_close": float(values.get("5. adjusted close", 0)),
                    "volume": int(values.get("6. volume", 0)),
                    "dividend_amount": float(values.get("7. dividend amount", 0)),
                    "split_coefficient": float(values.get("8. split coefficient", 0)),
                }
            )

        if not records:
            return None

        df = pd.DataFrame(records)
        df = df.set_index("date").sort_index()
        # mypy: column assignment returns Any, but we know it's DataFrame
        new_cols = [col.lower().replace(" ", "_") for col in df.columns]
        df.columns = new_cols
        return cast(pd.DataFrame, df)

    def _parse_batch_response(
        self, symbols: list[str], data: dict[str, Any]
    ) -> dict[str, pd.DataFrame]:
        """Parse BATCH_STOCK_PRICES response into per-symbol DataFrames.

        Args:
            symbols: Tickers that were requested.
            data: Raw Alpha Vantage JSON response.

        Returns:
            Mapping of symbol to single-row DataFrame of latest quote data.

        """
        result = {}
        stock_prices = data.get("Stock Prices", [])
        for item in stock_prices:
            symbol = item.get("1. symbol")
            if symbol in symbols:
                df = pd.DataFrame(
                    [
                        {
                            "date": datetime.now().date(),
                            "open": float(item.get("2. open", 0)),
                            "high": float(item.get("3. high", 0)),
                            "low": float(item.get("4. low", 0)),
                            "price": float(item.get("5. price", 0)),
                            "volume": int(item.get("6. volume", 0)),
                        }
                    ]
                )
                df = df.set_index("date")
                df.columns = [col.lower().replace(" ", "_") for col in df.columns]
                result[symbol] = df
        return result

    def _parse_weekly_response(
        self, symbol: str, data: dict[str, Any], start: datetime | None, end: datetime | None
    ) -> pd.DataFrame | None:
        """Parse an Alpha Vantage response into a normalized structure.

        Args:
            symbol: Ticker the response applies to.
            data: Raw Alpha Vantage JSON response.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.

        Returns:
            DataFrame indexed by date with OHLCV columns, or ``None`` when no series is present.

        Examples:
            >>> provider = AlphaVantageProvider(cache_dir="", warn_on_demo=False)
            >>> provider._parse_weekly_response("AAPL", {}, None, None) is None
            True
            >>> df = provider._parse_weekly_response("AAPL", {"Weekly Time Series": {"2024-01-05": {"1. open": "100.0", "2. high": "110.0", "3. low": "95.0", "4. close": "105.0", "5. volume": "1000"}}}, None, None)
            >>> list(df.columns)
            ['open', 'high', 'low', 'close', 'volume']
            >>> df.shape
            (1, 5)

        """
        time_series = data.get("Weekly Time Series")
        if not time_series:
            return None

        records = []
        for date_str, values in time_series.items():
            try:
                date = datetime.strptime(date_str, "%Y-%m-%d")
            except ValueError:
                continue

            if start and date < start:
                continue
            if end and date > end:
                continue

            records.append(
                {
                    "date": date,
                    "open": float(values.get("1. open", 0)),
                    "high": float(values.get("2. high", 0)),
                    "low": float(values.get("3. low", 0)),
                    "close": float(values.get("4. close", 0)),
                    "volume": int(values.get("5. volume", 0)),
                }
            )

        if not records:
            return None

        df = pd.DataFrame(records)
        df = df.set_index("date").sort_index()
        new_cols = [col.lower().replace(" ", "_") for col in df.columns]
        df.columns = new_cols
        return cast(pd.DataFrame, df)

    def _parse_weekly_adjusted_response(
        self, symbol: str, data: dict[str, Any], start: datetime | None, end: datetime | None
    ) -> pd.DataFrame | None:
        """Parse an Alpha Vantage response into a normalized structure.

        Args:
            symbol: Ticker the response applies to.
            data: Raw Alpha Vantage JSON response.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.

        Returns:
            DataFrame indexed by date with OHLCV/adjusted columns, or ``None`` when no series is present.

        Examples:
            >>> provider = AlphaVantageProvider(cache_dir="", warn_on_demo=False)
            >>> provider._parse_weekly_adjusted_response("AAPL", {}, None, None) is None
            True
            >>> df = provider._parse_weekly_adjusted_response("AAPL", {"Weekly Adjusted Time Series": {"2024-01-05": {"1. open": "100.0", "2. high": "110.0", "3. low": "95.0", "4. close": "105.0", "5. adjusted close": "104.0", "6. volume": "1000", "7. dividend amount": "0.5", "8. split coefficient": "1.0"}}}, None, None)
            >>> list(df.columns)
            ['open', 'high', 'low', 'close', 'adjusted_close', 'volume', 'dividend_amount', 'split_coefficient']
            >>> df.shape
            (1, 8)

        """
        time_series = data.get("Weekly Adjusted Time Series")
        if not time_series:
            return None

        records = []
        for date_str, values in time_series.items():
            try:
                date = datetime.strptime(date_str, "%Y-%m-%d")
            except ValueError:
                continue

            if start and date < start:
                continue
            if end and date > end:
                continue

            records.append(
                {
                    "date": date,
                    "open": float(values.get("1. open", 0)),
                    "high": float(values.get("2. high", 0)),
                    "low": float(values.get("3. low", 0)),
                    "close": float(values.get("4. close", 0)),
                    "adjusted_close": float(values.get("5. adjusted close", 0)),
                    "volume": int(values.get("6. volume", 0)),
                    "dividend_amount": float(values.get("7. dividend amount", 0)),
                    "split_coefficient": float(values.get("8. split coefficient", 0)),
                }
            )

        if not records:
            return None

        df = pd.DataFrame(records)
        df = df.set_index("date").sort_index()
        new_cols = [col.lower().replace(" ", "_") for col in df.columns]
        df.columns = new_cols
        return cast(pd.DataFrame, df)

    def _parse_monthly_response(
        self, symbol: str, data: dict[str, Any], start: datetime | None, end: datetime | None
    ) -> pd.DataFrame | None:
        """Parse an Alpha Vantage response into a normalized structure.

        Args:
            symbol: Ticker the response applies to.
            data: Raw Alpha Vantage JSON response.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.

        Returns:
            DataFrame indexed by date with OHLCV columns, or ``None`` when no series is present.

        Examples:
            >>> provider = AlphaVantageProvider(cache_dir="", warn_on_demo=False)
            >>> provider._parse_monthly_response("AAPL", {}, None, None) is None
            True
            >>> df = provider._parse_monthly_response("AAPL", {"Monthly Time Series": {"2024-01-31": {"1. open": "100.0", "2. high": "110.0", "3. low": "95.0", "4. close": "105.0", "5. volume": "1000"}}}, None, None)
            >>> list(df.columns)
            ['open', 'high', 'low', 'close', 'volume']
            >>> df.shape
            (1, 5)

        """
        time_series = data.get("Monthly Time Series")
        if not time_series:
            return None

        records = []
        for date_str, values in time_series.items():
            try:
                date = datetime.strptime(date_str, "%Y-%m-%d")
            except ValueError:
                continue

            if start and date < start:
                continue
            if end and date > end:
                continue

            records.append(
                {
                    "date": date,
                    "open": float(values.get("1. open", 0)),
                    "high": float(values.get("2. high", 0)),
                    "low": float(values.get("3. low", 0)),
                    "close": float(values.get("4. close", 0)),
                    "volume": int(values.get("5. volume", 0)),
                }
            )

        if not records:
            return None

        df = pd.DataFrame(records)
        df = df.set_index("date").sort_index()
        new_cols = [col.lower().replace(" ", "_") for col in df.columns]
        df.columns = new_cols
        return cast(pd.DataFrame, df)

    def _parse_monthly_adjusted_response(
        self, symbol: str, data: dict[str, Any], start: datetime | None, end: datetime | None
    ) -> pd.DataFrame | None:
        """Parse an Alpha Vantage response into a normalized structure.

        Args:
            symbol: Ticker the response applies to.
            data: Raw Alpha Vantage JSON response.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.

        Returns:
            DataFrame indexed by date with OHLCV/adjusted columns, or ``None`` when no series is present.

        Examples:
            >>> provider = AlphaVantageProvider(cache_dir="", warn_on_demo=False)
            >>> provider._parse_monthly_adjusted_response("AAPL", {}, None, None) is None
            True
            >>> df = provider._parse_monthly_adjusted_response("AAPL", {"Monthly Adjusted Time Series": {"2024-01-31": {"1. open": "100.0", "2. high": "110.0", "3. low": "95.0", "4. close": "105.0", "5. adjusted close": "104.0", "6. volume": "1000", "7. dividend amount": "0.5", "8. split coefficient": "1.0"}}}, None, None)
            >>> list(df.columns)
            ['open', 'high', 'low', 'close', 'adjusted_close', 'volume', 'dividend_amount', 'split_coefficient']
            >>> df.shape
            (1, 8)

        """
        time_series = data.get("Monthly Adjusted Time Series")
        if not time_series:
            return None

        records = []
        for date_str, values in time_series.items():
            try:
                date = datetime.strptime(date_str, "%Y-%m-%d")
            except ValueError:
                continue

            if start and date < start:
                continue
            if end and date > end:
                continue

            records.append(
                {
                    "date": date,
                    "open": float(values.get("1. open", 0)),
                    "high": float(values.get("2. high", 0)),
                    "low": float(values.get("3. low", 0)),
                    "close": float(values.get("4. close", 0)),
                    "adjusted_close": float(values.get("5. adjusted close", 0)),
                    "volume": int(values.get("6. volume", 0)),
                    "dividend_amount": float(values.get("7. dividend amount", 0)),
                    "split_coefficient": float(values.get("8. split coefficient", 0)),
                }
            )

        if not records:
            return None

        df = pd.DataFrame(records)
        df = df.set_index("date").sort_index()
        new_cols = [col.lower().replace(" ", "_") for col in df.columns]
        df.columns = new_cols
        return cast(pd.DataFrame, df)

    def _parse_global_quote_response(
        self, symbol: str, data: dict[str, Any]
    ) -> pd.DataFrame | None:
        """Parse an Alpha Vantage response into a normalized structure.

        Args:
            symbol: Ticker the quote applies to.
            data: Raw Alpha Vantage JSON response.

        Returns:
            Single-row DataFrame of quote data, or ``None`` when no quote is present.

        Examples:
            >>> provider = AlphaVantageProvider(cache_dir="", warn_on_demo=False)
            >>> provider._parse_global_quote_response("AAPL", {}) is None
            True
            >>> df = provider._parse_global_quote_response("AAPL", {"Global Quote": {"05. price": "150.0"}})
            >>> list(df.columns)
            ['open', 'high', 'low', 'price', 'volume', 'latest_trading_day', 'previous_close', 'change', 'change_percent']
            >>> df.shape
            (1, 9)

        """
        quote = data.get("Global Quote")
        if not quote:
            return None

        # GLOBAL_QUOTE returns a single data point with current price info
        df = pd.DataFrame(
            [
                {
                    "date": datetime.now().date(),
                    "open": float(quote.get("02. open", 0)),
                    "high": float(quote.get("03. high", 0)),
                    "low": float(quote.get("04. low", 0)),
                    "price": float(quote.get("05. price", 0)),
                    "volume": int(quote.get("06. volume", 0)),
                    "latest_trading_day": quote.get("07. latest trading day", ""),
                    "previous_close": float(quote.get("08. previous close", 0)),
                    "change": float(quote.get("09. change", 0)),
                    "change_percent": quote.get("10. change percent", "0%"),
                }
            ]
        )
        df = df.set_index("date")
        df.columns = [col.lower().replace(" ", "_") for col in df.columns]
        return cast(pd.DataFrame, df)

    def _parse_symbol_search_response(self, data: dict[str, Any]) -> list[dict[str, str]]:
        """Parse an Alpha Vantage response into a normalized structure.

        Args:
            data: Raw Alpha Vantage JSON response.

        Returns:
            List of symbol match dicts with keys: symbol, name, type, region, market, currency, match_score.

        Examples:
            >>> provider = AlphaVantageProvider(cache_dir="", warn_on_demo=False)
            >>> item = {"1. symbol": "AAPL", "2. name": "Apple Inc"}
            >>> item["3. type"] = "Equity"
            >>> item["7. matchScore"] = "0.8571"
            >>> provider._parse_symbol_search_response({"bestMatches": [item]})
            [{'symbol': 'AAPL', 'name': 'Apple Inc', 'type': 'Equity', 'region': '', 'market': '', 'currency': '', 'match_score': '0.8571'}]

        """
        best_matches = data.get("bestMatches", [])
        results: list[dict[str, str]] = []
        for item in best_matches:
            results.append(
                {
                    "symbol": item.get("1. symbol", ""),
                    "name": item.get("2. name", ""),
                    "type": item.get("3. type", ""),
                    "region": item.get("4. region", ""),
                    "market": item.get("5. market", ""),
                    "currency": item.get("6. currency", ""),
                    "match_score": item.get("7. matchScore", ""),
                }
            )
        return results

    def _parse_technical_indicator_response(
        self,
        symbol: str,
        indicator: str,
        data: dict[str, Any],
        start: datetime | None,
        end: datetime | None,
    ) -> pd.DataFrame | None:
        """Parse an Alpha Vantage response into a normalized structure.

        Args:
            symbol: Ticker the indicator applies to.
            indicator: Indicator name.
            data: Raw Alpha Vantage JSON response.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.

        Returns:
            DataFrame indexed by date with indicator values, or ``None`` when no series is present.

        Examples:
            >>> provider = AlphaVantageProvider(cache_dir="", warn_on_demo=False)
            >>> provider._parse_technical_indicator_response("AAPL", "SMA", {}, None, None) is None
            True
            >>> df = provider._parse_technical_indicator_response("AAPL", "SMA", {"Technical Analysis: SMA": {"SMA": {"2024-01-05": {"SMA": "150.5"}, "2024-01-04": {"SMA": "149.0"}}}}, None, None)
            >>> list(df.columns)
            ['sma']
            >>> df.shape
            (2, 1)

        """
        # Look for key like "Technical Analysis: SMA"
        ta_key = None
        for key in data:
            if "Technical Analysis" in key:
                ta_key = key
                break
        if not ta_key:
            return None

        ta_data = data.get(ta_key)
        if not ta_data:
            return None

        indicator_key = None
        for key in ta_data:
            if key.upper() == indicator.upper() or key == indicator:
                indicator_key = key
                break
        if not indicator_key:
            return None

        series = ta_data.get(indicator_key)
        if not series:
            return None

        records = []
        date_format = "%Y-%m-%d"
        for date_str, values in series.items():
            try:
                date = datetime.strptime(date_str, date_format)
            except ValueError:
                try:
                    date = datetime.strptime(date_str, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    continue
            if start and date < start:
                continue
            if end and date > end:
                continue
            # Take first value
            value_key = next(iter(values.keys())) if values else None
            if value_key is not None:
                records.append({"date": date, indicator.lower(): float(values[value_key])})
            else:  # pragma: no cover
                pass

        if not records:
            return None
        df = pd.DataFrame(records)
        df = df.set_index("date").sort_index()
        return cast(pd.DataFrame, df)

    def _parse_market_status_response(self, data: dict[str, Any]) -> pd.DataFrame | None:
        """Parse an Alpha Vantage response into a normalized structure.

        Args:
            data: Raw Alpha Vantage JSON response.

        Returns:
            DataFrame with market status information, or ``None`` when no markets are present.

        Examples:
            >>> provider = AlphaVantageProvider(cache_dir="", warn_on_demo=False)
            >>> provider._parse_market_status_response({"markets": []}) is None
            True
            >>> df = provider._parse_market_status_response({"markets": [{"market_type": "Equity", "region": "US", "current_status": "open"}]})
            >>> list(df.columns)
            ['market_type', 'region', 'market', 'primary_exchanges', 'local_open', 'local_close', 'current_status', 'notes']
            >>> df.shape
            (1, 8)

        """
        markets = data.get("markets", [])
        if not markets:
            return None

        records = []
        for market in markets:
            records.append(
                {
                    "market_type": market.get("market_type", ""),
                    "region": market.get("region", ""),
                    "market": market.get("market", ""),
                    "primary_exchanges": market.get("primary_exchanges", ""),
                    "local_open": market.get("local_open", ""),
                    "local_close": market.get("local_close", ""),
                    "current_status": market.get("current_status", ""),
                    "notes": market.get("notes", ""),
                }
            )

        df = pd.DataFrame(records)
        df.columns = [col.lower().replace(" ", "_") for col in df.columns]
        return cast(pd.DataFrame, df)

    def _parse_fx_daily_response(
        self,
        from_symbol: str,
        to_symbol: str,
        data: dict[str, Any],
        start: datetime | None,
        end: datetime | None,
    ) -> pd.DataFrame | None:
        """Parse an Alpha Vantage response into a normalized structure.

        Args:
            from_symbol: Currency code converted from.
            to_symbol: Currency code converted to.
            data: Raw Alpha Vantage JSON response.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.

        Returns:
            DataFrame indexed by date with OHLC columns, or ``None`` when no series is present.

        Examples:
            >>> provider = AlphaVantageProvider(cache_dir="", warn_on_demo=False)
            >>> provider._parse_fx_daily_response("USD", "EUR", {}, None, None) is None
            True
            >>> df = provider._parse_fx_daily_response("USD", "EUR", {"Time Series FX (Daily)": {"2024-01-05": {"1. open": "1.10", "2. high": "1.12", "3. low": "1.09", "4. close": "1.11"}}}, None, None)
            >>> list(df.columns)
            ['open', 'high', 'low', 'close']
            >>> df.shape
            (1, 4)

        """
        time_series = data.get("Time Series FX (Daily)")
        if not time_series:
            return None

        records = []
        for date_str, values in time_series.items():
            try:
                date = datetime.strptime(date_str, "%Y-%m-%d")
            except ValueError:
                continue

            if start and date < start:
                continue
            if end and date > end:
                continue

            records.append(
                {
                    "date": date,
                    "open": float(values.get("1. open", 0)),
                    "high": float(values.get("2. high", 0)),
                    "low": float(values.get("3. low", 0)),
                    "close": float(values.get("4. close", 0)),
                }
            )

        if not records:
            return None

        df = pd.DataFrame(records)
        df = df.set_index("date").sort_index()
        new_cols = [col.lower().replace(" ", "_") for col in df.columns]
        df.columns = new_cols
        return cast(pd.DataFrame, df)

    def _parse_fx_intraday_response(
        self,
        from_symbol: str,
        to_symbol: str,
        data: dict[str, Any],
        start: datetime | None,
        end: datetime | None,
    ) -> pd.DataFrame | None:
        """Parse an Alpha Vantage response into a normalized structure.

        Args:
            from_symbol: Currency code converted from.
            to_symbol: Currency code converted to.
            data: Raw Alpha Vantage JSON response.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.

        Returns:
            DataFrame indexed by timestamp with OHLC columns, or ``None`` when no series is present.

        Examples:
            >>> provider = AlphaVantageProvider(cache_dir="", warn_on_demo=False)
            >>> provider._parse_fx_intraday_response("USD", "EUR", {}, None, None) is None
            True
            >>> df = provider._parse_fx_intraday_response("USD", "EUR", {"Time Series FX (5min)": {"2024-01-05 10:00:00": {"1. open": "1.10", "2. high": "1.12", "3. low": "1.09", "4. close": "1.11"}}}, None, None)
            >>> list(df.columns)
            ['open', 'high', 'low', 'close']
            >>> df.shape
            (1, 4)

        """
        time_series_key = None
        for key in data:
            if key.startswith("Time Series FX"):
                time_series_key = key
                break

        if not time_series_key:
            return None

        time_series = data.get(time_series_key)
        if not time_series:
            return None

        records = []
        for date_str, values in time_series.items():
            try:
                date = datetime.strptime(date_str, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue

            if start and date < start:
                continue
            if end and date > end:
                continue

            records.append(
                {
                    "date": date,
                    "open": float(values.get("1. open", 0)),
                    "high": float(values.get("2. high", 0)),
                    "low": float(values.get("3. low", 0)),
                    "close": float(values.get("4. close", 0)),
                }
            )

        if not records:
            return None

        df = pd.DataFrame(records)
        df = df.set_index("date").sort_index()
        new_cols = [col.lower().replace(" ", "_") for col in df.columns]
        df.columns = new_cols
        return cast(pd.DataFrame, df)

    def _parse_currency_exchange_rate_response(
        self, from_currency: str, to_currency: str, data: dict[str, Any]
    ) -> pd.DataFrame | None:
        """Parse an Alpha Vantage response into a normalized structure.

        Args:
            from_currency: Currency code converted from.
            to_currency: Currency code converted to.
            data: Raw Alpha Vantage JSON response.

        Returns:
            Single-row DataFrame of exchange rate data, or ``None`` when no rate is present.

        Examples:
            >>> provider = AlphaVantageProvider(cache_dir="", warn_on_demo=False)
            >>> provider._parse_currency_exchange_rate_response("USD", "EUR", {}) is None
            True
            >>> df = provider._parse_currency_exchange_rate_response("USD", "EUR", {"Realtime Currency Exchange Rate": {"5. Exchange Rate": "0.85"}})
            >>> list(df.columns)
            ['from_currency_code', 'from_currency_name', 'to_currency_code', 'to_currency_name', 'exchange_rate', 'last_refreshed', 'time_zone', 'bid_price', 'ask_price']
            >>> df.shape
            (1, 9)

        """
        rate = data.get("Realtime Currency Exchange Rate")
        if not rate:
            return None

        df = pd.DataFrame(
            [
                {
                    "date": datetime.now().date(),
                    "from_currency_code": rate.get("1. From_Currency Code", from_currency),
                    "from_currency_name": rate.get("2. From_Currency Name", ""),
                    "to_currency_code": rate.get("3. To_Currency Code", to_currency),
                    "to_currency_name": rate.get("4. To_Currency Name", ""),
                    "exchange_rate": float(rate.get("5. Exchange Rate", 0)),
                    "last_refreshed": rate.get("6. Last Refreshed", ""),
                    "time_zone": rate.get("7. Time Zone", ""),
                    "bid_price": float(rate.get("8. Bid Price", 0)),
                    "ask_price": float(rate.get("9. Ask Price", 0)),
                }
            ]
        )
        df = df.set_index("date")
        df.columns = [col.lower().replace(" ", "_") for col in df.columns]
        return cast(pd.DataFrame, df)

    def _parse_crypto_response(
        self,
        symbol: str,
        market: str,
        data: dict[str, Any],
        start: datetime | None,
        end: datetime | None,
    ) -> pd.DataFrame | None:
        """Parse an Alpha Vantage response into a normalized structure.

        Args:
            symbol: Cryptocurrency symbol.
            market: Market/currency code.
            data: Raw Alpha Vantage JSON response.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.

        Returns:
            DataFrame indexed by date/timestamp with OHLCV columns, or ``None`` when no series is present.

        Examples:
            >>> provider = AlphaVantageProvider(cache_dir="", warn_on_demo=False)
            >>> provider._parse_crypto_response("BTC", "USD", {}, None, None) is None
            True
            >>> df = provider._parse_crypto_response("BTC", "USD", {"Time Series (Digital Currency Daily)": {"2024-01-05": {"1a. open (USD)": "40000.0", "2a. high (USD)": "42000.0", "3a. low (USD)": "39000.0", "4a. close (USD)": "41000.0", "5. volume": "1000"}}}, None, None)
            >>> list(df.columns)
            ['open', 'high', 'low', 'close', 'volume']
            >>> df.shape
            (1, 5)

        """
        # Find the time series key
        time_series_key = None
        for key in data:
            if "Time Series" in key and "Digital" in key:
                time_series_key = key
                break

        if not time_series_key:
            return None

        time_series = data.get(time_series_key)
        if not time_series:
            return None

        records = []
        date_format = "%Y-%m-%d"
        if "Intraday" in time_series_key:
            date_format = "%Y-%m-%d %H:%M:%S"

        for date_str, values in time_series.items():
            try:
                date = datetime.strptime(date_str, date_format)
            except ValueError:
                continue

            if start and date < start:
                continue
            if end and date > end:
                continue

            # Digital currency responses have both regular and market-specific values
            # Use the market-specific values (e.g., "1a. open (USD)")
            open_key = f"1a. open ({market})"
            high_key = f"2a. high ({market})"
            low_key = f"3a. low ({market})"
            close_key = f"4a. close ({market})"
            volume_key = "5. volume"

            record = {
                "date": date,
                "open": float(values.get(open_key, values.get("1. open", 0))),
                "high": float(values.get(high_key, values.get("2. high", 0))),
                "low": float(values.get(low_key, values.get("3. low", 0))),
                "close": float(values.get(close_key, values.get("4. close", 0))),
                "volume": float(values.get(volume_key, 0)),
            }
            records.append(record)

        if not records:
            return None

        df = pd.DataFrame(records)
        df = df.set_index("date").sort_index()
        new_cols = [col.lower().replace(" ", "_") for col in df.columns]
        df.columns = new_cols
        return cast(pd.DataFrame, df)

    def _parse_single_series_response(
        self, data: dict[str, Any], start: datetime | None, end: datetime | None
    ) -> pd.DataFrame | None:
        """Parse an Alpha Vantage response into a normalized structure.

        Args:
            data: Raw Alpha Vantage JSON response.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.

        Returns:
            DataFrame indexed by date with a single ``value`` column, or ``None`` when no series is present.

        Examples:
            >>> provider = AlphaVantageProvider(cache_dir="", warn_on_demo=False)
            >>> provider._parse_single_series_response({}, None, None) is None
            True
            >>> df = provider._parse_single_series_response({"data": [{"date": "2024-01-05", "value": "150.5"}]}, None, None)
            >>> list(df.columns)
            ['value']
            >>> df.shape
            (1, 1)

        """
        series = data.get("data")
        if not series:
            return None

        records = []
        for item in series:
            date_str = item.get("date")
            if not date_str:
                continue
            try:
                date = datetime.strptime(date_str, "%Y-%m-%d")
            except ValueError:
                try:
                    date = datetime.strptime(date_str, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    continue
            if start and date < start:
                continue
            if end and date > end:
                continue
            value = item.get("value")
            if value is None or value == ".":
                continue
            try:
                records.append({"date": date, "value": float(value)})
            except (TypeError, ValueError):
                continue

        if not records:
            return None

        df = pd.DataFrame(records)
        df = df.set_index("date").sort_index()
        return cast(pd.DataFrame, df)

    def _parse_sector_performance_response(self, data: dict[str, Any]) -> pd.DataFrame | None:
        """Parse an Alpha Vantage response into a normalized structure.

        Args:
            data: Raw Alpha Vantage JSON response.

        Returns:
            DataFrame with columns ``sector``, ``period``, ``performance``, or ``None`` when no data is present.

        Examples:
            >>> provider = AlphaVantageProvider(cache_dir="", warn_on_demo=False)
            >>> provider._parse_sector_performance_response({}) is None
            True
            >>> df = provider._parse_sector_performance_response({"Rank A: Real-Time Performance": {"Technology": "1.5"}})
            >>> list(df.columns)
            ['sector', 'period', 'performance']
            >>> df.shape
            (1, 3)

        """
        if not data:
            return None

        rank_keys = [k for k in data if k.startswith("Rank ")]
        if not rank_keys:
            return None

        records = []
        for key in rank_keys:
            # "Rank A: Real-Time Performance" -> "A: Real-Time"
            period = key.replace("Rank ", "").replace(" Performance", "")
            sectors = data.get(key)
            if not isinstance(sectors, dict):
                continue
            for sector, perf in sectors.items():
                try:
                    records.append({"sector": sector, "period": period, "performance": float(perf)})
                except (TypeError, ValueError):
                    continue

        if not records:
            return None

        df = pd.DataFrame(records)
        return cast(pd.DataFrame, df)

    def _fetch_single(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the TIME_SERIES_DAILY_ADJUSTED endpoint.

        Fetches daily adjusted OHLCV data per symbol via the TIME_SERIES_DAILY_ADJUSTED endpoint.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        for symbol in symbols:
            try:
                params = self._build_daily_params(symbol)
                resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()

                if "Error Message" in data:
                    raise ValueError(f"API error: {data['Error Message']}")
                if "Note" in data:
                    raise RuntimeError(f"API rate limit: {data['Note']}")

                df = self._parse_daily_response(symbol, data, start, end)
                if df is None or df.empty:
                    logger.warning("No data found for %s", symbol)
                    result.missing.append(symbol)
                    continue

                metadata = {"function": "TIME_SERIES_DAILY_ADJUSTED", "interval": interval}
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
                logger.error("Error fetching %s: %s", symbol, e)
                result.errors[symbol] = e
        return result

    def _fetch_batch(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the BATCH_STOCK_PRICES endpoint.

        Fetches real-time quotes for all symbols via the BATCH_STOCK_PRICES endpoint in a single request.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        try:
            params = self._build_batch_params(symbols)
            resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
            resp.raise_for_status()
            data = resp.json()

            if "Error Message" in data:
                raise ValueError(f"API error: {data['Error Message']}")
            if "Note" in data:
                raise RuntimeError(f"API rate limit: {data['Note']}")

            parsed = self._parse_batch_response(symbols, data)
            for symbol in symbols:
                df = parsed.get(symbol)
                if df is None or df.empty:
                    logger.warning("No data found for %s", symbol)
                    result.missing.append(symbol)
                    continue
                metadata = {"function": "BATCH_STOCK_PRICES", "interval": interval}
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
        except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
            logger.error("Batch fetch error: %s", e)
            for symbol in symbols:
                if symbol not in result.data:
                    result.errors[symbol] = e  # pragma: no cover
        return result

    def _fetch_intraday(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the TIME_SERIES_INTRADAY endpoint.

        Fetches intraday OHLCV data per symbol via the TIME_SERIES_INTRADAY endpoint.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        for symbol in symbols:
            try:
                params = self._build_intraday_params(symbol, interval)
                resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()

                if "Error Message" in data:
                    raise ValueError(f"API error: {data['Error Message']}")
                if "Note" in data:
                    raise RuntimeError(f"API rate limit: {data['Note']}")

                df = self._parse_intraday_response(symbol, data, start, end)
                if df is None or df.empty:
                    logger.warning("No data found for %s", symbol)
                    result.missing.append(symbol)
                    continue

                av_interval = self.INTRADAY_INTERVALS.get(interval, interval)
                metadata = {"function": "TIME_SERIES_INTRADAY", "interval": av_interval}
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
                logger.error("Error fetching %s: %s", symbol, e)
                result.errors[symbol] = e
        return result

    def _fetch_weekly(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the TIME_SERIES_WEEKLY endpoint.

        Fetches weekly OHLCV data per symbol via the TIME_SERIES_WEEKLY endpoint.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        for symbol in symbols:
            try:
                params = self._build_weekly_params(symbol)
                resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()

                if "Error Message" in data:
                    raise ValueError(f"API error: {data['Error Message']}")
                if "Note" in data:
                    raise RuntimeError(f"API rate limit: {data['Note']}")

                df = self._parse_weekly_response(symbol, data, start, end)
                if df is None or df.empty:
                    logger.warning("No data found for %s", symbol)
                    result.missing.append(symbol)
                    continue

                metadata = {"function": "TIME_SERIES_WEEKLY", "interval": interval}
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
                logger.error("Error fetching %s: %s", symbol, e)
                result.errors[symbol] = e
        return result

    def _fetch_weekly_adjusted(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the TIME_SERIES_WEEKLY_ADJUSTED endpoint.

        Fetches weekly adjusted OHLCV data per symbol via the TIME_SERIES_WEEKLY_ADJUSTED endpoint.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        for symbol in symbols:
            try:
                params = self._build_weekly_adjusted_params(symbol)
                resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()

                if "Error Message" in data:
                    raise ValueError(f"API error: {data['Error Message']}")
                if "Note" in data:
                    raise RuntimeError(f"API rate limit: {data['Note']}")

                df = self._parse_weekly_adjusted_response(symbol, data, start, end)
                if df is None or df.empty:
                    logger.warning("No data found for %s", symbol)
                    result.missing.append(symbol)
                    continue

                metadata = {"function": "TIME_SERIES_WEEKLY_ADJUSTED", "interval": interval}
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
                logger.error("Error fetching %s: %s", symbol, e)
                result.errors[symbol] = e
        return result

    def _fetch_monthly(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the TIME_SERIES_MONTHLY endpoint.

        Fetches monthly OHLCV data per symbol via the TIME_SERIES_MONTHLY endpoint.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        for symbol in symbols:
            try:
                params = self._build_monthly_params(symbol)
                resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()

                if "Error Message" in data:
                    raise ValueError(f"API error: {data['Error Message']}")
                if "Note" in data:
                    raise RuntimeError(f"API rate limit: {data['Note']}")

                df = self._parse_monthly_response(symbol, data, start, end)
                if df is None or df.empty:
                    logger.warning("No data found for %s", symbol)
                    result.missing.append(symbol)
                    continue

                metadata = {"function": "TIME_SERIES_MONTHLY", "interval": interval}
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
                logger.error("Error fetching %s: %s", symbol, e)
                result.errors[symbol] = e
        return result

    def _fetch_monthly_adjusted(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the TIME_SERIES_MONTHLY_ADJUSTED endpoint.

        Fetches monthly adjusted OHLCV data per symbol via the TIME_SERIES_MONTHLY_ADJUSTED endpoint.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        for symbol in symbols:
            try:
                params = self._build_monthly_adjusted_params(symbol)
                resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()

                if "Error Message" in data:
                    raise ValueError(f"API error: {data['Error Message']}")
                if "Note" in data:
                    raise RuntimeError(f"API rate limit: {data['Note']}")

                df = self._parse_monthly_adjusted_response(symbol, data, start, end)
                if df is None or df.empty:
                    logger.warning("No data found for %s", symbol)
                    result.missing.append(symbol)
                    continue

                metadata = {"function": "TIME_SERIES_MONTHLY_ADJUSTED", "interval": interval}
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
                logger.error("Error fetching %s: %s", symbol, e)
                result.errors[symbol] = e
        return result

    def _fetch_global_quote(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the GLOBAL_QUOTE endpoint.

        Fetches a real-time single-symbol quote per symbol via the GLOBAL_QUOTE endpoint.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        for symbol in symbols:
            try:
                params = self._build_global_quote_params(symbol)
                resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()

                if "Error Message" in data:
                    raise ValueError(f"API error: {data['Error Message']}")
                if "Note" in data:
                    raise RuntimeError(f"API rate limit: {data['Note']}")

                df = self._parse_global_quote_response(symbol, data)
                if df is None or df.empty:
                    logger.warning("No data found for %s", symbol)
                    result.missing.append(symbol)
                    continue

                metadata = {"function": "GLOBAL_QUOTE", "interval": interval}
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
                logger.error("Error fetching %s: %s", symbol, e)
                result.errors[symbol] = e
        return result

    def search_symbols(self, query: str) -> list[dict[str, str]]:
        """Search for symbols matching a query using SYMBOL_SEARCH endpoint.

        Args:
            query: Search query (company name or ticker symbol fragment).

        Returns:
            List of matching symbols, each a dict with keys:
            symbol, name, type, region, market, currency, match_score.
            Sorted by match score (best first). Empty list on error.

        """
        try:
            params = self._build_symbol_search_params(query)
            resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
            resp.raise_for_status()
            data = resp.json()

            if "Error Message" in data:
                logger.error("SYMBOL_SEARCH API error: %s", data["Error Message"])
                return []
            if "Note" in data:
                logger.error("SYMBOL_SEARCH rate limit: %s", data["Note"])
                return []

            matches = self._parse_symbol_search_response(data)
            logger.debug("SYMBOL_SEARCH for %r returned %d matches", query, len(matches))
            return matches
        except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
            logger.error("Error searching symbols for %r: %s", query, e)
            return []

    def get_market_status(self) -> pd.DataFrame | None:
        """Get current market status for various regions/markets.

        Uses the MARKET_STATUS endpoint.

        Returns:
            DataFrame with market status information, or ``None`` on error.

        """
        try:
            params = self._build_market_status_params()
            resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
            resp.raise_for_status()
            data = resp.json()

            if "Error Message" in data:
                logger.error("MARKET_STATUS API error: %s", data["Error Message"])
                return None
            if "Note" in data:
                logger.error("MARKET_STATUS rate limit: %s", data["Note"])
                return None

            df = self._parse_market_status_response(data)
            logger.debug("MARKET_STATUS returned %d markets", len(df) if df is not None else 0)
            return df
        except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
            logger.error("Error fetching market status: %s", e)
            return None

    def get_currency_exchange_rate(
        self, from_currency: str, to_currency: str
    ) -> pd.DataFrame | None:
        """Get real-time currency exchange rate using CURRENCY_EXCHANGE_RATE endpoint.

        Args:
            from_currency: The currency code to convert from (e.g., 'USD').
            to_currency: The currency code to convert to (e.g., 'JPY').

        Returns:
            DataFrame with exchange rate information, or None on error.

        """
        try:
            params = self._build_currency_exchange_rate_params(from_currency, to_currency)
            resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
            resp.raise_for_status()
            data = resp.json()

            if "Error Message" in data:
                logger.error("CURRENCY_EXCHANGE_RATE API error: %s", data["Error Message"])
                return None
            if "Note" in data:
                logger.error("CURRENCY_EXCHANGE_RATE rate limit: %s", data["Note"])
                return None

            df = self._parse_currency_exchange_rate_response(from_currency, to_currency, data)
            logger.debug(
                "CURRENCY_EXCHANGE_RATE %s/%s: %s",
                from_currency,
                to_currency,
                "success" if df is not None else "failed",
            )
            return df
        except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
            logger.error("Error fetching currency exchange rate: %s", e)
            return None

    def get_technical_indicator(
        self,
        symbol: str,
        indicator: str = "SMA",
        interval: str = "daily",
        time_period: int = 20,
        series_type: str = "close",
        **kwargs: Any,
    ) -> pd.DataFrame | None:
        """Fetch a technical indicator series for a single symbol.

        Args:
            symbol: Ticker symbol.
            indicator: Indicator name (e.g. ``"SMA"``, ``"RSI"``).
            interval: Time-series resolution (e.g. ``"daily"``, ``"5min"``).
            time_period: Indicator lookback period.
            series_type: Price series type (e.g. ``"close"``).
            **kwargs: Additional indicator-specific parameters.

        Returns:
            DataFrame indexed by date with indicator values, or ``None`` on
            error.

        """
        try:
            params = self._build_technical_indicator_params(
                symbol,
                indicator=indicator,
                interval=interval,
                time_period=time_period,
                series_type=series_type,
                **kwargs,
            )
            resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
            resp.raise_for_status()
            data = resp.json()
            if "Error Message" in data:
                logger.error("TECHNICAL_INDICATOR API error: %s", data["Error Message"])
                return None
            if "Note" in data:
                logger.error("TECHNICAL_INDICATOR rate limit: %s", data["Note"])
                return None
            df = self._parse_technical_indicator_response(symbol, indicator, data, None, None)
            return df
        except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
            logger.error("Error fetching technical indicator: %s", e)
            return None

    def get_sma(
        self,
        symbol: str,
        interval: str = "daily",
        time_period: int = 20,
        series_type: str = "close",
    ) -> pd.DataFrame | None:
        """Fetch a Simple Moving Average (SMA) series for a single symbol.

        Args:
            symbol: Ticker symbol.
            interval: Time-series resolution (e.g. ``"daily"``, ``"5min"``).
            time_period: SMA lookback period.
            series_type: Price series type (e.g. ``"close"``).

        Returns:
            DataFrame indexed by date with SMA values, or ``None`` on error.

        """
        return self.get_technical_indicator(
            symbol,
            indicator="SMA",
            interval=interval,
            time_period=time_period,
            series_type=series_type,
        )

    def get_ema(
        self,
        symbol: str,
        interval: str = "daily",
        time_period: int = 20,
        series_type: str = "close",
    ) -> pd.DataFrame | None:
        """Fetch an Exponential Moving Average (EMA) series for a single symbol.

        Convenience wrapper around :meth:`get_technical_indicator`.

        Args:
            symbol: Ticker symbol.
            interval: Time-series resolution (e.g. ``"daily"``).
            time_period: EMA lookback period.
            series_type: Price series type (e.g. ``"close"``).

        Returns:
            DataFrame indexed by date with EMA values, or ``None`` on error.

        """
        return self.get_technical_indicator(
            symbol,
            indicator="EMA",
            interval=interval,
            time_period=time_period,
            series_type=series_type,
        )

    def get_rsi(
        self,
        symbol: str,
        interval: str = "daily",
        time_period: int = 14,
        series_type: str = "close",
    ) -> pd.DataFrame | None:
        """Fetch a Relative Strength Index (RSI) series for a single symbol.

        Convenience wrapper around :meth:`get_technical_indicator`.

        Args:
            symbol: Ticker symbol.
            interval: Time-series resolution (e.g. ``"daily"``).
            time_period: RSI lookback period.
            series_type: Price series type (e.g. ``"close"``).

        Returns:
            DataFrame indexed by date with RSI values, or ``None`` on error.

        """
        return self.get_technical_indicator(
            symbol,
            indicator="RSI",
            interval=interval,
            time_period=time_period,
            series_type=series_type,
        )

    def get_macd(
        self, symbol: str, interval: str = "daily", series_type: str = "close"
    ) -> pd.DataFrame | None:
        """Fetch a Moving Average Convergence Divergence (MACD) series.

        Convenience wrapper around :meth:`get_technical_indicator`.

        Args:
            symbol: Ticker symbol.
            interval: Time-series resolution (e.g. ``"daily"``).
            series_type: Price series type (e.g. ``"close"``).

        Returns:
            DataFrame indexed by date with MACD values, or ``None`` on error.

        """
        return self.get_technical_indicator(
            symbol, indicator="MACD", interval=interval, series_type=series_type
        )

    def get_stoch(self, symbol: str, interval: str = "daily") -> pd.DataFrame | None:
        """Fetch a Stochastic Oscillator (STOCH) series for a single symbol.

        Convenience wrapper around :meth:`get_technical_indicator`.

        Args:
            symbol: Ticker symbol.
            interval: Time-series resolution (e.g. ``"daily"``).

        Returns:
            DataFrame indexed by date with Stochastic Oscillator values, or
            ``None`` on error.

        """
        return self.get_technical_indicator(symbol, indicator="STOCH", interval=interval)

    def get_bbands(
        self,
        symbol: str,
        interval: str = "daily",
        time_period: int = 20,
        series_type: str = "close",
    ) -> pd.DataFrame | None:
        """Fetch Bollinger Bands (BBANDS) for a single symbol.

        Convenience wrapper around :meth:`get_technical_indicator`.

        Args:
            symbol: Ticker symbol.
            interval: Time-series resolution (e.g. ``"daily"``).
            time_period: BBANDS lookback period.
            series_type: Price series type (e.g. ``"close"``).

        Returns:
            DataFrame indexed by date with Bollinger Bands values, or
            ``None`` on error.

        """
        return self.get_technical_indicator(
            symbol,
            indicator="BBANDS",
            interval=interval,
            time_period=time_period,
            series_type=series_type,
        )

    def get_sector_performance(self) -> pd.DataFrame | None:
        """Get sector performance rankings using the SECTOR endpoint.

        Returns:
            DataFrame with columns ``sector``, ``period``, ``performance``,
            or None on error.

        """
        try:
            params = self._build_sector_params()
            resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
            resp.raise_for_status()
            data = resp.json()

            if "Error Message" in data:
                logger.error("SECTOR API error: %s", data["Error Message"])
                return None
            if "Note" in data:
                logger.error("SECTOR rate limit: %s", data["Note"])
                return None

            df = self._parse_sector_performance_response(data)
            logger.debug("SECTOR returned %d sector/period rows", len(df) if df is not None else 0)
            return df
        except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
            logger.error("Error fetching sector performance: %s", e)
            return None

    def get_gold_spot(self, symbol: str = "GOLD") -> pd.DataFrame | None:
        """Get live gold/silver spot price using GOLD_SILVER_SPOT endpoint.

        Args:
            symbol: "GOLD" or "XAU" for gold, "SILVER" or "XAG" for silver.

        Returns:
            DataFrame with a single row of spot price data, or None on error.

        """
        try:
            params = self._build_gold_spot_params(symbol)
            resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
            resp.raise_for_status()
            data = resp.json()

            if "Error Message" in data:
                logger.error("GOLD_SILVER_SPOT API error: %s", data["Error Message"])
                return None
            if "Note" in data:
                logger.error("GOLD_SILVER_SPOT rate limit: %s", data["Note"])
                return None

            df = self._parse_single_series_response(data, None, None)
            logger.debug(
                "GOLD_SILVER_SPOT %s: %s", symbol, "success" if df is not None else "failed"
            )
            return df
        except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
            logger.error("Error fetching gold/silver spot: %s", e)
            return None

    def get_gold_history(
        self, symbol: str = "GOLD", interval: str = "daily"
    ) -> pd.DataFrame | None:
        """Get historical gold/silver prices using GOLD_SILVER_HISTORY endpoint.

        Args:
            symbol: "GOLD" or "XAU" for gold, "SILVER" or "XAG" for silver.
            interval: "daily", "weekly", or "monthly".

        Returns:
            DataFrame indexed by date with a ``value`` column, or None on error.

        """
        try:
            params = self._build_gold_history_params(symbol, interval=interval)
            resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
            resp.raise_for_status()
            data = resp.json()

            if "Error Message" in data:
                logger.error("GOLD_SILVER_HISTORY API error: %s", data["Error Message"])
                return None
            if "Note" in data:
                logger.error("GOLD_SILVER_HISTORY rate limit: %s", data["Note"])
                return None

            df = self._parse_single_series_response(data, None, None)
            logger.debug(
                "GOLD_SILVER_HISTORY %s/%s: %s",
                symbol,
                interval,
                "success" if df is not None else "failed",
            )
            return df
        except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
            logger.error("Error fetching gold/silver history: %s", e)
            return None

    def get_commodity(self, function: str, interval: str = "monthly") -> pd.DataFrame | None:
        """Get commodity price data (WTI, BRENT, COPPER, etc.).

        Args:
            function: Commodity function name (e.g. "WTI", "BRENT", "COPPER",
                "GOLD" via get_gold_history, "ALL_COMMODITIES").
            interval: Frequency of returned time series. Energy commodities
                accept "daily"/"weekly"/"monthly"; metals and agriculture
                accept "monthly"/"quarterly"/"annual".

        Returns:
            DataFrame indexed by date with a ``value`` column, or None on error.

        """
        try:
            params = self._build_commodity_params(function, interval=interval)
            resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
            resp.raise_for_status()
            data = resp.json()

            if "Error Message" in data:
                logger.error("%s API error: %s", function, data["Error Message"])
                return None
            if "Note" in data:
                logger.error("%s rate limit: %s", function, data["Note"])
                return None

            df = self._parse_single_series_response(data, None, None)
            logger.debug("%s/%s: %s", function, interval, "success" if df is not None else "failed")
            return df
        except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
            logger.error("Error fetching commodity %s: %s", function, e)
            return None

    def get_economic_indicator(
        self, function: str, interval: str | None = None, **kwargs: Any
    ) -> pd.DataFrame | None:
        """Get an economic indicator (REAL_GDP, CPI, UNEMPLOYMENT, etc.).

        Args:
            function: Economic indicator function name (e.g. "REAL_GDP",
                "CPI", "UNEMPLOYMENT", "FEDERAL_FUNDS_RATE", "TREASURY_YIELD").
            interval: Optional interval (e.g. "quarterly"/"annual" for
                REAL_GDP, "monthly"/"semiannual" for CPI,
                "daily"/"weekly"/"monthly" for FEDERAL_FUNDS_RATE).
            **kwargs: Additional params such as ``maturity`` for
                TREASURY_YIELD (e.g. "3month", "10year").

        Returns:
            DataFrame indexed by date with a ``value`` column, or None on error.

        """
        try:
            params = self._build_economic_indicator_params(function, interval=interval, **kwargs)
            resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
            resp.raise_for_status()
            data = resp.json()

            if "Error Message" in data:
                logger.error("%s API error: %s", function, data["Error Message"])
                return None
            if "Note" in data:
                logger.error("%s rate limit: %s", function, data["Note"])
                return None

            df = self._parse_single_series_response(data, None, None)
            logger.debug("%s: %s", function, "success" if df is not None else "failed")
            return df
        except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
            logger.error("Error fetching economic indicator %s: %s", function, e)
            return None

    def _fetch_sector_performance(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the SECTOR_PERFORMANCE endpoint.

        The endpoint returns a single global result that is replicated for
        every requested symbol.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        try:
            params = self._build_sector_params()
            resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
            resp.raise_for_status()
            data = resp.json()

            if "Error Message" in data:
                raise ValueError(f"API error: {data['Error Message']}")
            if "Note" in data:
                raise RuntimeError(f"API rate limit: {data['Note']}")

            df = self._parse_sector_performance_response(data)
            if df is None or df.empty:
                logger.warning("No sector performance data found")
                result.missing.extend(symbols)
                return result

            metadata = {"function": "SECTOR", "interval": interval}
            for symbol in symbols:
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
        except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
            logger.error("Error fetching sector performance: %s", e)
            for symbol in symbols:
                result.errors[symbol] = e
        return result

    def _fetch_market_status(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the MARKET_STATUS endpoint.

        Fetches global market status data and replicates it for every requested symbol.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        try:
            params = self._build_market_status_params()
            resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
            resp.raise_for_status()
            data = resp.json()

            if "Error Message" in data:
                raise ValueError(f"API error: {data['Error Message']}")
            if "Note" in data:
                raise RuntimeError(f"API rate limit: {data['Note']}")

            df = self._parse_market_status_response(data)
            if df is None or df.empty:
                logger.warning("No market status data found")
                result.missing.extend(symbols)
                return result

            # Market status doesn't use symbols, but we return the same data for all requested symbols
            metadata = {"function": "MARKET_STATUS", "interval": interval}
            for symbol in symbols:
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
        except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
            logger.error("Error fetching market status: %s", e)
            for symbol in symbols:
                result.errors[symbol] = e
        return result

    def _fetch_commodity(
        self,
        symbols: list[str],
        start: datetime | None,
        end: datetime | None,
        interval: str,
        function: str = "WTI",
    ) -> FetchResult:
        """Fetch market data using the commodity endpoint (WTI, BRENT, COPPER, etc.) endpoint.

        Fetches a global commodity time series and replicates it for every requested symbol.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        try:
            params = self._build_commodity_params(function, interval=interval or "monthly")
            resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
            resp.raise_for_status()
            data = resp.json()

            if "Error Message" in data:
                raise ValueError(f"API error: {data['Error Message']}")
            if "Note" in data:
                raise RuntimeError(f"API rate limit: {data['Note']}")

            df = self._parse_single_series_response(data, start, end)
            if df is None or df.empty:
                logger.warning("No commodity data found for %s", function)
                result.missing.extend(symbols)
                return result

            metadata = {"function": function, "interval": interval}
            for symbol in symbols:
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
        except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
            logger.error("Error fetching commodity %s: %s", function, e)
            for symbol in symbols:
                result.errors[symbol] = e
        return result

    def _fetch_economic_indicator(
        self,
        symbols: list[str],
        start: datetime | None,
        end: datetime | None,
        interval: str,
        function: str = "REAL_GDP",
    ) -> FetchResult:
        """Fetch market data using the economic indicator endpoint (REAL_GDP, CPI, UNEMPLOYMENT, etc.) endpoint.

        Fetches a global economic indicator time series and replicates it for every requested symbol.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        try:
            params = self._build_economic_indicator_params(function, interval=interval or None)
            resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
            resp.raise_for_status()
            data = resp.json()

            if "Error Message" in data:
                raise ValueError(f"API error: {data['Error Message']}")
            if "Note" in data:
                raise RuntimeError(f"API rate limit: {data['Note']}")

            df = self._parse_single_series_response(data, start, end)
            if df is None or df.empty:
                logger.warning("No economic indicator data found for %s", function)
                result.missing.extend(symbols)
                return result

            metadata = {"function": function, "interval": interval}
            for symbol in symbols:
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
        except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
            logger.error("Error fetching economic indicator %s: %s", function, e)
            for symbol in symbols:
                result.errors[symbol] = e
        return result

    def _fetch_gold(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the GOLD_SILVER_SPOT endpoint.

        Fetches real-time gold/silver spot prices per symbol via the GOLD_SILVER_SPOT endpoint. Symbols should be ``"GOLD"``/``"XAU"`` for gold or ``"SILVER"``/``"XAG"`` for silver; start/end are ignored.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        for symbol in symbols:
            try:
                upper = symbol.upper()
                if upper in ("GOLD", "XAU"):
                    metal = "GOLD"
                elif upper in ("SILVER", "XAG"):
                    metal = "SILVER"
                else:
                    logger.error(
                        "Invalid gold/silver symbol: %s (expected GOLD/XAU or SILVER/XAG)",
                        symbol,
                    )
                    result.errors[symbol] = ValueError(
                        f"Invalid gold/silver symbol: {symbol} (expected GOLD/XAU or SILVER/XAG)"
                    )
                    continue

                params = self._build_gold_spot_params(metal)
                resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()

                if "Error Message" in data:
                    raise ValueError(f"API error: {data['Error Message']}")
                if "Note" in data:
                    raise RuntimeError(f"API rate limit: {data['Note']}")

                df = self._parse_single_series_response(data, None, None)
                if df is None or df.empty:
                    logger.warning("No gold/silver spot data found for %s", metal)
                    result.missing.append(symbol)
                    continue

                metadata = {"function": "GOLD_SILVER_SPOT", "interval": interval, "symbol": metal}
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
                logger.error("Error fetching gold/silver spot for %s: %s", symbol, e)
                result.errors[symbol] = e
        return result

    def _fetch_fx_daily(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the FX_DAILY endpoint.

        Fetches daily FX rates per symbol pair (``FROM/TO``) via the FX_DAILY endpoint.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        for symbol in symbols:
            try:
                # Parse symbol pair
                if "/" not in symbol:
                    logger.error("Invalid FX symbol format: %s (expected FROM/TO)", symbol)
                    result.errors[symbol] = ValueError(
                        f"Invalid FX symbol format: {symbol} (expected FROM/TO)"
                    )
                    continue
                from_symbol, to_symbol = symbol.split("/", 1)

                params = self._build_fx_daily_params(from_symbol, to_symbol)
                resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()

                if "Error Message" in data:
                    raise ValueError(f"API error: {data['Error Message']}")
                if "Note" in data:
                    raise RuntimeError(f"API rate limit: {data['Note']}")

                df = self._parse_fx_daily_response(from_symbol, to_symbol, data, start, end)
                if df is None or df.empty:
                    logger.warning("No FX data found for %s/%s", from_symbol, to_symbol)
                    result.missing.append(symbol)
                    continue

                metadata = {
                    "function": "FX_DAILY",
                    "interval": interval,
                    "from_symbol": from_symbol,
                    "to_symbol": to_symbol,
                }
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
                logger.error("Error fetching FX daily for %s: %s", symbol, e)
                result.errors[symbol] = e
        return result

    def _fetch_fx_intraday(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the FX_INTRADAY endpoint.

        Fetches intraday FX rates per symbol pair (``FROM/TO``) via the FX_INTRADAY endpoint.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        for symbol in symbols:
            try:
                # Parse symbol pair
                if "/" not in symbol:
                    logger.error("Invalid FX symbol format: %s (expected FROM/TO)", symbol)
                    result.errors[symbol] = ValueError(
                        f"Invalid FX symbol format: {symbol} (expected FROM/TO)"
                    )
                    continue
                from_symbol, to_symbol = symbol.split("/", 1)

                params = self._build_fx_intraday_params(from_symbol, to_symbol, interval)
                resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()

                if "Error Message" in data:
                    raise ValueError(f"API error: {data['Error Message']}")
                if "Note" in data:
                    raise RuntimeError(f"API rate limit: {data['Note']}")

                df = self._parse_fx_intraday_response(from_symbol, to_symbol, data, start, end)
                if df is None or df.empty:
                    logger.warning("No FX intraday data found for %s/%s", from_symbol, to_symbol)
                    result.missing.append(symbol)
                    continue

                av_interval = self.INTRADAY_INTERVALS.get(interval.replace("fx_", ""), interval)
                metadata = {
                    "function": "FX_INTRADAY",
                    "interval": av_interval,
                    "from_symbol": from_symbol,
                    "to_symbol": to_symbol,
                }
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
                logger.error("Error fetching FX intraday for %s: %s", symbol, e)
                result.errors[symbol] = e
        return result

    def _fetch_currency_exchange_rate(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the CURRENCY_EXCHANGE_RATE endpoint.

        Fetches real-time currency exchange rates per symbol pair (``FROM/TO``) via the CURRENCY_EXCHANGE_RATE endpoint.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        for symbol in symbols:
            try:
                # Parse symbol pair
                if "/" not in symbol:
                    logger.error("Invalid FX symbol format: %s (expected FROM/TO)", symbol)
                    result.errors[symbol] = ValueError(
                        f"Invalid FX symbol format: {symbol} (expected FROM/TO)"
                    )
                    continue
                from_currency, to_currency = symbol.split("/", 1)

                params = self._build_currency_exchange_rate_params(from_currency, to_currency)
                resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()

                if "Error Message" in data:
                    raise ValueError(f"API error: {data['Error Message']}")
                if "Note" in data:
                    raise RuntimeError(f"API rate limit: {data['Note']}")

                df = self._parse_currency_exchange_rate_response(from_currency, to_currency, data)
                if df is None or df.empty:
                    logger.warning(
                        "No currency exchange rate data found for %s/%s", from_currency, to_currency
                    )
                    result.missing.append(symbol)
                    continue

                metadata = {
                    "function": "CURRENCY_EXCHANGE_RATE",
                    "interval": interval,
                    "from_currency": from_currency,
                    "to_currency": to_currency,
                }
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
                logger.error("Error fetching currency exchange rate for %s: %s", symbol, e)
                result.errors[symbol] = e
        return result

    def _fetch_symbol_search(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the SYMBOL_SEARCH endpoint.

        Searches for symbols matching a query via the SYMBOL_SEARCH endpoint (single query string in ``symbols``).

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        if not symbols:
            logger.warning("No query provided for symbol search")
            return result

        query = symbols[0]  # Use first symbol as search query
        try:
            params = self._build_symbol_search_params(query)
            resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
            resp.raise_for_status()
            data = resp.json()

            if "Error Message" in data:
                raise ValueError(f"API error: {data['Error Message']}")
            if "Note" in data:
                raise RuntimeError(f"API rate limit: {data['Note']}")

            matches = self._parse_symbol_search_response(data)
            if not matches:
                logger.warning("No symbol matches found for query: %s", query)
                result.missing.append(query)
                return result

            # Return matches as a DataFrame with the query as the symbol
            df = pd.DataFrame(matches)
            metadata = {"function": "SYMBOL_SEARCH", "interval": interval, "query": query}
            result.data[query] = MarketData(
                symbol=query,
                data=df,
                source=self.name,
                fetched_at=datetime.now(),
                metadata=metadata,
            )
        except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
            logger.error("Error searching symbols for %r: %s", query, e)
            result.errors[query] = e
        return result

    def _fetch_crypto_daily(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the DIGITAL_CURRENCY_DAILY endpoint.

        Fetches daily cryptocurrency data per symbol via the DIGITAL_CURRENCY_DAILY endpoint.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        for symbol in symbols:
            try:
                params = self._build_crypto_daily_params(symbol, "USD")
                resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()

                if "Error Message" in data:
                    raise ValueError(f"API error: {data['Error Message']}")
                if "Note" in data:
                    raise RuntimeError(f"API rate limit: {data['Note']}")

                df = self._parse_crypto_response(symbol, "USD", data, start, end)
                if df is None or df.empty:
                    logger.warning("No crypto data found for %s", symbol)
                    result.missing.append(symbol)
                    continue

                metadata = {
                    "function": "DIGITAL_CURRENCY_DAILY",
                    "interval": interval,
                    "symbol": symbol,
                    "market": "USD",
                }
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
                logger.error("Error fetching crypto daily for %s: %s", symbol, e)
                result.errors[symbol] = e
        return result

    def _fetch_crypto_weekly(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the DIGITAL_CURRENCY_WEEKLY endpoint.

        Fetches weekly cryptocurrency data per symbol via the DIGITAL_CURRENCY_WEEKLY endpoint.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        for symbol in symbols:
            try:
                params = self._build_crypto_weekly_params(symbol, "USD")
                resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()

                if "Error Message" in data:
                    raise ValueError(f"API error: {data['Error Message']}")
                if "Note" in data:
                    raise RuntimeError(f"API rate limit: {data['Note']}")

                df = self._parse_crypto_response(symbol, "USD", data, start, end)
                if df is None or df.empty:
                    logger.warning("No crypto weekly data found for %s", symbol)
                    result.missing.append(symbol)
                    continue

                metadata = {
                    "function": "DIGITAL_CURRENCY_WEEKLY",
                    "interval": interval,
                    "symbol": symbol,
                    "market": "USD",
                }
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
                logger.error("Error fetching crypto weekly for %s: %s", symbol, e)
                result.errors[symbol] = e
        return result

    def _fetch_crypto_monthly(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the DIGITAL_CURRENCY_MONTHLY endpoint.

        Fetches monthly cryptocurrency data per symbol via the DIGITAL_CURRENCY_MONTHLY endpoint.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        for symbol in symbols:
            try:
                params = self._build_crypto_monthly_params(symbol, "USD")
                resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()

                if "Error Message" in data:
                    raise ValueError(f"API error: {data['Error Message']}")
                if "Note" in data:
                    raise RuntimeError(f"API rate limit: {data['Note']}")

                df = self._parse_crypto_response(symbol, "USD", data, start, end)
                if df is None or df.empty:
                    logger.warning("No crypto monthly data found for %s", symbol)
                    result.missing.append(symbol)
                    continue

                metadata = {
                    "function": "DIGITAL_CURRENCY_MONTHLY",
                    "interval": interval,
                    "symbol": symbol,
                    "market": "USD",
                }
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
                logger.error("Error fetching crypto monthly for %s: %s", symbol, e)
                result.errors[symbol] = e
        return result

    def _fetch_crypto_intraday(
        self, symbols: list[str], start: datetime | None, end: datetime | None, interval: str
    ) -> FetchResult:
        """Fetch market data using the DIGITAL_CURRENCY_INTRADAY endpoint.

        Fetches intraday cryptocurrency data per symbol via the DIGITAL_CURRENCY_INTRADAY endpoint.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        for symbol in symbols:
            try:
                params = self._build_crypto_intraday_params(symbol, "USD", "5min")
                resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()

                if "Error Message" in data:
                    raise ValueError(f"API error: {data['Error Message']}")
                if "Note" in data:
                    raise RuntimeError(f"API rate limit: {data['Note']}")

                df = self._parse_crypto_response(symbol, "USD", data, start, end)
                if df is None or df.empty:
                    logger.warning("No crypto intraday data found for %s", symbol)
                    result.missing.append(symbol)
                    continue

                metadata = {
                    "function": "DIGITAL_CURRENCY_INTRADAY",
                    "interval": interval,
                    "symbol": symbol,
                    "market": "USD",
                }
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
                logger.error("Error fetching crypto intraday for %s: %s", symbol, e)
                result.errors[symbol] = e
        return result

    def _fetch_technical_indicator(
        self,
        symbols: list[str],
        start: datetime | None,
        end: datetime | None,
        interval: str,
        indicator: str = "SMA",
    ) -> FetchResult:
        """Fetch market data using a technical indicator endpoint.

        Fetches technical indicator values per symbol via the corresponding
        Alpha Vantage indicator endpoint (e.g. SMA, EMA, RSI).

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval or endpoint selector.
            indicator: Indicator name (e.g. ``"SMA"``, ``"RSI"``).

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        """
        result = FetchResult()
        av_interval = (
            self.INTRADAY_INTERVALS.get(interval, interval)
            if interval in self.INTRADAY_INTERVALS
            else interval
        )
        # map common intervals
        if interval in ("1m", "1h"):
            av_interval = self.INTRADAY_INTERVALS.get(interval, interval)
        elif interval in ("1d", "daily"):
            av_interval = "daily"
        elif interval in ("1w", "weekly"):
            av_interval = "weekly"
        elif interval in ("1mo", "monthly"):
            av_interval = "monthly"
        else:
            av_interval = interval

        for symbol in symbols:
            try:
                params = self._build_technical_indicator_params(
                    symbol, indicator=indicator.upper(), interval=av_interval
                )
                resp = requests.get(self.BASE_URL, params=params, timeout=self._timeout)
                resp.raise_for_status()
                data = resp.json()
                if "Error Message" in data:
                    raise ValueError(f"API error: {data['Error Message']}")
                if "Note" in data:
                    raise RuntimeError(f"API rate limit: {data['Note']}")
                df = self._parse_technical_indicator_response(symbol, indicator, data, start, end)
                if df is None or df.empty:
                    logger.warning("No technical indicator data found for %s", symbol)
                    result.missing.append(symbol)
                    continue
                metadata = {"function": indicator.upper(), "interval": interval, "symbol": symbol}
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=df,
                    source=self.name,
                    fetched_at=datetime.now(),
                    metadata=metadata,
                )
            except (ValueError, RuntimeError, KeyError, requests.RequestException) as e:
                logger.error("Error fetching technical indicator for %s: %s", symbol, e)
                result.errors[symbol] = e
        return result

    def fetch(
        self,
        symbols: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
        interval: str = "1d",
        **kwargs: Any,
    ) -> FetchResult:
        """Fetch market data from Alpha Vantage.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Alpha Vantage endpoint selector (see supported
                intervals below).
            **kwargs: Additional request options (e.g. ``ti_interval`` for
                technical indicators).

        Returns:
            A :class:`FetchResult` with data, errors, and missing symbols.

        Raises:
            ValueError: If an unknown interval/provider is requested.

        Supported intervals:
        - Daily: "1d", "daily" -> TIME_SERIES_DAILY_ADJUSTED
        - Weekly: "1w", "weekly", "week" -> TIME_SERIES_WEEKLY
        - Weekly Adjusted: "1wa", "weekly_adjusted" -> TIME_SERIES_WEEKLY_ADJUSTED
        - Monthly: "1mo", "monthly", "month" -> TIME_SERIES_MONTHLY
        - Monthly Adjusted: "1ma", "monthly_adjusted" -> TIME_SERIES_MONTHLY_ADJUSTED
        - Intraday: "1m", "5m", "15m", "30m", "1h", "60m" -> TIME_SERIES_INTRADAY
        - Global Quote: "quote", "realtime", "rt" -> GLOBAL_QUOTE (single symbol real-time)
        - Market Status: "market_status", "marketstatus" -> MARKET_STATUS
        - FX Daily: "fx_daily", "fx", "forex_daily" -> FX_DAILY (symbols as "FROM/TO")
        - FX Intraday: "fx_intraday", "fx_1m", "fx_5m", "fx_15m", "fx_30m", "fx_60m" -> FX_INTRADAY
        - Crypto Daily: "crypto_daily" -> DIGITAL_CURRENCY_DAILY
        - Crypto Weekly: "crypto_weekly" -> DIGITAL_CURRENCY_WEEKLY
        - Crypto Monthly: "crypto_monthly" -> DIGITAL_CURRENCY_MONTHLY
        - Crypto Intraday: "crypto_intraday" -> DIGITAL_CURRENCY_INTRADAY
        - Technical Indicators: "sma", "ema", "rsi", "macd", "bbands", "stoch", etc. -> TIME_SERIES_<INDICATOR> (default daily)
        - Sector Performance: "sector", "sector_performance", "sectors" -> SECTOR
        - Commodities: "wti", "brent", "natural_gas", "copper", "aluminum",
          "corn", "wheat", "cotton", "sugar", "coffee", "all_commodities" ->
          commodity endpoints (default granularity monthly)
        - Economic Indicators: "gdp", "cpi", "unemployment", "fed_funds_rate",
          "treasury_yield", etc. -> economic indicator endpoints
        - Currency Exchange Rate: "fx_rate", "currency_exchange_rate", "forex_rate" -> CURRENCY_EXCHANGE_RATE (symbols as "FROM/TO")
        - Symbol Search: "symbol_search", "search_symbols", "symbol_lookup" -> SYMBOL_SEARCH (single query string in symbols)
        - Precious Metals: "gold", "silver" -> GOLD_SILVER_SPOT (symbols "GOLD"/"XAU" or "SILVER"/"XAG")
        - Batch Quotes: any other interval -> BATCH_STOCK_PRICES

        Uses disk caching if cache_dir is configured.

        For technical indicators (interval in TECHNICAL_INDICATORS), the optional
        keyword argument ``ti_interval`` specifies the time-series resolution
        (e.g., "daily", "5min", "weekly", "monthly"). Defaults to "daily".

        Examples:
            >>> len(AlphaVantageProvider(cache_dir="/tmp/av_fetch_doc", warn_on_demo=False).fetch(["AAPL"], interval="1d").data)
            0

        """
        # Try cache first
        if self._cache_dir:
            key = self._cache_key(symbols, start, end, interval)
            path = self._cache_path(key)
            if self._is_cache_valid(path):
                cached = self._load_cache(path)
                if cached is not None:
                    logger.debug("Cache hit for %s", key)
                    return cached
                else:  # pragma: no cover
                    pass

        is_intraday = interval in self.INTRADAY_INTERVALS
        is_weekly = interval in self.WEEKLY_INTERVALS
        is_weekly_adjusted = interval in self.WEEKLY_ADJUSTED_INTERVALS
        is_monthly = interval in self.MONTHLY_INTERVALS
        is_monthly_adjusted = interval in self.MONTHLY_ADJUSTED_INTERVALS
        is_quote = interval in self.QUOTE_INTERVALS
        is_market_status = interval in self.MARKET_STATUS_INTERVALS
        is_fx_daily = interval in self.FX_DAILY_INTERVALS
        is_fx_intraday = interval in self.FX_INTRADAY_INTERVALS
        is_technical = interval in self.TECHNICAL_INDICATORS
        is_sector = interval in self.SECTOR_INTERVALS
        is_commodity = interval in self.COMMODITIES_INTERVALS
        is_economic = interval in self.ECONOMIC_INDICATORS
        is_currency_exchange_rate = interval in self.CURRENCY_EXCHANGE_RATE_INTERVALS
        is_symbol_search = interval in self.SYMBOL_SEARCH_INTERVALS
        is_gold = interval in self.GOLD_INTERVALS

        if interval in ("1d", "daily"):
            fetch_result = self._fetch_single(symbols, start, end, interval)
        elif is_weekly_adjusted:
            fetch_result = self._fetch_weekly_adjusted(symbols, start, end, interval)
        elif is_weekly:
            fetch_result = self._fetch_weekly(symbols, start, end, interval)
        elif is_monthly_adjusted:
            fetch_result = self._fetch_monthly_adjusted(symbols, start, end, interval)
        elif is_monthly:
            fetch_result = self._fetch_monthly(symbols, start, end, interval)
        elif is_intraday:
            fetch_result = self._fetch_intraday(symbols, start, end, interval)
        elif is_quote:
            fetch_result = self._fetch_global_quote(symbols, start, end, interval)
        elif is_market_status:
            fetch_result = self._fetch_market_status(symbols, start, end, interval)
        elif is_sector:
            fetch_result = self._fetch_sector_performance(symbols, start, end, interval)
        elif is_commodity:
            fetch_result = self._fetch_commodity(
                symbols, start, end, interval, function=self.COMMODITY_FUNCTION_MAP[interval]
            )
        elif is_economic:
            fetch_result = self._fetch_economic_indicator(
                symbols, start, end, interval, function=self.ECONOMIC_FUNCTION_MAP[interval]
            )
        elif is_fx_daily:
            fetch_result = self._fetch_fx_daily(symbols, start, end, interval)
        elif is_fx_intraday:
            fetch_result = self._fetch_fx_intraday(symbols, start, end, interval)
        elif is_currency_exchange_rate:
            fetch_result = self._fetch_currency_exchange_rate(symbols, start, end, interval)
        elif is_symbol_search:
            fetch_result = self._fetch_symbol_search(symbols, start, end, interval)
        elif is_gold:
            fetch_result = self._fetch_gold(symbols, start, end, interval)
        elif interval == "crypto_daily" or interval == "digital_daily":
            fetch_result = self._fetch_crypto_daily(symbols, start, end, interval)
        elif interval == "crypto_weekly" or interval == "digital_weekly":
            fetch_result = self._fetch_crypto_weekly(symbols, start, end, interval)
        elif interval == "crypto_monthly" or interval == "digital_monthly":
            fetch_result = self._fetch_crypto_monthly(symbols, start, end, interval)
        elif interval == "crypto_intraday" or interval == "digital_intraday":
            fetch_result = self._fetch_crypto_intraday(symbols, start, end, interval)
        elif is_technical:
            # Technical-indicator intervals pass the indicator name (e.g. "sma",
            # "rsi") as the interval; the underlying time-series resolution
            # can be specified via ti_interval kwarg (default: "daily").
            ti_interval = kwargs.get("ti_interval", "daily")
            fetch_result = self._fetch_technical_indicator(
                symbols, start, end, ti_interval, indicator=interval
            )
        else:
            # BATCH_STOCK_PRICES only returns latest quote, ignore start/end
            fetch_result = self._fetch_batch(symbols, start, end, interval)

        # Save to cache
        if self._cache_dir:
            cache_interval = interval
            if is_technical:
                ti_interval = kwargs.get("ti_interval", "daily")
                cache_interval = f"{interval}:{ti_interval}"
            key = self._cache_key(symbols, start, end, cache_interval)
            path = self._cache_path(key)
            self._save_cache(path, fetch_result)
            logger.debug("Cached result for %s", key)

        return fetch_result

    def fetch_many(
        self,
        requests: list[dict[str, Any]],
    ) -> dict[str, FetchResult]:
        """Fetch multiple requests using batched endpoints where possible.

        Groups requests by interval. For daily/weekly/monthly intervals,
        fetches each symbol individually (Alpha Vantage does not support
        batch historical). For intraday intervals, fetches each symbol
        individually via TIME_SERIES_INTRADAY. For real-time quotes, uses
        BATCH_STOCK_PRICES per group. For global quote, fetches per symbol
        via GLOBAL_QUOTE endpoint. For market status, sector, commodities,
        economic indicators, FX, crypto, currency exchange rate, symbol
        search, and precious metals endpoints, fetches per symbol.

        Args:
            requests: List of request dicts (each may contain ``symbols``,
                ``start``, ``end``, and ``interval``).

        Returns:
            Mapping of stable request key to :class:`FetchResult`.

        Examples:
            >>> isinstance(AlphaVantageProvider(cache_dir="/tmp/av_many_doc", warn_on_demo=False).fetch_many([{"symbols": ["AAPL"]}]), dict)
            True

        """
        results: dict[str, FetchResult] = {}

        groups: dict[
            str, list[tuple[list[str], datetime | None, datetime | None, str, dict[str, Any]]]
        ] = {}
        for req in requests:
            symbols = req.get("symbols", [])
            start = req.get("start")
            end = req.get("end")
            interval = req.get("interval", "1d")
            # Extract any extra kwargs (e.g., ti_interval for technical indicators)
            extra_kwargs = {
                k: v for k, v in req.items() if k not in ("symbols", "start", "end", "interval")
            }
            interval_key = interval
            bucket = groups.get(interval_key, [])
            bucket.append((symbols, start, end, interval, extra_kwargs))
            groups[interval_key] = bucket

        for interval, reqs in groups.items():
            all_symbols = sorted({s for symbols, _, _, _, _ in reqs for s in symbols})
            is_intraday = interval in self.INTRADAY_INTERVALS
            is_weekly = interval in self.WEEKLY_INTERVALS
            is_weekly_adjusted = interval in self.WEEKLY_ADJUSTED_INTERVALS
            is_monthly = interval in self.MONTHLY_INTERVALS
            is_monthly_adjusted = interval in self.MONTHLY_ADJUSTED_INTERVALS
            is_quote = interval in self.QUOTE_INTERVALS
            is_market_status = interval in self.MARKET_STATUS_INTERVALS
            is_sector = interval in self.SECTOR_INTERVALS
            is_commodity = interval in self.COMMODITIES_INTERVALS
            is_economic = interval in self.ECONOMIC_INDICATORS
            is_fx_daily = interval in self.FX_DAILY_INTERVALS
            is_fx_intraday = interval in self.FX_INTRADAY_INTERVALS
            is_crypto = interval in self.CRYPTO_INTERVALS
            is_digital = interval in self.DIGITAL_CURRENCY_INTERVALS
            is_technical = interval in self.TECHNICAL_INDICATORS
            is_currency_exchange_rate = interval in self.CURRENCY_EXCHANGE_RATE_INTERVALS
            is_symbol_search = interval in self.SYMBOL_SEARCH_INTERVALS
            is_gold = interval in self.GOLD_INTERVALS

            if (
                interval in ("1d", "daily")
                or is_weekly_adjusted
                or is_weekly
                or is_monthly_adjusted
                or is_monthly
            ):
                # No batch historical endpoint; fall back to per-symbol
                for symbols, start, end, interval, extra_kwargs in reqs:
                    key = self._request_key(symbols, start, end, interval)
                    results[key] = self.fetch(symbols, start, end, interval, **extra_kwargs)
            elif is_intraday:
                # No batch historical intraday endpoint; fall back to per-symbol
                for symbols, start, end, interval, extra_kwargs in reqs:
                    key = self._request_key(symbols, start, end, interval)
                    results[key] = self.fetch(symbols, start, end, interval, **extra_kwargs)
            elif is_quote:
                # GLOBAL_QUOTE is per-symbol; fall back to per-symbol
                for symbols, start, end, interval, extra_kwargs in reqs:
                    key = self._request_key(symbols, start, end, interval)
                    results[key] = self.fetch(symbols, start, end, interval, **extra_kwargs)
            elif (
                is_market_status
                or is_sector
                or is_commodity
                or is_economic
                or is_fx_daily
                or is_fx_intraday
                or is_crypto
                or is_digital
                or is_technical
                or is_currency_exchange_rate
                or is_symbol_search
                or is_gold
            ):
                # These endpoints are per-symbol/pair or single global result;
                # fall back to per-symbol
                for symbols, start, end, interval, extra_kwargs in reqs:
                    key = self._request_key(symbols, start, end, interval)
                    results[key] = self.fetch(symbols, start, end, interval, **extra_kwargs)
            else:
                # Batch real-time quotes
                batch_result = self._fetch_batch(all_symbols, None, None, interval)
                for symbols, start, end, interval, extra_kwargs in reqs:
                    key = self._request_key(symbols, start, end, interval)
                    sliced = FetchResult()
                    for symbol in symbols:
                        if symbol in batch_result.data:
                            sliced.data[symbol] = batch_result.data[symbol]
                        elif symbol in batch_result.errors:
                            sliced.errors[symbol] = batch_result.errors[symbol]
                        else:
                            sliced.missing.append(symbol)
                    results[key] = sliced

        return results

    def fetch_latest(self, symbols: list[str]) -> FetchResult:
        """Fetch the most recent market data for the given symbols.

        Issues a real-time batch quote request via the BATCH_STOCK_PRICES
        endpoint.

        Args:
            symbols: Tickers to fetch.

        Returns:
            A :class:`FetchResult` containing the latest quote data.

        Examples:
            >>> isinstance(AlphaVantageProvider(cache_dir="/tmp/av_latest_doc", warn_on_demo=False).fetch_latest(["AAPL"]), FetchResult)
            True

        """
        return self._fetch_batch(symbols, None, None, "1m")


def create_yfinance_provider(
    cache_dir: str = "./data/cache",
    cache_ttl_hours: float = 24.0,
) -> YFinanceProvider:
    """Convenience function to create a :class:`YFinanceProvider`.

    Args:
        cache_dir: Directory for on-disk cache files. Created if missing.
        cache_ttl_hours: Age (in hours) after which cached results expire.

    Returns:
        A configured :class:`YFinanceProvider` instance.

    Examples:
        >>> from quant_trading.data.yfinance_provider import create_yfinance_provider
        >>> provider = create_yfinance_provider(cache_dir="")
        >>> provider.name
        'yfinance'

    """
    return YFinanceProvider(
        cache_dir=cache_dir,
        cache_ttl_hours=cache_ttl_hours,
    )


def create_alphavantage_provider(
    api_key: str | None = None,
    cache_dir: str = "./data/cache",
    cache_ttl_hours: float = 24.0,
    timeout: float = 30.0,
    warn_on_demo: bool = True,
) -> AlphaVantageProvider:
    """Convenience function to create a :class:`AlphaVantageProvider`.

    Args:
        api_key: Alpha Vantage API key. Defaults to ``"demo"`` when not
            provided (rate-limited, suitable for testing).
        cache_dir: Directory for on-disk cache files. Created if missing.
        cache_ttl_hours: Age (in hours) after which cached results expire.
        timeout: HTTP request timeout in seconds.
        warn_on_demo: When True and the demo key is used, emit a warning
            about rate limits.

    Returns:
        A configured :class:`AlphaVantageProvider` instance.

    Examples:
        >>> from quant_trading.data.yfinance_provider import create_alphavantage_provider
        >>> provider = create_alphavantage_provider(cache_dir="", warn_on_demo=False)
        >>> provider.name
        'alphavantage'

    """
    return AlphaVantageProvider(
        api_key=api_key,
        cache_dir=cache_dir,
        cache_ttl_hours=cache_ttl_hours,
        timeout=timeout,
        warn_on_demo=warn_on_demo,
    )


__all__ = [
    "AlphaVantageProvider",
    "YFinanceProvider",
    "create_alphavantage_provider",
    "create_yfinance_provider",
]
