"""Tests for Tiingo data provider."""

import os
import pickle
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from quant_trading.data.providers import FetchResult, MarketData
from quant_trading.data.tiingo_provider import TiingoProvider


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


STOCK_PRICE_RESPONSE = [
    {
        "date": "2024-01-01T00:00:00.000Z",
        "open": 185.0,
        "high": 187.5,
        "low": 184.0,
        "close": 186.0,
        "volume": 50000000,
        "adjOpen": 185.0,
        "adjHigh": 187.5,
        "adjLow": 184.0,
        "adjClose": 186.0,
        "adjVolume": 50000000,
        "divCash": 0.0,
        "splitFactor": 1.0,
    },
    {
        "date": "2024-01-02T00:00:00.000Z",
        "open": 186.0,
        "high": 188.0,
        "low": 185.5,
        "close": 187.0,
        "volume": 45000000,
        "adjOpen": 186.0,
        "adjHigh": 188.0,
        "adjLow": 185.5,
        "adjClose": 187.0,
        "adjVolume": 45000000,
        "divCash": 0.0,
        "splitFactor": 1.0,
    },
]

CRYPTO_PRICE_RESPONSE = [
    {
        "ticker": "btcusd",
        "priceData": [
            {
                "date": "2024-01-01T00:00:00.000Z",
                "open": 42000.0,
                "high": 43000.0,
                "low": 41000.0,
                "close": 42500.0,
                "volume": 1000.0,
                "bidPrice": 42499.0,
                "bidSize": 10.0,
                "askPrice": 42501.0,
                "askSize": 10.0,
            },
            {
                "date": "2024-01-02T00:00:00.000Z",
                "open": 42500.0,
                "high": 43500.0,
                "low": 42000.0,
                "close": 43000.0,
                "volume": 1200.0,
                "bidPrice": 42999.0,
                "bidSize": 12.0,
                "askPrice": 43001.0,
                "askSize": 12.0,
            },
        ],
    }
]

FOREX_PRICE_RESPONSE = [
    {
        "ticker": "eurusd",
        "priceData": [
            {
                "date": "2024-01-01T00:00:00.000Z",
                "open": 1.09,
                "high": 1.10,
                "low": 1.08,
                "close": 1.095,
                "volume": 1000000.0,
            },
            {
                "date": "2024-01-02T00:00:00.000Z",
                "open": 1.095,
                "high": 1.105,
                "low": 1.09,
                "close": 1.10,
                "volume": 1200000.0,
            },
        ],
    }
]

EMPTY_RESPONSE: list[dict] = []


@pytest.fixture(autouse=True)
def _isolate_default_tiingo_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give tests using the default cache a private directory per test.

    The default ``cache_dir`` is the relative ``./data/cache``.  Sharing it
    across tests (and across interpreter/dependency versions) lets a pickle
    written by one environment fail to unpickle in another, so the fetch
    tests must not depend on repository-local cache state.
    """
    monkeypatch.chdir(tmp_path)


def test_tiingo_provider_init() -> None:
    """TiingoProvider initializes with correct defaults."""
    provider = TiingoProvider(api_key="test_key", cache_dir="/tmp/tiingo_test")
    assert provider.name == "tiingo"
    assert provider._api_key == "test_key"
    assert provider._cache_dir == "/tmp/tiingo_test"
    assert provider._rate_limit == 1.0


def test_tiingo_provider_init_default_rate_limit() -> None:
    """TiingoProvider uses default rate limit when not specified."""
    provider = TiingoProvider(api_key="test_key", cache_dir="/tmp/tiingo_test")
    assert provider._rate_limit == 1.0


def test_tiingo_provider_resolve_symbol_stock() -> None:
    """_resolve_symbol returns stock symbol unchanged."""
    provider = TiingoProvider(api_key="test")
    assert provider._resolve_symbol("AAPL") == ("AAPL", "stock")
    assert provider._resolve_symbol("MSFT") == ("MSFT", "stock")
    assert provider._resolve_symbol("aapl") == ("AAPL", "stock")


def test_tiingo_provider_resolve_symbol_crypto() -> None:
    """_resolve_symbol returns lowercase crypto pair with 'crypto' class."""
    provider = TiingoProvider(api_key="test")
    assert provider._resolve_symbol("BTC/USD") == ("btcusd", "crypto")
    assert provider._resolve_symbol("ETH/USDC") == ("ethusdc", "crypto")
    assert provider._resolve_symbol("btc/usdt") == ("btcusdt", "crypto")


def test_tiingo_provider_resolve_symbol_forex() -> None:
    """_resolve_symbol returns lowercase forex pair with 'forex' class."""
    provider = TiingoProvider(api_key="test")
    assert provider._resolve_symbol("EUR/USD") == ("eurusd", "forex")
    assert provider._resolve_symbol("GBP/USD") == ("gbpusd", "forex")
    assert provider._resolve_symbol("usd/jpy") == ("usdjpy", "forex")


def test_tiingo_provider_resolve_symbol_unknown_pair_defaults_to_crypto() -> None:
    """_resolve_symbol defaults to crypto for unknown pairs."""
    provider = TiingoProvider(api_key="test")
    assert provider._resolve_symbol("FOO/BAR") == ("foobar", "crypto")


def test_tiingo_provider_build_headers_with_key() -> None:
    """_build_headers includes Authorization when API key is set."""
    provider = TiingoProvider(api_key="test_key")
    headers = provider._build_headers()
    assert headers["Authorization"] == "Token test_key"
    assert headers["Content-Type"] == "application/json"


def test_tiingo_provider_build_headers_without_key() -> None:
    """_build_headers omits Authorization when no API key."""
    provider = TiingoProvider(api_key=None)
    headers = provider._build_headers()
    assert "Authorization" not in headers
    assert headers["Content-Type"] == "application/json"


def test_tiingo_provider_build_price_params() -> None:
    """_build_price_params constructs correct query parameters."""
    provider = TiingoProvider()
    params = provider._build_price_params(datetime(2024, 1, 1), datetime(2024, 1, 31), "daily")
    assert params == {
        "resampleFreq": "daily",
        "startDate": "2024-01-01",
        "endDate": "2024-01-31",
    }


def test_tiingo_provider_build_price_params_no_dates() -> None:
    """_build_price_params works without start/end dates."""
    provider = TiingoProvider()
    params = provider._build_price_params(None, None, "daily")
    assert params == {"resampleFreq": "daily"}


def test_tiingo_provider_build_crypto_price_params() -> None:
    """_build_crypto_price_params constructs correct query parameters."""
    provider = TiingoProvider()
    params = provider._build_crypto_price_params(
        datetime(2024, 1, 1), datetime(2024, 1, 31), "1hour"
    )
    assert params == {
        "resampleFreq": "1hour",
        "startDate": "2024-01-01",
        "endDate": "2024-01-31",
    }


def test_tiingo_provider_build_forex_price_params() -> None:
    """_build_forex_price_params constructs correct query parameters."""
    provider = TiingoProvider()
    params = provider._build_forex_price_params(datetime(2024, 1, 1), datetime(2024, 1, 31), "1day")
    assert params == {
        "resampleFreq": "1day",
        "startDate": "2024-01-01",
        "endDate": "2024-01-31",
    }


def test_tiingo_provider_rate_limit_wait() -> None:
    """_rate_limit_wait enforces minimum time between requests."""
    provider = TiingoProvider(rate_limit=0.01)
    t0 = time.time()
    provider._rate_limit_wait()
    provider._rate_limit_wait()
    elapsed = time.time() - t0
    assert elapsed >= 0.01


def test_tiingo_provider_get_cache_path() -> None:
    """_get_cache_path generates correct cache file path."""
    provider = TiingoProvider(cache_dir="/tmp/cache")
    path = provider._get_cache_path("AAPL", "1d", datetime(2024, 1, 1), datetime(2024, 1, 31))
    assert "AAPL_1d_20240101_20240131.pkl" in path
    assert path.startswith("/tmp/cache/")


def test_tiingo_provider_load_cache_nonexistent() -> None:
    """_load_cache returns None for nonexistent file."""
    provider = TiingoProvider(cache_dir="/tmp/cache")
    result = provider._load_cache("/tmp/cache/nonexistent.pkl")
    assert result is None


def test_tiingo_provider_load_cache_expired() -> None:
    """_load_cache returns None for expired cache."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmpdir:
        path = f"{tmpdir}/test.pkl"
        result = FetchResult()
        with open(path, "wb") as f:
            pickle.dump(result, f)

        provider = TiingoProvider(cache_dir=tmpdir, cache_ttl_hours=0)
        loaded = provider._load_cache(path)
        assert loaded is None


def test_tiingo_provider_load_cache_valid() -> None:
    """_load_cache returns valid cached result."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmpdir:
        path = f"{tmpdir}/test.pkl"
        result = FetchResult()
        with open(path, "wb") as f:
            pickle.dump(result, f)

        provider = TiingoProvider(cache_dir=tmpdir, cache_ttl_hours=24)
        loaded = provider._load_cache(path)
        assert loaded is not None
        assert loaded.is_success


def test_tiingo_provider_save_cache() -> None:
    """_save_cache writes result to cache file."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmpdir:
        path = f"{tmpdir}/test.pkl"
        result = FetchResult()
        provider = TiingoProvider(cache_dir=tmpdir)
        provider._save_cache(path, result)
        assert os.path.exists(path)


def test_tiingo_provider_save_cache_no_cache_dir() -> None:
    """_save_cache does nothing when cache_dir is empty."""
    provider = TiingoProvider(cache_dir="")
    provider._save_cache("/tmp/test.pkl", FetchResult())  # Should not raise


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_tiingo_provider_fetch_cache_hit(mock_get: MagicMock) -> None:
    """fetch() reuses a cached result instead of hitting the network."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmpdir:
        provider = TiingoProvider(api_key="test", cache_dir=tmpdir)
        cached_result = FetchResult()
        cache_path = provider._get_cache_path("AAPL", "1d", None, None)
        provider._save_cache(cache_path, cached_result)

        result = provider.fetch(["AAPL"])

        mock_get.assert_not_called()
        assert isinstance(result, FetchResult)


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_tiingo_provider_fetch_cache_hit_merges_cached_result(mock_get: MagicMock) -> None:
    """fetch() merges cached data, errors, and missing symbols into the result."""
    import tempfile

    index = pd.DatetimeIndex(["2024-01-01", "2024-01-02"], name="timestamp")
    frame = pd.DataFrame(
        {
            "open": [100.0, 101.0],
            "high": [102.0, 103.0],
            "low": [99.0, 100.5],
            "close": [101.0, 102.0],
            "volume": [1000, 2000],
        },
        index=index,
    )
    cached_result = FetchResult(
        data={
            "AAPL": MarketData(
                symbol="AAPL",
                data=frame,
                source="tiingo",
                fetched_at=datetime(2024, 1, 3),
            )
        },
        errors={"BAD": RuntimeError("cached hard error")},
        missing=["MISS"],
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        provider = TiingoProvider(api_key="test", cache_dir=tmpdir)
        cache_path = provider._get_cache_path("AAPL", "1d", None, None)
        provider._save_cache(cache_path, cached_result)

        result = provider.fetch(["AAPL"])

        mock_get.assert_not_called()
        assert list(result.data) == ["AAPL"]
        assert float(result.data["AAPL"].data["close"].iloc[-1]) == 102.0
        assert isinstance(result.errors["BAD"], RuntimeError)
        assert result.missing == ["MISS"]
        assert result.has_errors
        assert result.has_missing


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_tiingo_provider_fetch_stock_prices_success(mock_get) -> None:
    """_fetch_stock_prices returns data on successful response."""
    mock_get.return_value = FakeResponse(STOCK_PRICE_RESPONSE)
    provider = TiingoProvider(api_key="test")
    result = provider._fetch_stock_prices("AAPL", None, None, "daily")
    assert result.is_success
    assert "AAPL" in result.data
    df = result.data["AAPL"].data
    assert len(df) == 2
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_tiingo_provider_fetch_stock_prices_empty(mock_get) -> None:
    """_fetch_stock_prices returns missing for empty response."""
    mock_get.return_value = FakeResponse(EMPTY_RESPONSE)
    provider = TiingoProvider(api_key="test")
    result = provider._fetch_stock_prices("AAPL", None, None, "daily")
    assert result.has_missing
    assert "AAPL" in result.missing


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_tiingo_provider_fetch_stock_prices_error(mock_get) -> None:
    """_fetch_stock_prices returns error on request failure."""
    import requests

    mock_get.side_effect = requests.RequestException("Network error")
    provider = TiingoProvider(api_key="test")
    result = provider._fetch_stock_prices("AAPL", None, None, "daily")
    assert result.has_errors
    assert "AAPL" in result.errors


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_tiingo_provider_fetch_crypto_prices_success(mock_get) -> None:
    """_fetch_crypto_prices returns data on successful response."""
    mock_get.return_value = FakeResponse(CRYPTO_PRICE_RESPONSE)
    provider = TiingoProvider(api_key="test")
    result = provider._fetch_crypto_prices("btcusd", None, None, "1day")
    assert result.is_success
    assert "btcusd" in result.data
    df = result.data["btcusd"].data
    assert len(df) == 2
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_tiingo_provider_fetch_crypto_prices_empty(mock_get) -> None:
    """_fetch_crypto_prices returns missing for empty response."""
    mock_get.return_value = FakeResponse(EMPTY_RESPONSE)
    provider = TiingoProvider(api_key="test")
    result = provider._fetch_crypto_prices("btcusd", None, None, "1day")
    assert result.has_missing
    assert "btcusd" in result.missing


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_tiingo_provider_fetch_forex_prices_success(mock_get) -> None:
    """_fetch_forex_prices returns data on successful response."""
    mock_get.return_value = FakeResponse(FOREX_PRICE_RESPONSE)
    provider = TiingoProvider(api_key="test")
    result = provider._fetch_forex_prices("eurusd", None, None, "1day")
    assert result.is_success
    assert "eurusd" in result.data
    df = result.data["eurusd"].data
    assert len(df) == 2
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_tiingo_provider_fetch_forex_prices_empty(mock_get) -> None:
    """_fetch_forex_prices returns missing for empty response."""
    mock_get.return_value = FakeResponse(EMPTY_RESPONSE)
    provider = TiingoProvider(api_key="test")
    result = provider._fetch_forex_prices("eurusd", None, None, "1day")
    assert result.has_missing
    assert "eurusd" in result.missing


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_tiingo_provider_fetch_crypto_prices_error(mock_get) -> None:
    """_fetch_crypto_prices returns error on request failure."""
    import requests

    mock_get.side_effect = requests.RequestException("Network error")
    provider = TiingoProvider(api_key="test")
    result = provider._fetch_crypto_prices("btcusd", None, None, "1day")
    assert result.has_errors
    assert "btcusd" in result.errors


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_tiingo_provider_fetch_forex_prices_error(mock_get) -> None:
    """_fetch_forex_prices returns error on request failure."""
    import requests

    mock_get.side_effect = requests.RequestException("Network error")
    provider = TiingoProvider(api_key="test")
    result = provider._fetch_forex_prices("eurusd", None, None, "1day")
    assert result.has_errors
    assert "eurusd" in result.errors


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_tiingo_provider_fetch_mixed_symbols(mock_get) -> None:
    """fetch handles multiple symbols of different asset classes."""
    # Mock responses for different endpoints
    call_count = {"count": 0}

    def side_effect(*args, **kwargs):
        call_count["count"] += 1
        if call_count["count"] == 1:
            return FakeResponse(STOCK_PRICE_RESPONSE)
        elif call_count["count"] == 2:
            return FakeResponse(CRYPTO_PRICE_RESPONSE)
        else:
            return FakeResponse(FOREX_PRICE_RESPONSE)

    mock_get.side_effect = side_effect

    provider = TiingoProvider(api_key="test")
    result = provider.fetch(["AAPL", "BTC/USD", "EUR/USD"], interval="1d")

    assert result.is_success
    assert "AAPL" in result.data
    assert "btcusd" in result.data
    assert "eurusd" in result.data


def test_tiingo_provider_fetch_latest() -> None:
    """fetch_latest calls fetch with recent date range."""
    provider = TiingoProvider(api_key="test")
    # Just verify it runs without error (will return missing without API)
    result = provider.fetch_latest(["AAPL"])
    assert result.has_missing or result.has_errors or result.is_success


def test_tiingo_fetch_latest_returns_newest_bar_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """fetch_latest returns only the newest bar per symbol (not the full window)."""
    provider = TiingoProvider(api_key="test")
    df = pd.DataFrame(
        {"close": [186.0, 187.0]},
        index=pd.DatetimeIndex(["2024-01-01", "2024-01-02"]),
    )
    fetched = FetchResult()
    fetched.data["AAPL"] = MarketData(
        symbol="AAPL", data=df, source="tiingo", fetched_at=datetime(2024, 1, 2)
    )
    fetched.errors["BAD"] = ValueError("boom")
    fetched.missing = ["UNKNOWN"]
    monkeypatch.setattr(provider, "fetch", lambda *a, **k: fetched)
    result = provider.fetch_latest(["AAPL", "BAD", "UNKNOWN"])
    assert "AAPL" in result.data
    assert len(result.data["AAPL"].data) == 1
    assert float(result.data["AAPL"].data["close"].iloc[0]) == 187.0
    assert "BAD" in result.errors
    assert result.missing == ["UNKNOWN"]
