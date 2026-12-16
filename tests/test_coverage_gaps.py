"""Focused tests for remaining coverage gaps in data providers.

Covers reachable uncovered branches:

* file_provider.py:135 -- the abstract ``FileReader.read`` body, invoked
  directly on the class (abstractness blocks instantiation, not direct calls);
* file_provider.py:192-220 -- the ``ParquetReader`` parse-dates, index-column,
  symbol-column split, and missing-column standardization branches, exercised
  by monkeypatching ``pd.read_parquet`` (no pyarrow/fastparquet required);
* file_provider.py:342 and :346 -- ``FileDataProvider._load_symbol`` returning
  the symbol-keyed DataFrame, or ``None`` when the reader omits the symbol;
* tiingo_provider.py:502 and :561 -- the empty-``priceData`` missing branches
  in ``_fetch_crypto_prices``/``_fetch_forex_prices``;
* tiingo_provider.py:621, :623, :634 -- the crypto/forex routing branches in
  ``fetch`` and the cache write on a successful fetch;
* regime/detector.py:120-121 -- the ``OverflowError`` path in
  ``_coerce_finite_float``;
* regime/detector.py:256, :262, :265 -- the cycle-detection and fall-through
  branches of ``_safe``;
* regime/detector.py:556, :560, :563-564, :565->557, :569 -- the defensive
  branches of ``RegimeResult.to_dict``.

Previously covered here: tiingo_provider.py 364-365, 393-394, 620-625.
"""

from pathlib import Path
from typing import cast
from unittest.mock import MagicMock, patch

import pandas as pd

from quant_trading.data.file_provider import (
    FileDataProvider,
    FileFormatConfig,
    FileReader,
    ParquetReader,
)
from quant_trading.data.providers import FetchResult
from quant_trading.data.tiingo_provider import TiingoProvider
from quant_trading.regime.detector import RegimeResult

STOCK_PRICE_RESPONSE = [
    {
        "date": "2024-01-01T00:00:00.000Z",
        "adjOpen": 185.0,
        "adjHigh": 187.5,
        "adjLow": 184.0,
        "adjClose": 186.0,
        "adjVolume": 50000000,
    }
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
            }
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
            }
        ],
    }
]


class _PriceDataGetTruthyButItemEmpty(dict):
    """A mapping whose .get("priceData") is truthy but ["priceData"] is empty."""

    def get(self, key, default=None):
        if key == "priceData":
            return [{}]
        return super().get(key, default)

    def __getitem__(self, key):
        if key == "priceData":
            return []
        return super().__getitem__(key)


def _write_ohlcv_csv(path) -> None:
    df = pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=3, freq="D"),
            "open": [100.0, 101.0, 102.0],
            "high": [101.0, 102.0, 103.0],
            "low": [99.0, 100.0, 101.0],
            "close": [100.5, 101.5, 102.5],
            "volume": [1000, 1100, 1200],
        }
    )
    df.to_csv(path, index=False)


@patch("quant_trading.data.tiingo_provider.requests.get")
def test_tiingo_fetch_unknown_asset_class(mock_get) -> None:
    """fetch records an error when _resolve_symbol reports an unknown asset class.

    Exercises the defensive else-branch at tiingo_provider.py:625.
    """
    provider = TiingoProvider(api_key="test_key", cache_dir="")
    with patch.object(provider, "_resolve_symbol", return_value=("btcusd", "unknown_asset")):
        result = provider.fetch(["BTC/USD"])

    assert "BTC/USD" in result.errors
    assert isinstance(result.errors["BTC/USD"], ValueError)
    assert "Unknown asset class" in str(result.errors["BTC/USD"])
    assert not result.data
    assert not result.missing
    assert isinstance(result, FetchResult)
    # No API call should be made for an unknown asset class.
    mock_get.assert_not_called()


def test_tiingo_load_cache_corrupt_pickle(tmp_path) -> None:
    """_load_cache returns None when the cache file is a corrupt pickle.

    Exercises the except-branch at tiingo_provider.py:364-365.
    """
    provider = TiingoProvider(cache_dir=str(tmp_path))
    cache_path = tmp_path / "corrupt.pkl"
    cache_path.write_bytes(b"not a valid pickle")
    assert provider._load_cache(str(cache_path)) is None


def test_tiingo_save_cache_unwritable_path(tmp_path) -> None:
    """_save_cache does not raise when the cache path is unwritable.

    Exercises the except-branch at tiingo_provider.py:393-394.
    """
    provider = TiingoProvider(cache_dir=str(tmp_path))
    unwritable = tmp_path / "nonexistent_dir" / "cache.pkl"
    provider._save_cache(str(unwritable), FetchResult())
    assert not unwritable.exists()


class TestFileReaderAbstractRead:
    def test_abstract_read_body_executes_directly(self, tmp_path) -> None:
        """Calling the abstract FileReader.read body runs its ellipsis (line 135)."""
        result = FileReader.read(cast(FileReader, object()), tmp_path / "x.csv", FileFormatConfig())
        assert result is None


class TestFileDataProviderLoadSymbol:
    def test_load_symbol_returns_symbol_keyed_frame(self, tmp_path, monkeypatch) -> None:
        """_load_symbol returns the DataFrame keyed by the symbol (line 342)."""
        _write_ohlcv_csv(tmp_path / "AAPL.csv")
        provider = FileDataProvider(tmp_path)
        frame = pd.DataFrame(
            {
                "open": [1.0],
                "high": [2.0],
                "low": [3.0],
                "close": [4.0],
                "volume": [5.0],
            }
        )
        monkeypatch.setattr(provider._reader, "read", lambda path, config: {"AAPL": frame})
        assert provider._load_symbol("AAPL") is frame

    def test_load_symbol_returns_none_without_symbol_key(self, tmp_path, monkeypatch) -> None:
        """_load_symbol returns None when the reader omits the symbol (line 346)."""
        _write_ohlcv_csv(tmp_path / "AAPL.csv")
        provider = FileDataProvider(tmp_path)
        frame = pd.DataFrame(
            {
                "open": [1.0],
                "high": [2.0],
                "low": [3.0],
                "close": [4.0],
                "volume": [5.0],
            }
        )
        monkeypatch.setattr(provider._reader, "read", lambda path, config: {"MSFT": frame})
        assert provider._load_symbol("AAPL") is None


class TestTiingoFetchBranches:
    @patch("quant_trading.data.tiingo_provider.requests.get")
    def test_fetch_routes_crypto_to_crypto_prices(self, mock_get) -> None:
        """fetch routes a crypto symbol to _fetch_crypto_prices (line 621)."""
        response = MagicMock()
        response.json.return_value = CRYPTO_PRICE_RESPONSE
        mock_get.return_value = response
        provider = TiingoProvider(api_key="test_key", cache_dir="", rate_limit=0)
        with patch.object(provider, "_resolve_symbol", return_value=("btcusd", "crypto")):
            result = provider.fetch(["BTC/USD"])

        assert result.is_success
        assert "btcusd" in result.data

    @patch("quant_trading.data.tiingo_provider.requests.get")
    def test_fetch_routes_forex_to_forex_prices(self, mock_get) -> None:
        """fetch routes a forex symbol to _fetch_forex_prices (line 623)."""
        response = MagicMock()
        response.json.return_value = FOREX_PRICE_RESPONSE
        mock_get.return_value = response
        provider = TiingoProvider(api_key="test_key", cache_dir="", rate_limit=0)
        with patch.object(provider, "_resolve_symbol", return_value=("eurusd", "forex")):
            result = provider.fetch(["EUR/USD"])

        assert result.is_success
        assert "eurusd" in result.data

    @patch("quant_trading.data.tiingo_provider.requests.get")
    def test_fetch_crypto_empty_price_data_returns_missing(self, mock_get) -> None:
        """_fetch_crypto_prices reports missing when priceData is empty (line 502)."""
        response = MagicMock()
        response.json.return_value = [_PriceDataGetTruthyButItemEmpty()]
        mock_get.return_value = response
        provider = TiingoProvider(api_key="test_key", cache_dir="", rate_limit=0)
        with patch.object(provider, "_resolve_symbol", return_value=("btcusd", "crypto")):
            result = provider.fetch(["BTC/USD"])

        assert "btcusd" in result.missing
        assert not result.data
        assert not result.is_success

    @patch("quant_trading.data.tiingo_provider.requests.get")
    def test_fetch_forex_empty_price_data_returns_missing(self, mock_get) -> None:
        """_fetch_forex_prices reports missing when priceData is empty (line 561)."""
        response = MagicMock()
        response.json.return_value = [_PriceDataGetTruthyButItemEmpty()]
        mock_get.return_value = response
        provider = TiingoProvider(api_key="test_key", cache_dir="", rate_limit=0)
        with patch.object(provider, "_resolve_symbol", return_value=("eurusd", "forex")):
            result = provider.fetch(["EUR/USD"])

        assert "eurusd" in result.missing
        assert not result.data
        assert not result.is_success

    def test_fetch_writes_cache_on_success(self, tmp_path) -> None:
        """fetch calls _save_cache when a stock fetch succeeds (line 634)."""
        response = MagicMock()
        response.json.return_value = STOCK_PRICE_RESPONSE
        provider = TiingoProvider(api_key="test_key", cache_dir=str(tmp_path), rate_limit=0)
        with (
            patch("quant_trading.data.tiingo_provider.requests.get") as mock_get,
            patch.object(provider, "_resolve_symbol", return_value=("aapl", "stock")),
        ):
            mock_get.return_value = response
            result = provider.fetch(["AAPL"])

        assert result.is_success
        assert any(tmp_path.iterdir())


class _RaisingSegment:
    def to_dict(self):
        raise RuntimeError("boom")


class _ListReturningSegment:
    def to_dict(self):
        return []


class TestCoerceFiniteFloat:
    def test_coerce_finite_float_overflow_error(self) -> None:
        """_coerce_finite_float returns None on OverflowError (lines 120-121)."""
        from quant_trading.regime.detector import _coerce_finite_float

        assert _coerce_finite_float(10**400) is None


class TestSafeCyclesAndFallback:
    def test_safe_self_referential_mapping(self) -> None:
        """_safe short-cycles on a mapping cycle (line 256)."""
        from quant_trading.regime.detector import _safe

        cyclic: dict = {}
        cyclic["self"] = cyclic
        assert _safe(cyclic) == {"self": None}

    def test_safe_self_referential_sequence(self) -> None:
        """_safe short-cycles on a sequence cycle (line 262)."""
        from quant_trading.regime.detector import _safe

        cyclic: list = []
        cyclic.append(cyclic)
        assert _safe(cyclic) == [None]

    def test_safe_unsupported_type_returns_none(self) -> None:
        """_safe returns None for types with no branch (line 265)."""
        from quant_trading.regime.detector import _safe

        assert _safe({1, 2, 3}) is None


class TestRegimeResultToDictDefensiveBranches:
    def test_to_dict_segments_not_list_replaced(self) -> None:
        """to_dict replaces a non-list/tuple segments attribute (line 556)."""
        result = RegimeResult()
        del result.segments
        assert result.to_dict()["segments"] == []

    def test_to_dict_segment_without_to_dict_skipped(self) -> None:
        """to_dict skips segments without a callable to_dict (line 560)."""
        result = RegimeResult()
        result.segments = [object()]  # type: ignore[list-item]
        assert result.to_dict()["segments"] == []

    def test_to_dict_segment_to_dict_raises(self) -> None:
        """to_dict serializes None when a segment's to_dict raises (lines 563-564)."""
        result = RegimeResult()
        result.segments = [_RaisingSegment()]  # type: ignore[list-item]
        assert result.to_dict()["segments"] == []

    def test_to_dict_segment_to_dict_returns_non_dict(self) -> None:
        """to_dict skips a segment whose to_dict returns a non-dict (line 565->557)."""
        result = RegimeResult()
        result.segments = [_ListReturningSegment()]  # type: ignore[list-item]
        assert result.to_dict()["segments"] == []

    def test_to_dict_regimes_not_list_replaced(self) -> None:
        """to_dict replaces a non-list/tuple regimes attribute (line 569)."""
        result = RegimeResult()
        del result.regimes
        assert result.to_dict()["regimes"] == []


def _make_ohlcv_frame(with_symbol: bool = False, date_as_column: bool = True) -> pd.DataFrame:
    data: dict[str, object] = {
        "open": [1.0, 2.0, 3.0],
        "high": [2.0, 3.0, 4.0],
        "low": [0.5, 1.0, 1.5],
        "close": [1.5, 2.5, 3.5],
        "volume": [100, 110, 120],
    }
    if with_symbol:
        data["symbol"] = ["AAPL", "AAPL", "MSFT"]
    if date_as_column:
        data["date"] = pd.date_range("2024-01-01", periods=3, freq="D")
    return cast(pd.DataFrame, pd.DataFrame(data))


class TestParquetReaderBranches:
    def test_parquet_read_parse_dates_branch(self, monkeypatch) -> None:
        """ParquetReader.read parses date_column and sets the index (lines 192-196)."""
        monkeypatch.setattr(pd, "read_parquet", lambda path: _make_ohlcv_frame(date_as_column=True))
        reader = ParquetReader()
        result = reader.read(
            Path("x.parquet"),
            FileFormatConfig(parse_dates=True, date_column="date"),
        )
        assert "default" in result
        assert isinstance(result["default"].index, pd.DatetimeIndex)
        assert list(result["default"].columns) == ["open", "high", "low", "close", "volume"]

    def test_parquet_read_index_col_branch(self, monkeypatch) -> None:
        """ParquetReader.read converts the index when index_col is set (lines 197-200)."""
        monkeypatch.setattr(
            pd, "read_parquet", lambda path: _make_ohlcv_frame(date_as_column=False)
        )
        reader = ParquetReader()
        result = reader.read(
            Path("x.parquet"),
            FileFormatConfig(parse_dates=False, index_col=0),
        )
        assert "default" in result

    def test_parquet_split_by_symbol_column(self, monkeypatch) -> None:
        """ParquetReader._split_by_symbol groups by symbol_column (lines 205-210)."""
        monkeypatch.setattr(
            pd,
            "read_parquet",
            lambda path: _make_ohlcv_frame(with_symbol=True, date_as_column=True),
        )
        reader = ParquetReader()
        result = reader.read(
            Path("x.parquet"),
            FileFormatConfig(parse_dates=True, date_column="date", symbol_column="symbol"),
        )
        assert set(result) == {"AAPL", "MSFT"}

    def test_parquet_standardize_fills_missing_columns(self, monkeypatch) -> None:
        """ParquetReader._standardize_columns fills missing expected columns (lines 218-219)."""
        frame = pd.DataFrame({"open": [1.0], "high": [2.0], "low": [3.0], "close": [4.0]})
        monkeypatch.setattr(pd, "read_parquet", lambda path: frame)
        reader = ParquetReader()
        result = reader.read(Path("x.parquet"), FileFormatConfig(parse_dates=False))
        out = result["default"]
        assert "volume" in out.columns
        assert out["volume"].isna().all()
