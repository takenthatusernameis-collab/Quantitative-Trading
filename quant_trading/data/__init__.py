"""Data module for fetching and processing market data."""

from .file_provider import FileDataProvider, FileFormatConfig, create_file_provider
from .finnhub_provider import FinnhubProvider, create_finnhub_provider
from .polygon_provider import PolygonProvider, create_polygon_provider
from .providers import (
    DataManager,
    DataProvider,
    FetchResult,
    MarketData,
    create_data_manager_from_config,
)
from .synthetic import SyntheticDataProvider, create_synthetic_data, create_synthetic_provider
from .tiingo_provider import TiingoProvider, create_tiingo_provider
from .yfinance_provider import (
    AlphaVantageProvider,
    YFinanceProvider,
    create_alphavantage_provider,
    create_yfinance_provider,
)

__all__ = [
    "AlphaVantageProvider",
    "DataManager",
    "DataProvider",
    "FetchResult",
    "FileDataProvider",
    "FileFormatConfig",
    "FinnhubProvider",
    "MarketData",
    "PolygonProvider",
    "SyntheticDataProvider",
    "TiingoProvider",
    "YFinanceProvider",
    "create_alphavantage_provider",
    "create_data_manager_from_config",
    "create_file_provider",
    "create_finnhub_provider",
    "create_polygon_provider",
    "create_synthetic_data",
    "create_synthetic_provider",
    "create_tiingo_provider",
    "create_yfinance_provider",
]
