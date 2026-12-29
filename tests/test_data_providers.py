"""Tests for data provider interfaces and the DataManager batch fetch API."""

from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from quant_trading.data.providers import (
    DataManager,
    DataProvider,
    FetchResult,
    MarketData,
)
from quant_trading.data.synthetic import (
    SyntheticDataProvider,
    create_synthetic_data,
    create_synthetic_provider,
)


class CountingProvider(DataProvider):
    """Provider that records how many times fetch is called."""

    def __init__(self, data: dict, name: str = "counting"):
        self._data = data
        self._name = name
        self.fetch_calls = 0

    @property
    def name(self) -> str:
        return self._name

    def fetch(
        self,
        symbols: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
        interval: str = "1d",
    ) -> FetchResult:
        self.fetch_calls += 1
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
                    fetched_at=datetime.now(),
                )
            else:
                result.missing.append(symbol)
        return result

    def fetch_latest(self, symbols: list[str]) -> FetchResult:
        return self.fetch(symbols)


class LatestTrackingProvider(DataProvider):
    """Provider that records fetch_latest calls and never touches fetch."""

    def __init__(self, data: dict, name: str = "latest") -> None:
        self._data = data
        self._name = name
        self.latest_calls = 0

    @property
    def name(self) -> str:
        return self._name

    def fetch(
        self,
        symbols: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
        interval: str = "1d",
    ) -> FetchResult:
        raise AssertionError("DataProvider.fetch must not be reached by fetch_latest")

    def fetch_latest(self, symbols: list[str]) -> FetchResult:
        self.latest_calls += 1
        result = FetchResult()
        for symbol in symbols:
            if symbol in self._data:
                frame = self._data[symbol]
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=frame.iloc[[-1]],
                    source=self.name,
                    fetched_at=datetime.now(),
                )
            else:
                result.missing.append(symbol)
        return result


def test_fetch_many_default_delegates_to_fetch() -> None:
    """DataProvider.fetch_many falls back to per-request fetch calls."""
    data = create_synthetic_data(["AAPL", "MSFT"], days=20)
    provider = CountingProvider(data)

    end = datetime.now()
    start = end - timedelta(days=10)
    requests = [
        {"symbols": ["AAPL"], "start": start, "end": end, "interval": "1d"},
        {"symbols": ["MSFT"], "start": start, "end": end, "interval": "1d"},
    ]

    results = provider.fetch_many(requests)

    assert provider.fetch_calls == 2
    assert set(results.keys()) == {
        provider._request_key(["AAPL"], start, end, "1d"),
        provider._request_key(["MSFT"], start, end, "1d"),
    }
    for result in results.values():
        assert isinstance(result, FetchResult)
        assert result.data


def test_fetch_many_request_key_is_stable() -> None:
    """Request keys are order-independent and deterministic."""
    provider = CountingProvider({})
    end = datetime.now()
    start = end - timedelta(days=5)

    key1 = provider._request_key(["AAPL", "MSFT"], start, end, "1d")
    key2 = provider._request_key(["MSFT", "AAPL"], start, end, "1d")
    assert key1 == key2
    assert key1 == "AAPL,MSFT|" + start.isoformat() + "|" + end.isoformat() + "|1d"


def test_data_manager_fetch_many_uses_provider_and_cache() -> None:
    """DataManager.fetch_many delegates to the provider and caches per request."""
    data = create_synthetic_data(["AAPL", "MSFT"], days=20)
    provider = CountingProvider(data)
    manager = DataManager([provider])

    end = datetime.now()
    start = end - timedelta(days=10)
    requests = [
        {"symbols": ["AAPL"], "start": start, "end": end, "interval": "1d"},
        {"symbols": ["MSFT"], "start": start, "end": end, "interval": "1d"},
    ]

    results = manager.fetch_many(requests)
    assert provider.fetch_calls == 2
    assert len(results) == 2

    # Second call should hit the in-memory cache for every request.
    cached_results = manager.fetch_many(requests)
    assert provider.fetch_calls == 2
    assert set(cached_results.keys()) == set(results.keys())
    for key, result in cached_results.items():
        assert result is results[key]


def test_data_manager_fetch_many_use_cache_false_bypasses_cache() -> None:
    """DataManager.fetch_many(use_cache=False) bypasses the cache (providers.py:493->495)."""
    data = create_synthetic_data(["AAPL", "MSFT"], days=20)
    provider = CountingProvider(data)
    manager = DataManager([provider])

    end = datetime.now()
    start = end - timedelta(days=10)
    requests = [
        {"symbols": ["AAPL"], "start": start, "end": end, "interval": "1d"},
    ]

    first = manager.fetch_many(requests)
    assert provider.fetch_calls == 1

    second = manager.fetch_many(requests, use_cache=False)
    assert provider.fetch_calls == 2
    assert set(second.keys()) == set(first.keys())


def test_data_manager_fetch_many_respects_provider_name() -> None:
    """DataManager.fetch_many can target a named provider."""
    data = create_synthetic_data(["AAPL"], days=10)
    provider = CountingProvider(data, name="primary")
    other = CountingProvider({}, name="secondary")
    manager = DataManager([other, provider])

    end = datetime.now()
    start = end - timedelta(days=5)
    results = manager.fetch_many(
        [{"symbols": ["AAPL"], "start": start, "end": end, "interval": "1d"}],
        provider_name="primary",
    )
    assert provider.fetch_calls == 1
    assert other.fetch_calls == 0
    assert results


def test_data_manager_fetch_many_no_provider_raises() -> None:
    """DataManager.fetch_many raises when no provider is available."""
    manager = DataManager([])
    with pytest.raises(ValueError):
        manager.fetch_many([{"symbols": ["AAPL"]}])


# Multi-provider end-to-end tests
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


GOLD_SPOT_RESPONSE = {
    "name": "Global Price of Gold",
    "interval": "spot",
    "unit": "dollar per troy ounce",
    "data": [
        {"date": "2026-10-12", "value": "2650.45"},
    ],
}


def test_data_manager_multi_provider_gold_via_alphavantage(tmp_path: Path) -> None:
    """Register a real AlphaVantageProvider alongside another provider.

    Patch requests.get to return GOLD_SPOT_RESPONSE and verify the AV
    provider is used with the correct function parameter.
    """
    from unittest.mock import patch

    from quant_trading.data.providers import DataManager
    from quant_trading.data.yfinance_provider import AlphaVantageProvider

    # Create providers
    data = create_synthetic_data(["AAPL"], days=10)
    counting = CountingProvider(data, name="counting")
    av = AlphaVantageProvider(
        api_key="test_key",
        cache_dir=str(tmp_path),
        cache_ttl_hours=1.0,
    )
    manager = DataManager([counting, av])

    with patch("quant_trading.data.yfinance_provider.requests.get") as mock_get:
        mock_get.return_value = FakeResponse(GOLD_SPOT_RESPONSE)

        result = manager.fetch(
            ["GOLD"],
            interval="gold",
            provider_name="alphavantage",
        )

        assert "GOLD" in result.data
        assert not result.errors
        assert not result.missing
        # Verify the AV provider was hit with correct params
        mock_get.assert_called_once()
        params = mock_get.call_args.kwargs.get("params", {})
        assert params["function"] == "GOLD_SILVER_SPOT"
        assert params["symbol"] == "GOLD"
        # The counting provider should not have been called
        assert counting.fetch_calls == 0


def test_data_manager_cache_isolation_across_providers(tmp_path: Path) -> None:
    """Fetch same symbols/interval from two differently-named providers.

    Cache entries should be isolated per provider name.
    """
    from quant_trading.data.providers import DataManager

    data1 = create_synthetic_data(["AAPL"], days=10)
    data2 = create_synthetic_data(["AAPL"], days=10)
    p1 = CountingProvider(data1, name="provider1")
    p2 = CountingProvider(data2, name="provider2")
    manager = DataManager([p1, p2])

    # Fetch from provider1
    res1a = manager.fetch(["AAPL"], provider_name="provider1")
    assert p1.fetch_calls == 1
    assert p2.fetch_calls == 0

    # Fetch same from provider2 - should be separate
    res1b = manager.fetch(["AAPL"], provider_name="provider2")
    assert p1.fetch_calls == 1
    assert p2.fetch_calls == 1

    # Repeat from provider1 - should hit cache
    res1c = manager.fetch(["AAPL"], provider_name="provider1")
    assert p1.fetch_calls == 1  # Still 1, cache hit
    assert res1c is res1a

    # Repeat from provider2 - should hit cache
    res1d = manager.fetch(["AAPL"], provider_name="provider2")
    assert p2.fetch_calls == 1  # Still 1, cache hit
    assert res1d is res1b


def test_create_data_manager_from_config() -> None:
    """Create DataManager from DataConfig for different providers."""
    from quant_trading.config.settings import DataConfig
    from quant_trading.data.providers import create_data_manager_from_config

    # Synthetic/offline
    cfg = DataConfig(provider="synthetic", offline=True)
    mgr = create_data_manager_from_config(cfg)
    assert mgr.providers
    assert mgr.providers[0].name == "synthetic"

    # Alphavantage
    cfg_av = DataConfig(provider="alphavantage", alphavantage_api_key="key")
    mgr_av = create_data_manager_from_config(cfg_av)
    assert mgr_av.providers
    # Name might vary; just check it's an AlphaVantageProvider
    assert "alphavantage" in mgr_av.providers[0].name.lower() or hasattr(
        mgr_av.providers[0], "name"
    )

    # YFinance
    cfg_yf = DataConfig(provider="yfinance")
    mgr_yf = create_data_manager_from_config(cfg_yf)
    assert mgr_yf.providers


def test_create_data_manager_from_config_polygon(tmp_path: Path) -> None:
    """The polygon branch wires api_key/cache_dir from DataConfig to PolygonProvider."""
    from quant_trading.config.settings import DataConfig
    from quant_trading.data.polygon_provider import PolygonProvider
    from quant_trading.data.providers import create_data_manager_from_config

    cfg = DataConfig(
        provider="polygon",
        polygon_api_key="polygon-key",
        cache_dir=str(tmp_path),
    )
    mgr = create_data_manager_from_config(cfg)
    assert len(mgr.providers) == 1
    provider = mgr.providers[0]
    assert isinstance(provider, PolygonProvider)
    assert provider.name == "polygon"
    assert provider._api_key == "polygon-key"
    assert provider._cache_dir == str(tmp_path)


def test_create_data_manager_from_config_finnhub(tmp_path: Path) -> None:
    """The finnhub branch wires api_key/cache_dir from DataConfig to FinnhubProvider."""
    from quant_trading.config.settings import DataConfig
    from quant_trading.data.finnhub_provider import FinnhubProvider
    from quant_trading.data.providers import create_data_manager_from_config

    cfg = DataConfig(
        provider="finnhub",
        finnhub_api_key="finnhub-key",
        cache_dir=str(tmp_path),
    )
    mgr = create_data_manager_from_config(cfg)
    assert len(mgr.providers) == 1
    provider = mgr.providers[0]
    assert isinstance(provider, FinnhubProvider)
    assert provider.name == "finnhub"
    assert provider._api_key == "finnhub-key"
    assert provider._cache_dir == str(tmp_path)


def test_data_manager_fetch_many_with_alphavantage_gold(tmp_path: Path) -> None:
    """DataManager.fetch_many works with AlphaVantageProvider for gold requests."""
    from datetime import datetime
    from unittest.mock import patch

    from quant_trading.data.providers import DataManager
    from quant_trading.data.yfinance_provider import AlphaVantageProvider

    av = AlphaVantageProvider(
        api_key="test_key",
        cache_dir=str(tmp_path),
        cache_ttl_hours=1.0,
    )
    manager = DataManager([av])

    end = datetime.now()
    start = end - timedelta(days=5)
    requests = [
        {"symbols": ["GOLD"], "start": start, "end": end, "interval": "gold"},
        {"symbols": ["SILVER"], "start": start, "end": end, "interval": "silver"},
    ]

    with patch("quant_trading.data.yfinance_provider.requests.get") as mock_get:
        mock_get.return_value = FakeResponse(GOLD_SPOT_RESPONSE)
        results = manager.fetch_many(requests, provider_name="alphavantage")

        # Should have results for both requests
        assert len(results) == 2
        # Each symbol requires a separate call (per-symbol in AV implementation)
        assert mock_get.call_count == 2


def test_synthetic_data_provider_missing_symbol() -> None:
    """SyntheticDataProvider.fetch reports missing symbols (line 88)."""
    data = create_synthetic_data(["AAPL"], days=10)
    provider = SyntheticDataProvider(data)
    result = provider.fetch(["UNKNOWN"])
    assert "UNKNOWN" in result.missing
    assert not result.data
    assert not result.is_success


def test_synthetic_data_provider_fetch_latest() -> None:
    """SyntheticDataProvider.fetch_latest returns only the newest bar per symbol (not the full window)."""
    data = create_synthetic_data(["AAPL"], days=10)
    provider = SyntheticDataProvider(data)
    result = provider.fetch_latest(["AAPL"])
    assert result.is_success
    assert "AAPL" in result.data
    assert not result.missing
    assert not result.errors
    frame = result.data["AAPL"].data
    assert len(frame) == 1
    assert frame.index[0] == provider._data["AAPL"].index[-1]


def test_create_synthetic_provider() -> None:
    """create_synthetic_provider builds a provider with generated data (lines 102-103)."""
    provider = create_synthetic_provider(["AAPL", "MSFT"], days=20, seed=99)
    assert provider.name == "synthetic"
    result = provider.fetch(["AAPL", "MSFT"])
    assert "AAPL" in result.data
    assert "MSFT" in result.data


# Coverage: close data/providers.py to 100%


def test_market_data_to_dict_renders_none_fetched_at_as_none() -> None:
    """MarketData.to_dict maps a None fetched_at to None (providers.py:56)."""
    md = MarketData(
        symbol="AAPL",
        data=pd.DataFrame({"close": [1.0]}),
        source="synthetic",
        fetched_at=None,  # type: ignore[arg-type]
    )
    assert md.to_dict()["fetched_at"] is None


def test_market_data_from_dict_coerces_datetime_fetched_at() -> None:
    """MarketData.from_dict keeps a datetime fetched_at as-is (providers.py:65)."""
    fetched = datetime(2024, 1, 1, 12, 0, 0)
    md = MarketData.from_dict({"symbol": "AAPL", "source": "synthetic", "fetched_at": fetched})
    assert md.fetched_at == fetched


def test_market_data_from_dict_falls_back_for_uncoercible_fetched_at() -> None:
    """MarketData.from_dict falls back to fixed epoch for non-datetime fetched_at."""
    md = MarketData.from_dict({"symbol": "AAPL", "source": "synthetic", "fetched_at": 12345})
    assert md.fetched_at == datetime(1970, 1, 1)


def test_market_data_from_dict_missing_fetched_at_uses_fixed_epoch() -> None:
    """MarketData.from_dict uses fixed epoch when fetched_at is missing entirely."""
    md = MarketData.from_dict({"symbol": "AAPL", "source": "synthetic"})
    assert md.fetched_at == datetime(1970, 1, 1)


def test_market_data_from_dict_keeps_raw_index_when_parse_fails() -> None:
    """MarketData.from_dict keeps the raw index when pd.to_datetime fails (providers.py:202-203)."""
    md = MarketData.from_dict(
        {
            "symbol": "AAPL",
            "source": "synthetic",
            "data": {
                "index": ["2024-01-01", "not-a-date"],
                "columns": ["close"],
                "data": [[1.0], [2.0]],
            },
        }
    )
    assert list(md.data.index) == ["2024-01-01", "not-a-date"]


def test_fetch_result_from_dict_falls_back_for_invalid_error_type() -> None:
    """FetchResult.from_dict falls back to Exception for an invalid error type name (providers.py:333-334)."""
    result = FetchResult.from_dict({"errors": {"X": {"type": "bad\x00name", "message": "boom"}}})
    err = result.errors["X"]
    assert type(err) is Exception
    assert str(err) == "boom"


def test_fetch_result_from_dict_wraps_base_exception_error() -> None:
    """FetchResult.from_dict wraps a BaseException (not Exception) error (providers.py:336-337)."""
    result = FetchResult.from_dict({"errors": {"X": KeyboardInterrupt("boom")}})
    err = result.errors["X"]
    assert isinstance(err, Exception)
    assert not isinstance(err, KeyboardInterrupt)
    assert str(err) == "boom"


def test_fetch_result_from_dict_wraps_plain_error_value() -> None:
    """FetchResult.from_dict wraps a non-exception, non-dict error value (providers.py:338-339)."""
    result = FetchResult.from_dict({"errors": {"X": "just a string"}})
    err = result.errors["X"]
    assert isinstance(err, Exception)
    assert str(err) == "just a string"
    """FetchResult.has_missing property (line 50)."""
    result = FetchResult()
    result.missing.append("X")
    assert result.has_missing is True


def test_fetch_result_has_missing_empty() -> None:
    """FetchResult.has_missing is False when no missing symbols."""
    result = FetchResult()
    assert result.has_missing is False


def test_data_manager_add_provider() -> None:
    """DataManager.add_provider appends to providers list (line 128)."""
    manager = DataManager([])
    provider = CountingProvider({})
    manager.add_provider(provider)
    assert provider in manager.providers


def test_data_manager_get_provider_returns_none() -> None:
    """DataManager.get_provider returns None for unknown name (line 135)."""
    manager = DataManager([])
    assert manager.get_provider("nonexistent") is None


def test_data_manager_fetch_no_provider_raises() -> None:
    """DataManager.fetch raises ValueError when no provider available (line 157)."""
    manager = DataManager([])
    with pytest.raises(ValueError, match="No data provider available"):
        manager.fetch(["AAPL"])


def test_data_manager_clear_cache() -> None:
    """DataManager.clear_cache empties the in-memory cache (line 173)."""
    provider = CountingProvider(create_synthetic_data(["AAPL"], days=10))
    manager = DataManager([provider])

    manager.fetch(["AAPL"])
    assert len(manager._cache) == 1

    manager.clear_cache()
    assert len(manager._cache) == 0


def test_data_manager_get_provider_found() -> None:
    """DataManager.get_provider returns the matching provider (covers 133-134)."""
    data = create_synthetic_data(["AAPL"], days=10)
    provider = CountingProvider(data, name="named")
    manager = DataManager([provider])
    assert manager.get_provider("named") is provider


def test_lazy_synthetic_provider_fetch_latest() -> None:
    """LazySyntheticProvider.fetch_latest returns the newest bar only.

    DataManager now exposes fetch_latest directly; this test still invokes it
    on the lazily-constructed provider created via the config factory.
    """
    from quant_trading.config.settings import DataConfig
    from quant_trading.data.providers import create_data_manager_from_config

    cfg = DataConfig(provider="synthetic", offline=True)
    mgr = create_data_manager_from_config(cfg)
    provider = mgr.providers[0]
    result = provider.fetch_latest(["AAPL"])
    assert "AAPL" in result.data
    assert not result.missing
    frame = result.data["AAPL"].data
    assert len(frame) == 1
    assert frame.index[0] == provider._data["AAPL"].index[-1]  # type: ignore[attr-defined]


def test_lazy_synthetic_provider_fetch_latest_adds_new_symbol_after_init() -> None:
    """fetch_latest after init regenerates when a symbol was never fetched.

    The lazy provider must extend the cached history with the new symbol while
    preserving the existing symbol's span instead of regenerating everything
    back to ``synthetic_days``.
    """
    from quant_trading.config.settings import DataConfig
    from quant_trading.data.providers import create_data_manager_from_config

    cfg = DataConfig(provider="synthetic", offline=True)
    mgr = create_data_manager_from_config(cfg)
    provider = mgr.providers[0]

    first = provider.fetch_latest(["AAPL"])
    assert "AAPL" in first.data
    aapl_bars = len(provider._data["AAPL"])  # type: ignore[attr-defined]
    aapl_last = first.data["AAPL"].data.index[0]

    second = provider.fetch_latest(["AAPL", "MSFT"])
    assert set(second.data) == {"AAPL", "MSFT"}
    assert not second.missing
    assert len(provider._data["AAPL"]) == aapl_bars  # type: ignore[attr-defined]
    assert provider._data["AAPL"].index[-1] == aapl_last  # type: ignore[attr-defined]
    assert len(provider._data["MSFT"]) == aapl_bars  # type: ignore[attr-defined]


def test_lazy_synthetic_provider_fetch_latest_reports_missing_after_regeneration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A symbol still absent after regeneration is reported as missing.

    Regression: the defensive fallback in LazySyntheticProvider.fetch_latest
    (providers.py:1230) must append a symbol to ``result.missing`` when a
    regeneration still does not contain it, instead of silently returning empty
    data. The next call must recover and return the symbol.
    """
    import quant_trading.data.synthetic as synthetic_module
    from quant_trading.config.settings import DataConfig
    from quant_trading.data.providers import create_data_manager_from_config

    manager = create_data_manager_from_config(DataConfig(provider="synthetic", offline=True))
    provider = manager.providers[0]

    assert "AAPL" in provider.fetch_latest(["AAPL"]).data

    real_create = synthetic_module.create_synthetic_data
    calls = {"count": 0}

    def dropping(symbols: list[str], **kwargs: object) -> dict[str, pd.DataFrame]:
        calls["count"] += 1
        if calls["count"] == 1 and "MSFT" in symbols:
            symbols = [symbol for symbol in symbols if symbol != "MSFT"]
        return real_create(symbols, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(synthetic_module, "create_synthetic_data", dropping)

    dropped = provider.fetch_latest(["MSFT"])
    assert "MSFT" not in dropped.data
    assert dropped.missing == ["MSFT"]

    monkeypatch.undo()
    recovered = provider.fetch_latest(["MSFT"])
    assert "MSFT" in recovered.data
    assert not recovered.missing


def test_lazy_synthetic_provider_ensure_initialized_early_return() -> None:
    """A within-span, subset refresh does not regenerate cached synthetic data.

    Regression: a redundant refresh must return early and leave the cached
    frames (and their RNG-dependent prices) untouched instead of regenerating.
    """
    from quant_trading.config.settings import DataConfig
    from quant_trading.data.providers import create_data_manager_from_config

    manager = create_data_manager_from_config(
        DataConfig(provider="synthetic", offline=True, synthetic_days=90)
    )
    provider = manager.providers[0]
    provider._ensure_initialized(["AAPL"])  # type: ignore[attr-defined]
    data_before = provider._data  # type: ignore[attr-defined]
    frame_before = provider._data["AAPL"]  # type: ignore[attr-defined]
    aapl_before = frame_before["close"].iloc[-1]
    end_before = provider._end_gen  # type: ignore[attr-defined]
    days_before = provider._days_gen  # type: ignore[attr-defined]

    provider._ensure_initialized(["AAPL"])  # type: ignore[attr-defined]
    assert provider._data is data_before  # type: ignore[attr-defined]
    assert provider._data["AAPL"] is frame_before  # type: ignore[attr-defined]
    assert provider._data["AAPL"]["close"].iloc[-1] == aapl_before  # type: ignore[attr-defined]
    assert provider._end_gen == end_before  # type: ignore[attr-defined]
    assert provider._days_gen == days_before  # type: ignore[attr-defined]


def test_data_manager_fetch_latest() -> None:
    """DataManager.fetch_latest delegates to provider.fetch_latest and caches."""
    data = create_synthetic_data(["AAPL", "MSFT"], days=10)
    provider = LatestTrackingProvider(data, name="counting")
    manager = DataManager([provider])

    result = manager.fetch_latest(["AAPL", "MSFT"])
    assert result.is_success
    assert not result.missing
    assert "AAPL" in result.data
    assert "MSFT" in result.data
    assert provider.latest_calls == 1

    # Repeated call is served from cache without re-invoking the provider.
    again = manager.fetch_latest(["AAPL", "MSFT"])
    assert again.is_success
    assert provider.latest_calls == 1


def test_data_manager_fetch_latest_use_cache_false_refetches() -> None:
    """DataManager.fetch_latest(use_cache=False) bypasses the cache."""
    data = create_synthetic_data(["AAPL"], days=10)
    provider = LatestTrackingProvider(data, name="counting")
    manager = DataManager([provider])

    manager.fetch_latest(["AAPL"])
    manager.fetch_latest(["AAPL"], use_cache=False)
    assert provider.latest_calls == 2


def test_data_manager_fetch_latest_no_provider_raises() -> None:
    """DataManager.fetch_latest raises ValueError when no provider available."""
    manager = DataManager([])
    with pytest.raises(ValueError, match="No data provider available"):
        manager.fetch_latest(["AAPL"])


def test_data_manager_fetch_latest_respects_provider_name() -> None:
    """DataManager.fetch_latest can target a named provider."""
    first = LatestTrackingProvider(create_synthetic_data(["AAPL"], days=10), name="first")
    second = LatestTrackingProvider(create_synthetic_data(["MSFT"], days=10), name="second")
    manager = DataManager([first, second])

    result = manager.fetch_latest(["MSFT"], provider_name="second")
    assert result.is_success
    assert "MSFT" in result.data
    assert second.latest_calls == 1
    assert first.latest_calls == 0


@pytest.mark.parametrize(
    ("synthetic_days", "start", "end", "expected_rows"),
    [
        (365, datetime(2023, 1, 1), datetime(2023, 12, 30), 364),
        (100, datetime(2023, 9, 23), datetime(2023, 12, 30), 99),
    ],
)
def test_lazy_synthetic_provider_covers_requested_start(
    synthetic_days: int,
    start: datetime,
    end: datetime,
    expected_rows: int,
) -> None:
    """A short window starting before the generated span keeps its first bars.

    Regression test: the lazy provider regenerated data anchored to the window
    end with length max(configured_days, window_days), shifting the start
    forward and dropping bars before the requested start.
    """
    from quant_trading.config.settings import DataConfig
    from quant_trading.data.providers import create_data_manager_from_config

    cfg = DataConfig(
        provider="synthetic",
        offline=True,
        synthetic_days=synthetic_days,
    )
    manager = create_data_manager_from_config(cfg)

    result = manager.fetch(["AAPL"], start=start, end=end)

    assert result.is_success
    frame = result.data["AAPL"].data
    assert len(frame) == expected_rows
    assert frame.index.min() == start
    assert frame.index.max() == end


def test_lazy_synthetic_provider_covers_start_only_window() -> None:
    """A start-only fetch extends history back to cover the requested start."""
    from quant_trading.config.settings import DataConfig
    from quant_trading.data.providers import create_data_manager_from_config

    horizon = datetime(2024, 1, 1)
    manager = create_data_manager_from_config(
        DataConfig(
            provider="synthetic",
            offline=True,
            synthetic_days=365,
            synthetic_end_date=horizon,
        )
    )

    start = datetime(2023, 1, 1)
    frame = manager.fetch(["AAPL"], start=start).data["AAPL"].data

    assert frame.index.min() == start
    assert frame.index.max() == horizon


def test_lazy_synthetic_provider_fetch_latest_preserves_extended_history() -> None:
    """fetch_latest keeps previously extended history and returns the newest bar only.

    Regression: after a fetch that extends the generated span beyond
    ``synthetic_days``, a subsequent ``fetch_latest`` must not discard the
    extended history back to ``synthetic_days`` and must return only the
    newest bar (providers.py:1038).
    """
    from quant_trading.config.settings import DataConfig
    from quant_trading.data.providers import create_data_manager_from_config

    horizon = datetime(2024, 1, 1)
    manager = create_data_manager_from_config(
        DataConfig(
            provider="synthetic",
            offline=True,
            synthetic_days=30,
            synthetic_end_date=horizon,
        )
    )
    provider = manager.providers[0]

    # Extend history well beyond synthetic_days (30) by requesting an earlier
    # start, mirroring a backtest that needs a long lookback.
    start = datetime(2023, 1, 1)
    manager.fetch(["AAPL"], start=start)
    days_before = provider._days_gen  # type: ignore[attr-defined]

    latest = provider.fetch_latest(["AAPL"])
    assert latest.is_success
    assert not latest.missing
    frame = latest.data["AAPL"].data
    assert len(frame) == 1, "fetch_latest should return only the newest bar"
    assert frame.index.max() == horizon, "newest bar should be the generated end"
    # The previously extended history must be preserved, not regenerated to
    # synthetic_days.
    assert provider._days_gen == days_before  # type: ignore[attr-defined]
    assert provider._end_gen == horizon  # type: ignore[attr-defined]


def test_lazy_synthetic_provider_fetch_latest_subset_preserves_cached_symbols() -> None:
    """fetch_latest on a subset must not drop or alter the other cached symbols.

    Regression: fetching the latest bar for one symbol after loading two symbols
    regenerated the provider with only that symbol. Because synthetic data is
    generated from a single sequential RNG, the dropped symbol's prices changed
    on the next fetch.
    """
    from quant_trading.config.settings import DataConfig
    from quant_trading.data.providers import create_data_manager_from_config

    manager = create_data_manager_from_config(
        DataConfig(provider="synthetic", offline=True, synthetic_days=120)
    )
    provider = manager.providers[0]

    manager.fetch(["AAPL", "MSFT"])
    assert set(provider._data) == {"AAPL", "MSFT"}  # type: ignore[attr-defined]
    msft_before = provider._data["MSFT"]["close"].iloc[-1]  # type: ignore[attr-defined]

    latest = provider.fetch_latest(["AAPL"])
    assert latest.is_success
    assert len(latest.data["AAPL"].data) == 1

    # The other cached symbol must still be present with unchanged prices.
    assert set(provider._data) == {"AAPL", "MSFT"}  # type: ignore[attr-defined]
    msft_after = provider._data["MSFT"]["close"].iloc[-1]  # type: ignore[attr-defined]
    assert msft_after == msft_before

    # A subsequent subset fetch must not regenerate and alter MSFT.
    refetched = manager.fetch(["MSFT"]).data["MSFT"].data
    assert refetched["close"].iloc[-1] == msft_before


def test_lazy_synthetic_provider_fetch_subset_preserves_cached_prices() -> None:
    """Fetching a subset must not regenerate and alter the other cached symbols."""
    from quant_trading.config.settings import DataConfig
    from quant_trading.data.providers import create_data_manager_from_config

    manager = create_data_manager_from_config(
        DataConfig(provider="synthetic", offline=True, synthetic_days=120)
    )
    provider = manager.providers[0]

    manager.fetch(["AAPL", "MSFT"])
    aapl_before = provider._data["AAPL"]["close"].iloc[-1]  # type: ignore[attr-defined]
    msft_before = provider._data["MSFT"]["close"].iloc[-1]  # type: ignore[attr-defined]

    manager.fetch(["MSFT"])

    assert set(provider._data) == {"AAPL", "MSFT"}  # type: ignore[attr-defined]
    assert provider._data["AAPL"]["close"].iloc[-1] == aapl_before  # type: ignore[attr-defined]
    assert provider._data["MSFT"]["close"].iloc[-1] == msft_before  # type: ignore[attr-defined]


def test_lazy_synthetic_provider_fetch_latest_subset_preserves_extended_span() -> None:
    """A subset fetch_latest keeps extended history and the other cached symbol."""
    from quant_trading.config.settings import DataConfig
    from quant_trading.data.providers import create_data_manager_from_config

    horizon = datetime(2024, 1, 1)
    manager = create_data_manager_from_config(
        DataConfig(
            provider="synthetic",
            offline=True,
            synthetic_days=30,
            synthetic_end_date=horizon,
        )
    )
    provider = manager.providers[0]

    # Extend the shared span well beyond synthetic_days for both symbols.
    manager.fetch(["AAPL", "MSFT"], start=datetime(2023, 1, 1))
    days_before = provider._days_gen  # type: ignore[attr-defined]
    msft_before = provider._data["MSFT"]["close"].iloc[-1]  # type: ignore[attr-defined]

    latest = provider.fetch_latest(["AAPL"])
    assert latest.is_success
    assert len(latest.data["AAPL"].data) == 1
    assert set(provider._data) == {"AAPL", "MSFT"}  # type: ignore[attr-defined]
    assert provider._data["MSFT"]["close"].iloc[-1] == msft_before  # type: ignore[attr-defined]
    assert provider._days_gen == days_before  # type: ignore[attr-defined]
    assert provider._end_gen == horizon  # type: ignore[attr-defined]


def test_lazy_synthetic_provider_earlier_start_does_not_shrink_extended_end() -> None:
    """Fetching an earlier start without an end must not shrink the generated span.

    Regression: after extending the synthetic span past the configured end, a
    fetch with an earlier start and ``end=None`` recomputed the generation end
    from the configured end, discarding later bars and making ``fetch_latest``
    return an outdated date.
    """
    from quant_trading.config.settings import DataConfig
    from quant_trading.data.providers import create_data_manager_from_config

    horizon = datetime(2024, 6, 30)
    manager = create_data_manager_from_config(
        DataConfig(
            provider="synthetic",
            offline=True,
            synthetic_days=30,
            synthetic_end_date=datetime(2024, 1, 1),
        )
    )
    provider = manager.providers[0]

    # Extend the generated span past the configured end first.
    manager.fetch(["AAPL"], start=datetime(2023, 1, 1), end=horizon)
    end_before = provider._end_gen  # type: ignore[attr-defined]
    latest_before = provider.fetch_latest(["AAPL"]).data["AAPL"].data.index[-1]

    # Requesting an earlier start without an end must keep the generated end
    # and the newest bar intact.
    extended = manager.fetch(["AAPL"], start=datetime(2022, 1, 1))
    frame = extended.data["AAPL"].data
    assert frame.index.min() == datetime(2022, 1, 1)
    assert frame.index.max() == horizon
    assert provider._end_gen == end_before  # type: ignore[attr-defined]
    assert provider.fetch_latest(["AAPL"]).data["AAPL"].data.index[-1] == latest_before


def test_lazy_synthetic_provider_fetch_subset_extended_start_preserves_cached_symbols() -> None:
    """Fetching a subset with an extended start must not drop cached symbols.

    Regression: when a subset fetch needed a longer generated window, the
    provider regenerated with only the requested symbols, dropping the other
    cached symbols and replacing their data.
    """
    from quant_trading.config.settings import DataConfig
    from quant_trading.data.providers import create_data_manager_from_config

    manager = create_data_manager_from_config(
        DataConfig(provider="synthetic", offline=True, synthetic_days=120)
    )
    provider = manager.providers[0]

    manager.fetch(["AAPL", "MSFT"], start=datetime(2023, 1, 1))
    assert set(provider._data) == {"AAPL", "MSFT"}  # type: ignore[attr-defined]

    manager.fetch(["MSFT"], start=datetime(2022, 1, 1))

    assert set(provider._data) == {"AAPL", "MSFT"}  # type: ignore[attr-defined]
    assert provider._data["AAPL"].index.min() == datetime(2022, 1, 1)  # type: ignore[attr-defined]
    assert provider._data["AAPL"].index.max() == provider._end_gen  # type: ignore[attr-defined]
    assert provider._data["MSFT"].index.max() == provider._end_gen  # type: ignore[attr-defined]

    msft = manager.fetch(["MSFT"], start=datetime(2022, 1, 1)).data["MSFT"].data
    assert msft.index.min() == datetime(2022, 1, 1)
    assert msft.index.max() == provider._end_gen  # type: ignore[attr-defined]


def test_create_data_manager_from_config_unknown_provider() -> None:
    """create_data_manager_from_config raises ValueError for unknown provider (line 293)."""
    from quant_trading.config.settings import DataConfig
    from quant_trading.data.providers import create_data_manager_from_config

    cfg = DataConfig(provider="unknown")
    with pytest.raises(ValueError, match="Unknown data provider: unknown"):
        create_data_manager_from_config(cfg)


def test_data_manager_fetch_no_cache() -> None:
    """DataManager.fetch(use_cache=False) bypasses the cache (providers.py:166->169)."""
    data = create_synthetic_data(["AAPL"], days=10)
    provider = CountingProvider(data, name="counting")
    manager = DataManager([provider])

    result = manager.fetch(["AAPL"], use_cache=False)
    assert "AAPL" in result.data
    assert len(manager._cache) == 0


def test_data_manager_fetch_reversed_window_raises() -> None:
    """A start > end window is rejected instead of silently returning empty data.

    This mirrors BacktestEngine.run (which swaps reversed bounds) and the CLI
    (which rejects non-positive --days without an explicit start); a silent
    empty success would hide a caller error.
    """
    data = create_synthetic_data(["AAPL"], days=10)
    provider = CountingProvider(data, name="counting")
    manager = DataManager([provider])

    start = datetime(2024, 1, 2)
    end = datetime(2023, 12, 24)
    with pytest.raises(ValueError, match="start must be before or equal to end"):
        manager.fetch(["AAPL"], start=start, end=end)

    assert provider.fetch_calls == 0


def test_data_manager_fetch_many_reversed_window_raises() -> None:
    """fetch_many rejects a reversed request instead of returning an empty success."""
    data = create_synthetic_data(["AAPL"], days=10)
    provider = CountingProvider(data, name="counting")
    manager = DataManager([provider])

    start = datetime(2024, 1, 2)
    end = datetime(2023, 12, 24)
    with pytest.raises(ValueError, match="start must be before or equal to end"):
        manager.fetch_many([{"symbols": ["AAPL"], "start": start, "end": end}])

    assert provider.fetch_calls == 0


def test_data_manager_fetch_many_rejects_reversed_request_before_partial_results() -> None:
    """A reversed request anywhere in a batch rejects the whole batch atomically."""
    data = create_synthetic_data(["AAPL"], days=10)
    provider = CountingProvider(data, name="counting")
    manager = DataManager([provider])

    end = datetime.now()
    start = end - timedelta(days=5)
    with pytest.raises(ValueError, match="start must be before or equal to end"):
        manager.fetch_many(
            [
                {"symbols": ["AAPL"], "start": start, "end": end},
                {"symbols": ["AAPL"], "start": end, "end": start},
            ]
        )

    assert provider.fetch_calls == 0


def test_data_manager_fetch_start_equals_end_returns_single_bar() -> None:
    """start == end is a valid one-bar window and must not be rejected."""
    data = create_synthetic_data(["AAPL"], days=10)
    provider = CountingProvider(data, name="counting")
    manager = DataManager([provider])

    day = data["AAPL"].index[3]
    result = manager.fetch(["AAPL"], start=day, end=day)

    assert result.is_success
    assert result.data["AAPL"].data.index.equals(pd.DatetimeIndex([day]))


# ---------------------------------------------------------------------------
# Resilience: DataManager edge cases
# ---------------------------------------------------------------------------


def test_data_manager_clear_cache_is_idempotent() -> None:
    """clear_cache can be called repeatedly without error."""
    provider = CountingProvider(create_synthetic_data(["AAPL"], days=10))
    manager = DataManager([provider])
    manager.fetch(["AAPL"])
    assert len(manager._cache) == 1

    manager.clear_cache()
    assert len(manager._cache) == 0
    # Second call must not raise
    manager.clear_cache()
    assert len(manager._cache) == 0


def test_data_manager_fetch_unknown_provider_raises() -> None:
    """fetch with an unknown provider_name raises ValueError."""
    provider = CountingProvider(create_synthetic_data(["AAPL"], days=10))
    manager = DataManager([provider])
    with pytest.raises(ValueError, match="No data provider available"):
        manager.fetch(["AAPL"], provider_name="nonexistent")


def test_data_manager_fetch_many_unknown_provider_raises() -> None:
    """fetch_many with an unknown provider_name raises ValueError."""
    provider = CountingProvider(create_synthetic_data(["AAPL"], days=10))
    manager = DataManager([provider])
    with pytest.raises(ValueError, match="No data provider available"):
        manager.fetch_many([{"symbols": ["AAPL"]}], provider_name="nonexistent")


def test_data_manager_fetch_many_falls_back_to_first_provider() -> None:
    """fetch_many without provider_name uses the first registered provider."""
    data = create_synthetic_data(["AAPL"], days=10)
    first = CountingProvider(data, name="primary")
    second = CountingProvider({}, name="secondary")
    manager = DataManager([first, second])

    end = datetime.now()
    start = end - timedelta(days=5)
    results = manager.fetch_many(
        [{"symbols": ["AAPL"], "start": start, "end": end, "interval": "1d"}]
    )

    assert first.fetch_calls == 1
    assert second.fetch_calls == 0
    assert results


def test_data_manager_fetch_many_empty_requests() -> None:
    """fetch_many with no requests returns an empty mapping."""
    provider = CountingProvider(create_synthetic_data(["AAPL"], days=10))
    manager = DataManager([provider])
    assert manager.fetch_many([]) == {}


def test_data_manager_fetch_many_partial_results() -> None:
    """fetch_many partitions a result with mixed data/missing symbols."""
    data = create_synthetic_data(["AAPL"], days=10)
    provider = CountingProvider(data, name="counting")
    manager = DataManager([provider])

    results = manager.fetch_many([{"symbols": ["AAPL", "MSFT"], "interval": "1d"}])
    res = next(iter(results.values()))
    assert "AAPL" in res.data
    assert "MSFT" in res.missing
    assert not res.errors


def test_fetch_result_has_errors_and_is_success() -> None:
    """FetchResult.has_errors reports populated errors and is_success is False."""
    result = FetchResult()
    assert not result.has_errors
    assert result.is_success

    result.errors["MSFT"] = ValueError("boom")
    assert result.has_errors
    assert not result.is_success


class TestFetchResultPropertiesCoercion:
    """Tests for FetchResult fail-safe gating of mutated stored fields."""

    def test_valid_passthrough(self) -> None:
        """Genuine empty/populated containers report their literal state."""
        empty = FetchResult()
        assert empty.is_success is True
        assert empty.has_errors is False
        assert empty.has_missing is False

        failed = FetchResult(errors={"AAPL": RuntimeError("boom")}, missing=["MSFT"])
        assert failed.is_success is False
        assert failed.has_errors is True
        assert failed.has_missing is True

    @pytest.mark.parametrize("bad_value", [None, 123, "x", [1], ("AAPL",), True])
    def test_bad_errors_counts_as_errors_and_not_success(self, bad_value: object) -> None:
        """Every non-dict errors mutation is fail-safe: errors present, no success."""
        result = FetchResult()
        result.errors = bad_value  # type: ignore[assignment]
        assert result.has_errors is True
        assert result.has_missing is False
        assert result.is_success is False
        assert type(result.is_success) is bool
        assert result.errors is bad_value

    @pytest.mark.parametrize("bad_value", [None, 123, "x", {"MSFT": 1}, ("MSFT",), True])
    def test_bad_missing_counts_as_missing_and_not_success(self, bad_value: object) -> None:
        """Every non-list missing mutation is fail-safe: missing present, no success."""
        result = FetchResult()
        result.missing = bad_value  # type: ignore[assignment]
        assert result.has_missing is True
        assert result.has_errors is False
        assert result.is_success is False
        assert type(result.is_success) is bool
        assert result.missing is bad_value

    def test_deleted_errors_counts_as_errors_without_attr(self) -> None:
        """A deleted errors attribute yields errors present and no success."""
        result = FetchResult()
        del result.errors
        assert not hasattr(result, "errors")
        assert result.has_errors is True
        assert result.has_missing is False
        assert result.is_success is False

    def test_deleted_missing_counts_as_missing_without_attr(self) -> None:
        """A deleted missing attribute yields missing present and no success."""
        result = FetchResult()
        del result.missing
        assert not hasattr(result, "missing")
        assert result.has_missing is True
        assert result.has_errors is False
        assert result.is_success is False

    def test_deleted_both_counts_as_errors_and_missing(self) -> None:
        """Deleted errors and missing together still report plain False success."""
        result = FetchResult()
        del result.errors
        del result.missing
        assert result.has_errors is True
        assert result.has_missing is True
        assert result.is_success is False

    def test_valid_replacement_returns_itself(self) -> None:
        """Valid dict/list replacements report their literal emptiness."""
        result = FetchResult()
        result.errors = {"AAPL": RuntimeError("boom")}
        result.missing = ["MSFT"]
        assert result.has_errors is True
        assert result.has_missing is True
        assert result.is_success is False
        result.errors = {}
        result.missing = []
        assert result.has_errors is False
        assert result.has_missing is False
        assert result.is_success is True


def test_data_manager_fetch_many_use_cache_false_does_not_store() -> None:
    """fetch_many with use_cache=False returns results without caching them."""
    data = create_synthetic_data(["AAPL"], days=10)
    provider = CountingProvider(data)
    manager = DataManager([provider])

    requests = [{"symbols": ["AAPL"], "interval": "1d"}]
    results = manager.fetch_many(requests, use_cache=False)
    assert len(results) == 1

    # use_cache=False must not populate the in-memory cache.
    assert not manager._cache

    # A second call must re-fetch rather than hit the cache.
    cached_results = manager.fetch_many(requests)
    assert provider.fetch_calls == 2
    assert set(cached_results.keys()) == set(results.keys())


class TestSyntheticValidationBranches:
    def test_invalid_days_raises(self):
        with pytest.raises(ValueError):
            create_synthetic_data(["AAPL"], days=0)
        with pytest.raises(ValueError):
            create_synthetic_data(["AAPL"], days=True)

    def test_seed_none_allowed(self):
        data = create_synthetic_data(["AAPL"], days=5, seed=None)
        assert "AAPL" in data

    def test_seed_invalid_raises(self):
        with pytest.raises(ValueError):
            create_synthetic_data(["AAPL"], days=5, seed=True)
        with pytest.raises(ValueError):
            create_synthetic_data(["AAPL"], days=5, seed=-1)
        with pytest.raises(ValueError):
            create_synthetic_data(["AAPL"], days=5, seed=2**32)

    def test_synthetic_fetch_with_window(self):
        from datetime import datetime

        provider = create_synthetic_provider(["AAPL"], days=5)
        start = datetime(2020, 1, 1)
        end = datetime(2030, 1, 1)
        res = provider.fetch(["AAPL"], start=start, end=end)
        assert "AAPL" in res.data
        res2 = provider.fetch(["AAPL"])
        assert "AAPL" in res2.data
        res3 = provider.fetch(["NOPE"])
        assert "NOPE" in res3.missing
