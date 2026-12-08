"""Cross-cutting serialization round-trip tests.

Discovers serializable dataclasses (``to_dict()``/``from_dict()``) and asserts a
stable serialization round-trip to catch drift.

For most classes this is full object equality: ``from_dict(to_dict(x)) == x``.
A few classes deliberately omit pandas-backed runtime state from ``to_dict()``
(``BacktestResult`` drops ``equity_curve``/``trades``/``positions``;
``BacktestRegimeAnalysis`` drops ``equity_curve``), so their dataclass ``__eq__``
cannot compare the omitted fields meaningfully. For those we assert serialized-
form stability instead: ``from_dict(to_dict(x)).to_dict() == x.to_dict()``.
"""

import dataclasses
import importlib
import pkgutil
from datetime import datetime
from typing import Any, cast

import pandas as pd
import pytest

from quant_trading.backtest.analysis import BacktestRegimeAnalysis
from quant_trading.backtest.engine import BacktestResult, Trade
from quant_trading.backtest.metrics import BacktestMetrics
from quant_trading.backtest.trade_analysis import TradeAnalysis
from quant_trading.config.settings import (
    BacktestConfig,
    Config,
    DataConfig,
    PortfolioConfig,
    RiskConfig,
)
from quant_trading.data.providers import FetchResult, MarketData
from quant_trading.monte_carlo.simulator import MonteCarloResult
from quant_trading.optimization.base import OptimizationResult, ParameterGrid, ParameterSpace
from quant_trading.optimization.bayesian import BayesianOptimizerConfig
from quant_trading.optimization.walk_forward import WalkForwardResult, WalkForwardWindow
from quant_trading.portfolio.mean_variance import MeanVarianceResult
from quant_trading.portfolio.portfolio import Holding, Portfolio
from quant_trading.portfolio.rebalancer import RebalanceAction, RebalanceExecution, _RebalancePlan
from quant_trading.regime.detector import Regime, RegimeResult, RegimeSegment
from quant_trading.risk.limits import CheckResult, PortfolioLimit, PositionLimit
from quant_trading.risk.manager import PortfolioRisk
from quant_trading.risk.metrics import RiskMetrics
from quant_trading.strategies.base import Position, Signal

# Classes whose to_dict() omits or transforms runtime state (pandas/exception
# objects) so dataclass __eq__ is not meaningful: compare serialized form.
_DICT_STABLE = {BacktestResult, BacktestRegimeAnalysis, MarketData, FetchResult}


def _instances() -> list[tuple[type, Any]]:
    ts = datetime(2024, 1, 1, 12, 0, 0)
    metrics = BacktestMetrics()
    segment = RegimeSegment(
        regime=Regime.UNKNOWN,
        start=pd.Timestamp("2024-01-01"),
        end=pd.Timestamp("2024-01-02"),
        start_index=0,
        end_index=1,
        volatility=0.1,
        return_pct=0.05,
    )
    regime_result = RegimeResult(
        segments=[segment],
        regimes=[segment.regime],
        n_segments=1,
        current_regime=segment.regime,
    )
    window = WalkForwardWindow(
        train_start=datetime(2024, 1, 1),
        train_end=datetime(2024, 2, 1),
        test_start=datetime(2024, 2, 1),
        test_end=datetime(2024, 3, 1),
        best_params={"fast": 5},
    )
    backtest_result = BacktestResult(
        equity_curve=pd.Series(dtype=float),
        trades=pd.DataFrame(),
        positions=pd.DataFrame(),
        metrics=metrics,
        start_date=datetime(2024, 1, 1),
        end_date=datetime(2024, 1, 2),
        initial_capital=100000.0,
        final_value=100000.0,
        total_return=0.0,
        total_return_pct=0.0,
    )
    regime_analysis = BacktestRegimeAnalysis(
        result=regime_result,
        equity_curve=pd.Series(dtype=float),
    )
    return [
        (DataConfig, DataConfig()),
        (BacktestConfig, BacktestConfig()),
        (RiskConfig, RiskConfig()),
        (PortfolioConfig, PortfolioConfig()),
        (Config, Config()),
        (
            MonteCarloResult,
            MonteCarloResult(
                simulations=[metrics],
                original_metrics=metrics,
                n_simulations=1,
                confidence_level=0.95,
                start_time=datetime(2024, 1, 1),
                end_time=datetime(2024, 1, 2),
            ),
        ),
        (Signal, Signal(symbol="AAPL", action="buy", timestamp=ts, metadata={"key": "value"})),
        (Position, Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=160.0)),
        (Trade, Trade(symbol="AAPL", action="buy", quantity=100, price=150.0, timestamp=ts)),
        (WalkForwardWindow, window),
        (WalkForwardResult, WalkForwardResult(windows=[window])),
        (OptimizationResult, OptimizationResult(best_params={"x": 1}, best_score=1.0)),
        (BayesianOptimizerConfig, BayesianOptimizerConfig()),
        (
            ParameterSpace,
            ParameterSpace(name="fast", values=[5, 10, 15]),
        ),
        (
            ParameterGrid,
            ParameterGrid().add(ParameterSpace(name="fast", values=[5, 10, 15])),
        ),
        (RebalanceAction, RebalanceAction(symbol="AAPL", action="buy", quantity=10.0)),
        (
            RebalanceExecution,
            RebalanceExecution(symbol="AAPL", action="buy", requested_quantity=10.0),
        ),
        (_RebalancePlan, _RebalancePlan(cash=10000.0, fee_rate=0.001, positions={"AAPL": 5.0})),
        (
            MarketData,
            MarketData(
                symbol="AAPL",
                data=pd.DataFrame(
                    {"close": [100.0, 101.0]},
                    index=pd.to_datetime(["2024-01-01", "2024-01-02"]),
                ),
                source="synthetic",
                fetched_at=datetime(2024, 1, 1, 12, 0, 0),
                metadata={"interval": "1d"},
            ),
        ),
        (
            FetchResult,
            FetchResult(
                data={
                    "AAPL": MarketData(
                        symbol="AAPL",
                        data=pd.DataFrame({"close": [100.0]}),
                        source="synthetic",
                        fetched_at=datetime(2024, 1, 1),
                    )
                },
                errors={"MSFT": RuntimeError("boom")},
                missing=["GOOG"],
            ),
        ),
        (RegimeSegment, segment),
        (RegimeResult, regime_result),
        (Holding, Holding(symbol="AAPL", quantity=100, avg_cost=150.0, current_price=160.0)),
        (
            Portfolio,
            Portfolio(
                cash=10000.0,
                total_value=10000.0,
                holdings={"AAPL": Holding(symbol="AAPL")},
            ),
        ),
        (BacktestMetrics, metrics),
        (TradeAnalysis, TradeAnalysis()),
        (RiskMetrics, RiskMetrics()),
        (PortfolioRisk, PortfolioRisk()),
        (PositionLimit, PositionLimit()),
        (PortfolioLimit, PortfolioLimit()),
        (CheckResult, CheckResult(passed=True)),
        (
            MeanVarianceResult,
            MeanVarianceResult(
                weights={"AAPL": 0.6, "MSFT": 0.4},
                expected_return=0.1,
                expected_variance=0.02,
                expected_volatility=0.1414,
                success=True,
                message="Optimization successful",
            ),
        ),
        (BacktestResult, backtest_result),
        (BacktestRegimeAnalysis, regime_analysis),
    ]


@pytest.mark.parametrize(
    "cls,instance",
    _instances(),
    ids=[cls.__name__ for cls, _ in _instances()],
)
def test_serialization_round_trip(cls: type, instance: Any) -> None:
    """Serializable dataclasses must round-trip through to_dict/from_dict."""
    restored = cast(Any, cls).from_dict(instance.to_dict())
    if cls in _DICT_STABLE:
        assert restored.to_dict() == instance.to_dict()
    else:
        assert restored == instance


def test_walk_forward_window_from_dict_drops_unexpected_result_types() -> None:
    """WalkForwardWindow.from_dict coerces unexpected train/test result values to None.

    Covers the defensive branch at quant_trading/optimization/walk_forward.py:176
    where ``train_result``/``test_result`` are present but neither a dict nor a
    BacktestResult: the private ``_restore_result`` helper returns None for
    them, so the deserialized window keeps ``None`` for both fields.
    """
    from quant_trading.optimization.walk_forward import WalkForwardWindow

    data = {
        "train_start": "2024-01-01T00:00:00",
        "train_end": "2024-02-01T00:00:00",
        "test_start": "2024-02-01T00:00:00",
        "test_end": "2024-03-01T00:00:00",
        "best_params": {"fast": 5},
        "train_result": 42,
        "test_result": object(),
    }
    window = WalkForwardWindow.from_dict(data)
    assert window.train_result is None
    assert window.test_result is None
    assert window.best_params == {"fast": 5}


def test_walk_forward_result_from_dict_rejects_unexpected_combined_type() -> None:
    """WalkForwardResult.from_dict coerces an unexpected combined_test_result to None.

    Covers the defensive branch at quant_trading/optimization/walk_forward.py:278-279
    where ``combined_test_result`` is present but neither a dict nor a
    BacktestResult: it is silently dropped rather than propagated, so the
    deserialized result keeps ``combined_test_result=None``.
    """
    from quant_trading.optimization.walk_forward import WalkForwardResult

    data = {
        "windows": [],
        "combined_test_result": "not-a-backtest-result",
        "anchored": False,
    }
    result = WalkForwardResult.from_dict(data)
    assert result.combined_test_result is None
    assert result.anchored is False
    assert result.windows == []


def test_walk_forward_window_from_dict_restores_backtest_result_instance() -> None:
    """WalkForwardWindow.from_dict keeps an already-built BacktestResult (line 173).

    Covers the ``isinstance(value, BacktestResult)`` branch of ``_restore_result``:
    when ``train_result``/``test_result`` is already a ``BacktestResult`` it is
    returned unchanged rather than re-deserialized.
    """
    from quant_trading.optimization.walk_forward import WalkForwardWindow

    result = BacktestResult(
        equity_curve=pd.Series(dtype=float),
        trades=pd.DataFrame(),
        positions=pd.DataFrame(),
        metrics=BacktestMetrics(),
        start_date=datetime(2024, 1, 1),
        end_date=datetime(2024, 1, 2),
        initial_capital=100000.0,
        final_value=100000.0,
        total_return=0.0,
        total_return_pct=0.0,
    )
    data = {
        "train_start": "2024-01-01T00:00:00",
        "train_end": "2024-02-01T00:00:00",
        "test_start": "2024-02-01T00:00:00",
        "test_end": "2024-03-01T00:00:00",
        "best_params": {"fast": 5},
        "train_result": result,
        "test_result": result,
    }
    window = WalkForwardWindow.from_dict(data)
    assert window.train_result is result
    assert window.test_result is result
    assert window.best_params == {"fast": 5}


def test_walk_forward_window_from_dict_restores_backtest_result_from_dict() -> None:
    """WalkForwardWindow.from_dict rebuilds a BacktestResult from a dict (line 175).

    Covers the ``isinstance(value, dict)`` branch of ``_restore_result``: a dict
    payload is deserialized via ``BacktestResult.from_dict``.
    """
    from quant_trading.optimization.walk_forward import WalkForwardWindow

    result = BacktestResult(
        equity_curve=pd.Series(dtype=float),
        trades=pd.DataFrame(),
        positions=pd.DataFrame(),
        metrics=BacktestMetrics(),
        start_date=datetime(2024, 1, 1),
        end_date=datetime(2024, 1, 2),
        initial_capital=100000.0,
        final_value=100000.0,
        total_return=0.0,
        total_return_pct=0.0,
    )
    data = {
        "train_start": "2024-01-01T00:00:00",
        "train_end": "2024-02-01T00:00:00",
        "test_start": "2024-02-01T00:00:00",
        "test_end": "2024-03-01T00:00:00",
        "best_params": {"fast": 5},
        "train_result": result.to_dict(),
        "test_result": result.to_dict(),
    }
    window = WalkForwardWindow.from_dict(data)
    assert window.train_result is not None
    assert window.test_result is not None
    assert window.train_result.to_dict() == result.to_dict()
    assert window.test_result.to_dict() == result.to_dict()
    assert window.best_params == {"fast": 5}


def test_walk_forward_result_from_dict_restores_combined_test_result_from_dict() -> None:
    """WalkForwardResult.from_dict rebuilds combined_test_result from a dict (line 277).

    Covers the ``isinstance(combined, dict)`` branch: a dict payload for
    ``combined_test_result`` is deserialized via ``BacktestResult.from_dict``.
    """
    from quant_trading.optimization.walk_forward import WalkForwardResult

    result = BacktestResult(
        equity_curve=pd.Series(dtype=float),
        trades=pd.DataFrame(),
        positions=pd.DataFrame(),
        metrics=BacktestMetrics(),
        start_date=datetime(2024, 1, 1),
        end_date=datetime(2024, 1, 2),
        initial_capital=100000.0,
        final_value=100000.0,
        total_return=0.0,
        total_return_pct=0.0,
    )
    data = {
        "windows": [],
        "combined_test_result": result.to_dict(),
        "anchored": True,
    }
    restored = WalkForwardResult.from_dict(data)
    assert restored.combined_test_result is not None
    assert restored.combined_test_result.to_dict() == result.to_dict()
    assert restored.anchored is True
    assert restored.windows == []


def test_optimization_result_from_dict_coerces_datetime_start_time() -> None:
    """OptimizationResult.from_dict keeps a datetime start_time (base.py:755).

    Covers the datetime branch of the private ``_coerce_datetime`` helper in
    quant_trading/optimization/base.py: when ``start_time`` is already a
    ``datetime`` it is returned unchanged, so a round-trip preserves it.
    """
    from quant_trading.optimization.base import OptimizationResult

    start = datetime(2024, 1, 1, 12, 0, 0)
    data = {"best_params": {"x": 1}, "best_score": 1.0, "start_time": start}
    result = OptimizationResult.from_dict(data)
    assert result.start_time == start
    assert OptimizationResult.from_dict(result.to_dict()) == result


def test_optimization_result_from_dict_drops_uncoercible_start_time() -> None:
    """OptimizationResult.from_dict drops a non-coercible start_time (base.py:758).

    Covers the fallback branch of the private ``_coerce_datetime`` helper in
    quant_trading/optimization/base.py: when ``start_time`` is neither None,
    a datetime, nor an ISO-8601 string, it is coerced to None.
    """
    from quant_trading.optimization.base import OptimizationResult

    data = {"best_params": {"x": 1}, "best_score": 1.0, "start_time": 42}
    result = OptimizationResult.from_dict(data)
    assert result.start_time is None
    assert result.best_params == {"x": 1}
    assert result.best_score == 1.0


def test_optimization_result_from_dict_malformed_string_start_time_is_none() -> None:
    """OptimizationResult.from_dict drops a malformed (non-ISO) start_time string.

    A garbage timestamp string is "not coercible" and must resolve to None via
    the private ``_coerce_datetime`` helper (base.py), not raise.
    """
    from quant_trading.optimization.base import OptimizationResult

    data = {"best_params": {"x": 1}, "best_score": 1.0, "start_time": "not-a-date"}
    result = OptimizationResult.from_dict(data)
    assert result.start_time is None
    assert result.best_params == {"x": 1}


def test_every_dataclass_declares_to_dict_and_from_dict() -> None:
    """Every dataclass defined in ``quant_trading/`` must expose ``to_dict``/``from_dict``.

    This introspection guard complements the explicit round-trip cases above:
    it catches any new dataclass added to the package without the serialization
    methods, before it drifts out of the repo-wide serialization contract.
    Classes imported into a module (rather than defined there) are skipped so
    each dataclass is checked exactly once, where it is defined.
    """
    import quant_trading

    missing = []
    for module_info in pkgutil.walk_packages(quant_trading.__path__, prefix="quant_trading."):
        try:
            module = importlib.import_module(module_info.name)
        except Exception:  # noqa: BLE001, S112 - a module that cannot import is a separate failure
            continue
        for name, obj in vars(module).items():
            if not dataclasses.is_dataclass(obj) or not isinstance(obj, type):
                continue
            if getattr(obj, "__module__", None) != module_info.name:
                continue  # skip imported/re-exported dataclasses
            if "to_dict" not in obj.__dict__:
                missing.append(f"{module_info.name}.{name}.to_dict")
            if "from_dict" not in obj.__dict__:
                missing.append(f"{module_info.name}.{name}.from_dict")
    assert (
        not missing
    ), "dataclasses missing to_dict/from_dict (serialization contract):\n" + "\n".join(
        sorted(missing)
    )
