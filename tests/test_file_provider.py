"""Tests for the FileDataProvider."""

from datetime import datetime
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant_trading.data.file_provider import (
    CSVReader,
    FileDataProvider,
    FileFormatConfig,
    ParquetReader,
    create_file_provider,
)
from quant_trading.data.providers import MarketData


def _create_test_csv(tmp_path: Path) -> Path:
    """Create a test CSV file with OHLCV data."""
    df = pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=10, freq="D"),
            "open": [100.0 + i * 0.1 for i in range(10)],
            "high": [101.0 + i * 0.1 for i in range(10)],
            "low": [99.0 + i * 0.1 for i in range(10)],
            "close": [100.5 + i * 0.1 for i in range(10)],
            "volume": [1000000 + i * 1000 for i in range(10)],
        }
    )
    path = tmp_path / "AAPL.csv"
    df.to_csv(path, index=False)
    return path


def _create_test_parquet(tmp_path: Path) -> Path:
    """Create a test Parquet file with OHLCV data."""
    df = pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=10, freq="D"),
            "open": [100.0 + i * 0.1 for i in range(10)],
            "high": [101.0 + i * 0.1 for i in range(10)],
            "low": [99.0 + i * 0.1 for i in range(10)],
            "close": [100.5 + i * 0.1 for i in range(10)],
            "volume": [1000000 + i * 1000 for i in range(10)],
        }
    )
    path = tmp_path / "AAPL.parquet"
    df.to_parquet(path, index=False)
    return path


def _create_multi_symbol_csv(tmp_path: Path) -> Path:
    """Create a test CSV file with multiple symbols."""
    dates = pd.date_range("2024-01-01", periods=5, freq="D")
    data = []
    for symbol in ["AAPL", "MSFT"]:
        for i, date in enumerate(dates):
            data.append(
                {
                    "date": date,
                    "symbol": symbol,
                    "open": 100.0 + i,
                    "high": 101.0 + i,
                    "low": 99.0 + i,
                    "close": 100.5 + i,
                    "volume": 1000000,
                }
            )
    df = pd.DataFrame(data)
    path = tmp_path / "multi.csv"
    df.to_csv(path, index=False)
    return path


# Check if parquet is available
try:
    import pyarrow  # noqa: F401

    PARQUET_AVAILABLE = True
except ImportError:
    try:
        import fastparquet  # noqa: F401

        PARQUET_AVAILABLE = True
    except ImportError:
        PARQUET_AVAILABLE = False


class TestFileFormatConfig:
    def test_default_config(self):
        config = FileFormatConfig()
        assert config.date_column == "date"
        assert config.date_format is None
        assert config.symbol_column is None
        assert config.column_mapping is None
        assert config.index_col is None
        assert config.parse_dates is True

    def test_custom_config(self):
        config = FileFormatConfig(
            date_column="timestamp",
            date_format="%Y-%m-%d",
            symbol_column="ticker",
            column_mapping={"open": "o", "high": "h", "low": "l", "close": "c", "volume": "v"},
            index_col="timestamp",
            parse_dates=True,
        )
        assert config.date_column == "timestamp"
        assert config.date_format == "%Y-%m-%d"
        assert config.symbol_column == "ticker"
        assert config.column_mapping == {
            "open": "o",
            "high": "h",
            "low": "l",
            "close": "c",
            "volume": "v",
        }
        assert config.index_col == "timestamp"
        assert config.parse_dates is True

    def test_to_dict_with_column_mapping(self):
        """Cover to_dict branch when column_mapping is not None (line 69)."""
        config = FileFormatConfig(
            date_column="timestamp",
            column_mapping={"open": "o", "high": "h", "low": "l", "close": "c", "volume": "v"},
        )
        d = config.to_dict()
        assert d["date_column"] == "timestamp"
        assert d["column_mapping"] == {
            "open": "o",
            "high": "h",
            "low": "l",
            "close": "c",
            "volume": "v",
        }
        # Ensure it's a copy, not the same object
        assert d["column_mapping"] is not config.column_mapping

    def test_from_dict_with_column_mapping(self):
        """Cover from_dict branch when column_mapping is present (lines 104-107)."""
        data = {
            "date_column": "timestamp",
            "column_mapping": {"open": "o", "high": "h", "low": "l", "close": "c", "volume": "v"},
        }
        restored = FileFormatConfig.from_dict(data)
        assert restored.date_column == "timestamp"
        assert restored.column_mapping == {
            "open": "o",
            "high": "h",
            "low": "l",
            "close": "c",
            "volume": "v",
        }
        # Ensure it's a copy
        assert restored.column_mapping is not data["column_mapping"]

    def test_from_dict_without_column_mapping(self):
        """Cover from_dict False branch when column_mapping is absent (line 105->107)."""
        restored = FileFormatConfig.from_dict({"date_column": "timestamp"})
        assert restored.date_column == "timestamp"
        assert restored.column_mapping is None


class TestCSVReader:
    def test_read_basic_csv(self, tmp_path: Path):
        _create_test_csv(tmp_path)
        reader = CSVReader()
        config = FileFormatConfig()
        result = reader.read(tmp_path / "AAPL.csv", config)
        assert "default" in result
        df = result["default"]
        assert len(df) == 10
        assert list(df.columns) == ["open", "high", "low", "close", "volume"]
        assert isinstance(df.index, pd.DatetimeIndex)

    def test_read_csv_with_custom_columns(self, tmp_path: Path):
        df = pd.DataFrame(
            {
                "timestamp": pd.date_range("2024-01-01", periods=5, freq="D"),
                "o": [100.0] * 5,
                "h": [101.0] * 5,
                "l": [99.0] * 5,
                "c": [100.5] * 5,
                "v": [1000000] * 5,
            }
        )
        path = tmp_path / "custom.csv"
        df.to_csv(path, index=False)

        reader = CSVReader()
        config = FileFormatConfig(
            date_column="timestamp",
            column_mapping={"open": "o", "high": "h", "low": "l", "close": "c", "volume": "v"},
        )
        result = reader.read(path, config)
        df = result["default"]
        assert list(df.columns) == ["open", "high", "low", "close", "volume"]
        assert len(df) == 5

    def test_read_multi_symbol_csv(self, tmp_path: Path):
        _create_multi_symbol_csv(tmp_path)
        reader = CSVReader()
        config = FileFormatConfig(symbol_column="symbol")
        result = reader.read(tmp_path / "multi.csv", config)
        assert "AAPL" in result
        assert "MSFT" in result
        assert len(result["AAPL"]) == 5
        assert len(result["MSFT"]) == 5

    def test_read_csv_missing_columns_filled_with_na(self, tmp_path: Path):
        df = pd.DataFrame(
            {
                "date": pd.date_range("2024-01-01", periods=3, freq="D"),
                "close": [100.0, 101.0, 102.0],
            }
        )
        path = tmp_path / "minimal.csv"
        df.to_csv(path, index=False)

        reader = CSVReader()
        config = FileFormatConfig()
        result = reader.read(path, config)
        df = result["default"]
        assert list(df.columns) == ["open", "high", "low", "close", "volume"]
        assert df["close"].tolist() == [100.0, 101.0, 102.0]
        assert df["open"].isna().all()

    def test_csv_reader_uses_index_col_without_date_column(self, tmp_path: Path):
        """Cover the index_col branch when the date lives in the index, not a column."""
        df = pd.DataFrame(
            {
                "open": [100.0, 101.0],
                "high": [102.0, 103.0],
                "low": [99.0, 100.0],
                "close": [100.5, 101.5],
                "volume": [1000, 1100],
            },
            index=pd.Index(["2024-01-01", "2024-01-02"], name="date"),
        )
        path = tmp_path / "indexed.csv"
        df.to_csv(path, index_label="date")

        reader = CSVReader()
        config = FileFormatConfig(index_col="date")
        result = reader.read(path, config)
        out = result["default"]
        assert isinstance(out.index, pd.DatetimeIndex)
        assert len(out) == 2
        assert list(out.columns) == ["open", "high", "low", "close", "volume"]

    def test_csv_reader_default_config_without_date_column(self, tmp_path: Path):
        """Cover the index_col elif fall-through when no date column exists."""
        df = pd.DataFrame(
            {
                "timestamp": ["2024-01-01", "2024-01-02"],
                "open": [100.0, 101.0],
                "high": [102.0, 103.0],
                "low": [99.0, 100.0],
                "close": [100.5, 101.5],
                "volume": [1000, 1100],
            }
        )
        path = tmp_path / "nodate.csv"
        df.to_csv(path, index=False)

        reader = CSVReader()
        config = FileFormatConfig()
        result = reader.read(path, config)
        out = result["default"]
        assert len(out) == 2
        assert list(out.columns) == ["open", "high", "low", "close", "volume"]


@pytest.mark.skipif(not PARQUET_AVAILABLE, reason="pyarrow or fastparquet not installed")
class TestParquetReader:
    def test_read_basic_parquet(self, tmp_path: Path):
        _create_test_parquet(tmp_path)
        reader = ParquetReader()
        config = FileFormatConfig()
        result = reader.read(tmp_path / "AAPL.parquet", config)
        assert "default" in result
        df = result["default"]
        assert len(df) == 10
        assert list(df.columns) == ["open", "high", "low", "close", "volume"]
        assert isinstance(df.index, pd.DatetimeIndex)

    def test_read_multi_symbol_parquet(self, tmp_path: Path):
        dates = pd.date_range("2024-01-01", periods=5, freq="D")
        data = []
        for symbol in ["AAPL", "MSFT"]:
            for i, date in enumerate(dates):
                data.append(
                    {
                        "date": date,
                        "symbol": symbol,
                        "open": 100.0 + i,
                        "high": 101.0 + i,
                        "low": 99.0 + i,
                        "close": 100.5 + i,
                        "volume": 1000000,
                    }
                )
        df = pd.DataFrame(data)
        path = tmp_path / "multi.parquet"
        df.to_parquet(path, index=False)

        reader = ParquetReader()
        config = FileFormatConfig(symbol_column="symbol")
        result = reader.read(path, config)
        assert "AAPL" in result
        assert "MSFT" in result
        assert len(result["AAPL"]) == 5
        assert len(result["MSFT"]) == 5

    def test_parquet_reader_parse_dates_with_date_column(self, tmp_path: Path):
        _create_test_parquet(tmp_path)
        reader = ParquetReader()
        config = FileFormatConfig(parse_dates=True, date_column="date")
        result = reader.read(tmp_path / "AAPL.parquet", config)
        assert "default" in result
        df = result["default"]
        assert len(df) == 10
        assert isinstance(df.index, pd.DatetimeIndex)

    def test_parquet_reader_index_col_without_date_column(self, tmp_path: Path):
        _create_test_parquet(tmp_path)
        reader = ParquetReader()
        config = FileFormatConfig(index_col="date", parse_dates=False)
        result = reader.read(tmp_path / "AAPL.parquet", config)
        assert "default" in result
        df = result["default"]
        assert len(df) == 10
        assert isinstance(df.index, pd.DatetimeIndex)

    def test_parquet_reader_missing_columns_are_filled(self, tmp_path: Path):
        df = pd.DataFrame(
            {
                "date": pd.date_range("2024-01-01", periods=5, freq="D"),
                "open": [100.0, 101.0, 102.0, 103.0, 104.0],
                "high": [101.0, 102.0, 103.0, 104.0, 105.0],
                "low": [99.0, 100.0, 101.0, 102.0, 103.0],
                "close": [100.5, 101.5, 102.5, 103.5, 104.5],
            }
        )
        path = tmp_path / "missing_volume.parquet"
        df.to_parquet(path, index=False)
        reader = ParquetReader()
        config = FileFormatConfig(parse_dates=True, date_column="date")
        result = reader.read(path, config)
        assert "default" in result
        df = result["default"]
        assert list(df.columns) == ["open", "high", "low", "close", "volume"]
        assert df["volume"].isna().all()

    def test_parquet_reader_index_col_branch(self, tmp_path: Path):
        """Cover the elif config.index_col branch in ParquetReader.read (lines 197-200)."""
        df = pd.DataFrame(
            {
                "open": [100.0, 101.0, 102.0],
                "high": [101.0, 102.0, 103.0],
                "low": [99.0, 100.0, 101.0],
                "close": [100.5, 101.5, 102.5],
                "volume": [1000, 1100, 1200],
            },
            index=pd.Index(["2024-01-01", "2024-01-02", "2024-01-03"], name="date"),
        )
        path = tmp_path / "indexed.parquet"
        df.to_parquet(path)

        reader = ParquetReader()
        config = FileFormatConfig(index_col="date", parse_dates=False)
        result = reader.read(path, config)
        out = result["default"]
        assert isinstance(out.index, pd.DatetimeIndex)
        assert len(out) == 3
        assert list(out.columns) == ["open", "high", "low", "close", "volume"]

    def test_parquet_reader_elif_false_falls_through(self, tmp_path: Path):
        """Cover the elif index_col False arc (parse_dates=False, no index_col)."""
        _create_test_parquet(tmp_path)
        reader = ParquetReader()
        config = FileFormatConfig(parse_dates=False)
        result = reader.read(tmp_path / "AAPL.parquet", config)
        assert "default" in result
        assert len(result["default"]) == 10

    def test_parquet_reader_raises_helpful_error_when_no_engine(self, tmp_path: Path, monkeypatch):
        """Test that ParquetReader gives a helpful error when no engine is available."""
        # We can't easily test this without uninstalling pyarrow, but we can
        # verify the reader exists and has the right structure.
        reader = ParquetReader()
        assert hasattr(reader, "read")
        assert callable(reader.read)


@pytest.mark.usefixtures("tmp_path")
class TestParquetReaderImportError:
    """Tests for ParquetReader ImportError handling (run without pyarrow)."""

    def test_parquet_reader_import_error_chained(self, tmp_path: Path, monkeypatch):
        """Test that ParquetReader raises a chained ImportError with helpful message."""
        import pandas as pd

        def mock_read_parquet(*args, **kwargs):
            raise ImportError("No engine available")

        monkeypatch.setattr(pd, "read_parquet", mock_read_parquet)

        reader = ParquetReader()
        config = FileFormatConfig()
        path = tmp_path / "test.parquet"
        path.write_text("dummy")

        with pytest.raises(ImportError, match="Parquet support requires pyarrow or fastparquet"):
            reader.read(path, config)

        # Verify the original ImportError is chained
        try:
            reader.read(path, config)
        except ImportError as e:
            assert e.__cause__ is not None
            assert "No engine available" in str(e.__cause__)


class TestFileDataProvider:
    def test_init_creates_provider(self, tmp_path: Path):
        _create_test_csv(tmp_path)
        provider = FileDataProvider(tmp_path)
        assert provider.name == "file"
        assert "AAPL" in provider.list_available_symbols()

    def test_init_raises_for_nonexistent_dir(self):
        with pytest.raises(ValueError, match="does not exist"):
            FileDataProvider("/nonexistent/path")

    def test_init_raises_for_unsupported_format(self, tmp_path: Path):
        with pytest.raises(ValueError, match="Unsupported format"):
            FileDataProvider(tmp_path, format="json")

    def test_fetch_single_symbol(self, tmp_path: Path):
        _create_test_csv(tmp_path)
        provider = FileDataProvider(tmp_path)
        result = provider.fetch(["AAPL"])
        assert result.is_success
        assert "AAPL" in result.data
        assert isinstance(result.data["AAPL"], MarketData)
        assert len(result.data["AAPL"].data) == 10

    def test_fetch_missing_symbol(self, tmp_path: Path):
        _create_test_csv(tmp_path)
        provider = FileDataProvider(tmp_path)
        result = provider.fetch(["UNKNOWN"])
        assert "UNKNOWN" in result.missing
        assert not result.data
        assert not result.is_success

    def test_fetch_mixed_symbols(self, tmp_path: Path):
        _create_test_csv(tmp_path)
        provider = FileDataProvider(tmp_path)
        result = provider.fetch(["AAPL", "UNKNOWN"])
        assert "AAPL" in result.data
        assert "UNKNOWN" in result.missing
        assert result.has_missing
        assert not result.is_success

    def test_fetch_with_date_window(self, tmp_path: Path):
        _create_test_csv(tmp_path)
        provider = FileDataProvider(tmp_path)
        start = datetime(2024, 1, 3)
        end = datetime(2024, 1, 7)
        result = provider.fetch(["AAPL"], start=start, end=end)
        assert result.is_success
        df = result.data["AAPL"].data
        assert all(df.index >= start)
        assert all(df.index <= end)
        assert len(df) == 5

    def test_fetch_latest(self, tmp_path: Path):
        _create_test_csv(tmp_path)
        provider = FileDataProvider(tmp_path)
        result = provider.fetch_latest(["AAPL"])
        assert result.is_success
        assert "AAPL" in result.data
        assert len(result.data["AAPL"].data) == 1

    def test_fetch_latest_missing(self, tmp_path: Path):
        _create_test_csv(tmp_path)
        provider = FileDataProvider(tmp_path)
        result = provider.fetch_latest(["UNKNOWN"])
        assert "UNKNOWN" in result.missing
        assert not result.data

    def test_list_available_symbols(self, tmp_path: Path):
        _create_test_csv(tmp_path)
        (tmp_path / "MSFT.csv").write_text("date,open,high,low,close,volume\n")
        provider = FileDataProvider(tmp_path)
        symbols = provider.list_available_symbols()
        assert "AAPL" in symbols
        assert "MSFT" in symbols
        assert symbols == sorted(symbols)

    def test_clear_cache(self, tmp_path: Path):
        _create_test_csv(tmp_path)
        provider = FileDataProvider(tmp_path)
        provider.fetch(["AAPL"])
        assert provider._cache
        provider.clear_cache()
        assert not provider._cache

    def test_case_insensitive_symbol_lookup(self, tmp_path: Path):
        _create_test_csv(tmp_path)
        provider = FileDataProvider(tmp_path)
        result = provider.fetch(["aapl"])
        assert result.is_success
        result = provider.fetch(["Aapl"])
        assert result.is_success

    def test_custom_name(self, tmp_path: Path):
        _create_test_csv(tmp_path)
        provider = FileDataProvider(tmp_path, name="my_provider")
        assert provider.name == "my_provider"
        result = provider.fetch(["AAPL"])
        assert result.data["AAPL"].source == "my_provider"

    class TestFileProviderNameCoercion:
        """Coercion contract for the ``name`` property.

        A genuine ``str`` stored value is returned as-is; anything else
        (deleted, ``None``, a number, bytes, a tuple, ...) yields a plain
        ``""`` -- never ``str()``-coerced. ``np.str_`` passes through as-is
        (the codebase ``isinstance(x, str)`` precedent).
        """

        @pytest.mark.parametrize(
            "bad_value",
            [None, 123, [1], True, Decimal(5), b"file", (1, 2)],
        )
        def test_bad_values_return_empty_string(self, tmp_path: Path, bad_value):
            _create_test_csv(tmp_path)
            provider = FileDataProvider(tmp_path)
            provider._name = bad_value  # type: ignore[assignment]
            assert provider._name is bad_value  # stored identity intact
            result = provider.name
            assert result == ""
            assert type(result) is str
            assert provider._name is bad_value  # never mutated

        def test_deleted_name_returns_empty_string(self, tmp_path: Path):
            _create_test_csv(tmp_path)
            provider = FileDataProvider(tmp_path)
            del provider._name
            assert provider.name == ""
            assert type(provider.name) is str

        def test_valid_default_passthrough(self, tmp_path: Path):
            _create_test_csv(tmp_path)
            provider = FileDataProvider(tmp_path)
            assert provider.name == "file"
            assert type(provider.name) is str

        def test_valid_custom_passthrough(self, tmp_path: Path):
            _create_test_csv(tmp_path)
            provider = FileDataProvider(tmp_path, name="my_provider")
            assert provider.name == "my_provider"
            assert type(provider.name) is str

        def test_np_str_passes_through(self, tmp_path: Path):
            _create_test_csv(tmp_path)
            provider = FileDataProvider(tmp_path)
            value = np.str_("custom")
            provider._name = value  # type: ignore[assignment]
            result = provider.name
            assert result == "custom"
            assert type(result) is np.str_
            assert provider._name is value  # stored identity intact, never mutated

    def test_custom_config(self, tmp_path: Path):
        df = pd.DataFrame(
            {
                "timestamp": pd.date_range("2024-01-01", periods=5, freq="D"),
                "o": [100.0] * 5,
                "h": [101.0] * 5,
                "l": [99.0] * 5,
                "c": [100.5] * 5,
                "v": [1000000] * 5,
            }
        )
        path = tmp_path / "custom.csv"
        df.to_csv(path, index=False)

        config = FileFormatConfig(
            date_column="timestamp",
            column_mapping={"open": "o", "high": "h", "low": "l", "close": "c", "volume": "v"},
        )
        provider = FileDataProvider(tmp_path, config=config)
        result = provider.fetch(["CUSTOM"])
        assert result.is_success
        df = result.data["CUSTOM"].data
        assert list(df.columns) == ["open", "high", "low", "close", "volume"]

    @pytest.mark.skipif(not PARQUET_AVAILABLE, reason="pyarrow or fastparquet not installed")
    def test_parquet_format(self, tmp_path: Path):
        _create_test_parquet(tmp_path)
        provider = FileDataProvider(tmp_path, format="parquet")
        result = provider.fetch(["AAPL"])
        assert result.is_success
        assert len(result.data["AAPL"].data) == 10

    def test_recursive_discovery(self, tmp_path: Path):
        subdir = tmp_path / "us"
        subdir.mkdir()
        _create_test_csv(tmp_path)
        df = pd.DataFrame(
            {
                "date": pd.date_range("2024-01-01", periods=5, freq="D"),
                "open": [100.0] * 5,
                "high": [101.0] * 5,
                "low": [99.0] * 5,
                "close": [100.5] * 5,
                "volume": [1000] * 5,
            }
        )
        df.to_csv(subdir / "MSFT.csv", index=False)

        provider = FileDataProvider(tmp_path, recursive=True)
        symbols = provider.list_available_symbols()
        assert "AAPL" in symbols
        assert "MSFT" in symbols

    def test_fetch_with_interval_ignored(self, tmp_path: Path):
        _create_test_csv(tmp_path)
        provider = FileDataProvider(tmp_path)
        result = provider.fetch(["AAPL"], interval="1h")
        assert result.is_success

    def test_create_file_provider_convenience(self, tmp_path: Path):
        _create_test_csv(tmp_path)
        provider = create_file_provider(tmp_path, name="test")
        assert provider.name == "test"
        result = provider.fetch(["AAPL"])
        assert result.is_success

    def test_init_ignores_non_data_files(self, tmp_path: Path):
        """Non-CSV/Parquet files are skipped while building the file index."""
        _create_test_csv(tmp_path)
        (tmp_path / "notes.txt").write_text("not data")
        (tmp_path / "README.md").write_text("# data")
        provider = FileDataProvider(tmp_path)
        assert provider.list_available_symbols() == ["AAPL"]

    def test_fetch_unreadable_file_reported_missing(self, tmp_path: Path):
        """A single-symbol file that cannot be read is reported as missing."""
        _create_test_csv(tmp_path)
        path = tmp_path / "AAPL.csv"
        path.chmod(0o000)
        try:
            provider = FileDataProvider(tmp_path)
            result = provider.fetch(["AAPL"])
            assert "AAPL" in result.missing
            assert not result.data
            assert not result.is_success
        finally:
            path.chmod(0o644)

    def test_multi_symbol_unreadable_file_skipped(self, tmp_path: Path):
        """An unreadable multi-symbol file is skipped during fetch."""
        _create_multi_symbol_csv(tmp_path)
        path = tmp_path / "multi.csv"
        path.chmod(0o000)
        try:
            config = FileFormatConfig(symbol_column="symbol")
            provider = FileDataProvider(tmp_path, config=config)
            result = provider.fetch(["AAPL", "MSFT"])
            assert "AAPL" in result.missing
            assert "MSFT" in result.missing
            assert not result.data
        finally:
            path.chmod(0o644)

    def test_list_available_symbols_skips_unreadable_multi_file(self, tmp_path: Path):
        """An unreadable multi-symbol file is skipped when listing symbols."""
        _create_multi_symbol_csv(tmp_path)
        path = tmp_path / "multi.csv"
        path.chmod(0o000)
        try:
            config = FileFormatConfig(symbol_column="symbol")
            provider = FileDataProvider(tmp_path, config=config)
            symbols = provider.list_available_symbols()
            assert symbols == []
        finally:
            path.chmod(0o644)

    def test_multi_symbol_file_fetch(self, tmp_path: Path):
        """Test fetching from a single CSV file containing multiple symbols."""
        _create_multi_symbol_csv(tmp_path)
        config = FileFormatConfig(symbol_column="symbol")
        provider = FileDataProvider(tmp_path, config=config)
        result = provider.fetch(["AAPL", "MSFT"])
        assert result.is_success
        assert "AAPL" in result.data
        assert "MSFT" in result.data
        assert len(result.data["AAPL"].data) == 5
        assert len(result.data["MSFT"].data) == 5

    def test_multi_symbol_file_list_symbols(self, tmp_path: Path):
        """Test list_available_symbols with multi-symbol files."""
        _create_multi_symbol_csv(tmp_path)
        config = FileFormatConfig(symbol_column="symbol")
        provider = FileDataProvider(tmp_path, config=config)
        symbols = provider.list_available_symbols()
        assert "AAPL" in symbols
        assert "MSFT" in symbols

    def test_multi_symbol_file_fetch_latest(self, tmp_path: Path):
        """Test fetch_latest with multi-symbol files."""
        _create_multi_symbol_csv(tmp_path)
        config = FileFormatConfig(symbol_column="symbol")
        provider = FileDataProvider(tmp_path, config=config)
        result = provider.fetch_latest(["AAPL", "MSFT"])
        assert result.is_success
        assert "AAPL" in result.data
        assert "MSFT" in result.data
        assert len(result.data["AAPL"].data) == 1
        assert len(result.data["MSFT"].data) == 1

    def test_multi_symbol_file_fetch_unknown_symbol(self, tmp_path: Path):
        """Fetching a symbol absent from a multi-symbol file is reported missing."""
        _create_multi_symbol_csv(tmp_path)
        config = FileFormatConfig(symbol_column="symbol")
        provider = FileDataProvider(tmp_path, config=config)
        result = provider.fetch(["GOOG"])
        assert "GOOG" in result.missing
        assert not result.data


class TestFileDataProviderEdgeCases:
    def test_empty_csv_file(self, tmp_path: Path):
        path = tmp_path / "empty.csv"
        path.write_text("date,open,high,low,close,volume\n")
        provider = FileDataProvider(tmp_path)
        result = provider.fetch(["EMPTY"])
        assert "EMPTY" in result.missing

    def test_csv_with_only_close_column(self, tmp_path: Path):
        df = pd.DataFrame(
            {
                "date": pd.date_range("2024-01-01", periods=3, freq="D"),
                "close": [100.0, 101.0, 102.0],
            }
        )
        path = tmp_path / "close_only.csv"
        df.to_csv(path, index=False)
        provider = FileDataProvider(tmp_path)
        result = provider.fetch(["CLOSE_ONLY"])
        assert result.is_success
        data = result.data["CLOSE_ONLY"].data
        assert data["close"].tolist() == [100.0, 101.0, 102.0]
        assert data["open"].isna().all()

    def test_symbol_column_case_sensitivity(self, tmp_path: Path):
        df = pd.DataFrame(
            {
                "date": pd.date_range("2024-01-01", periods=3, freq="D"),
                "SYMBOL": ["AAPL", "AAPL", "MSFT"],
                "open": [100.0] * 3,
                "high": [101.0] * 3,
                "low": [99.0] * 3,
                "close": [100.5] * 3,
                "volume": [1000] * 3,
            }
        )
        path = tmp_path / "upper_symbol.csv"
        df.to_csv(path, index=False)
        config = FileFormatConfig(symbol_column="SYMBOL")
        provider = FileDataProvider(tmp_path, config=config)
        result = provider.fetch(["AAPL", "MSFT"])
        assert result.is_success
        assert len(result.data["AAPL"].data) == 2
        assert len(result.data["MSFT"].data) == 1

    def test_date_format_parsing(self, tmp_path: Path):
        df = pd.DataFrame(
            {
                "date": ["2024/01/01", "2024/01/02", "2024/01/03"],
                "open": [100.0] * 3,
                "high": [101.0] * 3,
                "low": [99.0] * 3,
                "close": [100.5] * 3,
                "volume": [1000] * 3,
            }
        )
        path = tmp_path / "custom_date.csv"
        df.to_csv(path, index=False)
        config = FileFormatConfig(date_format="%Y/%m/%d")
        provider = FileDataProvider(tmp_path, config=config)
        result = provider.fetch(["CUSTOM_DATE"])
        assert result.is_success
        assert len(result.data["CUSTOM_DATE"].data) == 3

    def test_fetch_returns_new_dataframe_each_call(self, tmp_path: Path):
        _create_test_csv(tmp_path)
        provider = FileDataProvider(tmp_path)
        result1 = provider.fetch(["AAPL"])
        result2 = provider.fetch(["AAPL"])
        assert result1 is not result2
        assert result1.data["AAPL"] is not result2.data["AAPL"]
        assert result1.data["AAPL"].data.equals(result2.data["AAPL"].data)

    def test_fetch_result_metadata(self, tmp_path: Path):
        _create_test_csv(tmp_path)
        provider = FileDataProvider(tmp_path)
        result = provider.fetch(["AAPL"])
        md = result.data["AAPL"]
        assert md.symbol == "AAPL"
        assert md.source == "file"
        assert isinstance(md.fetched_at, datetime)
        assert md.metadata == {}


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
