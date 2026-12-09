"""Tests for PolygonProvider."""

import pickle
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pandas as pd
import pytest
import requests

from quant_trading.data.polygon_provider import PolygonProvider
from quant_trading.data.providers import FetchResult, MarketData


class FakeResponseError(Exception):
    """Custom exception for fake response errors."""


class FakeResponse:
    """Mock response for requests.get."""

    def __init__(self, json_data: Any, status_code: int = 200) -> None:
        self._json_data = json_data
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise FakeResponseError(f"HTTP {self.status_code}")

    def json(self) -> Any:
        return self._json_data


AGGREGATES_RESPONSE = {
    "ticker": "AAPL",
    "queryCount": 2,
    "resultsCount": 2,
    "adjusted": True,
    "results": [
        {
            "v": 50000000,
            "vw": 185.50,
            "o": 185.00,
            "c": 186.00,
            "h": 187.50,
            "l": 184.00,
            "t": 1705320000000,  # 2024-01-15
            "n": 1000,
        },
        {
            "v": 45000000,
            "vw": 184.00,
            "o": 182.00,
            "c": 184.50,
            "h": 186.00,
            "l": 181.00,
            "t": 1705060800000,  # 2024-01-12
            "n": 900,
        },
    ],
    "status": "OK",
    "request_id": "test",
    "count": 2,
}


def test_polygon_provider_init() -> None:
    """Test PolygonProvider initialization."""
    provider = PolygonProvider(api_key="test_key", cache_dir="/tmp/test_poly")
    assert provider.name == "polygon"
    assert provider._api_key == "test_key"
    assert provider._cache_dir == "/tmp/test_poly"
    assert provider._rate_limit == 0.1


def test_polygon_provider_init_no_api_key() -> None:
    """Test PolygonProvider initialization without API key."""
    provider = PolygonProvider(cache_dir="/tmp/test_poly")
    assert provider._api_key is None


def test_polygon_provider_resolve_symbol_stock() -> None:
    """Test symbol resolution for stocks."""
    provider = PolygonProvider(api_key="test")
    assert provider._resolve_symbol("AAPL") == "AAPL"
    assert provider._resolve_symbol("aapl") == "AAPL"
    assert provider._resolve_symbol("MSFT") == "MSFT"


def test_polygon_provider_resolve_symbol_forex() -> None:
    """Test symbol resolution for forex pairs."""
    provider = PolygonProvider(api_key="test")
    assert provider._resolve_symbol("USD/EUR") == "C:USDEUR"
    assert provider._resolve_symbol("EUR/USD") == "C:EURUSD"
    assert provider._resolve_symbol("GBP/JPY") == "C:GBPJPY"


def test_polygon_provider_resolve_symbol_crypto() -> None:
    """Test symbol resolution for crypto pairs."""
    provider = PolygonProvider(api_key="test")
    assert provider._resolve_symbol("BTC/USD") == "X:BTCUSD"
    assert provider._resolve_symbol("ETH/BTC") == "X:ETHBTC"


def test_polygon_provider_build_aggregates_params() -> None:
    """Test building aggregates request parameters."""
    provider = PolygonProvider(api_key="test_key")
    start = datetime(2024, 1, 1)
    end = datetime(2024, 1, 31)
    params = provider._build_aggregates_params("AAPL", 1, "day", start, end)
    assert params["apiKey"] == "test_key"
    assert params["adjusted"] == "true"
    assert params["sort"] == "asc"
    assert params["from"] == "2024-01-01"
    assert params["to"] == "2024-01-31"


def test_polygon_provider_build_aggregates_params_no_dates() -> None:
    """Test building aggregates request parameters without dates."""
    provider = PolygonProvider(api_key="test_key")
    params = provider._build_aggregates_params("AAPL", 1, "day", None, None)
    assert params["apiKey"] == "test_key"
    assert "from" not in params
    assert "to" not in params


def test_polygon_provider_build_aggregates_url() -> None:
    """Test building aggregates endpoint URL."""
    provider = PolygonProvider(api_key="test")
    url = provider._build_aggregates_url("AAPL", 1, "day")
    assert url == "https://api.polygon.io/v2/aggs/ticker/AAPL/range/1/day"


def test_polygon_provider_cache_key() -> None:
    """Test cache key generation."""
    provider = PolygonProvider(api_key="test", cache_dir="/tmp/test_poly")
    start = datetime(2024, 1, 1)
    end = datetime(2024, 1, 31)
    key = provider._cache_key(["AAPL", "MSFT"], start, end, "1d")
    assert key == "polygon_AAPL,MSFT_2024-01-01T00:00:00_2024-01-31T00:00:00_1d.pkl"


def test_polygon_provider_cache_key_none_dates() -> None:
    """Test cache key generation with None dates."""
    provider = PolygonProvider(api_key="test", cache_dir="/tmp/test_poly")
    key = provider._cache_key(["AAPL"], None, None, "1d")
    assert key == "polygon_AAPL_none_none_1d.pkl"


def test_polygon_provider_request_key() -> None:
    """Test request key generation."""
    start = datetime(2024, 1, 1)
    end = datetime(2024, 1, 31)
    key = PolygonProvider._request_key(["MSFT", "AAPL"], start, end, "1d")
    assert key == "AAPL,MSFT|2024-01-01T00:00:00|2024-01-31T00:00:00|1d"


def test_polygon_provider_parse_aggregates_response() -> None:
    """Test parsing aggregates response."""
    provider = PolygonProvider(api_key="test")
    df = provider._parse_aggregates_response(AGGREGATES_RESPONSE, "AAPL")
    assert df is not None
    assert len(df) == 2
    assert list(df.columns) == ["open", "high", "low", "close", "volume", "vwap", "transactions"]
    assert isinstance(df.index, pd.DatetimeIndex)


def test_polygon_provider_parse_aggregates_response_empty() -> None:
    """Test parsing empty aggregates response."""
    provider = PolygonProvider(api_key="test")
    empty_response = {"status": "OK", "results": []}
    df = provider._parse_aggregates_response(empty_response, "AAPL")
    assert df is None


def test_polygon_provider_parse_aggregates_response_no_results() -> None:
    """Test parsing response with no results key."""
    provider = PolygonProvider(api_key="test")
    no_results = {"status": "OK"}
    df = provider._parse_aggregates_response(no_results, "AAPL")
    assert df is None


def test_polygon_provider_fetch_no_api_key() -> None:
    """Test fetch without API key returns errors."""
    provider = PolygonProvider(cache_dir="/tmp/test_poly")
    result = provider.fetch(["AAPL"])
    assert "AAPL" in result.errors
    assert isinstance(result.errors["AAPL"], ValueError)
    assert "API key is required" in str(result.errors["AAPL"])
    assert not result.data


@patch("quant_trading.data.polygon_provider.requests.get")
def test_polygon_provider_fetch_success(mock_get: Any, tmp_path: Path) -> None:
    """Test successful fetch."""
    mock_get.return_value = FakeResponse(AGGREGATES_RESPONSE)
    provider = PolygonProvider(api_key="test_key", cache_dir=str(tmp_path))
    result = provider.fetch(["AAPL"], start=datetime(2024, 1, 1), end=datetime(2024, 1, 31))
    assert result.is_success
    assert "AAPL" in result.data
    assert len(result.data["AAPL"].data) == 2
    assert result.data["AAPL"].source == "polygon"
    assert result.data["AAPL"].metadata["polygon_symbol"] == "AAPL"  # type: ignore[index]
    assert mock_get.call_count == 1


@patch("quant_trading.data.polygon_provider.requests.get")
def test_polygon_provider_fetch_missing_symbol(mock_get: Any, tmp_path: Path) -> None:
    """Test fetch with missing symbol."""
    no_data_response = {"status": "OK", "results": []}
    mock_get.return_value = FakeResponse(no_data_response)
    provider = PolygonProvider(api_key="test_key", cache_dir=str(tmp_path))
    result = provider.fetch(["UNKNOWN"])
    assert "UNKNOWN" in result.missing
    assert not result.data


@patch("quant_trading.data.polygon_provider.requests.get")
def test_polygon_provider_fetch_error_status(mock_get: Any, tmp_path: Path) -> None:
    """Test fetch with error status from API."""
    error_response = {"status": "ERROR", "error": "Invalid symbol"}
    mock_get.return_value = FakeResponse(error_response)
    provider = PolygonProvider(api_key="test_key", cache_dir=str(tmp_path))
    result = provider.fetch(["BAD"])
    assert "BAD" in result.missing
    assert not result.data


@patch("quant_trading.data.polygon_provider.requests.get")
def test_polygon_provider_fetch_http_error(mock_get: Any, tmp_path: Path) -> None:
    """Test fetch with HTTP error."""
    mock_get.side_effect = requests.HTTPError("429 Too Many Requests")
    provider = PolygonProvider(api_key="test_key", cache_dir=str(tmp_path))
    result = provider.fetch(["AAPL"])
    assert "AAPL" in result.errors
    assert isinstance(result.errors["AAPL"], requests.HTTPError)


@patch("quant_trading.data.polygon_provider.requests.get")
def test_polygon_provider_fetch_caching(mock_get: Any, tmp_path: Path) -> None:
    """Test that fetch results are cached."""
    mock_get.return_value = FakeResponse(AGGREGATES_RESPONSE)
    provider = PolygonProvider(api_key="test_key", cache_dir=str(tmp_path), cache_ttl_hours=1.0)

    # First fetch
    result1 = provider.fetch(["AAPL"], start=datetime(2024, 1, 1), end=datetime(2024, 1, 31))
    assert result1.is_success
    assert mock_get.call_count == 1

    # Second fetch should hit cache
    result2 = provider.fetch(["AAPL"], start=datetime(2024, 1, 1), end=datetime(2024, 1, 31))
    assert result2.is_success
    assert mock_get.call_count == 1  # Should not call API again
    # Cache returns equal data (not necessarily same object due to pickle round-trip)
    assert result1.data.keys() == result2.data.keys()
    assert result1.data["AAPL"].data.equals(result2.data["AAPL"].data)


@patch("quant_trading.data.polygon_provider.requests.get")
def test_polygon_provider_fetch_cache_expiry(mock_get: Any, tmp_path: Path) -> None:
    """Test cache expiry."""
    mock_get.return_value = FakeResponse(AGGREGATES_RESPONSE)
    provider = PolygonProvider(api_key="test_key", cache_dir=str(tmp_path), cache_ttl_hours=0.0)

    # First fetch
    _result1 = provider.fetch(["AAPL"])
    assert mock_get.call_count == 1

    # Second fetch with expired cache should call API again
    _result2 = provider.fetch(["AAPL"])
    assert mock_get.call_count == 2


@patch("quant_trading.data.polygon_provider.requests.get")
def test_polygon_provider_fetch_latest(mock_get: Any, tmp_path: Path) -> None:
    """Test fetch_latest returns only the latest row."""
    mock_get.return_value = FakeResponse(AGGREGATES_RESPONSE)
    provider = PolygonProvider(api_key="test_key", cache_dir=str(tmp_path))
    result = provider.fetch_latest(["AAPL"])
    assert result.is_success
    assert "AAPL" in result.data
    assert len(result.data["AAPL"].data) == 1  # Only latest row


@patch("quant_trading.data.polygon_provider.requests.get")
def test_polygon_provider_fetch_forex(mock_get: Any, tmp_path: Path) -> None:
    """Test fetch with forex symbol."""
    mock_get.return_value = FakeResponse(AGGREGATES_RESPONSE)
    provider = PolygonProvider(api_key="test_key", cache_dir=str(tmp_path))
    result = provider.fetch(["USD/EUR"])
    assert result.is_success
    # Verify the resolved symbol was used in the API call
    call_args = mock_get.call_args
    assert "C:USDEUR" in call_args[0][0]  # URL contains resolved symbol


@patch("quant_trading.data.polygon_provider.requests.get")
def test_polygon_provider_fetch_crypto(mock_get: Any, tmp_path: Path) -> None:
    """Test fetch with crypto symbol."""
    mock_get.return_value = FakeResponse(AGGREGATES_RESPONSE)
    provider = PolygonProvider(api_key="test_key", cache_dir=str(tmp_path))
    result = provider.fetch(["BTC/USD"])
    assert result.is_success
    # Verify the resolved symbol was used in the API call
    call_args = mock_get.call_args
    assert "X:BTCUSD" in call_args[0][0]  # URL contains resolved symbol


def test_polygon_provider_fetch_many(tmp_path: Path) -> None:
    """Test fetch_many delegates to fetch."""
    provider = PolygonProvider(api_key="test_key", cache_dir=str(tmp_path))

    # Mock the fetch method
    original_fetch = provider.fetch
    call_count = 0

    def counting_fetch(symbols, start=None, end=None, interval="1d"):
        nonlocal call_count
        call_count += 1
        return original_fetch(symbols, start, end, interval)

    provider.fetch = counting_fetch  # type: ignore[method-assign]

    requests_list = [
        {
            "symbols": ["AAPL"],
            "start": datetime(2024, 1, 1),
            "end": datetime(2024, 1, 31),
            "interval": "1d",
        },
        {
            "symbols": ["MSFT"],
            "start": datetime(2024, 1, 1),
            "end": datetime(2024, 1, 31),
            "interval": "1d",
        },
    ]

    with patch("quant_trading.data.polygon_provider.requests.get") as mock_get:
        mock_get.return_value = FakeResponse(AGGREGATES_RESPONSE)
        results = provider.fetch_many(requests_list)

    assert call_count == 2
    assert len(results) == 2


def test_polygon_provider_cache_path() -> None:
    """Test cache path generation."""
    provider = PolygonProvider(api_key="test", cache_dir="/tmp/test_poly")
    path = provider._cache_path("test_key.pkl")
    assert path == "/tmp/test_poly/test_key.pkl"


def test_polygon_provider_is_cache_valid(tmp_path: Path) -> None:
    """Test cache validity check."""
    provider = PolygonProvider(api_key="test", cache_dir=str(tmp_path))

    # Non-existent file
    assert not provider._is_cache_valid("/nonexistent/path.pkl")

    # Create a file
    cache_file = tmp_path / "valid.pkl"
    cache_file.write_text("test")
    assert provider._is_cache_valid(str(cache_file))


def test_polygon_provider_cache_invalid_after_ttl(tmp_path: Path) -> None:
    """Test cache invalidation after TTL."""
    provider = PolygonProvider(api_key="test", cache_dir=str(tmp_path), cache_ttl_hours=0.0)

    cache_file = tmp_path / "old.pkl"
    cache_file.write_text("test")
    # Cache TTL is 0, so it should be invalid
    assert not provider._is_cache_valid(str(cache_file))


def test_polygon_provider_load_cache(tmp_path: Path) -> None:
    """Test loading cache."""
    provider = PolygonProvider(api_key="test", cache_dir=str(tmp_path))
    from quant_trading.data.providers import FetchResult

    result = FetchResult()
    cache_file = tmp_path / "test.pkl"
    with open(cache_file, "wb") as f:
        pickle.dump(result, f)

    loaded = provider._load_cache(str(cache_file))
    assert isinstance(loaded, FetchResult)
    assert loaded.data == result.data
    assert loaded.errors == result.errors
    assert loaded.missing == result.missing


def test_polygon_provider_load_cache_invalid(tmp_path: Path) -> None:
    """Test loading invalid cache."""
    provider = PolygonProvider(api_key="test", cache_dir=str(tmp_path))
    cache_file = tmp_path / "invalid.pkl"
    cache_file.write_text("not a pickle")

    loaded = provider._load_cache(str(cache_file))
    assert loaded is None


def test_polygon_provider_save_cache(tmp_path: Path) -> None:
    """Test saving cache."""
    provider = PolygonProvider(api_key="test", cache_dir=str(tmp_path))
    from quant_trading.data.providers import FetchResult

    result = FetchResult()
    cache_file = tmp_path / "save_test.pkl"
    provider._save_cache(str(cache_file), result)

    assert cache_file.exists()
    with open(cache_file, "rb") as f:
        loaded = pickle.load(f)
    assert isinstance(loaded, FetchResult)


@patch("quant_trading.data.polygon_provider.requests.get")
def test_polygon_provider_get_ticker_details(mock_get: Any, tmp_path: Path) -> None:
    """Test get_ticker_details."""
    details_response = {
        "status": "OK",
        "results": {
            "ticker": "AAPL",
            "name": "Apple Inc.",
            "market": "stocks",
            "locale": "us",
            "primary_exchange": "XNAS",
            "type": "CS",
            "active": True,
            "currency_name": "usd",
        },
    }
    mock_get.return_value = FakeResponse(details_response)
    provider = PolygonProvider(api_key="test_key", cache_dir=str(tmp_path))
    details = provider.get_ticker_details("AAPL")
    assert details is not None
    assert details["ticker"] == "AAPL"
    assert details["name"] == "Apple Inc."


def test_polygon_provider_get_ticker_details_no_api_key(tmp_path: Path) -> None:
    """Test get_ticker_details without API key."""
    provider = PolygonProvider(cache_dir=str(tmp_path))
    details = provider.get_ticker_details("AAPL")
    assert details is None


@patch("quant_trading.data.polygon_provider.requests.get")
def test_polygon_provider_get_ticker_details_error(mock_get: Any, tmp_path: Path) -> None:
    """Test get_ticker_details with error."""
    mock_get.side_effect = requests.RequestException("Network error")
    provider = PolygonProvider(api_key="test_key", cache_dir=str(tmp_path))
    details = provider.get_ticker_details("AAPL")
    assert details is None


def test_create_polygon_provider() -> None:
    """Test create_polygon_provider convenience function."""
    from quant_trading.data.polygon_provider import create_polygon_provider

    provider = create_polygon_provider(api_key="test", cache_dir="/tmp/test")
    assert isinstance(provider, PolygonProvider)
    assert provider.name == "polygon"
    assert provider._api_key == "test"


def test_polygon_provider_init_falsy_cache_dir() -> None:
    """Test initialization with a falsy cache dir skips makedirs."""
    provider = PolygonProvider(api_key="test_key", cache_dir="")
    assert provider.name == "polygon"
    assert provider._cache_dir == ""


def test_polygon_provider_resolve_symbol_unknown_pair() -> None:
    """Test symbol resolution defaults to crypto for unknown pairs."""
    provider = PolygonProvider(api_key="test")
    assert provider._resolve_symbol("FOO/BAR") == "X:FOOBAR"


def test_polygon_provider_build_aggregates_params_no_api_key() -> None:
    """Test building params without an api key omits apiKey."""
    provider = PolygonProvider(cache_dir="/tmp/test_poly")
    params = provider._build_aggregates_params("AAPL", 1, "day", None, None)
    assert "apiKey" not in params
    assert params["adjusted"] == "true"


def test_polygon_provider_load_cache_invalid_type(tmp_path: Path) -> None:
    """Test loading a cache file with a non-FetchResult object."""
    provider = PolygonProvider(api_key="test", cache_dir=str(tmp_path))
    cache_file = tmp_path / "invalid_type.pkl"
    with open(cache_file, "wb") as f:
        pickle.dump("not a fetch result", f)
    loaded = provider._load_cache(str(cache_file))
    assert loaded is None


def test_polygon_provider_save_cache_unwritable_path(tmp_path: Path) -> None:
    """Test saving cache to an unwritable path is handled."""
    provider = PolygonProvider(api_key="test", cache_dir=str(tmp_path))
    cache_file = tmp_path / "nonexistent_dir" / "cache.pkl"
    provider._save_cache(str(cache_file), FetchResult())
    assert not cache_file.exists()


@patch("quant_trading.data.polygon_provider.requests.get")
def test_polygon_provider_fetch_no_cache_dir(mock_get: Any) -> None:
    """Test fetch with no cache dir skips cache read and write."""
    mock_get.return_value = FakeResponse(AGGREGATES_RESPONSE)
    provider = PolygonProvider(api_key="test_key", cache_dir="")
    result = provider.fetch(["AAPL"], start=datetime(2024, 1, 1), end=datetime(2024, 1, 31))
    assert result.is_success
    assert "AAPL" in result.data
    assert mock_get.call_count == 1


@patch("quant_trading.data.polygon_provider.requests.get")
def test_polygon_provider_fetch_cache_valid_but_unreadable(mock_get: Any, tmp_path: Path) -> None:
    """Test fetch falls through to API when cache is valid but unreadable."""
    mock_get.return_value = FakeResponse(AGGREGATES_RESPONSE)
    provider = PolygonProvider(api_key="test_key", cache_dir=str(tmp_path))
    key = provider._cache_key(["AAPL"], None, None, "1d")
    with open(provider._cache_path(key), "wb") as f:
        pickle.dump("not a fetch result", f)
    result = provider.fetch(["AAPL"])
    assert result.is_success
    assert "AAPL" in result.data
    assert mock_get.call_count == 1


def test_polygon_provider_fetch_latest_empty_data(tmp_path: Path) -> None:
    """Test fetch_latest records a symbol as missing when its frame is empty."""
    provider = PolygonProvider(api_key="test_key", cache_dir=str(tmp_path))
    empty_md = MarketData(
        symbol="AAPL",
        data=pd.DataFrame(),
        source="polygon",
        fetched_at=datetime(2024, 1, 1),
    )
    provider.fetch = lambda symbols, start=None, end=None, interval="1d": FetchResult(  # type: ignore[method-assign]
        data={"AAPL": empty_md}
    )
    result = provider.fetch_latest(["AAPL"])
    assert "AAPL" in result.missing
    assert not result.data


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
