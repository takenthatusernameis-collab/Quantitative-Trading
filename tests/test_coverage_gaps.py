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
  branches of ``RegimeResult.to_dict``;
* backtest/trade_analysis.py:304 -- the unknown-key ``numbers.Integral`` branch
  of ``_plain_symbol_value``;
* backtest/trade_analysis.py:308 -- the fall-through ``return None`` branch of
  ``_plain_symbol_value`` for unsupported (non-Real) values;
* backtest/trade_analysis.py:341-342 -- the non-mapping inner value branch of
  ``_plain_symbol_stats``;
* risk/manager.py:585 -- the ``_safe`` sequence-cycle branch of
  ``PortfolioRisk.to_dict``;
* data/finnhub_provider.py:401 -- the empty-DataFrame branch of
  ``_parse_candle_response``;
* data/polygon_provider.py:415 -- the empty-DataFrame branch of
  ``_parse_aggregates_response``;
* backtest/analysis.py:277, :283, :286 -- the ``_safe`` mapping-cycle,
  sequence-cycle, and fall-through branches;
* backtest/analysis.py:694, :697-698, :699 -- the ``to_dict`` segment branches
  (non-callable, raising, and non-dict results);
* backtest/engine.py:1115 -- the ``_safe`` sequence-cycle branch of
  ``BacktestResult.to_dict``;
* backtest/engine.py:93-117 -- ``_coerce_finite_float``: the bool/non-Real
  rejection branch, the finite Real conversion, the OverflowError handler,
  and the final non-finite rejection;
* backtest/engine.py:132-160 -- ``_iso``: the non-datetime rejection, the
  isoformat-raises branch, the non-str isoformat-result branch, and the
  datetime passthrough;
* backtest/engine.py:169-201 -- ``_plain_signal_strength``: finite strengths
  (including integral Floats/Fractions) and the unusable-strength fallback
  (bool, np.bool_, non-Real, non-finite, oversized);
* backtest/engine.py:1094-1117 -- ``_safe``: the bool/Integral/non-Real/
  non-str-key/mapping-cycle branches reachable through an analysis
  ``to_dict`` mapping;
* backtest/engine.py:1120-1135 -- ``_plain_int``: the bool/Integral
  finite/non-integral/non-coercible branches behind ``total_trades``;
* backtest/engine.py:1238-1252 -- the ``_finite`` copy inside
  ``BacktestResult.from_dict``: the bool rejection, OverflowError, non-finite,
  and non-Real conversion branches;
* backtest/engine.py:1813 -- the ``price``-is-``None`` path of
  ``_process_signal``;
* monte_carlo/simulator.py:276, :282, :285 -- the ``_safe`` mapping-cycle,
  sequence-cycle, and fall-through branches;
* monte_carlo/simulator.py:314-315 -- the ``_iso`` isoformat-raises branch;
* monte_carlo/simulator.py:346-347, :349 -- the ``_serialized_metrics``
  to_dict-raises and non-dict-result branches;
* monte_carlo/simulator.py:1208-1209 -- the ``periods_per_year < 1`` validation
  error branch for non-int Real values (e.g. ``0.5``);
* strategies/base.py:649, :657 -- the ``get_parameters`` matching-attribute
  sync and no-matching-attribute fall-through branches.
* strategies/base.py:723 -- the ``set_parameter`` int-sync branch that writes a
  coerced integer attribute back into the parameters dict;
* utils/formatting.py:50-51 -- the ``_finite`` OverflowError branch for an
  oversized Real whose ``math.isfinite`` raises.
* utils/formatting.py:84-87 -- the ``format_currency`` body (sign computation,
  thousands-separator formatting, currency prefix);
* utils/formatting.py:114-115 -- the ``format_percent`` body (ratio-to-percent
  computation ``value * 100`` with decimals formatting);
* utils/formatting.py:142-143 -- the ``format_number`` body (_finite
  sanitization plus thousands-separator formatting);
* utils/formatting.py:174-175 -- the ``format_basis_points`` body (_finite
  sanitization plus ``bps / 10000 * 100`` computation);
* utils/formatting.py:211-226 -- the ``format_shares`` body (_finite
  sanitization plus whole-vs-fractional formatting);
* utils/formatting.py:258-289 -- the ``format_duration_days`` body (_finite
  sanitization plus the day/week/month/year branching);
* backtest/report.py:76-77 -- the same ``_finite`` OverflowError branch
  (duplicate of formatting.py) in the report module's local helper.
* risk/limits.py:66-67 -- the same ``_finite`` OverflowError branch (duplicate
  of formatting.py/report.py) in the limits module's local helper.
* risk/limits.py:65 -- the ``math.isfinite(value)`` true-branch return inside
  the ``try`` in ``_finite`` (risk/limits.py), reached by a finite oversized
  Real such as ``1e308``;
* risk/limits.py:68-72 -- the non-finite and unconvertible fallback path
  in ``_finite`` after the inner ``try`` (duplicate of the
  formatting/report helpers), reached by ``float("inf")``, ``float("nan")``,
  a non-Real string such as ``"nan"``, or a value whose ``float()`` raises
  (e.g. ``object()``); the ``float(value)`` conversion and the final
  ``result if math.isfinite(result) else default`` (and its
  ``TypeError``/``ValueError``/``OverflowError`` handler) all execute.
* risk/limits.py:61 -- the bool reject branch (``_finite(True/False)`` /
  ``np.bool_``), reached before the Real/isfinite checks in ``_finite``
  because bool is a subclass of int and must not coerce to 1.0/0.0.
* risk/limits.py:103-109 -- the ``_coerce_finite_float`` strict contract:
  the bool/non-Real rejection branch (``isinstance(value, (bool, np.bool_)) or
  not isinstance(value, numbers.Real)`` returns ``None``), the
  ``float(value)`` conversion with its ``OverflowError`` handler, and the
  final ``result if math.isfinite(result) else None`` check; reached by bools
  (``True``/``False``/``np.bool_``) and non-Real values such as ``"nan"`` and
  ``None`` for the rejection branch, a finite Real (``1.5``) and a non-finite
  Real (``float("nan")``/``float("inf")``) for the conversion/finiteness
  checks, and ``10**400`` for the ``OverflowError`` handler;
* risk/limits.py:141 -- the bool/non-Real rejection branch of
  ``_validate_init_param`` raises ``ValueError`` (reached by ``True``,
  ``"1.0"``, ...);
* risk/limits.py:144-145 -- the ``OverflowError`` handler in
  ``_validate_init_param`` (reached by an oversized int such as ``10**400``
  whose ``math.isfinite`` raises);
* risk/limits.py:147 -- the final ``raise ValueError`` in
  ``_validate_init_param`` for non-finite values and predicate failures
  (reached by ``float("inf")`` and by a predicate that returns ``False``);
* risk/limits.py:177-183 -- the ``_iso`` non-datetime rejection,
  isoformat-raises, and non-str-return branches (reached by ``_iso("2024-01-15")``
  / ``_iso(42)`` for the ``None`` return, by a ``datetime`` subclass whose
  ``isoformat()`` raises for lines 179-182, and by a ``datetime`` subclass whose
  ``isoformat()`` returns a non-``str`` for line 183);
* risk/limits.py:205-214 -- the ``_coerce_datetime`` paths: the ``None`` early
  return (line 206), the ``datetime`` passthrough (lines 207-208), the ISO-8601
  string parse (lines 209-211), the unparseable-string handler returning
  ``None`` (lines 212-213), and the non-string/non-datetime fallback return
  (line 214); reached by ``_coerce_datetime(None)`` and by a datetime passed
  through, by ``_coerce_datetime("2024-01-15T12:30:45")``, by
  ``_coerce_datetime("not-a-date")``, and by ``_coerce_datetime(object())``.
* risk/limits.py:245 -- the ``return abs(position.market_value)`` in
  ``gross_exposure``, reached by a long and a short ``Position``.
* risk/limits.py:341 -- the ``return {...}`` body of ``PositionLimit.to_dict``,
  reached by calling ``to_dict()`` on a ``PositionLimit``;
* risk/limits.py:374-376 -- the ``from_dict`` known-fields filter and
  constructor call, reached by deserializing a partial dictionary.
* risk/limits.py:400-419 -- the ``PositionLimit.check`` body: the empty-list
  initialization, the zero-quantity early return, the coerced portfolio value
  and position percentage computation, the max-size and max-value violation
  branches, and the final return; reached by a flat position, by a position
  exceeding both limits, by a non-finite portfolio value (percentage falls
  back to 0), and by an in-limit position.
* risk/limits.py:538-542 -- the ``max_positions`` integer validation in
  ``PortfolioLimit.__post_init__``: the ``isinstance`` check, the
  fractional-rejection ``raise``, and the ``int()`` coercion; reached by an
  integral float ``max_positions`` (coerced to ``int``) and by a fractional
  ``max_positions`` (raises ``ValueError``).
 * risk/limits.py:584 -- the ``return {...}`` body of ``PortfolioLimit.to_dict``,
   reached by calling ``to_dict()`` on a ``PortfolioLimit``;
 * risk/limits.py:621-623 -- the ``from_dict`` body of ``PortfolioLimit``
   (``known``, ``init_kwargs``, ``return cls(**init_kwargs)``), reached by
   deserializing a (partial) dictionary;
 * risk/limits.py:651-659 -- the ``position_risk`` body (quantity read,
    zero-quantity early return, basis selection, non-finite/non-positive basis
    guard, and risk computation), reached by calling ``position_risk`` on a
    normal, flat, and basis-invalid ``Position``;
 * risk/limits.py:679 -- the ``portfolio_risk`` body (sum of per-position risks
   over all positions), reached by calling ``portfolio_risk`` on a dict of
   positions;
 * risk/limits.py:705-708 -- the ``portfolio_risk_pct`` body (coerce portfolio
    value, non-positive/non-finite guard returning 0.0, and the risk-to-value
    division), reached by calling ``portfolio_risk_pct`` on a dict of positions
    with a positive finite value, and by calling it with non-positive and
    non-finite values;
 * risk/limits.py:737-741 -- the ``leverage`` body (coerce portfolio value,
     non-positive/non-finite guard returning 0.0, and the gross-exposure-to-value
     division), reached by calling ``leverage`` on a dict of positions with a
     positive finite value, and by calling it with non-positive and non-finite
     values;
 * risk/limits.py:776-824 -- the ``PortfolioLimit.check`` body (violation list
     initialization, portfolio value/peak coercion, the max-positions count
     check, the per-position size check with the non-coercible-value fallback,
     the drawdown check, the portfolio-risk check, the leverage check, and the
     final return), reached by calling ``check`` with empty positions, with too
     many positions, with an oversized position, with a drawdown beyond the
     limit, with portfolio risk above the limit, and with leverage above the
     limit;
 * risk/limits.py:867 -- the ``return {...}`` body of ``CheckResult.to_dict``;
 * risk/limits.py:900-908 -- the ``CheckResult.from_dict`` body (coerced timestamp,
   epoch fallback, ``passed`` bool TypeError, constructor call);
 * risk/limits.py:950-951 -- the ``CheckResult.add_violation`` body;
* portfolio/mean_variance.py:299 -- the ``continue`` branch in ``_matrices`` when
  a covariance row symbol is not in the expected returns index;
* portfolio/mean_variance.py:302->301 -- the skipped assignment branch in
  ``_matrices`` when a covariance column symbol is not in the expected returns
  index;
* portfolio/mean_variance.py:335 -- the ``target_return`` branch of
  ``_objective`` that returns portfolio variance directly;
"""

import logging
from datetime import date, datetime, timezone
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from quant_trading.backtest.engine import BacktestConfig, BacktestEngine, BacktestResult, Trade
from quant_trading.backtest.engine import _coerce_finite_float as _coerce_finite_float_engine
from quant_trading.backtest.engine import _iso as _iso_engine
from quant_trading.backtest.engine import _plain_signal_strength as _plain_signal_strength_engine
from quant_trading.backtest.report import _finite as _finite_report
from quant_trading.backtest.trade_analysis import _plain_symbol_stats, _plain_symbol_value
from quant_trading.data.file_provider import (
    FileDataProvider,
    FileFormatConfig,
    FileReader,
    ParquetReader,
)
from quant_trading.data.finnhub_provider import FinnhubProvider
from quant_trading.data.polygon_provider import PolygonProvider
from quant_trading.data.providers import FetchResult, MarketData, _latest_only
from quant_trading.data.tiingo_provider import TiingoProvider
from quant_trading.optimization.bayesian import _convert_to_native
from quant_trading.optimization.sensitivity import _finite as _finite_sensitivity
from quant_trading.optimization.sensitivity import generate_sensitivity_report_html
from quant_trading.portfolio.mean_variance import MeanVarianceOptimizer, MeanVarianceResult
from quant_trading.regime.detector import RegimeResult, _plain_int
from quant_trading.regime.detector import _coerce_finite_float as _coerce_finite_float_detector
from quant_trading.regime.detector import _finite as _finite_detector
from quant_trading.regime.detector import _safe as _safe_detector
from quant_trading.risk.limits import (
    _EPOCH,
    CheckResult,
    PortfolioLimit,
    PositionLimit,
    _coerce_datetime,
    _coerce_finite_float,
    _iso,
    _validate_init_param,
    gross_exposure,
)
from quant_trading.risk.limits import _finite as _finite_limits
from quant_trading.risk.manager import PortfolioRisk
from quant_trading.risk.metrics import RiskMetrics
from quant_trading.strategies import (
    available_strategies,
    get_available_strategies,
    get_strategy_factory,
)
from quant_trading.strategies.base import (
    Position,
    Signal,
    Strategy,
    StrategyManager,
)
from quant_trading.strategies.base import _coerce_finite_float as _coerce_finite_float_base
from quant_trading.strategies.base import _finite as _finite_base
from quant_trading.strategies.factory import (
    StrategyRegistry,
    create_strategy,
    get_strategy,
    register_strategy,
    strategy_keys,
)
from quant_trading.utils.formatting import (
    _finite,
    format_basis_points,
    format_currency,
    format_duration_days,
    format_number,
    format_percent,
    format_shares,
)
from quant_trading.utils.logging import clear_loggers, get_logger, setup_logger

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


class TestPlainSymbolValueIntegral:
    def test_plain_symbol_value_unknown_key_integral(self) -> None:
        """_plain_symbol_value gates an unknown-key Integral via _plain_int (line 304)."""

        assert _plain_symbol_value("unknown_key", np.int64(7)) == 7
        assert _plain_symbol_value("unknown_key", np.uint32(9)) == 9


class TestPlainSymbolValueFallthrough:
    def test_plain_symbol_value_unsupported_type_returns_none(self) -> None:
        """_plain_symbol_value returns None for unsupported types (trade_analysis.py:308).

        A value that is not bool, str/None, Integral, or Real falls through all
        branches and reaches the final ``return None``.
        """
        assert _plain_symbol_value("unknown_key", [1, 2, 3]) is None
        assert _plain_symbol_value("unknown_key", {"a": 1}) is None
        assert _plain_symbol_value("unknown_key", object()) is None


class TestPlainSymbolStatsNonMapping:
    def test_plain_symbol_stats_non_mapping_inner_value(self) -> None:
        """_plain_symbol_stats serializes a non-mapping inner value as {} (lines 341-342)."""

        assert _plain_symbol_stats({"AAPL": "not a mapping"}) == {"AAPL": {}}
        assert _plain_symbol_stats({"AAPL": 42, "MSFT": ["a", "b"]}) == {"AAPL": {}, "MSFT": {}}


class TestRiskManagerSafeSequenceCycle:
    def test_portfolio_risk_to_dict_safe_sequence_cycle(self) -> None:
        """PortfolioRisk.to_dict _safe returns None on a sequence cycle (line 585)."""

        class _CyclicAttribution:
            def to_dict(self) -> dict[str, object]:
                cycle: list[object] = []
                cycle.append(cycle)
                return {"cycle": cycle}

        pr = PortfolioRisk(total_market_value=100000.0, cash=50000.0)
        pr.risk_attribution = _CyclicAttribution()  # type: ignore[assignment]
        data = pr.to_dict()
        assert data["risk_attribution"] == {"cycle": [None]}


class TestFinnhubEmptyDataFrame:
    def test_parse_candle_response_empty_frame_returns_none(self, monkeypatch) -> None:
        """_parse_candle_response returns None when the DataFrame is empty (line 401)."""
        real_dataframe = pd.DataFrame
        monkeypatch.setattr(pd, "DataFrame", lambda *args, **kwargs: real_dataframe())
        provider = FinnhubProvider(api_key="test")
        response = {
            "s": "ok",
            "t": [1705320000],
            "o": [185.0],
            "h": [187.5],
            "l": [184.0],
            "c": [186.0],
            "v": [50000000],
        }
        assert provider._parse_candle_response(response, "AAPL") is None


class TestPolygonEmptyDataFrame:
    def test_parse_aggregates_response_empty_frame_returns_none(self, monkeypatch) -> None:
        """_parse_aggregates_response returns None when the DataFrame is empty (line 415)."""
        real_dataframe = pd.DataFrame
        monkeypatch.setattr(pd, "DataFrame", lambda *args, **kwargs: real_dataframe())
        provider = PolygonProvider(api_key="test")
        response = {
            "results": [
                {
                    "t": 1705320000000,
                    "o": 185.0,
                    "h": 187.5,
                    "l": 184.0,
                    "c": 186.0,
                    "v": 50000000,
                    "vw": 185.5,
                    "n": 1000,
                }
            ],
            "status": "OK",
        }
        assert provider._parse_aggregates_response(response, "AAPL") is None


class TestBacktestAnalysisSafeCycles:
    def test_safe_mapping_cycle(self) -> None:
        """_safe short-cycles on a mapping cycle (line 277)."""
        from quant_trading.backtest.analysis import _safe

        cyclic: dict = {}
        cyclic["self"] = cyclic
        assert _safe(cyclic) == {"self": None}

    def test_safe_sequence_cycle(self) -> None:
        """_safe short-cycles on a sequence cycle (line 283)."""
        from quant_trading.backtest.analysis import _safe

        cyclic: list = []
        cyclic.append(cyclic)
        assert _safe(cyclic) == [None]

    def test_safe_unsupported_type_returns_none(self) -> None:
        """_safe returns None for types with no branch (line 286)."""
        from quant_trading.backtest.analysis import _safe

        assert _safe({1, 2, 3}) is None


class TestBacktestRegimeAnalysisToDictSegments:
    def test_to_dict_segment_without_callable_to_dict(self) -> None:
        """to_dict skips a segment without a callable to_dict (line 694)."""

        from quant_trading.backtest.analysis import BacktestRegimeAnalysis

        analysis = BacktestRegimeAnalysis(
            result=RegimeResult(),
            equity_curve=pd.Series([100000.0, 105000.0]),
        )
        analysis.result.segments = [object()]  # type: ignore[list-item]
        assert analysis.to_dict()["segments"] == []

    def test_to_dict_segment_to_dict_raises(self) -> None:
        """to_dict serializes None when a segment's to_dict raises (lines 697-698)."""
        from quant_trading.backtest.analysis import BacktestRegimeAnalysis

        analysis = BacktestRegimeAnalysis(
            result=RegimeResult(),
            equity_curve=pd.Series([100000.0, 105000.0]),
        )
        analysis.result.segments = [_RaisingSegment()]  # type: ignore[list-item]
        assert analysis.to_dict()["segments"] == []

    def test_to_dict_segment_to_dict_returns_non_dict(self) -> None:
        """to_dict skips a segment whose to_dict returns a non-dict (line 699)."""
        from quant_trading.backtest.analysis import BacktestRegimeAnalysis

        analysis = BacktestRegimeAnalysis(
            result=RegimeResult(),
            equity_curve=pd.Series([100000.0, 105000.0]),
        )
        analysis.result.segments = [_ListReturningSegment()]  # type: ignore[list-item]
        assert analysis.to_dict()["segments"] == []


class TestAnalysisFiniteOverflow:
    """Tests for the local _finite helper in backtest/analysis.py."""

    def test_finite_overflow_error_returns_default(self) -> None:
        """_finite returns default on OverflowError (analysis.py:99-100)."""
        from quant_trading.backtest.analysis import _finite

        assert _finite(10**400) == 0.0
        assert _finite(10**400, default=-1.0) == -1.0


class TestAnalysisSafeBoolBranch:
    """Tests for the bool branch of _safe in backtest/analysis.py."""

    def test_safe_bool_branch_returns_bool(self) -> None:
        """_safe returns bool(value) for bool input (analysis.py:269)."""
        from quant_trading.backtest.analysis import _safe

        assert _safe(True) is True
        assert _safe(False) is False
        assert _safe(np.bool_(True)) is True
        assert _safe(np.bool_(False)) is False


class TestBacktestEngineSafeSequenceCycle:
    def test_backtest_result_to_dict_safe_sequence_cycle(self) -> None:
        """BacktestResult.to_dict _safe returns None on a sequence cycle (line 1115)."""
        cycle: list = []
        cycle.append(cycle)

        class _CyclicTradeAnalysis:
            def to_dict(self) -> dict[str, list]:
                return {"cycle": cycle}

        dates = pd.date_range("2024-01-01", periods=10, freq="D")
        equity = pd.Series([100000.0 + step * 10.0 for step in range(10)], index=dates)
        result = BacktestResult(
            equity_curve=equity,
            trades=pd.DataFrame(),
            positions={},
            metrics=MagicMock(),
            start_date=datetime(2024, 1, 1),
            end_date=datetime(2024, 1, 10),
            initial_capital=100000.0,
            final_value=100090.0,
            total_return=90.0,
            total_return_pct=0.09,
        )
        result.trade_analysis = _CyclicTradeAnalysis()  # type: ignore[assignment]
        data = result.to_dict()
        assert data["trade_analysis"] == {"cycle": [None]}


class TestProcessSignalPriceNone:
    def test_process_signal_price_none_no_holding(self) -> None:
        """_process_signal takes the price-is-None path with no holding (line 1813)."""
        config = BacktestConfig(initial_capital=100000.0)
        engine = BacktestEngine(config=config)
        engine.risk_manager.disable()
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=None)
        trades: list[Trade] = []
        engine._process_signal(signal, trades, datetime.now())
        assert trades == []


class TestSimulatorSafeCycles:
    def test_safe_mapping_cycle(self) -> None:
        """_safe short-cycles on a mapping cycle (simulator.py:276)."""
        from quant_trading.monte_carlo.simulator import _safe

        cyclic: dict = {}
        cyclic["self"] = cyclic
        assert _safe(cyclic) == {"self": None}

    def test_safe_sequence_cycle(self) -> None:
        """_safe short-cycles on a sequence cycle (simulator.py:282)."""
        from quant_trading.monte_carlo.simulator import _safe

        cyclic: list = []
        cyclic.append(cyclic)
        assert _safe(cyclic) == [None]

    def test_safe_unsupported_type_returns_none(self) -> None:
        """_safe returns None for types with no branch (simulator.py:285)."""
        from quant_trading.monte_carlo.simulator import _safe

        assert _safe({1, 2, 3}) is None


class TestSimulatorIsoAndSerializedMetrics:
    def test_iso_isoformat_raise_returns_none(self) -> None:
        """_iso returns None when isoformat() raises (simulator.py:314-315)."""
        from quant_trading.monte_carlo.simulator import _iso

        class _BrokenIsoDatetime(datetime):
            def isoformat(self):
                raise RuntimeError("boom")

        assert _iso(_BrokenIsoDatetime(2024, 1, 1)) is None

    def test_serialized_metrics_to_dict_raises_returns_none(self) -> None:
        """_serialized_metrics returns None when to_dict raises (simulator.py:346-347)."""
        from quant_trading.monte_carlo.simulator import _serialized_metrics

        class _RaisingMetrics:
            def to_dict(self):
                raise RuntimeError("boom")

        assert _serialized_metrics(_RaisingMetrics()) is None

    def test_serialized_metrics_to_dict_returns_non_dict(self) -> None:
        """_serialized_metrics returns None when to_dict returns a non-dict (simulator.py:349)."""
        from quant_trading.monte_carlo.simulator import _serialized_metrics

        class _ListMetrics:
            def to_dict(self):
                return [1, 2, 3]

        assert _serialized_metrics(_ListMetrics()) is None


class TestSimulatorPeriodsPerYearValidation:
    def test_periods_per_year_non_int_real_below_one_raises(self) -> None:
        """periods_per_year=0.5 raises ValueError at simulator.py:1208-1209."""
        from quant_trading.monte_carlo.simulator import MonteCarloSimulator

        with pytest.raises(ValueError, match="invalid periods_per_year"):
            MonteCarloSimulator(periods_per_year=0.5)  # type: ignore[arg-type]


class _IntAttrFloatParamStrategy(Strategy):
    """Strategy whose parameter is a non-int Real while its attribute is an int."""

    def __init__(self) -> None:
        super().__init__("Test", {"period": 10.0})
        self.period = 10

    def validate_parameters(self) -> None:
        if self.period <= 0:
            raise ValueError("period must be positive")

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        return []


class TestStrategyGetParameters:
    def test_get_parameters_syncs_int_attribute(self) -> None:
        """get_parameters copies the int attribute for a non-int Real parameter (base.py:649, 657)."""
        strategy = _IntAttrFloatParamStrategy()
        assert strategy.get_parameters() == {"period": 10}

    def test_get_parameters_keeps_value_without_matching_attribute(self) -> None:
        """get_parameters keeps the parameter value when no attribute matches (base.py:649 false branch)."""
        strategy = _IntAttrFloatParamStrategy()
        delattr(strategy, "period")
        assert strategy.get_parameters() == {"period": 10.0}


class _IntSyncStrategy(Strategy):
    """Strategy whose validate_parameters coerces the period attribute to int."""

    def __init__(self) -> None:
        super().__init__("Test", {"period": 10.0})
        self.period = 10

    def validate_parameters(self) -> None:
        if self.period <= 0:
            raise ValueError("period must be positive")
        self.period = int(self.period)

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        return []


class TestSetParameterIntSync:
    def test_set_parameter_syncs_coerced_int_attribute(self) -> None:
        """set_parameter leaves the coerced int attribute reflected in parameters.

        set_parameter tentatively sets ``period`` to ``10.0`` (a float), then
        ``validate_parameters`` coerces the attribute to ``int``. The
        ``__init_subclass__`` wrapper (base.py:560-577) syncs the integer
        attribute back into the parameters dict, so the redundant sync block
        formerly in set_parameter's else branch is now unreachable.
        The assertion still pins the observable behavior: parameters["period"]
        is the int 10, not the float 10.0.
        """
        strategy = _IntSyncStrategy()
        strategy.set_parameter("period", 10.0)
        # The int sync is performed by the __init_subclass__ wrapper (verified by tracing).
        assert strategy.parameters["period"] == 10
        assert isinstance(strategy.parameters["period"], int)
        assert strategy.period == 10


class TestFormattingFiniteOverflow:
    def test_finite_overflow_error_returns_default(self) -> None:
        """_finite returns default on OverflowError (formatting.py:50-51)."""
        assert _finite(10**400) == 0.0
        assert _finite(10**400, default=-1.0) == -1.0


class TestFormattingFiniteBoolBranch:
    def test_finite_rejects_bool_returns_default(self) -> None:
        """_finite rejects bool/np.bool_ and returns default (formatting.py:44-45).

        Bool is a subclass of int, so True/False must not be silently coerced
        to 1.0/0.0; they take the early bool branch and return ``default``.
        """
        assert _finite(True) == 0.0
        assert _finite(False) == 0.0
        assert _finite(np.bool_(True)) == 0.0
        assert _finite(True, default=-1.0) == -1.0
        assert _finite(False, default=-1.0) == -1.0


class TestFormattingFiniteRealConversion:
    def test_finite_returns_float_value_for_finite_real(self) -> None:
        """_finite returns float(value) for a finite Real (formatting.py:46-49).

        A finite Real passes the ``math.isfinite`` check and returns
        ``float(value)``; integral values are coerced to float.
        """
        assert _finite(1.5) == 1.5
        assert _finite(3) == 3.0
        assert _finite(np.float64(2.5)) == 2.5


class TestFormattingFiniteNonRealPath:
    def test_finite_converts_non_real_and_falls_back_for_non_finite(self) -> None:
        """_finite converts strings and falls back to default for non-finite (formatting.py:52-56).

        Non-Real values skip the Real branch and reach the ``float(value)``
        conversion; unconvertible values take the handler, and a non-finite
        result fails the final finiteness check.
        """
        assert _finite("3.14") == 3.14
        assert _finite("not a number") == 0.0
        assert _finite(None) == 0.0
        assert _finite(float("nan")) == 0.0
        assert _finite(float("inf")) == 0.0
        assert _finite("3.14", default=-1.0) == 3.14


class TestFormatCurrency:
    def test_format_currency_default_decimals_and_thousands(self) -> None:
        """format_currency formats with two decimals and thousands separators (formatting.py:84-87)."""
        assert format_currency(1234.5) == "$1,234.50"

    def test_format_currency_negative_sign_and_zero_decimals(self) -> None:
        """format_currency emits a minus sign for negative values (formatting.py:85)."""
        assert format_currency(-1000, decimals=0) == "-$1,000"

    def test_format_currency_non_finite_sanitized_to_zero(self) -> None:
        """format_currency sanitizes NaN/inf via _finite (formatting.py:84)."""
        assert format_currency(float("nan")) == "$0.00"
        assert format_currency(float("inf")) == "$0.00"
        assert format_currency(float("-inf")) == "$0.00"


class TestFormatPercent:
    def test_format_percent_ratio_to_percent(self) -> None:
        """format_percent multiplies the ratio by 100 (formatting.py:114-115)."""
        assert format_percent(0.05) == "5.00%"
        assert format_percent(1.5, decimals=1) == "150.0%"

    def test_format_percent_decimals_and_thousands(self) -> None:
        """format_percent honors a custom decimals count (formatting.py:115)."""
        assert format_percent(0.12345, decimals=3) == "12.345%"
        assert format_percent(123.4567, decimals=2) == "12345.67%"

    def test_format_percent_non_finite_sanitized_to_zero(self) -> None:
        """format_percent sanitizes NaN/inf via _finite (formatting.py:114)."""
        assert format_percent(float("nan")) == "0.00%"
        assert format_percent(float("inf")) == "0.00%"
        assert format_percent(float("-inf")) == "0.00%"


class TestFormatNumber:
    def test_format_number_thousands_separator(self) -> None:
        """format_number formats with thousands separators (formatting.py:142-143)."""
        assert format_number(1234567) == "1,234,567"

    def test_format_number_decimals(self) -> None:
        """format_number honors a custom decimals count (formatting.py:143)."""
        assert format_number(1234.5678, decimals=2) == "1,234.57"

    def test_format_number_non_finite_sanitized_to_zero(self) -> None:
        """format_number sanitizes NaN/inf via _finite (formatting.py:142)."""
        assert format_number(float("nan")) == "0"
        assert format_number(float("inf")) == "0"
        assert format_number(float("-inf")) == "0"


class TestFormatBasisPoints:
    def test_format_basis_points_to_percent(self) -> None:
        """format_basis_points converts basis points to percent (formatting.py:174-175)."""
        assert format_basis_points(100) == "1.0%"
        assert format_basis_points(150) == "1.5%"

    def test_format_basis_points_decimals(self) -> None:
        """format_basis_points honors a custom decimals count (formatting.py:175)."""
        assert format_basis_points(25, decimals=2) == "0.25%"

    def test_format_basis_points_non_finite_sanitized_to_zero(self) -> None:
        """format_basis_points sanitizes NaN/inf via _finite (formatting.py:174)."""
        assert format_basis_points(float("nan")) == "0.0%"
        assert format_basis_points(float("inf")) == "0.0%"
        assert format_basis_points(float("-inf")) == "0.0%"


class TestFormatShares:
    def test_format_shares_whole_number(self) -> None:
        """format_shares formats a whole quantity with thousands separators (formatting.py:211-215)."""
        assert format_shares(100) == "100"
        assert format_shares(1234567) == "1,234,567"

    def test_format_shares_fractional(self) -> None:
        """format_shares formats fractional shares trimming trailing zeros (formatting.py:223-224)."""
        assert format_shares(10.5) == "10.5"
        assert format_shares(10000000.5) == "10,000,000.5"

    def test_format_shares_custom_decimals(self) -> None:
        """format_shares honors a custom decimals count (formatting.py:216-217, :226)."""
        assert format_shares(100, decimals=2) == "100.00"
        assert format_shares(10.5, decimals=2) == "10.50"

    def test_format_shares_non_finite_sanitized_to_zero(self) -> None:
        """format_shares sanitizes NaN/inf via _finite (formatting.py:211)."""
        assert format_shares(float("nan")) == "0"
        assert format_shares(float("inf")) == "0"
        assert format_shares(float("-inf")) == "0"


class TestReportFiniteOverflow:
    def test_report_finite_overflow_error_returns_default(self) -> None:
        """_finite returns default on OverflowError (backtest/report.py:76-77)."""
        assert _finite_report(10**400) == 0.0
        assert _finite_report(10**400, default=-1.0) == -1.0


class TestLimitsFiniteOverflow:
    def test_limits_finite_overflow_error_returns_default(self) -> None:
        """_finite returns default on OverflowError (risk/limits.py:66-67)."""
        assert _finite_limits(10**400) == 0.0
        assert _finite_limits(10**400, default=-1.0) == -1.0


class TestLimitsFiniteTrueBranch:
    def test_limits_finite_true_branch_returns_value(self) -> None:
        """_finite returns float(value) for a finite oversized Real (risk/limits.py:65)."""
        assert _finite_limits(1e308) == 1e308


class TestLimitsFiniteNonFinitePath:
    def test_limits_finite_non_finite_returns_default(self) -> None:
        """_finite returns default via the float() fallback (risk/limits.py:68-72).

        The inner ``math.isfinite(value)`` check fails for inf/nan, so
        execution falls through to the ``float(value)`` conversion and the
        final finiteness check, both of which substitute ``default``; a
        non-Real value whose ``float()`` raises takes the handler instead.
        """
        assert _finite_limits(float("inf")) == 0.0
        assert _finite_limits(float("nan")) == 0.0
        assert _finite_limits("nan") == 0.0
        assert _finite_limits(object()) == 0.0
        assert _finite_limits(float("inf"), default=-1.0) == -1.0
        assert _finite_limits("nan", default=-1.0) == -1.0


class TestLimitsFiniteBoolBranch:
    def test_limits_finite_bool_rejects_bool(self) -> None:
        """_finite rejects bool/np.bool_ and returns default (risk/limits.py:60-61).

        Bool is a subclass of int, so True/False must not be silently coerced
        to 1.0/0.0; they take the early bool branch and return ``default``.
        """
        assert _finite_limits(True) == 0.0
        assert _finite_limits(False) == 0.0
        assert _finite_limits(np.bool_(True)) == 0.0
        assert _finite_limits(True, default=-1.0) == -1.0
        assert _finite_limits(False, default=-1.0) == -1.0


class TestLimitsCoerceFiniteFloatRejectBranch:
    def test_coerce_finite_float_rejects_bool_and_non_real(self) -> None:
        """_coerce_finite_float returns None for bools and non-Reals (risk/limits.py:103-104).

        Booleans (True/False/np.bool_) and non-Real values ("nan", None,
        ...) take the early rejection branch and return None instead of being
        coerced. The conversion/finiteness path is covered separately.
        """
        assert _coerce_finite_float(True) is None
        assert _coerce_finite_float(False) is None
        assert _coerce_finite_float(np.bool_(True)) is None
        assert _coerce_finite_float("nan") is None
        assert _coerce_finite_float(None) is None


class TestLimitsCoerceFiniteFloatConversionPath:
    def test_coerce_finite_float_conversion_and_overflow(self) -> None:
        """_coerce_finite_float converts finite Reals and rejects non-finite/overflows (risk/limits.py:105-109).

        A finite Real takes the ``float(value)`` conversion and the
        ``math.isfinite`` pass (returns the float); non-finite Reals fail the
        final finiteness check; an oversized int raises ``OverflowError`` in
        ``float()``, taking the handler and returning ``None``.
        """
        assert _coerce_finite_float(1.5) == 1.5
        assert _coerce_finite_float(3) == 3.0
        assert _coerce_finite_float(np.float64(2.5)) == 2.5
        assert _coerce_finite_float(float("nan")) is None
        assert _coerce_finite_float(float("inf")) is None
        assert _coerce_finite_float(-float("inf")) is None
        assert _coerce_finite_float(10**400) is None


class TestValidateInitParam:
    def test_validate_init_param_rejects_bool_and_non_real(self) -> None:
        """_validate_init_param raises ValueError for bool and non-Real values (limits.py:141)."""
        with pytest.raises(ValueError, match="invalid x"):
            _validate_init_param(True, "x", lambda v: True, "must be finite")
        with pytest.raises(ValueError, match="invalid x"):
            _validate_init_param("1.0", "x", lambda v: True, "must be finite")

    def test_validate_init_param_overflow_error(self) -> None:
        """_validate_init_param raises ValueError on OverflowError (limits.py:144-145)."""
        with pytest.raises(ValueError, match="invalid x"):
            _validate_init_param(10**400, "x", lambda v: True, "must be finite")

    def test_validate_init_param_non_finite_and_predicate_failure(self) -> None:
        """_validate_init_param raises ValueError for non-finite values and predicate failures (limits.py:147)."""
        with pytest.raises(ValueError, match="invalid x"):
            _validate_init_param(float("inf"), "x", lambda v: True, "must be finite")
        with pytest.raises(ValueError, match="must be positive"):
            _validate_init_param(-1.0, "x", lambda v: v > 0, "must be positive")


class TestLimitsIso:
    def test_iso_non_datetime_returns_none(self) -> None:
        """_iso returns None for non-datetime input (risk/limits.py:177)."""
        assert _iso("2024-01-15") is None  # type: ignore[arg-type]
        assert _iso(42) is None  # type: ignore[arg-type]

    def test_iso_isoformat_raise_returns_none(self) -> None:
        """_iso returns None when isoformat() raises (risk/limits.py:179-182)."""

        class _BrokenIsoDatetime(datetime):
            def isoformat(self):
                raise RuntimeError("boom")

        assert _iso(_BrokenIsoDatetime(2024, 1, 15)) is None

    def test_iso_non_str_return_returns_none(self) -> None:
        """_iso returns None when isoformat() returns a non-str (risk/limits.py:183)."""

        class _NonStrIsoDatetime(datetime):
            def isoformat(self):
                return 42

        assert _iso(_NonStrIsoDatetime(2024, 1, 15)) is None


class TestCoerceDatetime:
    def test_coerce_datetime_none_returns_none(self) -> None:
        """_coerce_datetime returns None for a None input (risk/limits.py:205-206)."""
        assert _coerce_datetime(None) is None

    def test_coerce_datetime_passthrough_returns_same_object(self) -> None:
        """_coerce_datetime returns datetime inputs unchanged (risk/limits.py:207-208)."""
        value = datetime(2024, 1, 15, 12, 30, 45)
        assert _coerce_datetime(value) is value

    def test_coerce_datetime_parses_iso_string(self) -> None:
        """_coerce_datetime parses ISO-8601 strings (risk/limits.py:209-211)."""
        assert _coerce_datetime("2024-01-15") == datetime(2024, 1, 15)
        assert _coerce_datetime("2024-01-15T12:30:45") == datetime(2024, 1, 15, 12, 30, 45)
        assert _coerce_datetime("2024-01-15T12:30:45.123456+00:00") == datetime(
            2024, 1, 15, 12, 30, 45, 123456, tzinfo=timezone.utc
        )

    def test_coerce_datetime_unparseable_string_returns_none(self) -> None:
        """_coerce_datetime returns None when fromisoformat() raises (risk/limits.py:211-213)."""
        assert _coerce_datetime("not-a-date") is None

    def test_coerce_datetime_fallback_returns_none(self) -> None:
        """_coerce_datetime returns None for unexpected types (risk/limits.py:214)."""
        assert _coerce_datetime(object()) is None
        assert _coerce_datetime(42) is None


class TestGrossExposure:
    def test_gross_exposure_absolute_market_value(self) -> None:
        """gross_exposure returns abs(position.market_value) (risk/limits.py:245).

        A short position counts with the same magnitude as a long position of
        equal size, since exposure is measured on the absolute market value.
        """
        long_pos = Position(symbol="AAPL", quantity=10, avg_price=150.0, current_price=150.0)
        short_pos = Position(symbol="AAPL", quantity=-10, avg_price=150.0, current_price=150.0)
        assert gross_exposure(long_pos) == 1500.0
        assert gross_exposure(short_pos) == 1500.0


class TestPositionLimitSerialization:
    def test_to_dict_returns_all_fields(self) -> None:
        """PositionLimit.to_dict serializes all four fields (risk/limits.py:341-346)."""
        pl = PositionLimit(
            max_size=0.2,
            max_value=100000.0,
            stop_loss_pct=0.05,
            take_profit_pct=0.15,
        )
        assert pl.to_dict() == {
            "max_size": 0.2,
            "max_value": 100000.0,
            "stop_loss_pct": 0.05,
            "take_profit_pct": 0.15,
        }

    def test_from_dict_uses_defaults_for_missing_keys(self) -> None:
        """PositionLimit.from_dict falls back to defaults for missing keys (risk/limits.py:374-376)."""
        restored = PositionLimit.from_dict({"max_size": 0.2, "max_value": 100000.0})
        assert restored.max_size == 0.2
        assert restored.max_value == 100000.0
        assert restored.stop_loss_pct == 0.05
        assert restored.take_profit_pct == 0.15


class TestPositionLimitCheck:
    def test_zero_quantity_returns_empty_violations(self) -> None:
        """PositionLimit.check returns no violations for a flat position (risk/limits.py:400-403, :419)."""
        pl = PositionLimit(max_size=0.1, max_value=5000.0)
        flat = Position(symbol="AAPL", quantity=0, avg_price=150.0, current_price=150.0)
        assert pl.check(flat, portfolio_value=100000.0) == []

    def test_both_size_and_value_violations(self) -> None:
        """PositionLimit.check reports both max-size and max-value violations (risk/limits.py:400-419)."""
        pl = PositionLimit(max_size=0.1, max_value=5000.0)
        pos = Position(symbol="AAPL", quantity=100, avg_price=100.0, current_price=100.0)
        assert pl.check(pos, portfolio_value=50000.0) == [
            "Position size 20.00% exceeds max 10.00%",
            "Position value $10,000.00 exceeds max $5,000.00",
        ]

    def test_non_finite_portfolio_value_falls_back_to_max_value_only(self) -> None:
        """PositionLimit.check falls back to a zero percentage for non-finite portfolio value (risk/limits.py:405-409, :414-417)."""
        pl = PositionLimit(max_size=0.1, max_value=5000.0)
        pos = Position(symbol="AAPL", quantity=100, avg_price=100.0, current_price=100.0)
        assert pl.check(pos, portfolio_value=float("inf")) == [
            "Position value $10,000.00 exceeds max $5,000.00",
        ]

    def test_in_limits_returns_empty_violations(self) -> None:
        """PositionLimit.check returns no violations when within both limits (risk/limits.py:400-409, :419)."""
        pl = PositionLimit(max_size=0.1, max_value=50000.0)
        pos = Position(symbol="AAPL", quantity=100, avg_price=100.0, current_price=100.0)
        assert pl.check(pos, portfolio_value=100000.0) == []


class TestPortfolioLimitMaxPositions:
    def test_integral_float_max_positions_is_coerced_to_int(self) -> None:
        """An integral float max_positions is coerced to int (risk/limits.py:538, :542)."""
        pl = PortfolioLimit(max_positions=3.0)  # type: ignore[arg-type]
        assert pl.max_positions == 3
        assert isinstance(pl.max_positions, int)

    def test_fractional_max_positions_raises_value_error(self) -> None:
        """A fractional max_positions raises ValueError (risk/limits.py:538-541)."""
        with pytest.raises(ValueError, match="invalid max_positions: the value must be an integer"):
            PortfolioLimit(max_positions=2.5)  # type: ignore[arg-type]


class TestPortfolioLimitToDict:
    def test_to_dict_returns_all_fields(self) -> None:
        """PortfolioLimit.to_dict serializes all six fields (risk/limits.py:584)."""
        pl = PortfolioLimit(max_positions=10, max_drawdown=0.15)
        assert pl.to_dict() == {
            "max_positions": 10,
            "max_position_size": 0.1,
            "max_portfolio_risk": 0.02,
            "max_drawdown": 0.15,
            "max_leverage": 1.0,
            "stop_loss_pct": 0.05,
        }


class TestPortfolioLimitFromDict:
    def test_from_dict_uses_defaults_for_missing_keys(self) -> None:
        """PortfolioLimit.from_dict falls back to defaults for missing keys (risk/limits.py:621-623).

        Calling ``from_dict`` on a (partial) dictionary executes the
        ``known`` / ``init_kwargs`` / ``return cls(**init_kwargs)`` body and
        reconstructs a ``PortfolioLimit`` with the provided fields and the
        class defaults for everything else.
        """
        restored = PortfolioLimit.from_dict({"max_positions": 10, "max_drawdown": 0.15})
        assert restored.max_positions == 10
        assert restored.max_drawdown == 0.15
        assert restored.max_position_size == 0.1
        assert restored.max_portfolio_risk == 0.02
        assert restored.max_leverage == 1.0
        assert restored.stop_loss_pct == 0.05


class TestPortfolioLimitPositionRisk:
    def test_position_risk_normal_position(self) -> None:
        """position_risk computes abs(quantity) * basis * stop_loss_pct (risk/limits.py:651, :655, :659).

        avg_price is positive, so it is used as the basis.
        """
        pl = PortfolioLimit(stop_loss_pct=0.05)
        pos = Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0)
        assert pl.position_risk(pos) == 750.0

    def test_position_risk_flat_position_returns_zero(self) -> None:
        """position_risk returns 0.0 for a zero-quantity position (risk/limits.py:652-653)."""
        pl = PortfolioLimit(stop_loss_pct=0.05)
        flat = Position(symbol="AAPL", quantity=0, avg_price=150.0, current_price=150.0)
        assert pl.position_risk(flat) == 0.0

    def test_position_risk_non_finite_basis_returns_zero(self) -> None:
        """position_risk returns 0.0 when the basis is non-finite (risk/limits.py:656-657).

        avg_price is not positive, so current_price is used as the basis; a
        non-finite basis fails the isfinite guard.
        """
        pl = PortfolioLimit(stop_loss_pct=0.05)
        pos = Position(
            symbol="AAPL", quantity=100, avg_price=float("inf"), current_price=float("nan")
        )
        assert pl.position_risk(pos) == 0.0

    def test_position_risk_non_positive_basis_returns_zero(self) -> None:
        """position_risk returns 0.0 when the basis is non-positive (risk/limits.py:656-657)."""
        pl = PortfolioLimit(stop_loss_pct=0.05)
        pos = Position(symbol="AAPL", quantity=100, avg_price=-10.0, current_price=0.0)
        assert pl.position_risk(pos) == 0.0


class TestPortfolioLimitPortfolioRisk:
    def test_portfolio_risk_sums_per_position_risk(self) -> None:
        """portfolio_risk returns the sum of per-position risks (risk/limits.py:679).

        Calls ``PortfolioLimit.portfolio_risk`` on a dict of positions and
        asserts it equals the sum of each position's ``position_risk``.
        """
        pl = PortfolioLimit(stop_loss_pct=0.05)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0),
            "MSFT": Position(symbol="MSFT", quantity=-50, avg_price=300.0, current_price=300.0),
            "GOOGL": Position(symbol="GOOGL", quantity=0, avg_price=100.0, current_price=100.0),
        }
        expected = sum(pl.position_risk(pos) for pos in positions.values())
        assert pl.portfolio_risk(positions) == expected
        assert pl.portfolio_risk(positions) == 750.0 + 750.0 + 0.0


class TestPortfolioLimitPortfolioRiskPct:
    def test_portfolio_risk_pct_returns_risk_over_value(self) -> None:
        """portfolio_risk_pct returns portfolio_risk(positions) / portfolio_value (risk/limits.py:705-708)."""
        pl = PortfolioLimit(stop_loss_pct=0.05)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0),
            "MSFT": Position(symbol="MSFT", quantity=-50, avg_price=300.0, current_price=300.0),
        }
        expected = pl.portfolio_risk(positions) / 100000.0
        assert pl.portfolio_risk_pct(positions, portfolio_value=100000.0) == expected

    def test_portfolio_risk_pct_non_positive_and_non_finite_return_zero(self) -> None:
        """portfolio_risk_pct returns 0.0 for non-positive or non-finite portfolio value (risk/limits.py:706-707)."""
        pl = PortfolioLimit(stop_loss_pct=0.05)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0)
        }
        assert pl.portfolio_risk_pct(positions, portfolio_value=0.0) == 0.0
        assert pl.portfolio_risk_pct(positions, portfolio_value=-100.0) == 0.0
        assert pl.portfolio_risk_pct(positions, portfolio_value=float("inf")) == 0.0
        assert pl.portfolio_risk_pct(positions, portfolio_value=float("nan")) == 0.0
        assert pl.portfolio_risk_pct(positions, portfolio_value=None) == 0.0  # type: ignore[arg-type]


class TestPortfolioLimitLeverage:
    def test_leverage_returns_gross_over_value(self) -> None:
        """leverage returns gross_exposure(positions) / portfolio_value (risk/limits.py:737-741).

        gross_exposure sums abs(position.market_value) over all positions, so a
        long and a short of equal magnitude both count.
        """
        pl = PortfolioLimit(stop_loss_pct=0.05)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0),
            "MSFT": Position(symbol="MSFT", quantity=-50, avg_price=300.0, current_price=300.0),
        }
        gross = sum(gross_exposure(pos) for pos in positions.values())
        expected = gross / 100000.0
        assert pl.leverage(positions, portfolio_value=100000.0) == expected
        assert pl.leverage(positions, portfolio_value=100000.0) == 0.3

    def test_leverage_non_positive_and_non_finite_return_zero(self) -> None:
        """leverage returns 0.0 for non-positive or non-finite portfolio value (risk/limits.py:738-739)."""
        pl = PortfolioLimit(stop_loss_pct=0.05)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0)
        }
        assert pl.leverage(positions, portfolio_value=0.0) == 0.0
        assert pl.leverage(positions, portfolio_value=-100.0) == 0.0
        assert pl.leverage(positions, portfolio_value=float("inf")) == 0.0
        assert pl.leverage(positions, portfolio_value=float("nan")) == 0.0
        assert pl.leverage(positions, portfolio_value=None) == 0.0  # type: ignore[arg-type]


class TestPortfolioLimitCheck:
    def test_empty_positions_returns_no_violations(self) -> None:
        """check returns an empty list for no positions (risk/limits.py:776-777, :824)."""
        pl = PortfolioLimit()
        assert pl.check({}, portfolio_value=100000.0, peak_value=100000.0) == []

    def test_too_many_positions_yields_count_violation(self) -> None:
        """check reports a max_positions violation (risk/limits.py:784-787)."""
        pl = PortfolioLimit(max_positions=2)
        positions = {
            f"SYM{i}": Position(symbol=f"SYM{i}", quantity=1, avg_price=10.0, current_price=10.0)
            for i in range(3)
        }
        violations = pl.check(positions, portfolio_value=100000.0, peak_value=100000.0)
        assert any("exceeds max 2" in v for v in violations)

    def test_position_size_violation_and_non_coercible_value_fallback(self) -> None:
        """check reports a size violation; non-coercible value falls back to 0% (risk/limits.py:778-783, :792-799)."""
        pl = PortfolioLimit(max_position_size=0.1)
        pos = Position(symbol="AAPL", quantity=100, avg_price=100.0, current_price=200.0)
        violations = pl.check({"AAPL": pos}, portfolio_value=100000.0, peak_value=100000.0)
        assert any("Position AAPL size 20.00% exceeds max 10.00%" in v for v in violations)
        # A non-coercible portfolio value makes the per-position percentage fall
        # back to 0, so no size violation is raised.
        violations = pl.check({"AAPL": pos}, portfolio_value="nan", peak_value=100000.0)  # type: ignore[arg-type]
        assert not any("size" in v for v in violations)

    def test_drawdown_violation(self) -> None:
        """check reports a drawdown violation (risk/limits.py:802-810)."""
        pl = PortfolioLimit(max_drawdown=0.20)
        pos = Position(symbol="AAPL", quantity=1, avg_price=10.0, current_price=10.0)
        violations = pl.check({"AAPL": pos}, portfolio_value=79000.0, peak_value=100000.0)
        assert any("Drawdown" in v for v in violations)

    def test_portfolio_risk_violation(self) -> None:
        """check reports a portfolio risk violation (risk/limits.py:812-816)."""
        pl = PortfolioLimit(stop_loss_pct=0.05)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=200, avg_price=150.0, current_price=150.0),
            "MSFT": Position(symbol="MSFT", quantity=200, avg_price=150.0, current_price=150.0),
            "FLAT": Position(symbol="FLAT", quantity=0, avg_price=100.0, current_price=100.0),
        }
        # risk = 2 * (200 * 150 * 0.05) = 3000; risk_pct = 3000 / 100000 = 0.03 > 0.02
        violations = pl.check(positions, portfolio_value=100000.0, peak_value=100000.0)
        assert any("Portfolio risk" in v for v in violations)

    def test_leverage_violation(self) -> None:
        """check reports a leverage violation (risk/limits.py:818-822)."""
        pl = PortfolioLimit(max_leverage=1.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=1000, avg_price=150.0, current_price=150.0),
            "MSFT": Position(symbol="MSFT", quantity=500, avg_price=100.0, current_price=100.0),
        }
        # gross = 150000 + 50000 = 200000; leverage = 200000 / 100000 = 2.0 > 1.0
        violations = pl.check(positions, portfolio_value=100000.0, peak_value=100000.0)
        assert any("Portfolio leverage" in v for v in violations)


class TestCheckResultSerialization:
    def test_to_dict_returns_passed_violations_timestamp(self) -> None:
        """CheckResult.to_dict serializes passed, violations, and timestamp (risk/limits.py:867-871)."""
        res = CheckResult(passed=False, violations=["Position too large"])
        data = res.to_dict()
        assert set(data) == {"passed", "violations", "timestamp"}
        assert data["passed"] is False
        assert data["violations"] == ["Position too large"]
        assert isinstance(data["timestamp"], str)

    def test_from_dict_reconstructs_with_defaults_and_epoch(self) -> None:
        """CheckResult.from_dict rebuilds with defaults and an epoch timestamp (risk/limits.py:900-904, :908-912)."""
        restored = CheckResult.from_dict({"passed": True})
        assert restored.passed is True
        assert restored.violations == []
        assert restored.timestamp == _EPOCH

    def test_from_dict_invalid_timestamp_falls_back_to_epoch(self) -> None:
        """CheckResult.from_dict falls back to _EPOCH for an uncoercible timestamp (risk/limits.py:900-904)."""
        restored = CheckResult.from_dict({"passed": True, "timestamp": "not-a-date"})
        assert restored.timestamp == _EPOCH

    def test_from_dict_parses_valid_timestamp(self) -> None:
        """CheckResult.from_dict parses a valid ISO-8601 timestamp (risk/limits.py:900-901, 901->905)."""
        restored = CheckResult.from_dict({"passed": True, "timestamp": "2024-01-15T12:30:45"})
        assert restored.passed is True
        assert restored.timestamp == datetime(2024, 1, 15, 12, 30, 45)

    def test_from_dict_non_bool_passed_raises_type_error(self) -> None:
        """CheckResult.from_dict raises TypeError for a non-bool passed (risk/limits.py:906-907)."""
        with pytest.raises(TypeError, match="passed must be a bool"):
            CheckResult.from_dict({"passed": "yes"})

    def test_add_violation_appends_and_marks_failed(self) -> None:
        """CheckResult.add_violation appends a message and sets passed = False (risk/limits.py:950-951)."""
        res = CheckResult(passed=True)
        res.add_violation("Position too large")
        assert res.passed is False
        assert res.violations == ["Position too large"]


class TestFormatDurationDays:
    def test_format_duration_days_negative(self) -> None:
        """format_duration_days negates via abs recursion (formatting.py:259-260)."""
        assert format_duration_days(-1) == "-1 day"

    def test_format_duration_days_zero(self) -> None:
        """format_duration_days returns '0 days' for zero (formatting.py:261-262)."""
        assert format_duration_days(0) == "0 days"

    def test_format_duration_days_whole_day(self) -> None:
        """format_duration_days formats a single whole day (formatting.py:263-265)."""
        assert format_duration_days(1) == "1 day"

    def test_format_duration_days_whole_days(self) -> None:
        """format_duration_days formats whole days under a week (formatting.py:266)."""
        assert format_duration_days(3) == "3 days"

    def test_format_duration_days_weeks(self) -> None:
        """format_duration_days formats exact, whole, and fractional weeks (formatting.py:267-273)."""
        assert format_duration_days(7) == "1 week"
        assert format_duration_days(14) == "2 weeks"
        assert format_duration_days(10) == "1.4 weeks"

    def test_format_duration_days_months(self) -> None:
        """format_duration_days formats exact and fractional months (formatting.py:274-281)."""
        assert format_duration_days(30) == "1 month"
        assert format_duration_days(60.88) == "2 months"
        assert format_duration_days(60) == "2.0 months"

    def test_format_duration_days_years(self) -> None:
        """format_duration_days formats exact, whole, and fractional years (formatting.py:282-289)."""
        assert format_duration_days(400) == "1 year"
        assert format_duration_days(730.5) == "2 years"
        assert format_duration_days(800) == "2.2 years"

    def test_format_duration_days_non_finite_sanitized_to_zero(self) -> None:
        """format_duration_days sanitizes NaN/inf via _finite (formatting.py:258)."""
        assert format_duration_days(float("nan")) == "0 days"
        assert format_duration_days(float("inf")) == "0 days"
        assert format_duration_days(float("-inf")) == "0 days"


class TestMeanVarianceMatricesExtraSymbols:
    """Tests for _matrices handling of extra symbols in covariance (mean_variance.py)."""

    def test_matrices_skips_extra_row_symbol(self) -> None:
        """_matrices ignores covariance rows for symbols not in expected_returns (line 299)."""
        expected_returns = {"AAPL": 0.10, "MSFT": 0.12}
        covariance = {
            "AAPL": {"AAPL": 0.04, "MSFT": 0.01},
            "MSFT": {"AAPL": 0.01, "MSFT": 0.05},
            "GOOGL": {"GOOGL": 0.03, "AAPL": 0.005},  # Extra row symbol
        }
        opt = MeanVarianceOptimizer(expected_returns, covariance)
        symbols, mu, sigma = opt._matrices()
        assert symbols == ["AAPL", "MSFT"]
        assert mu.shape == (2,)
        assert sigma.shape == (2, 2)
        # GOOGL row should be ignored, not raise

    def test_matrices_skips_extra_col_symbol(self) -> None:
        """_matrices ignores covariance columns for symbols not in expected_returns (line 302->301)."""
        expected_returns = {"AAPL": 0.10, "MSFT": 0.12}
        covariance = {
            "AAPL": {"AAPL": 0.04, "MSFT": 0.01, "GOOGL": 0.005},  # Extra col symbol
            "MSFT": {"AAPL": 0.01, "MSFT": 0.05},
        }
        opt = MeanVarianceOptimizer(expected_returns, covariance)
        symbols, mu, sigma = opt._matrices()
        assert symbols == ["AAPL", "MSFT"]
        assert mu.shape == (2,)
        assert sigma.shape == (2, 2)
        # GOOGL column in AAPL row should be ignored


class TestMeanVarianceObjectiveTargetReturn:
    """Tests for _objective target_return branch (mean_variance.py:335)."""

    def test_objective_returns_variance_when_target_return_set(self) -> None:
        """_objective returns portfolio_variance when target_return is set (line 335)."""
        expected_returns = {"AAPL": 0.10, "MSFT": 0.12}
        covariance = {
            "AAPL": {"AAPL": 0.04, "MSFT": 0.01},
            "MSFT": {"AAPL": 0.01, "MSFT": 0.05},
        }
        opt = MeanVarianceOptimizer(expected_returns, covariance, target_return=0.11)
        _symbols, mu, sigma = opt._matrices()
        weights = np.array([0.5, 0.5])
        # When target_return is set, _objective returns portfolio_variance
        # directly (skipping the risk-adjusted utility calculation)
        result = opt._objective(weights, mu, sigma)
        portfolio_variance = float(weights @ sigma @ weights)
        assert result == portfolio_variance
        # Verify it's NOT the utility value
        utility = -float(mu @ weights) + 0.5 * opt.risk_aversion * portfolio_variance
        assert result != utility


class TestMeanVarianceResultToDict:
    """Tests for MeanVarianceResult.to_dict (mean_variance.py:78)."""

    def test_to_dict_serializes_all_fields(self) -> None:
        """to_dict returns a dict with all fields (line 78)."""
        result = MeanVarianceResult(
            weights={"AAPL": 0.6, "MSFT": 0.4},
            expected_return=0.108,
            expected_variance=0.02,
            expected_volatility=0.1414,
            success=True,
            message="Optimization successful",
        )
        data = result.to_dict()
        assert set(data) == {
            "weights",
            "expected_return",
            "expected_variance",
            "expected_volatility",
            "success",
            "message",
        }
        assert data["weights"] == {"AAPL": 0.6, "MSFT": 0.4}
        assert data["expected_return"] == 0.108
        assert data["expected_variance"] == 0.02
        assert data["expected_volatility"] == 0.1414
        assert data["success"] is True
        assert data["message"] == "Optimization successful"
        # Ensure it's a shallow copy (no shared mutable state)
        assert data["weights"] is not result.weights


class TestBayesianConvertToNative:
    """Tests for _convert_to_native (bayesian.py:75, 79)."""

    def test_convert_numpy_array_to_list(self) -> None:
        """_convert_to_native converts np.ndarray to list (line 75)."""
        import numpy as np

        arr = np.array([1, 2, 3])
        result = _convert_to_native(arr)
        assert result == [1, 2, 3]
        assert isinstance(result, list)

    def test_convert_numpy_integer_to_int(self) -> None:
        """_convert_to_native converts np.integer to int (line 71)."""
        import numpy as np

        result = _convert_to_native(np.int64(42))
        assert result == 42
        assert isinstance(result, int)

    def test_convert_numpy_floating_to_float(self) -> None:
        """_convert_to_native converts np.floating to float (line 73)."""
        import numpy as np

        result = _convert_to_native(np.float64(3.14))
        assert result == 3.14
        assert isinstance(result, float)

    def test_convert_dict_recursively(self) -> None:
        """_convert_to_native recursively converts dict values (line 77)."""
        import numpy as np

        data = {"a": np.int64(1), "b": {"c": np.float64(2.5)}}
        result = _convert_to_native(data)
        assert result == {"a": 1, "b": {"c": 2.5}}

    def test_convert_list_recursively(self) -> None:
        """_convert_to_native recursively converts list/tuple elements (line 79)."""
        import numpy as np

        data = [np.int64(1), (np.float64(2.5), np.int64(3))]
        result = _convert_to_native(data)
        assert result == [1, [2.5, 3]]

    def test_convert_passthrough_for_other_types(self) -> None:
        """_convert_to_native passes through unsupported types unchanged (line 80)."""
        assert _convert_to_native("string") == "string"
        assert _convert_to_native(None) is None
        assert _convert_to_native(42) == 42
        assert _convert_to_native(3.14) == 3.14


class TestSensitivityReportHtmlChartEmbedded:
    """Tests for the chart-embedded branch of generate_sensitivity_report_html (sensitivity.py:813).

    When matplotlib is unavailable the chart block is skipped and the else branch
    (line 817) runs; that path is covered by tests/test_sensitivity.py. When a chart
    *is* available, the ``if chart is not None:`` branch at line 812-815 embeds the
    base64 PNG as ``data:image/png;base64,...``. Matplotlib is not installed in this
    environment, so we simulate availability by flipping the import-time flag and
    stubbing the chart helper to return a fake base64 string.
    """

    def test_generate_sensitivity_report_html_embeds_chart_when_available(
        self, monkeypatch
    ) -> None:
        """An available chart is embedded as a base64 PNG (sensitivity.py:813)."""
        from quant_trading.optimization import sensitivity

        monkeypatch.setattr(sensitivity, "MATPLOTLIB_AVAILABLE", True)
        monkeypatch.setattr(
            sensitivity,
            "create_1d_sensitivity_plot",
            lambda *args, **kwargs: "fakebase64",
        )

        all_results = [{"params": {"fast_period": 5}, "score": 1.5}]
        html = generate_sensitivity_report_html(all_results)

        assert "data:image/png;base64,fakebase64" in html
        assert "<h3>1D Sensitivity: fast_period</h3>" in html


class TestSensitivityFiniteOverflow:
    def test_sensitivity_finite_overflow_error_returns_default(self) -> None:
        """_finite returns default on OverflowError (sensitivity.py:68-69).

        An oversized ``numbers.Real`` (``10**400``) makes ``math.isfinite``
        raise ``OverflowError`` inside the ``try``, reaching the ``except``
        branch that returns ``default``.
        """
        assert _finite_sensitivity(10**400) == 0.0
        assert _finite_sensitivity(10**400, default=-1.0) == -1.0


class TestRegimeDetectorFiniteHelpers:
    """Tests for the finite-coercion helpers in regime/detector.py.

    Covers the local ``_finite`` OverflowError/bool/non-finite branches
    (detector.py:73, 78-84), the ``_coerce_finite_float`` reject branch
    (detector.py:117), the ``_plain_int`` bool/Real branches
    (detector.py:201, 204-207), and the ``_safe`` bool branch (detector.py:248).
    """

    def test_finite_bool_reject_branch(self) -> None:
        """_finite rejects bool/np.bool_ and returns default (detector.py:73)."""
        assert _finite_detector(True) == 0.0
        assert _finite_detector(False) == 0.0
        assert _finite_detector(np.bool_(True)) == 0.0
        assert _finite_detector(True, default=-1.0) == -1.0
        assert _finite_detector(False, default=-1.0) == -1.0

    def test_finite_overflow_and_non_finite(self) -> None:
        """_finite handles OverflowError and non-finite fallbacks (detector.py:78-84)."""
        assert _finite_detector(10**400) == 0.0
        assert _finite_detector(float("inf")) == 0.0
        assert _finite_detector(float("nan")) == 0.0
        assert _finite_detector("nan") == 0.0
        assert _finite_detector(object()) == 0.0
        assert _finite_detector(10**400, default=-1.0) == -1.0

    def test_coerce_finite_float_rejects_bool_and_non_real(self) -> None:
        """_coerce_finite_float returns None for bools and non-Reals (detector.py:117)."""
        assert _coerce_finite_float_detector(True) is None
        assert _coerce_finite_float_detector(False) is None
        assert _coerce_finite_float_detector(np.bool_(True)) is None
        assert _coerce_finite_float_detector("nan") is None
        assert _coerce_finite_float_detector(None) is None

    def test_plain_int_bool_and_real_branches(self) -> None:
        """_plain_int rejects bools and coerces finite Reals (detector.py:201, 204-207)."""
        assert _plain_int(True) == 0
        assert _plain_int(False) == 0
        assert _plain_int(np.bool_(True)) == 0
        assert _plain_int(1.5) == 0
        assert _plain_int(3.0) == 3
        assert _plain_int(np.int64(7)) == 7

    def test_safe_bool_branch(self) -> None:
        """_safe returns bool(value) for bool input (detector.py:248)."""
        assert _safe_detector(True) is True
        assert _safe_detector(False) is False
        assert _safe_detector(np.bool_(True)) is True
        assert _safe_detector(np.bool_(False)) is False


class TestLoggingUtils:
    """Tests for the logging utilities in quant_trading/utils/logging.py.

    Covers the uncovered branches: the early-return when handlers already
    exist (logging.py:40), the file-handler branch (logging.py:49-52), the
    get_logger handlers-exist branch (logging.py:76->78), and clear_loggers
    with no names / with names (logging.py:101-111).
    """

    def test_setup_logger_returns_existing_logger_without_duplicating_handlers(
        self,
    ) -> None:
        """setup_logger returns the same logger and does not add handlers (logging.py:40)."""
        name = "quant_trading.test.logging.existing"
        clear_loggers(name)
        logger = setup_logger(name)
        handler_count = len(logger.handlers)
        again = setup_logger(name)
        assert again is logger
        assert len(logger.handlers) == handler_count
        clear_loggers(name)

    def test_setup_logger_creates_file_handler(self, tmp_path) -> None:
        """setup_logger with log_file creates the parent dir and a file handler (logging.py:49-52)."""
        name = "quant_trading.test.logging.file"
        log_file = tmp_path / "sub" / "test.log"
        clear_loggers(name)
        logger = setup_logger(name, log_file=str(log_file))
        assert log_file.exists()
        assert any(isinstance(h, logging.FileHandler) for h in logger.handlers)
        clear_loggers(name)

    def test_get_logger_skips_setup_when_handlers_exist(self) -> None:
        """get_logger returns the existing logger without re-running setup (logging.py:76->78)."""
        name = "quant_trading.test.logging.get"
        clear_loggers(name)
        logger = setup_logger(name)
        assert get_logger(name) is logger
        assert len(logger.handlers) == 1
        clear_loggers(name)

    def test_clear_loggers_with_no_names_clears_root(self) -> None:
        """clear_loggers() with no names clears the root logger handlers (logging.py:101-102)."""
        handler = logging.StreamHandler()
        logging.getLogger("").addHandler(handler)
        try:
            clear_loggers()
            assert logging.getLogger("").handlers == []
        finally:
            clear_loggers()

    def test_clear_loggers_with_names_removes_and_closes_handlers(self) -> None:
        """clear_loggers(name) removes and closes each logger's handlers (logging.py:103-111)."""
        name = "quant_trading.test.logging.clear"
        clear_loggers(name)
        logger = setup_logger(name)

        class _FlagHandler(logging.Handler):
            def __init__(self) -> None:
                super().__init__()
                self.closed = False

            def close(self) -> None:
                self.closed = True
                super().close()

        flag = _FlagHandler()
        logger.addHandler(flag)
        clear_loggers(name)
        assert logger.handlers == []
        assert flag.closed

    def test_clear_loggers_swallows_close_errors(self) -> None:
        """clear_loggers ignores OSError/ValueError raised by handler.close (logging.py:109-110)."""
        name = "quant_trading.test.logging.clear.error"

        class _RaisingHandler(logging.Handler):
            def close(self) -> None:
                raise OSError("close failed")

        clear_loggers(name)
        logger = setup_logger(name)
        logger.addHandler(_RaisingHandler())
        clear_loggers(name)  # must not propagate the OSError
        assert logger.handlers == []
        clear_loggers(name)


class TestStrategiesConvenienceFunctions:
    """Tests for the convenience functions in quant_trading/strategies/__init__.py.

    Covers the delegate bodies: get_available_strategies returns list_strategies()
    (line 291), available_strategies returns list_strategies() (line 305), and
    get_strategy_factory returns get_registry() (line 320).
    """

    def test_get_available_strategies_returns_registry_mapping(self) -> None:
        """get_available_strategies returns the registry's strategy mapping (line 291)."""
        strategies = get_available_strategies()
        assert isinstance(strategies, dict)
        assert "ema" in strategies
        assert "rsi" in strategies

    def test_available_strategies_returns_registry_mapping(self) -> None:
        """available_strategies returns the registry's strategy mapping (line 305)."""
        strategies = available_strategies()
        assert isinstance(strategies, dict)
        assert "ema" in strategies
        assert "rsi" in strategies

    def test_get_strategy_factory_returns_global_registry(self) -> None:
        """get_strategy_factory returns the global StrategyRegistry (line 320)."""
        from quant_trading.strategies.factory import StrategyRegistry

        registry = get_strategy_factory()
        assert isinstance(registry, StrategyRegistry)


class _FactoryTestStrategy(Strategy):
    """A minimal Strategy subclass used to exercise the registry branches."""

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        return []


class TestStrategyFactoryCoverage:
    """Tests covering the remaining branches of quant_trading/strategies/factory.py.

    Covers register validation (TypeError/ValueError branches), unregister,
    get/get_all/keys/primary_keys/aliases_for, create (success and unknown-key
    error), and the global convenience functions get_strategy/create_strategy/
    strategy_keys.
    """

    def test_register_rejects_non_strategy_subclass(self) -> None:
        """register raises TypeError for a non-Strategy class (factory.py:112)."""
        registry = StrategyRegistry()
        with pytest.raises(TypeError, match="must be a subclass of Strategy"):
            registry.register("not_a_strategy", object)  # type: ignore[arg-type]

    def test_register_key_collides_with_alias(self) -> None:
        """register raises ValueError when the key is already an alias (factory.py:121)."""
        registry = StrategyRegistry()
        registry.register("base", _FactoryTestStrategy, aliases=["alias"])
        with pytest.raises(ValueError, match="collides with alias"):
            registry.register("alias", _FactoryTestStrategy)

    def test_register_alias_duplicates_primary_key(self) -> None:
        """register raises ValueError when an alias duplicates the primary key (factory.py:127)."""
        registry = StrategyRegistry()
        with pytest.raises(ValueError, match="duplicates primary key"):
            registry.register("key", _FactoryTestStrategy, aliases=["key"])

    def test_register_alias_collides_with_primary_key(self) -> None:
        """register raises ValueError when an alias collides with an existing primary key (factory.py:129)."""
        registry = StrategyRegistry()
        registry.register("existing", _FactoryTestStrategy)
        with pytest.raises(ValueError, match="collides with primary key"):
            registry.register("other", _FactoryTestStrategy, aliases=["existing"])

    def test_register_alias_claimed_by_another_primary(self) -> None:
        """register raises ValueError when an alias is already claimed by another primary (factory.py:132)."""
        registry = StrategyRegistry()
        registry.register("first", _FactoryTestStrategy, aliases=["shared"])
        with pytest.raises(ValueError, match="already registered for"):
            registry.register("second", _FactoryTestStrategy, aliases=["shared"])

    def test_unregister_removes_strategy_and_aliases(self) -> None:
        """unregister removes the strategy and its aliases (factory.py:151-153)."""
        registry = StrategyRegistry()
        registry.register("base", _FactoryTestStrategy, aliases=["a1", "a2"])
        registry.unregister("base")
        assert registry.get("base") is None
        assert registry.get("a1") is None
        assert registry.get("a2") is None
        assert "base" not in registry.primary_keys()
        remaining_keys = registry.keys()
        assert "a1" not in remaining_keys

    def test_get_returns_class_by_key_and_alias(self) -> None:
        """get resolves primary keys and aliases and returns None when missing (factory.py:166-167)."""
        registry = StrategyRegistry()
        registry.register("base", _FactoryTestStrategy, aliases=["alias"])
        assert registry.get("base") is _FactoryTestStrategy
        assert registry.get("alias") is _FactoryTestStrategy
        assert registry.get("nope") is None

    def test_keys_and_primary_keys(self) -> None:
        """keys includes aliases while primary_keys does not (factory.py:186, 195)."""
        registry = StrategyRegistry()
        registry.register("base", _FactoryTestStrategy, aliases=["a1", "a2"])
        assert registry.primary_keys() == ["base"]
        assert set(registry.keys()) == {"base", "a1", "a2"}

    def test_aliases_for_returns_sorted_aliases(self) -> None:
        """aliases_for returns sorted aliases and an empty list for unknown keys (factory.py:210-213)."""
        registry = StrategyRegistry()
        registry.register("base", _FactoryTestStrategy, aliases=["zeta", "alpha"])
        assert registry.aliases_for("base") == ["alpha", "zeta"]
        assert registry.aliases_for("nope") == []

    def test_create_instantiates_and_raises_for_unknown(self) -> None:
        """create builds an instance and raises ValueError for an unknown key (factory.py:231-234)."""
        registry = StrategyRegistry()
        registry.register("base", _FactoryTestStrategy)
        instance = registry.create("base", name="base")
        assert isinstance(instance, _FactoryTestStrategy)
        with pytest.raises(ValueError, match="Unknown strategy:"):
            registry.create("nope")

    def test_global_get_strategy_returns_class(self) -> None:
        """get_strategy resolves a registered key via the global registry (factory.py:268)."""
        from quant_trading.strategies.factory import get_registry

        key = "tmp_factory_probe_get"
        register_strategy(key, _FactoryTestStrategy)
        try:
            assert get_strategy(key) is _FactoryTestStrategy
            assert get_strategy("does_not_exist_factory") is None
        finally:
            get_registry().unregister(key)

    def test_global_create_strategy_instantiates_and_raises(self) -> None:
        """create_strategy builds an instance and raises ValueError for unknown keys (factory.py:285)."""
        from quant_trading.strategies.factory import get_registry

        key = "tmp_factory_probe_create"
        register_strategy(key, _FactoryTestStrategy)
        try:
            instance = create_strategy(key, name="probe")
            assert isinstance(instance, _FactoryTestStrategy)
            with pytest.raises(ValueError, match="Unknown strategy:"):
                create_strategy("does_not_exist_factory")
        finally:
            get_registry().unregister(key)

    def test_global_strategy_keys_includes_aliases(self) -> None:
        """strategy_keys returns primary keys plus aliases from the global registry (factory.py:305)."""
        from quant_trading.strategies.factory import get_registry

        key = "tmp_factory_probe_keys"
        register_strategy(key, _FactoryTestStrategy, aliases=["probe_alias"])
        try:
            keys = strategy_keys()
            assert key in keys
            assert "probe_alias" in keys
        finally:
            get_registry().unregister(key)


class _BoolParamStrategy(Strategy):
    """Strategy storing a bool parameter to hit continue branches."""

    def __init__(self, name: str = "Test", parameters: dict[str, object] | None = None) -> None:
        super().__init__(name, parameters or {"enabled": True})

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        return []


class _RollingValidateStrategy(Strategy):
    """Strategy whose validate_parameters raises to exercise set_parameter rollback."""

    def __init__(self) -> None:
        super().__init__("Test", {"period": 10.0})
        self.period = 10

    def validate_parameters(self) -> None:
        if self.period <= 0:
            raise ValueError("period must be positive")

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        return []


class _AlwaysFailingStrategy(Strategy):
    """Strategy whose validate_parameters always raises (exercises key-absent rollback)."""

    def __init__(self) -> None:
        super().__init__("Test", {})

    def validate_parameters(self) -> None:
        raise ValueError("always fails")

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        return []


class TestBaseFiniteHelpers:
    """Tests for the finite-coercion helpers in quant_trading/strategies/base.py.

    Covers base._finite (lines 47-59) and base._coerce_finite_float (lines 96-102).
    """

    def test_finite_bool_and_overflow(self) -> None:
        assert _finite_base(True) == 0.0
        assert _finite_base(False) == 0.0
        assert _finite_base(np.bool_(True)) == 0.0
        assert _finite_base(10**400) == 0.0
        assert _finite_base(10**400, default=-1.0) == -1.0

    def test_finite_real_and_fallback(self) -> None:
        assert _finite_base(1.5) == 1.5
        assert _finite_base(3) == 3.0
        assert _finite_base("3.14") == 3.14
        assert _finite_base(float("nan")) == 0.0
        assert _finite_base(float("inf")) == 0.0
        assert _finite_base(None) == 0.0
        assert _finite_base(object()) == 0.0

    def test_coerce_finite_float_reject_and_overflow(self) -> None:
        assert _coerce_finite_float_base(True) is None
        assert _coerce_finite_float_base(False) is None
        assert _coerce_finite_float_base(np.bool_(True)) is None
        assert _coerce_finite_float_base("nan") is None
        assert _coerce_finite_float_base(None) is None
        assert _coerce_finite_float_base(10**400) is None

    def test_coerce_finite_float_finite_and_non_finite(self) -> None:
        assert _coerce_finite_float_base(1.5) == 1.5
        assert _coerce_finite_float_base(3) == 3.0
        assert _coerce_finite_float_base(np.int64(7)) == 7.0
        assert _coerce_finite_float_base(float("nan")) is None
        assert _coerce_finite_float_base(float("inf")) is None


class TestSignalSerialization:
    """Tests for Signal serialization branches in quant_trading/strategies/base.py.

    Covers to_dict (lines 200-201, 247-266) and from_dict (lines 306-312).
    """

    def test_to_dict_price_none_and_value(self) -> None:
        assert Signal(symbol="AAPL", action="buy", price=None).to_dict()["price"] is None
        assert Signal(symbol="AAPL", action="buy", price=150.0).to_dict()["price"] == 150.0

    def test_to_dict_timestamp_branches(self) -> None:
        from datetime import datetime

        class _BadIso(datetime):
            def isoformat(self):
                raise RuntimeError("boom")

        assert (
            Signal(symbol="AAPL", action="buy", timestamp="not-a-date").to_dict()["timestamp"]  # type: ignore[arg-type]
            is None
        )
        assert (
            Signal(symbol="AAPL", action="buy", timestamp=_BadIso(2024, 1, 1)).to_dict()[
                "timestamp"
            ]
            is None
        )
        assert (
            Signal(symbol="AAPL", action="buy", timestamp=datetime(2024, 1, 1, 12)).to_dict()[
                "timestamp"
            ]
            == "2024-01-01T12:00:00"
        )

    def test_to_dict_metadata_symbol_action(self) -> None:
        assert (
            Signal(symbol="AAPL", action="buy", metadata="not-a-mapping").to_dict()["metadata"]  # type: ignore[arg-type]
            == {}
        )
        assert Signal(symbol="AAPL", action="buy", metadata={"k": "v"}).to_dict()["metadata"] == {
            "k": "v"
        }
        data = Signal(symbol=123, action=None).to_dict()  # type: ignore[arg-type]
        assert data["symbol"] == ""
        assert data["action"] == "hold"

    def test_to_dict_metadata_raise_returns_empty(self) -> None:
        from collections.abc import Mapping

        class _RaisingMapping(Mapping):
            def __getitem__(self, key):
                raise RuntimeError("boom")

            def __iter__(self):
                return iter(["a"])

            def __len__(self):
                return 1

        assert (
            Signal(symbol="AAPL", action="buy", metadata=_RaisingMapping()).to_dict()["metadata"]  # type: ignore[arg-type]
            == {}
        )

    def test_from_dict_reconstructs(self) -> None:
        from datetime import datetime

        signal = Signal.from_dict(
            {
                "symbol": "AAPL",
                "action": "buy",
                "strength": 0.5,
                "price": 150.0,
                "timestamp": "2024-01-01T12:00:00",
                "metadata": {"k": "v"},
            }
        )
        assert signal.symbol == "AAPL"
        assert signal.action == "buy"
        assert signal.strength == 0.5
        assert signal.price == 150.0
        assert signal.timestamp == datetime(2024, 1, 1, 12)
        assert signal.metadata == {"k": "v"}


class TestPositionCoverage:
    """Tests for Position serialization and computed properties in base.py.

    Covers market_value None branch (line 418), pnl (lines 437-439, 442),
    to_dict (lines 475-480), and from_dict (line 515).
    """

    def test_market_value_none_quantity(self) -> None:
        pos = Position(symbol="AAPL", quantity=10, current_price=100.0)
        pos.quantity = None  # type: ignore[assignment]
        assert pos.market_value == 0.0

    def test_pnl(self) -> None:
        pos = Position(symbol="AAPL", unrealized_pnl=100.0, realized_pnl=50.0)
        assert pos.pnl == 150.0

    def test_to_dict(self) -> None:
        pos = Position(
            symbol="AAPL",
            quantity=10,
            avg_price=10.0,
            current_price=12.0,
            unrealized_pnl=1.0,
            realized_pnl=2.0,
        )
        data = pos.to_dict()
        assert data["symbol"] == "AAPL"
        assert data["quantity"] == 10.0
        assert data["avg_price"] == 10.0

    def test_from_dict(self) -> None:
        pos = Position.from_dict({"symbol": "AAPL", "quantity": 5})
        assert pos.symbol == "AAPL"
        assert pos.quantity == 5.0


class TestStrategyBaseCoverage:
    """Tests for Strategy base-method branches in base.py.

    Covers validate_parameters default (line 623), update_positions (line 635),
    get_parameters continue (line 648), and __init_subclass sync continue (line 567).
    """

    def test_validate_parameters_default(self) -> None:
        class _Plain(Strategy):
            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
                return []

        _Plain("T").validate_parameters()

    def test_update_positions(self) -> None:
        class _Plain(Strategy):
            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
                return []

        strategy = _Plain("T")
        strategy.update_positions({"AAPL": Position(symbol="AAPL", quantity=1)})
        assert strategy.positions["AAPL"].quantity == 1.0

    def test_get_parameters_continues_for_bool(self) -> None:
        assert _BoolParamStrategy().get_parameters() == {"enabled": True}

    def test_init_subclass_continue_branch(self) -> None:
        _BoolParamStrategy().validate_parameters()


class TestSetParameterRollback:
    """Tests for set_parameter rollback branches in base.py (lines 696-711)."""

    def test_validation_failure_rolls_back(self) -> None:
        strategy = _RollingValidateStrategy()
        with pytest.raises(ValueError, match="period must be positive"):
            strategy.set_parameter("period", -1.0)
        assert strategy.parameters["period"] == 10.0
        assert strategy.period == 10

    def test_new_key_validation_failure_rolls_back(self) -> None:
        strategy = _AlwaysFailingStrategy()
        with pytest.raises(ValueError, match="always fails"):
            strategy.set_parameter("new_key", 1.0)
        assert "new_key" not in strategy.parameters


class TestFromConfig:
    """Tests for Strategy.from_config in base.py (lines 740-749)."""

    def test_from_config_missing_type_raises(self) -> None:
        with pytest.raises(ValueError, match="must contain 'type' key"):
            Strategy.from_config({"name": "x"})

    def test_from_config_creates_strategy(self) -> None:
        from quant_trading.strategies.factory import get_registry, register_strategy

        key = "tmp_base_from_config"
        register_strategy(key, _BoolParamStrategy)
        try:
            instance = Strategy.from_config({"type": key, "name": "Probe"})
            assert isinstance(instance, _BoolParamStrategy)
            assert instance.name == "Probe"
        finally:
            get_registry().unregister(key)


class TestStrategyManagerCoverage:
    """Tests for StrategyManager in base.py (lines 782, 796, 810, 822, 834-837)."""

    def test_add_remove_get_generate_all(self) -> None:
        manager = StrategyManager()

        class _Plain(Strategy):
            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
                return []

        one = _Plain("One")
        two = _Plain("Two")
        manager.add_strategy(one)
        manager.add_strategy(two)
        assert manager.get_strategy("One") is one
        assert manager.get_strategy("Missing") is None
        manager.remove_strategy("Two")
        assert manager.get_strategy("Two") is None
        signals = manager.generate_all_signals({})
        assert set(signals) == {"One"}


class TestRiskMetricsFiniteOverflow:
    """Tests for the local ``_finite`` helper nested in ``RiskMetrics.from_dict`` (risk/metrics.py:306-319).

    Every other ``_finite`` copy (formatting, report, limits, detector, base,
    sensitivity) is pinned for its ``10**400`` OverflowError branch in this
    file; the risk/metrics.py local copy was not. ``_finite`` is a nested
    function, so it is exercised indirectly through ``RiskMetrics.from_dict``.
    """

    def test_from_dict_overflow_error_returns_zero(self) -> None:
        """An oversized Real hits the OverflowError branch and returns 0.0 (risk/metrics.py:313-314)."""
        assert RiskMetrics.from_dict({"sharpe_ratio": 10**400}).sharpe_ratio == 0.0
        assert RiskMetrics.from_dict({"max_drawdown": 10**400}).max_drawdown == 0.0

    def test_from_dict_bool_returns_zero(self) -> None:
        """Bool is rejected before the Real check and returns 0.0 (risk/metrics.py:307-308)."""
        assert RiskMetrics.from_dict({"sharpe_ratio": True}).sharpe_ratio == 0.0
        assert RiskMetrics.from_dict({"sharpe_ratio": False}).sharpe_ratio == 0.0

    def test_from_dict_non_finite_returns_zero(self) -> None:
        """Non-finite Reals fail the final finiteness check and return 0.0 (risk/metrics.py:318-319)."""
        assert RiskMetrics.from_dict({"sharpe_ratio": float("inf")}).sharpe_ratio == 0.0
        assert RiskMetrics.from_dict({"sharpe_ratio": float("-inf")}).sharpe_ratio == 0.0
        assert RiskMetrics.from_dict({"sharpe_ratio": float("nan")}).sharpe_ratio == 0.0

    def test_from_dict_non_real_returns_zero(self) -> None:
        """Non-Real values fall through the float() conversion fallback to 0.0 (risk/metrics.py:315-319)."""
        for value in ("nan", None, object()):
            data = cast("dict[str, float]", {"sharpe_ratio": value})
            assert RiskMetrics.from_dict(data).sharpe_ratio == 0.0


class TestEngineFiniteHelpers:
    """Tests for the defensive helpers in backtest/engine.py.

    ``_coerce_finite_float`` (engine.py:93), ``_iso`` (engine.py:132), and
    ``_plain_signal_strength`` (engine.py:169) are module level and are
    imported directly. The nested ``_safe`` (engine.py:1094),
    ``_plain_int`` (engine.py:1120), and the ``_finite`` copy inside
    ``BacktestResult.from_dict`` (engine.py:1238) are exercised through
    ``BacktestResult.to_dict``/``from_dict``.
    """

    def test_coerce_finite_float_rejects_bool_and_non_real(self) -> None:
        """Returns None for bools/np.bool_ and non-Reals (engine.py:98-103)."""
        for value in (True, False, np.bool_(True), np.bool_(False), "nan", "3.14", None, object()):
            assert _coerce_finite_float_engine(value) is None

    def test_coerce_finite_float_converts_and_rejects_overflow(self) -> None:
        """Converts finite Reals and rejects non-finite/oversized values (engine.py:105-117)."""
        assert _coerce_finite_float_engine(1.5) == 1.5
        assert _coerce_finite_float_engine(3) == 3.0
        assert _coerce_finite_float_engine(np.float64(2.5)) == 2.5
        assert _coerce_finite_float_engine(Fraction(3, 2)) == 1.5
        assert _coerce_finite_float_engine(np.int64(7)) == 7.0
        assert _coerce_finite_float_engine(float("nan")) is None
        assert _coerce_finite_float_engine(float("inf")) is None
        assert _coerce_finite_float_engine(-float("inf")) is None
        assert _coerce_finite_float_engine(10**400) is None

    def test_iso_serializes_datetimes_and_rejects_others(self) -> None:
        """Returns isoformat strings for datetimes, None otherwise (engine.py:139-159)."""
        cases = [
            (datetime(2024, 1, 15, 12, 30, 45), "2024-01-15T12:30:45"),
            (pd.Timestamp("2024-01-15T12:30:45"), "2024-01-15T12:30:45"),
            (None, None),
            ("2024-01-15T12:30:45", None),
            (date(2024, 1, 15), None),
            (42, None),
            (Decimal("1.5"), None),
            (object(), None),
        ]
        for value, expected in cases:
            assert _iso_engine(cast("Any", value)) == expected

    def test_iso_broken_isoformat_returns_none(self) -> None:
        """A raising or non-str isoformat() returns None (engine.py:141-159)."""

        class _RaisingDatetime(datetime):
            def isoformat(self, *args: Any, **kwargs: Any) -> str:
                raise RuntimeError("boom")

        class _NonStrDatetime(datetime):
            def isoformat(self, *args: Any, **kwargs: Any) -> Any:
                return 42

        assert _iso_engine(_RaisingDatetime(2024, 1, 1)) is None
        assert _iso_engine(_NonStrDatetime(2024, 1, 1)) is None

    def test_plain_signal_strength_sanitizes_direct_mutation(self) -> None:
        """Returns a plain finite strength, or 0.0 when unusable (engine.py:211-219)."""
        signal: Any = Signal("AAPL", "buy", 0.5)
        assert _plain_signal_strength_engine(signal) == 0.5

        signal.strength = float("nan")
        assert _plain_signal_strength_engine(signal) == 0.0
        signal.strength = float("inf")
        assert _plain_signal_strength_engine(signal) == 0.0
        signal.strength = True
        assert _plain_signal_strength_engine(signal) == 0.0
        signal.strength = np.bool_(False)
        assert _plain_signal_strength_engine(signal) == 0.0
        signal.strength = "strong"
        assert _plain_signal_strength_engine(signal) == 0.0
        signal.strength = None
        assert _plain_signal_strength_engine(signal) == 0.0
        signal.strength = 10**400
        assert _plain_signal_strength_engine(signal) == 0.0
        signal.strength = Fraction(3, 2)
        assert _plain_signal_strength_engine(signal) == 1.5

    def test_to_dict_safe_bool_integral_and_unsupported(self) -> None:
        """_safe gates bools/Integrals/non-Reals/non-str keys and cycles (engine.py:1094-1117)."""

        class _FakeAnalysis:
            def __init__(self) -> None:
                self.data: dict[Any, Any] = {
                    "bool": True,
                    "np_bool": np.bool_(False),
                    "int": 7,
                    "np_int": np.int64(8),
                    "real": 2.5,
                    "non_finite": float("inf"),
                    "oversized": Fraction(10**400, 3),
                    "oversized_int": 10**400,
                    "neg_oversized_int": -(10**400),
                    "decimal": Decimal("1.5"),
                    "date": date(2024, 1, 1),
                    "set": {1, 2},
                    "bytes": b"x",
                    "none": None,
                    "text": "keep",
                    "tuple": (1, 2),
                    "list": [1, "two", None, True],
                    7: "int-key",
                }
                self.data["cyclic"] = self.data

            def to_dict(self) -> dict[Any, Any]:
                return self.data

        result = BacktestResult(
            equity_curve=pd.Series(dtype=float),
            trades=pd.DataFrame(),
            positions={},
            metrics=MagicMock(),
            start_date=datetime(2024, 1, 1),
            end_date=datetime(2024, 1, 2),
            initial_capital=100000.0,
            final_value=100000.0,
            total_return=0.0,
            total_return_pct=0.0,
        )
        result.trade_analysis = _FakeAnalysis()  # type: ignore[assignment]
        serialized = result.to_dict()["trade_analysis"]
        assert isinstance(serialized, dict)
        assert serialized["bool"] is True
        assert serialized["np_bool"] is False
        assert serialized["int"] == 7 and isinstance(serialized["int"], int)
        assert serialized["np_int"] == 8 and isinstance(serialized["np_int"], int)
        assert serialized["real"] == 2.5
        assert serialized["non_finite"] == 0.0
        assert serialized["oversized"] == 0.0
        assert serialized["oversized_int"] == 0.0
        assert serialized["neg_oversized_int"] == 0.0
        assert serialized["decimal"] is None
        assert serialized["date"] is None
        assert serialized["set"] is None
        assert serialized["bytes"] is None
        assert serialized["none"] is None
        assert serialized["text"] == "keep"
        assert serialized["tuple"] == [1, 2]
        assert serialized["list"] == [1, "two", None, True]
        assert serialized["7"] == "int-key"
        assert serialized["cyclic"] is None

    def test_to_dict_plain_int_branches(self) -> None:
        """_plain_int gates total_trades for bool/Integral/non-integral/non-coercible (engine.py:1120-1135)."""
        result = BacktestResult(
            equity_curve=pd.Series(dtype=float),
            trades=pd.DataFrame(),
            positions={},
            metrics=MagicMock(),
            start_date=datetime(2024, 1, 1),
            end_date=datetime(2024, 1, 2),
            initial_capital=100000.0,
            final_value=100000.0,
            total_return=0.0,
            total_return_pct=0.0,
        )
        cases = [
            (True, 0),
            (False, 0),
            (np.bool_(True), 0),
            (5, 5),
            (np.int64(7), 7),
            (5.0, 5),
            (Fraction(7, 2), 0),
            ("5", 0),
            (None, 0),
            (object(), 0),
            (10**400, 0),
            (float("nan"), 0),
            (float("inf"), 0),
            (-3, -3),
        ]
        for value, expected in cases:
            result.metrics.num_trades = cast("Any", value)
            assert result.to_dict()["total_trades"] == expected

    def test_from_dict_finite_helper_branches(self) -> None:
        """_finite in BacktestResult.from_dict sanitizes bool/overflow/non-finite/non-Real (engine.py:1238-1252)."""
        base = {
            "initial_capital": 100000.0,
            "final_value": 100000.0,
            "total_return": 0.0,
        }
        cases = [
            ("total_return", True, "total_return", 0.0),
            ("total_return", np.bool_(False), "total_return", 0.0),
            ("total_return", 10**400, "total_return", 0.0),
            ("total_return", float("inf"), "total_return", 0.0),
            ("total_return", float("-inf"), "total_return", 0.0),
            ("total_return", float("nan"), "total_return", 0.0),
            ("total_return", "nan", "total_return", 0.0),
            ("total_return", None, "total_return", 0.0),
            ("total_return", object(), "total_return", 0.0),
            ("initial_capital", 10**400, "initial_capital", 0.0),
            ("final_value", float("inf"), "final_value", 0.0),
            ("total_costs", Decimal("1.5"), "total_costs", 1.5),
            ("total_costs", Fraction(3, 2), "total_costs", 1.5),
        ]
        for key, value, attribute, expected in cases:
            data: dict[str, Any] = dict(base)
            data[key] = value
            result = BacktestResult.from_dict(data)
            assert getattr(result, attribute) == expected


class TestProvidersLatestOnlyMissingAppend:
    """Tests for _latest_only in data/providers.py.

    Covers the missing-append branch (providers.py:463-465): when a symbol's
    frame is None or empty and the symbol is not already recorded as missing,
    it is appended to latest.missing.
    """

    def test_latest_only_appends_empty_frame_symbol_not_already_missing(
        self,
    ) -> None:
        """An empty frame not already missing gets appended (providers.py:463-465)."""
        result = FetchResult()
        result.data["AAPL"] = MarketData(
            symbol="AAPL",
            data=pd.DataFrame(),
            source="synthetic",
            fetched_at=pd.Timestamp("2024-01-01"),
        )
        latest = _latest_only(result)
        assert "AAPL" in latest.missing

    def test_latest_only_skips_frame_when_symbol_already_missing(
        self,
    ) -> None:
        """An empty frame whose symbol is already missing is not re-appended (providers.py:463->465)."""
        result = FetchResult()
        result.missing = ["AAPL"]
        result.data["AAPL"] = MarketData(
            symbol="AAPL",
            data=pd.DataFrame(),
            source="synthetic",
            fetched_at=pd.Timestamp("2024-01-01"),
        )
        latest = _latest_only(result)
        assert latest.missing == ["AAPL"]


class TestLoggingCoverageGaps:
    def test_setup_logger_with_log_file(self, tmp_path) -> None:
        """setup_logger creates parent dir and file handler (logging.py:49-52)."""
        log_file = tmp_path / "sub" / "test.log"
        logger = setup_logger("quant_trading.doctest.logfile", log_file=str(log_file))
        assert any(isinstance(h, logging.FileHandler) for h in logger.handlers)
        assert log_file.parent.exists()
        clear_loggers("quant_trading.doctest.logfile")

    def test_clear_loggers_no_names_clears_root(self) -> None:
        """clear_loggers() with no args uses root logger name "" (logging.py:102)."""
        root = logging.getLogger()
        root.addHandler(logging.NullHandler())
        clear_loggers()
        assert len(logging.getLogger().handlers) == 0
        # restore nothing needed

    def test_clear_loggers_handler_close_raises(self) -> None:
        """clear_loggers swallows OSError/ValueError from handler.close() (logging.py:109-110)."""

        class _BadHandler(logging.Handler):
            def emit(self, record) -> None:  # pragma: no cover
                pass

            def close(self) -> None:
                raise ValueError("boom")

        logger = setup_logger("quant_trading.doctest.badclose")
        bad = _BadHandler()
        logger.addHandler(bad)
        # should not raise
        clear_loggers("quant_trading.doctest.badclose")
        assert len(logging.getLogger("quant_trading.doctest.badclose").handlers) == 0
