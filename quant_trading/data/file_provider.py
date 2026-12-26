"""File-based data provider for local OHLCV data.

This module provides :class:`FileDataProvider` which reads market data from
CSV or Parquet files on the local filesystem. It is useful for backtesting
with custom datasets, CSV exports from other platforms, or when API access
is unavailable.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar, cast

import pandas as pd

from quant_trading.data.providers import DataProvider, FetchResult, MarketData


@dataclass
class FileFormatConfig:
    """Configuration for parsing a specific file format.

    Attributes:
        date_column: Name of the column containing timestamps. Defaults to "date".
        date_format: Optional strptime format string for parsing dates.
            If None, pandas will infer the format.
        symbol_column: Optional name of the column containing the symbol.
            If provided, a single file can contain multiple symbols.
        column_mapping: Mapping from standard OHLCV column names to
            the actual column names in the file. Keys are standard names
            (open, high, low, close, volume), values are file column names.
        index_col: Column to use as the DataFrame index. If None, the
            date_column will be parsed and set as a DatetimeIndex.
        parse_dates: Whether to parse the date_column as datetime.
            Defaults to True.
    """

    date_column: str = "date"
    date_format: str | None = None
    symbol_column: str | None = None
    column_mapping: dict[str, str] | None = None
    index_col: str | int | None = None
    parse_dates: bool = True

    def to_dict(self) -> dict[str, Any]:
        """Serialize this file-format configuration to a plain dictionary.

        ``column_mapping`` is copied so the returned dictionary shares no
        mutable state with the configuration.

        Returns:
            Dictionary with keys ``date_column``, ``date_format``,
            ``symbol_column``, ``column_mapping``, ``index_col``, and
            ``parse_dates``.

        Examples:
            >>> from quant_trading.data.file_provider import FileFormatConfig
            >>> config = FileFormatConfig(date_column="timestamp", parse_dates=False)
            >>> d = config.to_dict()
            >>> d["date_column"], d["parse_dates"]
            ('timestamp', False)
            >>> d["column_mapping"] is None
            True

        """
        return {
            "date_column": self.date_column,
            "date_format": self.date_format,
            "symbol_column": self.symbol_column,
            "column_mapping": (
                dict(self.column_mapping) if self.column_mapping is not None else None
            ),
            "index_col": self.index_col,
            "parse_dates": self.parse_dates,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FileFormatConfig:
        """Deserialize a file-format configuration from a dictionary.

        Missing keys fall back to the class defaults and extra keys are ignored.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`FileFormatConfig`.

        Examples:
            >>> from quant_trading.data.file_provider import FileFormatConfig
            >>> restored = FileFormatConfig.from_dict(
            ...     {"date_column": "timestamp", "parse_dates": False}
            ... )
            >>> restored.date_column, restored.parse_dates
            ('timestamp', False)
            >>> defaults = FileFormatConfig.from_dict({})
            >>> defaults.date_column, defaults.parse_dates
            ('date', True)

        """
        column_mapping = data.get("column_mapping")
        if column_mapping is not None:
            column_mapping = dict(column_mapping)
        return cls(
            date_column=data.get("date_column", "date"),
            date_format=data.get("date_format"),
            symbol_column=data.get("symbol_column"),
            column_mapping=column_mapping,
            index_col=data.get("index_col"),
            parse_dates=data.get("parse_dates", True),
        )


class FileReader(ABC):
    """Abstract base class for file format readers."""

    @abstractmethod
    def read(self, path: Path, config: FileFormatConfig) -> dict[str, pd.DataFrame]:
        """Read and parse a file into symbol-keyed DataFrames.

        Args:
            path: Path to the data file.
            config: Parsing configuration.

        Returns:
            Dictionary mapping symbol to OHLCV DataFrame with DatetimeIndex.

        Examples:
            Subclasses parse ``path`` using ``config`` and return a
            symbol-keyed dictionary of OHLCV DataFrames.
        """
        ...


class CSVReader(FileReader):
    """Reader for CSV files."""

    def read(self, path: Path, config: FileFormatConfig) -> dict[str, pd.DataFrame]:
        df = pd.read_csv(
            path,
            parse_dates=config.parse_dates,
            date_format=config.date_format,
            index_col=config.index_col,
        )

        if config.parse_dates and config.date_column in df.columns:
            df[config.date_column] = pd.to_datetime(
                df[config.date_column], format=config.date_format
            )
            df = df.set_index(config.date_column)
        elif config.index_col is not None:
            df.index = pd.to_datetime(df.index, format=config.date_format)

        return self._split_by_symbol(df, config)

    def _split_by_symbol(
        self, df: pd.DataFrame, config: FileFormatConfig
    ) -> dict[str, pd.DataFrame]:
        if config.symbol_column and config.symbol_column in df.columns:
            result = {}
            for symbol, group in df.groupby(config.symbol_column):
                result[str(symbol).upper()] = self._standardize_columns(group, config)
            return result
        return {"default": self._standardize_columns(df, config)}

    def _standardize_columns(self, df: pd.DataFrame, config: FileFormatConfig) -> pd.DataFrame:
        mapping = config.column_mapping or {}
        rename_map = {v: k for k, v in mapping.items()}
        df = df.rename(columns=rename_map)
        expected: list[str] = ["open", "high", "low", "close", "volume"]
        for col in expected:
            if col not in df.columns:
                df[col] = pd.NA
        return cast(pd.DataFrame, df.loc[:, expected])


class ParquetReader(FileReader):
    """Reader for Parquet files."""

    def read(self, path: Path, config: FileFormatConfig) -> dict[str, pd.DataFrame]:
        try:
            df = pd.read_parquet(path)
        except ImportError as err:
            raise ImportError(
                "Parquet support requires pyarrow or fastparquet. "
                "Install with: pip install pyarrow"
            ) from err

        if config.parse_dates and config.date_column in df.columns:
            df[config.date_column] = pd.to_datetime(
                df[config.date_column], format=config.date_format
            )
            df = df.set_index(config.date_column)
        elif config.index_col is not None:
            df.index = pd.to_datetime(df.index, format=config.date_format)

        return self._split_by_symbol(df, config)

    def _split_by_symbol(
        self, df: pd.DataFrame, config: FileFormatConfig
    ) -> dict[str, pd.DataFrame]:
        if config.symbol_column and config.symbol_column in df.columns:
            result = {}
            for symbol, group in df.groupby(config.symbol_column):
                result[str(symbol).upper()] = self._standardize_columns(group, config)
            return result
        return {"default": self._standardize_columns(df, config)}

    def _standardize_columns(self, df: pd.DataFrame, config: FileFormatConfig) -> pd.DataFrame:
        mapping = config.column_mapping or {}
        rename_map = {v: k for k, v in mapping.items()}
        df = df.rename(columns=rename_map)
        expected: list[str] = ["open", "high", "low", "close", "volume"]
        for col in expected:
            if col not in df.columns:
                df[col] = pd.NA
        return cast(pd.DataFrame, df.loc[:, expected])


class FileDataProvider(DataProvider):
    """Data provider reading OHLCV data from local files.

    Supports CSV and Parquet formats. Files can be organized as:
    - One file per symbol (e.g., ``data/AAPL.csv``, ``data/MSFT.csv``)
    - Single file with a symbol column (configured via ``symbol_column``)
    - Directory of files where filename (without extension) is the symbol

    Attributes:
        _data_dir: Root directory containing data files.
        _reader: Format-specific reader instance.
        _config: Parsing configuration.
        _cache: In-memory cache of loaded DataFrames keyed by symbol.
        _name: Provider identifier.
        _multi_symbol_mode: Whether files contain multiple symbols via symbol_column.
    """

    _READERS: ClassVar[dict[str, FileReader]] = {
        "csv": CSVReader(),
        "parquet": ParquetReader(),
    }

    def __init__(
        self,
        data_dir: str | Path,
        format: str = "csv",
        config: FileFormatConfig | None = None,
        name: str = "file",
        recursive: bool = False,
    ) -> None:
        """Initialize the file data provider.

        Args:
            data_dir: Directory containing data files.
            format: File format - "csv" or "parquet".
            config: Optional parsing configuration. Defaults to standard CSV format.
            name: Provider identifier. Defaults to "file".
            recursive: Whether to search subdirectories. Defaults to False.

        Raises:
            ValueError: If format is not supported or data_dir does not exist.

        Examples:
            >>> import tempfile
            >>> import pandas as pd
            >>> from quant_trading.data.file_provider import FileDataProvider, FileFormatConfig
            >>> with tempfile.TemporaryDirectory() as tmp:
            ...     df = pd.DataFrame({
            ...         "date": pd.date_range("2024-01-01", periods=5),
            ...         "open": [100.0]*5, "high": [101.0]*5,
            ...         "low": [99.0]*5, "close": [100.5]*5, "volume": [1000]*5
            ...     })
            ...     df.to_csv(f"{tmp}/AAPL.csv", index=False)
            ...     provider = FileDataProvider(tmp)
            ...     result = provider.fetch(["AAPL"])
            ...     result.is_success
            True
        """
        self._data_dir = Path(data_dir)
        if not self._data_dir.exists():
            raise ValueError(f"Data directory does not exist: {data_dir}")

        if format not in self._READERS:
            raise ValueError(
                f"Unsupported format: {format}. Supported: {list(self._READERS.keys())}"
            )

        self._reader = self._READERS[format]
        self._format = format
        self._config = config or FileFormatConfig()
        self._name = name
        self._recursive = recursive
        self._cache: dict[str, pd.DataFrame] = {}
        self._file_index: dict[str, Path] = {}
        self._multi_symbol_files: list[Path] = []
        self._build_file_index()

    def _build_file_index(self) -> None:
        """Scan the data directory and build a symbol-to-file mapping.

        Examples:
            Walks ``self._data_dir`` for ``.csv``/``.parquet`` files and maps
            each uppercased file stem to its path in ``self._file_index``.
        """
        pattern = "**/*" if self._recursive else "*"
        # Only index files that match this provider's declared format. Without
        # this filter, a mixed-format directory (e.g. AAPL.csv next to
        # AAPL.parquet) would let the last glob win and a parquet provider
        # silently read a CSV file (or vice versa), returning empty results.
        expected_suffix = f".{self._format}"
        for path in self._data_dir.glob(pattern):
            if not path.is_file():
                continue
            if path.suffix.lower() != expected_suffix:
                continue

            if self._config.symbol_column:
                # For multi-symbol files, we don't know symbols until we read the file.
                # Track these files separately.
                self._multi_symbol_files.append(path)
            else:
                # Single-symbol file: use filename stem as symbol.
                symbol = path.stem.upper()
                self._file_index[symbol] = path

    def _load_symbol(self, symbol: str) -> pd.DataFrame | None:
        """Load and parse data for a symbol, using cache.

        Args:
            symbol: Ticker to load; looked up case-insensitively.

        Examples:
            Returns the cached DataFrame for ``symbol``, or ``None`` when it
            is not present in any loaded file.
        """
        symbol_upper = symbol.upper()
        if symbol_upper in self._cache:
            return self._cache[symbol_upper]

        # First check single-symbol files
        path = self._file_index.get(symbol_upper)
        if path is not None:
            try:
                data = self._reader.read(path, self._config)
                if symbol_upper in data:
                    df = data[symbol_upper]
                elif "default" in data and len(data) == 1:
                    df = data["default"]
                else:
                    return None
                self._cache[symbol_upper] = df
                return df
            except (OSError, ValueError, KeyError, pd.errors.ParserError):
                # File reading/parsing errors: treat as missing symbol
                return None

        # Then check multi-symbol files
        for path in self._multi_symbol_files:
            try:
                data = self._reader.read(path, self._config)
                if symbol_upper in data:
                    df = data[symbol_upper]
                    self._cache[symbol_upper] = df
                    return df
            except (OSError, ValueError, KeyError, pd.errors.ParserError):
                # Skip files that can't be read
                continue

        return None

    @property
    def name(self) -> str:
        """Return the provider name.

        The stored identifier is returned as-is only when it is a genuine
        ``str``; anything else (deleted, ``None``, a number, bytes, a tuple,
        ...) yields a plain ``""`` -- no ``str()`` coercion of an invented
        identifier. ``np.str_`` values pass through as-is, mirroring the
        ``isinstance(x, str)`` precedent used elsewhere in the codebase
        (e.g. ``backtest/engine.py``, ``strategies/base.py``). Stored
        ``_name`` is never mutated.

        Examples:
            >>> import tempfile
            >>> import pandas as pd
            >>> from quant_trading.data.file_provider import FileDataProvider
            >>> with tempfile.TemporaryDirectory() as tmp:
            ...     df = pd.DataFrame({"date": pd.date_range("2024-01-01",
            ...                                      periods=1),
            ...                          "open": [100.0], "high": [101.0],
            ...                          "low": [99.0], "close": [100.5],
            ...                          "volume": [1000]})
            ...     df.to_csv(f"{tmp}/AAPL.csv", index=False)
            ...     provider = FileDataProvider(tmp)
            ...     provider._name = None  # type: ignore[assignment]
            ...     provider.name
            ''
        """
        stored = getattr(self, "_name", None)
        if isinstance(stored, str):
            return stored
        return ""

    def fetch(
        self,
        symbols: list[str],
        start: datetime | None = None,
        end: datetime | None = None,
        interval: str = "1d",
    ) -> FetchResult:
        """Fetch data for the requested symbols from local files.

        Args:
            symbols: Tickers to fetch.
            start: Optional inclusive start of the requested window.
            end: Optional inclusive end of the requested window.
            interval: Bar interval (currently only "1d" is supported).

        Returns:
            A :class:`FetchResult` with successful data and missing symbols.

        Examples:
            Returns per-symbol OHLCV data; symbols with no matching file are
            listed in the result's ``missing`` field.
        """
        result = FetchResult()
        for symbol in symbols:
            df = self._load_symbol(symbol)
            if df is not None:
                if start is not None:
                    df = df[df.index >= start]
                if end is not None:
                    df = df[df.index <= end]
                if not df.empty:
                    result.data[symbol] = MarketData(
                        symbol=symbol,
                        data=df,
                        source=self.name,
                        fetched_at=datetime.now(),
                    )
                else:
                    result.missing.append(symbol)
            else:
                result.missing.append(symbol)
        return result

    def fetch_latest(self, symbols: list[str]) -> FetchResult:
        """Fetch the latest available data for the requested symbols.

        Args:
            symbols: Tickers to fetch.

        Returns:
            A :class:`FetchResult` with the most recent row for each symbol.

        Examples:
            Returns the most recent row for each requested symbol.
        """
        result = FetchResult()
        for symbol in symbols:
            df = self._load_symbol(symbol)
            if df is not None and not df.empty:
                latest = df.iloc[[-1]]
                result.data[symbol] = MarketData(
                    symbol=symbol,
                    data=latest,
                    source=self.name,
                    fetched_at=datetime.now(),
                )
            else:
                result.missing.append(symbol)
        return result

    def list_available_symbols(self) -> list[str]:
        """Return a sorted list of symbols available in the data directory.

        For multi-symbol files, this requires reading all files to extract symbols.

        Returns:
            List of symbol names.

        Examples:
            Returns the uppercased, sorted set of symbols discovered on disk.
        """
        symbols = set(self._file_index.keys())

        # For multi-symbol files, we need to read them to get the symbols.
        # We do this lazily and cache the results.
        for path in self._multi_symbol_files:
            try:
                data = self._reader.read(path, self._config)
                symbols.update(k.upper() for k in data if k != "default")
            except (OSError, ValueError, KeyError, pd.errors.ParserError):
                # Skip files that can't be read
                continue

        return sorted(symbols)

    def clear_cache(self) -> None:
        """Clear the in-memory DataFrame cache.

        Examples:
            Drops all symbol DataFrames held in ``self._cache``.
        """
        self._cache.clear()


def create_file_provider(
    data_dir: str | Path,
    format: str = "csv",
    config: FileFormatConfig | None = None,
    name: str = "file",
    recursive: bool = False,
) -> FileDataProvider:
    """Convenience function to create a :class:`FileDataProvider`.

    Args:
        data_dir: Directory containing data files.
        format: File format - "csv" or "parquet".
        config: Optional parsing configuration.
        name: Provider identifier.
        recursive: Whether to search subdirectories.

    Returns:
        A configured :class:`FileDataProvider` instance.

    Examples:
        >>> from quant_trading.data.file_provider import create_file_provider
        >>> import tempfile
        >>> with tempfile.TemporaryDirectory() as tmp:
        ...     provider = create_file_provider(tmp)
        ...     provider.name
        'file'
    """
    return FileDataProvider(data_dir, format, config, name, recursive)


__all__ = [
    "CSVReader",
    "FileDataProvider",
    "FileFormatConfig",
    "FileReader",
    "ParquetReader",
    "create_file_provider",
]
