"""Focused tests closing coverage gaps in the priority data/regime modules.

Covers the reachable uncovered lines in:
- quant_trading/data/file_provider.py
- quant_trading/data/tiingo_provider.py
- quant_trading/regime/detector.py

Unreachable defensive guards (e.g. the overflow branch of _coerce_finite_float
with no real trigger in this Python, the redundant empty priceData returns in
the tiingo crypto/forex fetchers, and the unreachable fetch else-branch) are
noted in the session handoff rather than forced with unrealistic mocks.
"""

import os
import pickle
import time
from pathlib import Path
from typing import cast
from unittest.mock import patch

import pandas as pd
import pytest

from quant_trading.data.file_provider import (
    FileDataProvider,
    FileFormatConfig,
    FileReader,
    ParquetReader,
)
from quant_trading.data.providers import FetchResult
from quant_trading.data.tiingo_provider import TiingoProvider
from quant_trading.regime.detector import (
    RegimeResult,
    _coerce_finite_float,
    _safe,
)

# ---------------------------------------------------------------------------
# file_provider: FileReader abstract body
# ---------------------------------------------------------------------------


class _ConcreteFileReader(FileReader):
    """Concrete reader that delegates to the abstract FileReader.read body."""

    def read(self, path, config):
        return super().read(path, config)


def test_file_reader_abstract_body_executed_via_super(tmp_path: Path):
    """Cover the FileReader.read abstract ellipsis body (line 135)."""
    path = tmp_path / "x.csv"
    path.write_text("date,open\n2024-01-01,100\n")
    reader = _ConcreteFileReader()
    assert reader.read(path, FileFormatConfig()) is None


# ---------------------------------------------------------------------------
# file_provider: ParquetReader without a parquet engine
# ---------------------------------------------------------------------------


def _parquet_dataframe(with_symbol: bool = False, missing_volume: bool = False) -> pd.DataFrame:
    data = {
        "date": pd.date_range("2024-01-01", periods=5, freq="D"),
        "open": [100.0] * 5,
        "high": [101.0] * 5,
        "low": [99.0] * 5,
        "close": [100.5] * 5,
        "volume": [1000] * 5,
    }
    if with_symbol:
        data["symbol"] = ["AAPL", "AAPL", "AAPL", "MSFT", "MSFT"]
    if missing_volume:
        del data["volume"]
    return cast(pd.DataFrame, pd.DataFrame(data))


def test_parquet_reader_parse_dates_branch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Cover ParquetReader.read parse_dates + index_col branches (lines 192-200)."""
    monkeypatch.setattr(pd, "read_parquet", lambda *args, **kwargs: _parquet_dataframe())
    reader = ParquetReader()
    config = FileFormatConfig(parse_dates=True, date_column="date")
    path = tmp_path / "x.parquet"
    path.write_text("dummy")
    result = reader.read(path, config)
    assert "default" in result
    assert isinstance(result["default"].index, pd.DatetimeIndex)


def test_parquet_reader_index_col_branch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Cover the elif config.index_col branch (lines 197-200)."""
    monkeypatch.setattr(pd, "read_parquet", lambda *args, **kwargs: _parquet_dataframe())
    reader = ParquetReader()
    config = FileFormatConfig(parse_dates=False, index_col="date")
    path = tmp_path / "x.parquet"
    path.write_text("dummy")
    result = reader.read(path, config)
    assert "default" in result


def test_parquet_reader_neither_branch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Cover the fall-through when neither parse_dates nor index_col applies (line 200)."""
    monkeypatch.setattr(pd, "read_parquet", lambda *args, **kwargs: _parquet_dataframe())
    reader = ParquetReader()
    config = FileFormatConfig(parse_dates=False)
    path = tmp_path / "x.parquet"
    path.write_text("dummy")
    result = reader.read(path, config)
    assert "default" in result


def test_parquet_reader_symbol_column_and_missing_columns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Cover symbol-column splitting and missing-column fill (lines 205-220)."""
    monkeypatch.setattr(
        pd,
        "read_parquet",
        lambda *args, **kwargs: _parquet_dataframe(with_symbol=True, missing_volume=True),
    )
    reader = ParquetReader()
    config = FileFormatConfig(symbol_column="symbol", parse_dates=True, date_column="date")
    path = tmp_path / "x.parquet"
    path.write_text("dummy")
    result = reader.read(path, config)
    assert set(result) == {"AAPL", "MSFT"}
    assert list(result["AAPL"].columns) == ["open", "high", "low", "close", "volume"]
    assert result["AAPL"]["volume"].isna().all()


# ---------------------------------------------------------------------------
# file_provider: FileDataProvider._load_symbol branches
# ---------------------------------------------------------------------------


def _make_csv(path: Path, symbol: str = "AAPL", n: int = 5) -> None:
    df = pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=n, freq="D"),
            "open": [100.0 + i for i in range(n)],
            "high": [101.0 + i for i in range(n)],
            "low": [99.0 + i for i in range(n)],
            "close": [100.5 + i for i in range(n)],
            "volume": [1000 + i * 100 for i in range(n)],
        }
    )
    df.to_csv(path, index=False)


def test_load_symbol_returns_symbol_keyed_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Cover the symbol-keyed data branch (line 342)."""
    _make_csv(tmp_path / "AAPL.csv")
    provider = FileDataProvider(tmp_path)
    df = pd.DataFrame({"open": [1.0], "high": [2.0], "low": [0.5], "close": [1.5], "volume": [100]})
    monkeypatch.setattr(provider._reader, "read", lambda path, config: {"AAPL": df})
    assert provider._load_symbol("AAPL") is df


def test_load_symbol_returns_none_when_symbol_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Cover the missing-symbol return-None branch (line 346)."""
    _make_csv(tmp_path / "AAPL.csv")
    provider = FileDataProvider(tmp_path)
    df = pd.DataFrame({"open": [1.0], "high": [2.0], "low": [0.5], "close": [1.5], "volume": [100]})
    monkeypatch.setattr(provider._reader, "read", lambda path, config: {"OTHER": df})
    assert provider._load_symbol("AAPL") is None


# ---------------------------------------------------------------------------
# tiingo_provider: cache read/write failure paths
# ---------------------------------------------------------------------------


def test_load_cache_corrupt_file_returns_none(tmp_path: Path):
    """Cover the _load_cache exception path (lines 364-365)."""
    path = tmp_path / "corrupt.pkl"
    path.write_bytes(b"not a pickle at all")
    provider = TiingoProvider(cache_dir=str(tmp_path), cache_ttl_hours=24)
    assert provider._load_cache(str(path)) is None


def test_save_cache_write_failure_returns_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Cover the _save_cache exception path (lines 393-394)."""

    def failing_dump(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(pickle, "dump", failing_dump)
    provider = TiingoProvider(cache_dir=str(tmp_path))
    provider._save_cache(str(tmp_path / "test.pkl"), FetchResult())


STOCK_RESPONSE = [
    {
        "date": "2024-01-01T00:00:00.000Z",
        "adjOpen": 185.0,
        "adjHigh": 187.5,
        "adjLow": 184.0,
        "adjClose": 186.0,
        "adjVolume": 50000000,
    }
]

CRYPTO_RESPONSE = [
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
            },
        ],
    }
]

FOREX_RESPONSE = [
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
        ],
    }
]

EMPTY_PRICEDATA_RESPONSE: list[dict] = [{"priceData": []}]


class FakeResponse:
    def __init__(self, json_data, status_code: int = 200):
        self._json_data = json_data
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._json_data


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_fetch_caches_successful_result(mock_get, tmp_path: Path):
    """Cover the successful-fetch cache write (line 634)."""
    mock_get.return_value = FakeResponse(STOCK_RESPONSE)
    provider = TiingoProvider(api_key="test", cache_dir=str(tmp_path))
    result = provider.fetch(["AAPL"], interval="1d")
    assert result.is_success
    assert "AAPL" in result.data
    assert any(tmp_path.iterdir())


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_fetch_crypto_and_forex_branches(mock_get, tmp_path: Path):
    """Cover the crypto (620-621) and forex (622-623) branches of fetch."""
    calls = {"n": 0}

    def side_effect(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return FakeResponse(CRYPTO_RESPONSE)
        return FakeResponse(FOREX_RESPONSE)

    mock_get.side_effect = side_effect
    provider = TiingoProvider(api_key="test", cache_dir=str(tmp_path))
    result = provider.fetch(["BTC/USD", "EUR/USD"], interval="1d")
    assert result.is_success
    assert "btcusd" in result.data
    assert "eurusd" in result.data


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_fetch_crypto_empty_price_data_returns_missing(mock_get):
    """Cover empty crypto priceData yielding a missing result."""
    mock_get.return_value = FakeResponse(EMPTY_PRICEDATA_RESPONSE)
    provider = TiingoProvider(api_key="test")
    result = provider._fetch_crypto_prices("btcusd", None, None, "1day")
    assert result.has_missing
    assert "btcusd" in result.missing


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_fetch_forex_empty_price_data_returns_missing(mock_get):
    """Cover empty forex priceData yielding a missing result."""
    mock_get.return_value = FakeResponse(EMPTY_PRICEDATA_RESPONSE)
    provider = TiingoProvider(api_key="test")
    result = provider._fetch_forex_prices("eurusd", None, None, "1day")
    assert result.has_missing
    assert "eurusd" in result.missing


# ---------------------------------------------------------------------------
# regime/detector: _coerce_finite_float overflow and non-finite branches
# ---------------------------------------------------------------------------


class _OverflowFloat(float):
    def __float__(self):
        raise OverflowError("too large")


def test_coerce_finite_float_overflow_returns_none():
    """Cover the _coerce_finite_float OverflowError branch (line 120)."""
    assert _coerce_finite_float(_OverflowFloat(1.5)) is None


def test_coerce_finite_float_non_finite_returns_none():
    """Cover the non-finite return branch of _coerce_finite_float (line 121)."""
    assert _coerce_finite_float(float("inf")) is None
    assert _coerce_finite_float(float("nan")) is None


# ---------------------------------------------------------------------------
# regime/detector: _safe cycle and fallthrough branches
# ---------------------------------------------------------------------------


def test_safe_mapping_cycle_returns_none():
    """Cover the _safe mapping cycle branch (line 256)."""
    cyclic = {}
    cyclic["self"] = cyclic
    assert _safe(cyclic) == {"self": None}


def test_safe_sequence_cycle_returns_none():
    """Cover the _safe sequence cycle branch (line 262)."""
    cyclic = []
    cyclic.append(cyclic)
    assert _safe(cyclic) == [None]


def test_safe_unsupported_type_returns_none():
    """Cover the _safe fallthrough for unsupported types (line 265)."""
    assert _safe(b"bytes") is None
    assert _safe(object()) is None


# ---------------------------------------------------------------------------
# regime/detector: RegimeResult.to_dict defensive branches
# ---------------------------------------------------------------------------


def test_to_dict_segments_non_list_defaults_empty():
    """Cover the non-list segments branch of RegimeResult.to_dict (line 556)."""
    result = RegimeResult(segments="not-a-list", regimes=["bull_low_vol"])
    assert result.to_dict()["segments"] == []


def test_to_dict_segment_without_callable_to_dict_is_skipped():
    """Cover skipping a segment without a callable to_dict (line 560)."""
    result = RegimeResult(segments=[object()])
    assert result.to_dict()["segments"] == []


def test_to_dict_segment_to_dict_raising_is_skipped():
    """Cover segment.to_dict raising an exception (lines 563-564)."""

    class BadSegment:
        def to_dict(self):
            raise RuntimeError("boom")

    result = RegimeResult(segments=[BadSegment()])
    assert result.to_dict()["segments"] == []


def test_to_dict_regimes_non_list_defaults_empty():
    """Cover the non-list regimes branch of RegimeResult.to_dict (line 569)."""
    result = RegimeResult(segments=[], regimes="not-a-list")
    assert result.to_dict()["regimes"] == []


# ---------------------------------------------------------------------------
# tiingo_provider: cache TTL expiry
# ---------------------------------------------------------------------------


def test_load_cache_expired_returns_none(tmp_path: Path):
    """Cover the _load_cache TTL-expiry branch (line 360)."""
    path = tmp_path / "stale.pkl"
    path.write_bytes(pickle.dumps(FetchResult()))
    old = time.time() - 3600.0
    os.utime(path, (old, old))
    provider = TiingoProvider(cache_dir=str(tmp_path), cache_ttl_hours=0.0)
    assert provider._load_cache(str(path)) is None


# ---------------------------------------------------------------------------
# regime/detector: _coerce_finite_float non-Real branch
# ---------------------------------------------------------------------------


def test_coerce_finite_float_non_real_returns_none():
    """Cover the non-Real return branch of _coerce_finite_float (line 117)."""
    assert _coerce_finite_float("3.14") is None
    assert _coerce_finite_float(None) is None
    assert _coerce_finite_float([1, 2]) is None


# ---------------------------------------------------------------------------
# regime/detector: RegimeResult.to_dict segment branch
# ---------------------------------------------------------------------------


def test_to_dict_segment_to_dict_returning_dict_is_appended():
    """Cover appending a segment whose to_dict returns a dict (line 566)."""

    class GoodSegment:
        def to_dict(self):
            return {"regime": "bull_low_vol", "volatility": 0.1}

    result = RegimeResult(segments=[GoodSegment()], regimes=[])
    assert result.to_dict()["segments"] == [{"regime": "bull_low_vol", "volatility": 0.1}]
