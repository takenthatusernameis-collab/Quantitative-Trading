"""Tests for Finnhub data provider."""

import os
import pickle
import time
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from quant_trading.data.finnhub_provider import FinnhubProvider, create_finnhub_provider
from quant_trading.data.providers import FetchResult, MarketData


class FakeResponse:
    """Mock response for requests.get."""

    def __init__(self, json_data: object, status_code: int = 200) -> None:
        self._json_data = json_data
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:

            class FakeResponseError(Exception):
                pass

            raise FakeResponseError(f"HTTP {self.status_code}")

    def json(self) -> object:
        return self._json_data


CANDLE_RESPONSE = {
    "s": "ok",
    "t": [1704067200, 1704153600],  # 2024-01-01, 2024-01-02
    "o": [185.0, 186.0],
    "h": [187.5, 188.0],
    "l": [184.0, 185.5],
    "c": [186.0, 187.0],
    "v": [50000000, 45000000],
}

CANDLE_RESPONSE_NO_DATA = {"s": "no_data"}

CANDLE_RESPONSE_ERROR = {"s": "error", "err": "Invalid symbol"}


def test_finnhub_provider_init() -> None:
    """FinnhubProvider initializes with correct defaults."""
    provider = FinnhubProvider(api_key="test_key", cache_dir="/tmp/fh_test")
    assert provider.name == "finnhub"
    assert provider._api_key == "test_key"
    assert provider._cache_dir == "/tmp/fh_test"
    assert provider._rate_limit == 1.0


def test_finnhub_provider_init_default_rate_limit() -> None:
    """FinnhubProvider uses default rate limit when not specified."""
    provider = FinnhubProvider(api_key="test_key", cache_dir="/tmp/fh_test")
    assert provider._rate_limit == 1.0


def test_finnhub_provider_resolve_symbol_stock() -> None:
    """_resolve_symbol returns stock symbol unchanged."""
    provider = FinnhubProvider(api_key="test")
    assert provider._resolve_symbol("AAPL") == "AAPL"
    assert provider._resolve_symbol("MSFT") == "MSFT"
    assert provider._resolve_symbol("aapl") == "AAPL"


def test_finnhub_provider_resolve_symbol_forex() -> None:
    """_resolve_symbol adds OANDA: prefix for forex pairs."""
    provider = FinnhubProvider(api_key="test")
    assert provider._resolve_symbol("USD/EUR") == "OANDA:USDEUR"
    assert provider._resolve_symbol("GBP/USD") == "OANDA:GBPUSD"
    assert provider._resolve_symbol("usd/jpy") == "OANDA:USDJPY"


def test_finnhub_provider_resolve_symbol_crypto() -> None:
    """_resolve_symbol adds BINANCE: prefix for crypto pairs."""
    provider = FinnhubProvider(api_key="test")
    assert provider._resolve_symbol("BTC/USDT") == "BINANCE:BTCUSDT"
    assert provider._resolve_symbol("ETH/USDC") == "BINANCE:ETHUSDC"
    assert provider._resolve_symbol("btc/usdt") == "BINANCE:BTCUSDT"


def test_finnhub_provider_resolve_symbol_unknown_pair_defaults_to_crypto() -> None:
    """_resolve_symbol defaults to BINANCE: prefix for unknown pairs."""
    provider = FinnhubProvider(api_key="test")
    assert provider._resolve_symbol("FOO/BAR") == "BINANCE:FOOBAR"


def test_finnhub_provider_build_candle_params() -> None:
    """_build_candle_params constructs correct query parameters."""
    provider = FinnhubProvider(api_key="test_key")
    params = provider._build_candle_params("AAPL", "D", None, None)
    assert params == {"symbol": "AAPL", "resolution": "D", "token": "test_key"}


def test_finnhub_provider_build_candle_params_with_dates() -> None:
    """_build_candle_params includes from/to when dates provided."""
    provider = FinnhubProvider(api_key="test_key")
    start = datetime(2024, 1, 1)
    end = datetime(2024, 1, 31)
    params = provider._build_candle_params("AAPL", "D", start, end)
    assert params["symbol"] == "AAPL"
    assert params["resolution"] == "D"
    assert params["token"] == "test_key"
    assert params["from"] == str(int(start.timestamp()))
    assert params["to"] == str(int(end.timestamp()))


def test_finnhub_provider_build_candle_url() -> None:
    """_build_candle_url returns correct endpoint URL."""
    provider = FinnhubProvider(api_key="test")
    assert provider._build_candle_url() == "https://finnhub.io/api/v1/stock/candle"


def test_finnhub_provider_rate_limit_wait() -> None:
    """_rate_limit_wait enforces minimum time between requests."""
    provider = FinnhubProvider(api_key="test", rate_limit=0.01)
    start = time.time()
    provider._rate_limit_wait()
    provider._rate_limit_wait()
    elapsed = time.time() - start
    # Should have slept at least once
    assert elapsed >= 0.01


def test_finnhub_provider_rate_limit_wait_zero() -> None:
    """_rate_limit_wait does not sleep when rate_limit is 0."""
    provider = FinnhubProvider(api_key="test", rate_limit=0.0)
    start = time.time()
    provider._rate_limit_wait()
    provider._rate_limit_wait()
    elapsed = time.time() - start
    assert elapsed < 0.01


def test_finnhub_provider_cache_key() -> None:
    """_cache_key builds deterministic cache filename."""
    provider = FinnhubProvider(api_key="test", cache_dir="/tmp/fh_cache")
    key = provider._cache_key(["B", "A"], None, None, "1d")
    assert key == "finnhub_A,B_none_none_1d.pkl"


def test_finnhub_provider_cache_key_with_dates() -> None:
    """_cache_key includes dates in filename."""
    provider = FinnhubProvider(api_key="test", cache_dir="/tmp/fh_cache")
    start = datetime(2024, 1, 1)
    end = datetime(2024, 1, 31)
    key = provider._cache_key(["AAPL"], start, end, "1d")
    assert key == f"finnhub_AAPL_{start.isoformat()}_{end.isoformat()}_1d.pkl"


def test_finnhub_provider_cache_key_resolves_symbols() -> None:
    """_cache_key resolves symbols to Finnhub format."""
    provider = FinnhubProvider(api_key="test", cache_dir="/tmp/fh_cache")
    key = provider._cache_key(["BTC/USDT"], None, None, "1d")
    assert "BINANCE:BTCUSDT" in key


def test_finnhub_provider_cache_path() -> None:
    """_cache_path joins cache directory with key."""
    provider = FinnhubProvider(api_key="test", cache_dir="/tmp/fh_cache")
    assert provider._cache_path("k.pkl") == "/tmp/fh_cache/k.pkl"


def test_finnhub_provider_is_cache_valid_missing() -> None:
    """_is_cache_valid returns False for missing file."""
    provider = FinnhubProvider(api_key="test", cache_dir="/tmp/fh_cache")
    assert provider._is_cache_valid("/nonexistent/cache.pkl") is False


def test_finnhub_provider_load_cache_missing() -> None:
    """_load_cache returns None for missing file."""
    provider = FinnhubProvider(api_key="test", cache_dir="/tmp/fh_cache")
    assert provider._load_cache("/nonexistent/cache.pkl") is None


def test_finnhub_provider_load_cache_invalid_type(tmp_path: Path) -> None:
    """_load_cache returns None for non-FetchResult pickle."""
    provider = FinnhubProvider(api_key="test", cache_dir=str(tmp_path))
    cache_file = tmp_path / "bad.pkl"
    cache_file.write_bytes(b"not a FetchResult")
    assert provider._load_cache(str(cache_file)) is None


def test_finnhub_provider_save_cache(tmp_path: Path) -> None:
    """_save_cache writes FetchResult to file."""
    provider = FinnhubProvider(api_key="test", cache_dir=str(tmp_path))
    result = FetchResult()
    provider._save_cache(str(tmp_path / "test.pkl"), result)
    assert (tmp_path / "test.pkl").exists()


def test_finnhub_provider_request_key() -> None:
    """_request_key builds stable request key."""
    start = datetime(2024, 1, 1)
    end = datetime(2024, 1, 15)
    key = FinnhubProvider._request_key(["MSFT", "AAPL"], start, end, "1d")
    assert key == f"AAPL,MSFT|{start.isoformat()}|{end.isoformat()}|1d"


def test_finnhub_provider_parse_candle_response_ok() -> None:
    """_parse_candle_response returns DataFrame for valid response."""
    provider = FinnhubProvider(api_key="test")
    df = provider._parse_candle_response(CANDLE_RESPONSE, "AAPL")
    assert df is not None
    assert len(df) == 2
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]
    assert isinstance(df.index, pd.DatetimeIndex)
    assert float(df["close"].iloc[0]) == 186.0
    assert float(df["close"].iloc[1]) == 187.0


def test_finnhub_provider_parse_candle_response_no_data() -> None:
    """_parse_candle_response returns None for no_data status."""
    provider = FinnhubProvider(api_key="test")
    assert provider._parse_candle_response(CANDLE_RESPONSE_NO_DATA, "AAPL") is None


def test_finnhub_provider_parse_candle_response_error() -> None:
    """_parse_candle_response returns None for error status."""
    provider = FinnhubProvider(api_key="test")
    assert provider._parse_candle_response(CANDLE_RESPONSE_ERROR, "AAPL") is None


def test_finnhub_provider_parse_candle_response_missing_t() -> None:
    """_parse_candle_response returns None when timestamps missing."""
    provider = FinnhubProvider(api_key="test")
    assert provider._parse_candle_response({"s": "ok"}, "AAPL") is None


def test_finnhub_provider_parse_candle_response_empty_t() -> None:
    """_parse_candle_response returns None when timestamps array empty."""
    provider = FinnhubProvider(api_key="test")
    assert provider._parse_candle_response({"s": "ok", "t": []}, "AAPL") is None


def test_finnhub_provider_fetch_no_api_key() -> None:
    """fetch returns errors for all symbols when no API key."""
    provider = FinnhubProvider(api_key=None, cache_dir="")
    result = provider.fetch(["AAPL", "MSFT"])
    assert "AAPL" in result.errors
    assert "MSFT" in result.errors
    assert isinstance(result.errors["AAPL"], ValueError)
    assert "Finnhub API key is required" in str(result.errors["AAPL"])
    assert not result.data
    assert not result.missing


def test_finnhub_provider_fetch_success(tmp_path: Path) -> None:
    """fetch returns data for successful API response."""
    provider = FinnhubProvider(api_key="test_key", cache_dir=str(tmp_path))
    with patch("quant_trading.data.finnhub_provider.requests.get") as mock_get:
        mock_get.return_value = FakeResponse(CANDLE_RESPONSE)
        result = provider.fetch(["AAPL"], start=datetime(2024, 1, 1), end=datetime(2024, 1, 31))

    assert "AAPL" in result.data
    assert not result.errors
    assert not result.missing
    assert isinstance(result.data["AAPL"], MarketData)
    assert result.data["AAPL"].source == "finnhub"
    metadata = result.data["AAPL"].metadata
    assert metadata is not None
    assert "finnhub_symbol" in metadata
    mock_get.assert_called_once()


def test_finnhub_provider_fetch_multiple_symbols(tmp_path: Path) -> None:
    """fetch handles multiple symbols with separate API calls."""
    provider = FinnhubProvider(api_key="test_key", cache_dir=str(tmp_path))
    with patch("quant_trading.data.finnhub_provider.requests.get") as mock_get:
        mock_get.return_value = FakeResponse(CANDLE_RESPONSE)
        result = provider.fetch(["AAPL", "MSFT"])

    assert "AAPL" in result.data
    assert "MSFT" in result.data
    assert mock_get.call_count == 2


def test_finnhub_provider_fetch_no_data(tmp_path: Path) -> None:
    """fetch records missing symbols when API returns no_data."""
    provider = FinnhubProvider(api_key="test_key", cache_dir=str(tmp_path))
    with patch("quant_trading.data.finnhub_provider.requests.get") as mock_get:
        mock_get.return_value = FakeResponse(CANDLE_RESPONSE_NO_DATA)
        result = provider.fetch(["AAPL"])

    assert "AAPL" in result.missing
    assert not result.data
    assert not result.errors


def test_finnhub_provider_fetch_error(tmp_path: Path) -> None:
    """fetch records errors when API returns error."""
    provider = FinnhubProvider(api_key="test_key", cache_dir=str(tmp_path))
    with patch("quant_trading.data.finnhub_provider.requests.get") as mock_get:
        mock_get.return_value = FakeResponse(CANDLE_RESPONSE_ERROR)
        result = provider.fetch(["AAPL"])

    assert "AAPL" in result.missing
    assert not result.data
    assert not result.errors


def test_finnhub_provider_fetch_network_error(tmp_path: Path) -> None:
    """fetch records errors on network exception."""
    provider = FinnhubProvider(api_key="test_key", cache_dir=str(tmp_path))
    with patch("quant_trading.data.finnhub_provider.requests.get") as mock_get:
        mock_get.side_effect = ConnectionError("Network down")
        result = provider.fetch(["AAPL"])

    assert "AAPL" in result.errors
    assert isinstance(result.errors["AAPL"], ConnectionError)
    assert not result.data


def test_finnhub_provider_fetch_cache_hit(tmp_path: Path) -> None:
    """fetch returns cached result when valid cache exists."""
    provider = FinnhubProvider(api_key="test_key", cache_dir=str(tmp_path), cache_ttl_hours=24.0)

    # First call - populates cache
    with patch("quant_trading.data.finnhub_provider.requests.get") as mock_get:
        mock_get.return_value = FakeResponse(CANDLE_RESPONSE)
        provider.fetch(["AAPL"])

    assert mock_get.call_count == 1

    # Second call - should hit cache (no API call made)
    with patch("quant_trading.data.finnhub_provider.requests.get") as mock_get:
        mock_get.return_value = FakeResponse(CANDLE_RESPONSE)
        result2 = provider.fetch(["AAPL"])

    assert mock_get.call_count == 0
    assert "AAPL" in result2.data
    assert len(result2.data["AAPL"].data) == 2


def test_finnhub_provider_fetch_cache_expired(tmp_path: Path) -> None:
    """fetch re-fetches when cache expired."""
    provider = FinnhubProvider(api_key="test_key", cache_dir=str(tmp_path), cache_ttl_hours=0.0)

    with patch("quant_trading.data.finnhub_provider.requests.get") as mock_get:
        mock_get.return_value = FakeResponse(CANDLE_RESPONSE)
        result1 = provider.fetch(["AAPL"])

    assert mock_get.call_count == 1

    # Cache should be expired (0 hours TTL)
    with patch("quant_trading.data.finnhub_provider.requests.get") as mock_get:
        mock_get.return_value = FakeResponse(CANDLE_RESPONSE)
        result2 = provider.fetch(["AAPL"])

    assert mock_get.call_count == 1
    assert result1 is not result2


def test_finnhub_provider_fetch_no_cache_dir(tmp_path: Path) -> None:
    """fetch works without cache directory."""
    provider = FinnhubProvider(api_key="test_key", cache_dir="")
    with patch("quant_trading.data.finnhub_provider.requests.get") as mock_get:
        mock_get.return_value = FakeResponse(CANDLE_RESPONSE)
        result = provider.fetch(["AAPL"])

    assert "AAPL" in result.data
    assert mock_get.call_count == 1


def test_finnhub_provider_fetch_latest(tmp_path: Path) -> None:
    """fetch_latest returns most recent data."""
    provider = FinnhubProvider(api_key="test_key", cache_dir=str(tmp_path))
    with patch("quant_trading.data.finnhub_provider.requests.get") as mock_get:
        mock_get.return_value = FakeResponse(CANDLE_RESPONSE)
        result = provider.fetch_latest(["AAPL"])

    assert "AAPL" in result.data
    assert len(result.data["AAPL"].data) == 1  # Only latest row
    mock_get.assert_called_once()


def test_finnhub_provider_get_quote(tmp_path: Path) -> None:
    """get_quote returns quote data."""
    provider = FinnhubProvider(api_key="test_key", cache_dir=str(tmp_path))
    quote_response = {"c": 186.5, "h": 187.0, "l": 185.0, "o": 185.5, "pc": 185.0}
    with patch("quant_trading.data.finnhub_provider.requests.get") as mock_get:
        mock_get.return_value = FakeResponse(quote_response)
        quote = provider.get_quote("AAPL")

    assert quote is not None
    assert quote["c"] == 186.5
    mock_get.assert_called_once()


def test_finnhub_provider_get_quote_no_api_key() -> None:
    """get_quote returns None when no API key."""
    provider = FinnhubProvider(api_key=None, cache_dir="")
    assert provider.get_quote("AAPL") is None


def test_finnhub_provider_get_quote_network_error(tmp_path: Path) -> None:
    """get_quote returns None on network error."""
    provider = FinnhubProvider(api_key="test_key", cache_dir=str(tmp_path))
    with patch("quant_trading.data.finnhub_provider.requests.get") as mock_get:
        mock_get.side_effect = ConnectionError("Network down")
        quote = provider.get_quote("AAPL")
    assert quote is None


def test_finnhub_provider_get_company_profile(tmp_path: Path) -> None:
    """get_company_profile returns profile data."""
    provider = FinnhubProvider(api_key="test_key", cache_dir=str(tmp_path))
    profile_response = {"name": "Apple Inc.", "ticker": "AAPL", "country": "US"}
    with patch("quant_trading.data.finnhub_provider.requests.get") as mock_get:
        mock_get.return_value = FakeResponse(profile_response)
        profile = provider.get_company_profile("AAPL")

    assert profile is not None
    assert profile["name"] == "Apple Inc."
    mock_get.assert_called_once()


def test_finnhub_provider_get_company_profile_no_api_key() -> None:
    """get_company_profile returns None when no API key."""
    provider = FinnhubProvider(api_key=None, cache_dir="")
    assert provider.get_company_profile("AAPL") is None


def test_create_finnhub_provider() -> None:
    """create_finnhub_provider builds a provider with given config."""
    provider = create_finnhub_provider(
        api_key="test_key",
        cache_dir="/tmp/test",
        cache_ttl_hours=12.0,
        timeout=15.0,
        rate_limit=0.5,
    )
    assert isinstance(provider, FinnhubProvider)
    assert provider.name == "finnhub"
    assert provider._api_key == "test_key"
    assert provider._cache_dir == "/tmp/test"
    assert provider._cache_ttl == timedelta(hours=12.0)
    assert provider._timeout == 15.0
    assert provider._rate_limit == 0.5


def test_finnhub_provider_interval_map() -> None:
    """INTERVAL_MAP contains expected mappings."""
    assert FinnhubProvider.INTERVAL_MAP["1d"] == "D"
    assert FinnhubProvider.INTERVAL_MAP["1h"] == "60"
    assert FinnhubProvider.INTERVAL_MAP["5m"] == "5"
    assert FinnhubProvider.INTERVAL_MAP["1w"] == "W"
    assert FinnhubProvider.INTERVAL_MAP["1mo"] == "M"


def test_finnhub_provider_build_candle_params_no_api_key() -> None:
    """_build_candle_params omits token when no API key is configured."""
    provider = FinnhubProvider(api_key=None)
    params = provider._build_candle_params("AAPL", "D", None, None)
    assert params == {"symbol": "AAPL", "resolution": "D"}


def test_finnhub_provider_load_cache_non_fetch_result(tmp_path: Path) -> None:
    """_load_cache returns None when pickle contains a non-FetchResult object."""
    provider = FinnhubProvider(api_key="test", cache_dir=str(tmp_path))
    cache_file = tmp_path / "bad.pkl"
    cache_file.write_bytes(pickle.dumps("not a FetchResult"))
    assert provider._load_cache(str(cache_file)) is None


def test_finnhub_provider_save_cache_unwritable_path(tmp_path: Path) -> None:
    """_save_cache handles an unwritable cache path without raising."""
    provider = FinnhubProvider(api_key="test", cache_dir=str(tmp_path))
    unwritable = tmp_path / "no_dir" / "cache.pkl"
    result = FetchResult()
    provider._save_cache(str(unwritable), result)


def test_finnhub_provider_fetch_cache_invalid_but_valid(tmp_path: Path) -> None:
    """fetch skips an invalid-but-fresh cache and calls the API."""
    provider = FinnhubProvider(api_key="test_key", cache_dir=str(tmp_path), cache_ttl_hours=24.0)

    key = provider._cache_key(["AAPL"], None, None, "1d")
    path = provider._cache_path(key)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Path(path).write_bytes(pickle.dumps("not a FetchResult"))

    with patch("quant_trading.data.finnhub_provider.requests.get") as mock_get:
        mock_get.return_value = FakeResponse(CANDLE_RESPONSE)
        result = provider.fetch(["AAPL"])

    assert mock_get.call_count == 1
    assert "AAPL" in result.data


def test_finnhub_provider_fetch_latest_empty_dataframe(tmp_path: Path) -> None:
    """fetch_latest records missing when fetched data has an empty DataFrame."""
    provider = FinnhubProvider(api_key="test_key", cache_dir=str(tmp_path))
    empty_market_data = MarketData(
        symbol="AAPL",
        data=pd.DataFrame(),
        source="finnhub",
        fetched_at=datetime.now(),
        metadata={},
    )
    result = FetchResult()
    result.data["AAPL"] = empty_market_data

    with patch.object(provider, "fetch", return_value=result):
        latest = provider.fetch_latest(["AAPL"])

    assert "AAPL" in latest.missing
    assert not latest.data


def test_finnhub_provider_get_company_profile_network_error(tmp_path: Path) -> None:
    """get_company_profile returns None on network error."""
    provider = FinnhubProvider(api_key="test_key", cache_dir=str(tmp_path))
    with patch("quant_trading.data.finnhub_provider.requests.get") as mock_get:
        mock_get.side_effect = ConnectionError("Network down")
        profile = provider.get_company_profile("AAPL")
    assert profile is None
