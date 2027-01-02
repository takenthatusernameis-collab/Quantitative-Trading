"""Tests for the optimization module."""

import importlib.util
import itertools
import json
import os
from collections.abc import Callable
from concurrent.futures import Future, _base
from concurrent.futures.process import BrokenProcessPool, ProcessPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest
from typing_extensions import Self

from quant_trading.backtest.engine import BacktestResult
from quant_trading.data.providers import DataManager, DataProvider, FetchResult
from quant_trading.optimization import (
    BaseOptimizer,
    GridSearch,
    OptimizationResult,
    ParameterGrid,
    ParameterSpace,
    RandomSearch,
    WalkForwardOptimizer,
    maximize_calmar,
    maximize_profit_factor,
    maximize_sharpe,
    maximize_sortino,
    maximize_total_return,
    maximize_win_rate,
    minimize_max_drawdown,
)

try:
    from quant_trading.optimization import BayesianOptimizer
except ImportError:
    BayesianOptimizer: Any = None  # type: ignore[no-redef]
try:
    from quant_trading.optimization.bayesian import BayesianOptimizerConfig
except ImportError:
    BayesianOptimizerConfig: Any = None  # type: ignore[no-redef]
from quant_trading.strategies.base import Signal, Strategy
from quant_trading.strategies.examples import MovingAverageCrossover, RSIStrategy


# Optional dependencies used by some tests. Tests that require them are
# skipped (not failed) when the dependency is unavailable so the suite is
# deterministic in any environment without network or extra packages.
def _module_available(name: str) -> bool:
    """Return True if a top-level module can be imported."""
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


_HAS_SKOPT = _module_available("skopt")
_HAS_YFINANCE = _module_available("yfinance")

skip_if_no_skopt = pytest.mark.skipif(
    not _HAS_SKOPT, reason="scikit-optimize (skopt) is not installed"
)
skip_if_no_yfinance = pytest.mark.skipif(not _HAS_YFINANCE, reason="yfinance is not installed")


class MockDataProvider(DataProvider):
    """Mock data provider for testing."""

    def __init__(self, data: dict[str, pd.DataFrame]) -> None:
        self._data = data
        self._name = "mock"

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
        from quant_trading.data.providers import MarketData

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
                    fetched_at=datetime(2026, 1, 15),
                )
            else:
                result.missing.append(symbol)
        return result

    def fetch_latest(self, symbols: list[str]) -> FetchResult:
        return self.fetch(symbols)

    def fetch_many(
        self,
        requests: list[dict[str, Any]],
    ) -> dict[str, FetchResult]:
        results = {}
        for req in requests:
            symbols = req.get("symbols", [])
            start = req.get("start")
            end = req.get("end")
            interval = req.get("interval", "1d")
            key = self._request_key(symbols, start, end, interval)
            results[key] = self.fetch(symbols, start, end, interval)
        return results


def create_test_data(symbol: str, days: int = 100, end: datetime | None = None) -> pd.DataFrame:
    """Create deterministic test price data."""
    np.random.seed(42)
    dates = pd.date_range(end=end or datetime(2026, 1, 15), periods=days, freq="D")
    returns = np.random.normal(0.0005, 0.02, days)
    prices = 100 * np.exp(np.cumsum(returns))

    df: pd.DataFrame = pd.DataFrame(
        {
            "open": prices * (1 + np.random.uniform(-0.005, 0.005, days)),
            "high": prices * (1 + np.random.uniform(0, 0.01, days)),
            "low": prices * (1 - np.random.uniform(0, 0.01, days)),
            "close": prices,
            "volume": np.random.randint(1000000, 10000000, days),
        },
        index=dates,
    )
    return df


def test_parameter_space_grid() -> None:
    """Test ParameterSpace grid generation."""
    space = ParameterSpace("test", min_val=1, max_val=5, step=1, param_type=int)
    values = space.generate_grid()
    assert values == [1, 2, 3, 4, 5]

    space_float = ParameterSpace("test", min_val=1.0, max_val=2.0, step=0.5)
    values = space_float.generate_grid()
    assert values == [1.0, 1.5, 2.0]

    space_values = ParameterSpace("test", values=[1, 2, 3, 5, 8])
    values = space_values.generate_grid()
    assert values == [1, 2, 3, 5, 8]


def test_parameter_space_random() -> None:
    """Test ParameterSpace random sampling."""
    space = ParameterSpace("test", min_val=0, max_val=10, param_type=int)
    samples = space.sample_random(5)
    assert len(samples) == 5
    assert all(0 <= s <= 10 for s in samples)
    assert all(isinstance(s, int) for s in samples)

    space_values = ParameterSpace("test", values=[1, 2, 3])
    samples = space_values.sample_random(10)
    assert len(samples) == 10
    assert all(s in [1, 2, 3] for s in samples)


def test_parameter_grid() -> None:
    """Test ParameterGrid combination generation."""
    grid = ParameterGrid()
    grid.add(ParameterSpace("a", values=[1, 2]))
    grid.add(ParameterSpace("b", values=[10, 20]))

    combos = grid.generate_combinations()
    assert len(combos) == 4
    assert {"a": 1, "b": 10} in combos
    assert {"a": 1, "b": 20} in combos
    assert {"a": 2, "b": 10} in combos
    assert {"a": 2, "b": 20} in combos


def test_parameter_grid_validator() -> None:
    """Test ParameterGrid with cross-parameter validator."""
    grid = ParameterGrid()
    grid.add(ParameterSpace("fast_period", values=[5, 10, 15], param_type=int))
    grid.add(ParameterSpace("slow_period", values=[10, 20, 30], param_type=int))
    grid.set_validator(lambda p: p["fast_period"] < p["slow_period"])

    combos = grid.generate_combinations()
    # Should filter out invalid combinations where fast_period >= slow_period
    assert all(c["fast_period"] < c["slow_period"] for c in combos)
    # Total combinations without filter: 3 * 3 = 9
    # Valid: (5,10), (5,20), (5,30), (10,20), (10,30), (15,20), (15,30) = 7
    assert len(combos) == 7


def test_parameter_grid_random() -> None:
    """Test ParameterGrid random sampling."""
    grid = ParameterGrid()
    grid.add(ParameterSpace("a", min_val=1, max_val=10, param_type=int))
    grid.add(ParameterSpace("b", values=[10, 20, 30]))

    combos = grid.sample_random(5)
    assert len(combos) == 5
    for combo in combos:
        assert "a" in combo
        assert "b" in combo
        assert 1 <= combo["a"] <= 10
        assert combo["b"] in [10, 20, 30]


def test_parameter_space_to_dict() -> None:
    """Test ParameterSpace.to_dict serialization."""
    space = ParameterSpace(
        "test_param",
        values=[1, 2, 3],
        min_val=0.0,
        max_val=10.0,
        step=1.0,
        distribution="log",
        param_type=int,
    )
    data = space.to_dict()

    assert data["name"] == "test_param"
    assert data["values"] == [1, 2, 3]
    assert data["min_val"] == 0.0
    assert data["max_val"] == 10.0
    assert data["step"] == 1.0
    assert data["distribution"] == "log"
    assert data["param_type"] == "int"


def test_parameter_space_to_dict_none_values() -> None:
    """Test ParameterSpace.to_dict with None values."""
    space = ParameterSpace("test_param", min_val=0.0, max_val=10.0, step=1.0, param_type=float)
    data = space.to_dict()

    assert data["name"] == "test_param"
    assert data["values"] is None
    assert data["min_val"] == 0.0
    assert data["max_val"] == 10.0
    assert data["step"] == 1.0
    assert data["distribution"] is None
    assert data["param_type"] == "float"


def test_parameter_space_from_dict() -> None:
    """Test ParameterSpace.from_dict deserialization."""
    data = {
        "name": "test_param",
        "values": [1, 2, 3],
        "min_val": 0.0,
        "max_val": 10.0,
        "step": 1.0,
        "distribution": "log",
        "param_type": "int",
    }
    space = ParameterSpace.from_dict(data)

    assert space.name == "test_param"
    assert space.values == [1, 2, 3]
    assert space.min_val == 0.0
    assert space.max_val == 10.0
    assert space.step == 1.0
    assert space.distribution == "log"
    assert space.param_type == int


def test_parameter_space_from_dict_defaults() -> None:
    """Test ParameterSpace.from_dict with missing optional fields."""
    data = {"name": "test_param", "values": []}
    space = ParameterSpace.from_dict(data)

    assert space.name == "test_param"
    assert space.values == []
    assert space.min_val is None
    assert space.max_val is None
    assert space.step is None
    assert space.distribution is None
    assert space.param_type == float


def test_parameter_space_round_trip() -> None:
    """Test ParameterSpace round-trip serialization."""
    original = ParameterSpace(
        "test_param",
        values=[1, 2, 3],
        min_val=0.0,
        max_val=10.0,
        step=1.0,
        distribution="log",
        param_type=int,
    )
    data = original.to_dict()
    restored = ParameterSpace.from_dict(data)

    assert restored.name == original.name
    assert restored.values == original.values
    assert restored.min_val == original.min_val
    assert restored.max_val == original.max_val
    assert restored.step == original.step
    assert restored.distribution == original.distribution
    assert restored.param_type == original.param_type


def test_parameter_grid_to_dict() -> None:
    """Test ParameterGrid.to_dict serialization."""
    grid = ParameterGrid()
    grid.add(ParameterSpace("a", values=[1, 2], param_type=int))
    grid.add(ParameterSpace("b", min_val=0.0, max_val=1.0, step=0.5, param_type=float))

    data = grid.to_dict()

    assert "spaces" in data
    assert "a" in data["spaces"]
    assert "b" in data["spaces"]
    assert data["spaces"]["a"]["name"] == "a"
    assert data["spaces"]["a"]["values"] == [1, 2]
    assert data["spaces"]["a"]["param_type"] == "int"
    assert data["spaces"]["b"]["name"] == "b"
    assert data["spaces"]["b"]["min_val"] == 0.0
    assert data["spaces"]["b"]["max_val"] == 1.0
    assert data["spaces"]["b"]["step"] == 0.5
    assert data["spaces"]["b"]["param_type"] == "float"


def test_parameter_grid_from_dict() -> None:
    """Test ParameterGrid.from_dict deserialization."""
    data = {
        "spaces": {
            "a": {"name": "a", "values": [1, 2], "param_type": "int"},
            "b": {"name": "b", "min_val": 0.0, "max_val": 1.0, "step": 0.5, "param_type": "float"},
        }
    }
    grid = ParameterGrid.from_dict(data)

    assert "a" in grid.spaces
    assert "b" in grid.spaces
    assert grid.spaces["a"].name == "a"
    assert grid.spaces["a"].values == [1, 2]
    assert grid.spaces["a"].param_type == int
    assert grid.spaces["b"].name == "b"
    assert grid.spaces["b"].min_val == 0.0
    assert grid.spaces["b"].max_val == 1.0
    assert grid.spaces["b"].step == 0.5
    assert grid.spaces["b"].param_type == float


def test_parameter_grid_round_trip() -> None:
    """Test ParameterGrid round-trip serialization."""
    original = ParameterGrid()
    original.add(ParameterSpace("a", values=[1, 2], param_type=int))
    original.add(ParameterSpace("b", min_val=0.0, max_val=1.0, step=0.5, param_type=float))

    data = original.to_dict()
    restored = ParameterGrid.from_dict(data)

    assert list(restored.spaces.keys()) == list(original.spaces.keys())
    for name in original.spaces:
        orig_space = original.spaces[name]
        rest_space = restored.spaces[name]
        assert rest_space.name == orig_space.name
        assert rest_space.values == orig_space.values
        assert rest_space.min_val == orig_space.min_val
        assert rest_space.max_val == orig_space.max_val
        assert rest_space.step == orig_space.step
        assert rest_space.distribution == orig_space.distribution
        assert rest_space.param_type == orig_space.param_type


def test_parameter_grid_from_dict_empty() -> None:
    """Test ParameterGrid.from_dict with empty spaces."""
    grid = ParameterGrid.from_dict({})
    assert grid.spaces == {}

    grid = ParameterGrid.from_dict({"spaces": {}})
    assert grid.spaces == {}


def test_objective_functions() -> None:
    """Test objective functions."""
    from quant_trading.backtest.metrics import BacktestMetrics

    equity_curve = pd.Series([100000, 101000, 102000, 101500, 103000])
    trades = pd.DataFrame(
        [
            {"pnl": 100},
            {"pnl": -50},
            {"pnl": 200},
        ]
    )

    metrics = BacktestMetrics()
    metrics.sharpe_ratio = 1.5
    metrics.total_return_pct = 3.0
    metrics.calmar_ratio = 2.0
    metrics.max_drawdown_pct = -2.0
    metrics.profit_factor = 2.5
    metrics.win_rate = 0.67
    metrics.sortino_ratio = 3.0
    metrics.num_trades = 3

    from quant_trading.backtest.engine import BacktestResult

    result = BacktestResult(
        equity_curve=equity_curve,
        trades=trades,
        positions={},
        metrics=metrics,
        start_date=datetime(2026, 1, 15) - timedelta(days=10),
        end_date=datetime(2026, 1, 15),
        initial_capital=100000.0,
        final_value=103000.0,
        total_return=3000.0,
        total_return_pct=3.0,
    )

    assert maximize_sharpe(result) == 1.5
    assert maximize_total_return(result) == 3.0
    assert maximize_calmar(result) == 2.0
    assert minimize_max_drawdown(result) == 2.0  # negative of -2.0
    assert maximize_profit_factor(result) == 2.5
    assert maximize_win_rate(result) == 0.67
    assert maximize_sortino(result) == 3.0


def test_maximize_sortino_none_returns_zero() -> None:
    """maximize_sortino returns 0.0 when the Sortino ratio is unset."""
    from quant_trading.backtest.engine import BacktestResult
    from quant_trading.backtest.metrics import BacktestMetrics

    metrics = BacktestMetrics()
    eq = pd.Series([100000, 105000], index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")])
    result = BacktestResult(
        equity_curve=eq,
        trades=pd.DataFrame(),
        positions={},
        metrics=metrics,
        start_date=pd.Timestamp("2024-01-01"),
        end_date=pd.Timestamp("2024-01-31"),
        initial_capital=100000,
        final_value=105000,
        total_return=5000,
        total_return_pct=5.0,
    )
    assert maximize_sortino(result) == 0.0


def test_grid_search() -> None:
    """Test GridSearch optimization."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    optimizer = GridSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        verbose=False,
    )

    result = optimizer.run()

    assert result.best_params is not None
    assert "fast_period" in result.best_params
    assert "slow_period" in result.best_params
    assert result.best_score != float("-inf")
    assert len(result.all_results) == 4


def test_grid_search_periods_per_year_is_threaded() -> None:
    """The optimizer must annualize its backtests with the requested period count."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[2], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[3], param_type=int))

    def _score(periods_per_year: int) -> float:
        optimizer = GridSearch(
            strategy_cls=MovingAverageCrossover,
            param_grid=param_grid,
            objective=maximize_sharpe,
            symbols=symbols,
            start=datetime(2026, 1, 15) - timedelta(days=50),
            end=datetime(2026, 1, 15),
            initial_capital=100000.0,
            data_manager=data_manager,
            periods_per_year=periods_per_year,
            verbose=False,
        )
        return optimizer.run().best_score

    assert _score(12) != pytest.approx(_score(252))


def test_random_search() -> None:
    """Test RandomSearch optimization."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", min_val=5, max_val=15, param_type=int))
    param_grid.add(ParameterSpace("slow_period", min_val=20, max_val=30, param_type=int))

    optimizer = RandomSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_iter=5,
        random_state=42,
        verbose=False,
    )

    result = optimizer.run()

    assert result.best_params is not None
    assert "fast_period" in result.best_params
    assert "slow_period" in result.best_params
    assert result.best_score != float("-inf")
    assert len(result.all_results) == 5


def test_optimization_result_to_dataframe() -> None:
    """Test OptimizationResult to_dataframe method."""
    from quant_trading.optimization.base import OptimizationResult

    result = OptimizationResult(
        best_params={"a": 1},
        best_score=1.0,
        all_results=[
            {"params": {"a": 1}, "score": 1.0},
            {"params": {"a": 2}, "score": 0.5},
        ],
    )

    df = result.to_dataframe()
    assert len(df) == 2
    assert list(df.columns) == ["params", "score"]


def test_optimization_result_get_top_n() -> None:
    """Test OptimizationResult get_top_n method."""
    from quant_trading.optimization.base import OptimizationResult

    result = OptimizationResult(
        best_params={"a": 1},
        best_score=1.0,
        all_results=[
            {"params": {"a": 1}, "score": 1.0},
            {"params": {"a": 2}, "score": 0.5},
            {"params": {"a": 3}, "score": 0.8},
        ],
    )

    top = result.get_top_n(2)
    assert len(top) == 2
    assert top[0]["score"] == 1.0
    assert top[1]["score"] == 0.8


def test_walk_forward_optimizer() -> None:
    """Test WalkForwardOptimizer."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=200)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    optimizer = WalkForwardOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=180),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_windows=3,
        train_size=0.7,
        anchored=True,
        optimizer="grid",
        verbose=False,
    )

    result = optimizer.run()

    assert len(result.windows) == 3
    for window in result.windows:
        assert window.best_params is not None
        assert window.train_result is not None
        assert window.test_result is not None

    df = result.to_dataframe()
    assert len(df) == 3
    assert "train_return_pct" in df.columns
    assert "test_return_pct" in df.columns

    summary = result.summary()
    assert "n_windows" in summary
    assert summary["n_windows"] == 3


def test_grid_search_with_multiple_symbols() -> None:
    """Test GridSearch with multiple symbols."""
    symbols = ["AAPL", "MSFT"]
    mock_data = {
        "AAPL": create_test_data("AAPL", days=60),
        "MSFT": create_test_data("MSFT", days=60),
    }
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    optimizer = GridSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        verbose=False,
    )

    result = optimizer.run()

    assert result.best_params is not None
    assert len(result.all_results) == 4


def test_random_search_different_objectives() -> None:
    """Test RandomSearch with different objective functions."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("period", values=[10, 14, 20], param_type=int))
    param_grid.add(ParameterSpace("oversold", values=[20, 30], param_type=int))
    param_grid.add(ParameterSpace("overbought", values=[70, 80], param_type=int))

    for objective in [
        maximize_sharpe,
        maximize_total_return,
        maximize_calmar,
        minimize_max_drawdown,
        maximize_profit_factor,
        maximize_win_rate,
    ]:
        optimizer = RandomSearch(
            strategy_cls=RSIStrategy,
            param_grid=param_grid,
            objective=objective,
            symbols=symbols,
            start=datetime(2026, 1, 15) - timedelta(days=50),
            end=datetime(2026, 1, 15),
            initial_capital=100000.0,
            data_manager=data_manager,
            n_iter=3,
            random_state=42,
            verbose=False,
        )

        result = optimizer.run()
        assert result.best_params is not None
        assert result.best_score != float("-inf")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


def test_walk_forward_combine_with_partial_windows() -> None:
    """Test WalkForwardOptimizer _combine_test_results with some None test results."""
    from quant_trading.backtest.engine import run_backtest
    from quant_trading.optimization.walk_forward import WalkForwardWindow

    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=100)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20], param_type=int))

    optimizer = WalkForwardOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=90),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_windows=2,
        train_size=0.5,
        anchored=True,
        verbose=False,
    )

    start_dt = datetime(2026, 1, 15) - timedelta(days=90)
    windows = [
        WalkForwardWindow(
            train_start=start_dt,
            train_end=start_dt + timedelta(days=30),
            test_start=start_dt + timedelta(days=30),
            test_end=start_dt + timedelta(days=60),
            best_params={"fast_period": 5, "slow_period": 20},
            test_result=None,
        ),
        WalkForwardWindow(
            train_start=start_dt,
            train_end=start_dt + timedelta(days=45),
            test_start=start_dt + timedelta(days=45),
            test_end=start_dt + timedelta(days=75),
            best_params={"fast_period": 5, "slow_period": 20},
        ),
    ]
    strategy = MovingAverageCrossover(fast_period=5, slow_period=20)
    windows[1].test_result = run_backtest(
        strategy=strategy,
        symbols=symbols,
        start=windows[1].test_start,
        end=windows[1].test_end,
        initial_capital=100000.0,
        data_manager=data_manager,
    )

    combined = optimizer._combine_test_results(windows)
    assert combined is not None


def test_parameter_space_log_distribution() -> None:
    """Test ParameterSpace log distribution sampling."""
    space = ParameterSpace("test", min_val=1, max_val=100, distribution="log")
    samples = space.sample_random(5, rng=np.random.default_rng(42))
    assert len(samples) == 5
    assert all(1 <= s <= 100 for s in samples)
    # Log distribution should produce values in range


@skip_if_no_skopt
def test_bayesian_optimizer() -> None:
    """Test BayesianOptimizer optimization."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", min_val=5, max_val=15, param_type=int))
    param_grid.add(ParameterSpace("slow_period", min_val=20, max_val=30, param_type=int))

    optimizer = BayesianOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_initial_points=3,
        n_calls=8,
        random_state=42,
        verbose=False,
    )

    result = optimizer.run()

    assert result.best_params is not None
    assert "fast_period" in result.best_params
    assert "slow_period" in result.best_params
    assert result.best_score != float("-inf")
    assert len(result.all_results) == 8


@skip_if_no_skopt
def test_bayesian_optimizer_config_from_dict_rejects_invalid_noise() -> None:
    """Invalid noise values are rejected by from_dict (no silent coercion)."""
    for noise in [
        float("nan"),
        float("inf"),
        -float("inf"),
        "not a number",
        None,
        True,
        False,
        -0.001,
    ]:
        with pytest.raises(ValueError, match="invalid noise"):
            BayesianOptimizerConfig.from_dict({"noise": noise})


@skip_if_no_skopt
def test_bayesian_optimizer_config_from_dict_accepts_valid_noise() -> None:
    """Valid noise values round-trip through from_dict unchanged."""
    for noise in [0.0, 1e-6, 0.001, 0.5, 1.0]:
        config = BayesianOptimizerConfig.from_dict({"noise": noise})
        assert config.noise == noise


@pytest.mark.parametrize(
    "field,value",
    [
        ("n_initial_points", True),
        ("n_initial_points", -1),
        ("n_initial_points", "10"),
        ("n_initial_points", float("nan")),
        ("n_calls", True),
        ("n_calls", 0),
        ("n_calls", -1),
        ("n_calls", "50"),
        ("acq_func", ""),
        ("acq_func", 123),
        ("acq_func", None),
        ("acq_optimizer", ""),
        ("acq_optimizer", 123),
        ("acq_optimizer", None),
        ("random_state", True),
        ("random_state", "42"),
        ("random_state", float("nan")),
        ("noise", True),
        ("noise", "not a number"),
        ("noise", None),
        ("noise", -0.001),
        ("noise", float("inf")),
    ],
)
@skip_if_no_skopt
def test_bayesian_optimizer_config_from_dict_rejects_invalid_fields(field: str, value: Any) -> None:
    """from_dict rejects invalid values for every field with a clear ValueError."""
    with pytest.raises(ValueError, match=f"invalid {field}"):
        BayesianOptimizerConfig.from_dict({field: value})


@skip_if_no_skopt
@pytest.mark.parametrize("field", ["n_initial_points", "n_calls", "random_state"])
@pytest.mark.parametrize("value", [2.5, 1.5, 3.0001])
def test_bayesian_config_rejects_fractional_int_fields(field: str, value: float) -> None:
    """Fractional floats for int-typed config fields are rejected, not truncated."""
    kwargs: dict[str, Any] = {field: cast(int, value)}
    # When testing n_calls, also set n_initial_points to a valid value
    if field == "n_calls":
        kwargs["n_initial_points"] = 1
    with pytest.raises(ValueError, match=f"invalid {field}: the value must be an integer"):
        BayesianOptimizerConfig(**kwargs)


@skip_if_no_skopt
@pytest.mark.parametrize("field", ["n_initial_points", "n_calls", "random_state"])
@pytest.mark.parametrize("value,expected", [(2.0, 2), (1.0, 1), (4.0, 4)])
def test_bayesian_config_coerces_integer_valued_float_int_fields(
    field: str, value: float, expected: int
) -> None:
    """Integer-valued floats for int-typed config fields are coerced to ``int``."""
    kwargs: dict[str, Any] = {field: cast(int, value)}
    # When testing n_calls, also set n_initial_points to a valid value
    if field == "n_calls":
        kwargs["n_initial_points"] = 1
    config = BayesianOptimizerConfig(**kwargs)
    stored = getattr(config, field)
    assert stored == expected
    assert isinstance(stored, int)


@skip_if_no_skopt
def test_bayesian_config_rejects_n_initial_points_above_n_calls() -> None:
    """``n_initial_points`` must not exceed ``n_calls``."""
    with pytest.raises(ValueError, match="must not exceed n_calls"):
        BayesianOptimizerConfig(n_initial_points=10, n_calls=5)


@skip_if_no_skopt
@pytest.mark.parametrize("n_initial_points", [0, -1])
def test_bayesian_config_rejects_non_positive_n_initial_points(
    n_initial_points: Any,
) -> None:
    """``n_initial_points`` must be at least 1 (scikit-optimize requires > 0)."""
    with pytest.raises(ValueError, match="invalid n_initial_points"):
        BayesianOptimizerConfig(n_initial_points=n_initial_points, n_calls=5)


@skip_if_no_skopt
@pytest.mark.parametrize("acq_func", ["bogus", "ei", "lcb", "EI ", " gp_hedge"])
def test_bayesian_config_rejects_unknown_acq_func(acq_func: str) -> None:
    with pytest.raises(ValueError, match="invalid acq_func"):
        BayesianOptimizerConfig(n_calls=5, n_initial_points=1, acq_func=acq_func)


@skip_if_no_skopt
@pytest.mark.parametrize(
    "acq_func",
    ["gp_hedge", "EI", "LCB", "MES", "PVRS", "PI", "EIps", "PIps"],
)
def test_bayesian_config_accepts_valid_acq_func(acq_func: str) -> None:
    config = BayesianOptimizerConfig(n_calls=5, n_initial_points=1, acq_func=acq_func)
    assert config.acq_func == acq_func


@skip_if_no_skopt
@pytest.mark.parametrize("field", ["n_initial_points", "n_calls", "random_state"])
@pytest.mark.parametrize("value", [2.5, 1.5, 3.0001])
def test_bayesian_optimizer_rejects_fractional_int_fields(field: str, value: float) -> None:
    """Fractional floats for int-typed optimizer fields are rejected, not truncated."""
    grid = ParameterGrid().add(ParameterSpace("fast_period", min_val=5, max_val=15, param_type=int))
    kwargs: dict[str, Any] = {field: cast(int, value)}
    # When testing n_calls, also set n_initial_points to a valid value
    if field == "n_calls":
        kwargs["n_initial_points"] = 1
    with pytest.raises(ValueError, match=f"invalid {field}: the value must be an integer"):
        BayesianOptimizer(strategy_cls=MovingAverageCrossover, param_grid=grid, **kwargs)


@skip_if_no_skopt
@pytest.mark.parametrize("field", ["n_initial_points", "n_calls", "random_state"])
@pytest.mark.parametrize("value,expected", [(2.0, 2), (1.0, 1), (4.0, 4)])
def test_bayesian_optimizer_coerces_integer_valued_float_int_fields(
    field: str, value: float, expected: int
) -> None:
    """Integer-valued floats for int-typed optimizer fields are coerced to ``int``."""
    grid = ParameterGrid().add(ParameterSpace("fast_period", min_val=5, max_val=15, param_type=int))
    kwargs: dict[str, Any] = {field: cast(int, value)}
    # When testing n_calls, also set n_initial_points to a valid value
    if field == "n_calls":
        kwargs["n_initial_points"] = 1
    optimizer = BayesianOptimizer(strategy_cls=MovingAverageCrossover, param_grid=grid, **kwargs)
    stored = getattr(optimizer, field)
    assert stored == expected
    assert isinstance(stored, int)


@skip_if_no_skopt
def test_bayesian_optimizer_rejects_n_initial_points_above_n_calls() -> None:
    """``n_initial_points`` must not exceed ``n_calls``."""
    grid = ParameterGrid().add(ParameterSpace("fast_period", min_val=5, max_val=15, param_type=int))
    with pytest.raises(ValueError, match="must not exceed n_calls"):
        BayesianOptimizer(
            strategy_cls=MovingAverageCrossover,
            param_grid=grid,
            n_initial_points=10,
            n_calls=5,
        )


def test_convert_to_native_list_tuple_and_ndarray() -> None:
    """_convert_to_native converts ndarray and list/tuple inputs to native types.

    Covers the ndarray ``.tolist()`` branch and the list/tuple comprehension
    branch of :func:`_convert_to_native`.
    """
    import numpy as np

    from quant_trading.optimization.bayesian import _convert_to_native

    assert _convert_to_native(np.array([1, 2])) == [1, 2]
    assert _convert_to_native([np.int64(1), np.float64(2.0)]) == [1, 2.0]
    assert _convert_to_native((np.int64(1), np.float64(2.0))) == [1, 2.0]
    assert _convert_to_native({"a": [np.int64(1)]}) == {"a": [1]}


@skip_if_no_skopt
def test_bayesian_optimizer_categorical() -> None:
    """Test BayesianOptimizer with categorical parameters."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10, 15], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 25, 30], param_type=int))

    optimizer = BayesianOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_initial_points=3,
        n_calls=8,
        random_state=42,
        verbose=False,
    )

    result = optimizer.run()

    assert result.best_params is not None
    assert "fast_period" in result.best_params
    assert "slow_period" in result.best_params
    assert result.best_score != float("-inf")
    assert len(result.all_results) == 8


@skip_if_no_skopt
def test_bayesian_optimizer_multiple_symbols() -> None:
    """Test BayesianOptimizer with multiple symbols."""
    symbols = ["AAPL", "MSFT"]
    mock_data = {
        "AAPL": create_test_data("AAPL", days=60),
        "MSFT": create_test_data("MSFT", days=60),
    }
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", min_val=5, max_val=15, param_type=int))
    param_grid.add(ParameterSpace("slow_period", min_val=20, max_val=30, param_type=int))

    optimizer = BayesianOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_initial_points=3,
        n_calls=8,
        random_state=42,
        verbose=False,
    )

    result = optimizer.run()

    assert result.best_params is not None
    assert len(result.all_results) == 8


@skip_if_no_skopt
def test_bayesian_optimizer_different_objectives() -> None:
    """Test BayesianOptimizer with different objective functions."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("period", min_val=10, max_val=20, param_type=int))
    param_grid.add(ParameterSpace("oversold", min_val=20, max_val=35, param_type=int))
    param_grid.add(ParameterSpace("overbought", min_val=65, max_val=80, param_type=int))

    for objective in [
        maximize_sharpe,
        maximize_total_return,
        maximize_calmar,
        minimize_max_drawdown,
        maximize_profit_factor,
        maximize_win_rate,
    ]:
        optimizer = BayesianOptimizer(
            strategy_cls=RSIStrategy,
            param_grid=param_grid,
            objective=objective,
            symbols=symbols,
            start=datetime(2026, 1, 15) - timedelta(days=50),
            end=datetime(2026, 1, 15),
            initial_capital=100000.0,
            data_manager=data_manager,
            n_initial_points=3,
            n_calls=8,
            random_state=42,
            verbose=False,
        )

        result = optimizer.run()
        assert result.best_params is not None
        assert result.best_score != float("-inf")


@skip_if_no_skopt
def test_walk_forward_with_bayesian() -> None:
    """Test WalkForwardOptimizer with Bayesian optimizer."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=200)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    optimizer = WalkForwardOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=180),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_windows=3,
        train_size=0.7,
        anchored=True,
        optimizer="bayesian",
        optimizer_kwargs={"n_initial_points": 2, "n_calls": 5, "random_state": 42},
        verbose=False,
    )

    result = optimizer.run()

    assert len(result.windows) == 3
    for window in result.windows:
        assert window.best_params is not None
        assert window.train_result is not None
        assert window.test_result is not None

    df = result.to_dataframe()
    assert len(df) == 3
    assert "train_return_pct" in df.columns
    assert "test_return_pct" in df.columns

    summary = result.summary()
    assert "n_windows" in summary
    assert summary["n_windows"] == 3


class RaisingStrategy(Strategy):
    """Strategy that raises ValueError in generate_signals for error handling tests."""

    def __init__(self, name: str = "Raising", **kwargs: Any) -> None:
        super().__init__(name, kwargs)

    def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
        raise ValueError("boom")


def test_parameter_space_requires_values_or_min() -> None:
    """Test ParameterSpace __post_init__ raises when neither values nor min_val provided."""
    with pytest.raises(ValueError, match="Either values or min_val must be provided"):
        ParameterSpace("test")


def test_parameter_space_generate_grid_fallback() -> None:
    """Test generate_grid returns empty list when min_val set but max_val/step not."""
    space = ParameterSpace("test", min_val=1.0)
    assert space.generate_grid() == []


@pytest.mark.parametrize("step", [0, 0.0, -1, -0.5])
def test_parameter_space_generate_grid_rejects_a_non_positive_step(step: float) -> None:
    """A step of zero would make the grid loop forever, so it is rejected."""
    space = ParameterSpace("test", min_val=1.0, max_val=5.0, step=step)
    with pytest.raises(ValueError, match="step must be greater than 0"):
        space.generate_grid()


def test_parameter_space_generate_grid_with_values_ignores_the_step() -> None:
    """An explicit list of values is used as it is, whatever the step is."""
    space = ParameterSpace("test", values=[1, 2, 3], step=0)
    assert space.generate_grid() == [1, 2, 3]


def test_parameter_space_generate_grid_rejects_an_inverted_range() -> None:
    """A minimum above the maximum cannot generate a grid."""
    space = ParameterSpace("test", min_val=5.0, max_val=2.0, step=1.0)
    with pytest.raises(ValueError, match="minimum.*greater than the maximum"):
        space.generate_grid()


def test_parameter_space_generate_grid_rejects_an_inverted_range_with_float_step() -> None:
    """An inverted range is rejected whatever the step size is."""
    space = ParameterSpace("test", min_val=10.0, max_val=1.0, step=0.5)
    with pytest.raises(ValueError, match="minimum.*greater than the maximum"):
        space.generate_grid()


def test_parameter_space_sample_random_fallback() -> None:
    """Test sample_random returns empty list when min_val set but max_val not."""
    space = ParameterSpace("test", min_val=1.0)
    assert space.sample_random(3) == []


def test_parameter_grid_empty_generate_combinations() -> None:
    """Test empty ParameterGrid generates a single empty combination."""
    grid = ParameterGrid()
    assert grid.generate_combinations() == [{}]


def test_parameter_grid_empty_sample_random() -> None:
    """Test empty ParameterGrid samples empty dicts."""
    grid = ParameterGrid()
    assert grid.sample_random(3) == [{}, {}, {}]


def test_parameter_grid_empty_sample_random_returns_independent_dicts() -> None:
    """Empty-grid samples must be independent dicts, not shared references."""
    grid = ParameterGrid()
    combos = grid.sample_random(3)
    assert combos[0] is not combos[1]
    assert combos[0] is not combos[2]
    combos[0]["x"] = 1.0
    assert combos[1] == {}
    assert combos[2] == {}


def test_optimization_result_duration_none() -> None:
    """Test duration_seconds is None when start/end not set."""
    result = OptimizationResult(best_params={}, best_score=0.0)
    assert result.duration_seconds is None


def test_optimization_result_duration_set() -> None:
    """Test duration_seconds calculates when start/end set."""
    start = datetime(2026, 1, 15)
    end = start + timedelta(seconds=5)
    result = OptimizationResult(best_params={}, best_score=0.0, start_time=start, end_time=end)
    assert result.duration_seconds == pytest.approx(5.0, abs=0.1)


def test_optimization_result_to_dataframe_empty() -> None:
    """Test to_dataframe returns empty DataFrame when no results."""
    result = OptimizationResult(best_params={}, best_score=0.0)
    df = result.to_dataframe()
    assert df.empty


def test_optimization_result_from_dict_rejects_invalid_best_score() -> None:
    """Invalid best_score values (bool, NaN, non-numeric) raise ValueError.
    Infinite values (inf, -inf) are accepted as sentinels.
    """
    import pytest

    invalid_cases = [
        float("nan"),
        "not a number",
        None,
        True,
        False,
    ]
    for invalid_value in invalid_cases:
        with pytest.raises(ValueError, match="invalid best_score"):
            OptimizationResult.from_dict({"best_score": invalid_value})

    # inf and -inf are valid sentinels
    result = OptimizationResult.from_dict({"best_score": float("inf")})
    assert result.best_score == float("inf")
    result = OptimizationResult.from_dict({"best_score": float("-inf")})
    assert result.best_score == float("-inf")


def test_optimization_result_from_dict_accepts_valid_best_score() -> None:
    """Valid finite best_score values are accepted."""
    result = OptimizationResult.from_dict({"best_score": 0.0})
    assert result.best_score == 0.0
    result = OptimizationResult.from_dict({"best_score": 1.5})
    assert result.best_score == 1.5
    result = OptimizationResult.from_dict({"best_score": -0.5})
    assert result.best_score == -0.5
    result = OptimizationResult.from_dict({"best_score": 100})
    assert result.best_score == 100.0
    # inf/-inf as sentinels
    result = OptimizationResult.from_dict({"best_score": float("inf")})
    assert result.best_score == float("inf")
    result = OptimizationResult.from_dict({"best_score": float("-inf")})
    assert result.best_score == float("-inf")


def test_optimization_result_constructor_rejects_invalid_best_score() -> None:
    """Direct construction with invalid best_score raises ValueError."""
    import pytest

    invalid_cases = [
        float("nan"),
        "not a number",
        None,
        True,
        False,
    ]
    for invalid_value in invalid_cases:
        with pytest.raises(ValueError, match="invalid best_score"):
            OptimizationResult(best_params={}, best_score=cast(float, invalid_value))

    # inf and -inf are valid sentinels
    result = OptimizationResult(best_params={}, best_score=float("inf"))
    assert result.best_score == float("inf")
    result = OptimizationResult(best_params={}, best_score=float("-inf"))
    assert result.best_score == float("-inf")


def test_base_optimizer_evaluate_params_error() -> None:
    """Test _evaluate_params catches ValueError and returns -inf score."""
    from quant_trading.optimization.base import BaseOptimizer, ParameterGrid, ParameterSpace

    class TestOptimizer(BaseOptimizer):
        def run(self) -> OptimizationResult:
            return OptimizationResult(best_params={}, best_score=0.0)

    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20], param_type=int))

    optimizer = TestOptimizer(
        strategy_cls=RaisingStrategy,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        verbose=True,
    )

    params, score, result = optimizer._evaluate_params({"fast_period": 5, "slow_period": 20})
    assert params == {"fast_period": 5, "slow_period": 20}
    assert score == float("-inf")
    assert result is None


def test_base_optimizer_evaluate_params_error_quiet() -> None:
    """_evaluate_params with verbose=False skips the error print (265->267)."""
    from quant_trading.optimization.base import BaseOptimizer, ParameterGrid, ParameterSpace

    class TestOptimizer(BaseOptimizer):
        def run(self) -> OptimizationResult:
            return OptimizationResult(best_params={}, best_score=0.0)

    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20], param_type=int))

    optimizer = TestOptimizer(
        strategy_cls=RaisingStrategy,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        verbose=False,
    )

    _params, score, result = optimizer._evaluate_params({"fast_period": 5, "slow_period": 20})
    assert score == float("-inf")
    assert result is None


def test_base_optimizer_evaluate_params_non_finite_score_verbose(
    capsys: pytest.CaptureFixture[Any],
) -> None:
    """_evaluate_params prints when verbose=True and objective returns non-finite score (base.py:1318)."""
    from quant_trading.optimization.base import BaseOptimizer, ParameterGrid, ParameterSpace

    class TestOptimizer(BaseOptimizer):
        def run(self) -> OptimizationResult:
            return OptimizationResult(best_params={}, best_score=0.0)

    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20], param_type=int))

    def objective_nan(_result: BacktestResult) -> float:
        return float("nan")

    optimizer = TestOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=objective_nan,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        verbose=True,
    )

    params, score, result = optimizer._evaluate_params({"fast_period": 5, "slow_period": 20})
    assert params == {"fast_period": 5, "slow_period": 20}
    assert score == float("-inf")
    assert result is None
    out = capsys.readouterr().out
    assert "Non-finite score nan for" in out
    assert "treating as failure" in out


def test_base_optimizer_evaluate_params_inf_score_verbose(
    capsys: pytest.CaptureFixture[Any],
) -> None:
    """_evaluate_params prints when verbose=True and objective returns inf score (base.py:1318)."""
    from quant_trading.optimization.base import BaseOptimizer, ParameterGrid, ParameterSpace

    class TestOptimizer(BaseOptimizer):
        def run(self) -> OptimizationResult:
            return OptimizationResult(best_params={}, best_score=0.0)

    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20], param_type=int))

    def objective_inf(_result: BacktestResult) -> float:
        return float("inf")

    optimizer = TestOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=objective_inf,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        verbose=True,
    )

    params, score, result = optimizer._evaluate_params({"fast_period": 5, "slow_period": 20})
    assert params == {"fast_period": 5, "slow_period": 20}
    assert score == float("-inf")
    assert result is None
    out = capsys.readouterr().out
    assert "Non-finite score inf for" in out
    assert "treating as failure" in out


def test_base_optimizer_n_jobs_minus_one_uses_cpu_count() -> None:
    """n_jobs=-1 resolves to os.cpu_count() (base.py:640-641)."""
    from quant_trading.optimization.base import BaseOptimizer, ParameterGrid, ParameterSpace

    class TestOptimizer(BaseOptimizer):
        def run(self) -> OptimizationResult:
            return OptimizationResult(best_params={}, best_score=0.0)

    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5], param_type=int))

    optimizer = TestOptimizer(
        strategy_cls=RaisingStrategy,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_jobs=-1,
    )
    expected = os.cpu_count() or 1
    assert optimizer.n_jobs == max(expected, 1)


def test_grid_search_verbose(capsys: pytest.CaptureFixture[Any]) -> None:
    """Test GridSearch verbose prints progress."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20], param_type=int))

    optimizer = GridSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        verbose=True,
    )

    optimizer.run()
    out = capsys.readouterr().out
    assert "GridSearch: Evaluating" in out
    assert "New best" in out
    assert "GridSearch complete" in out


def test_grid_search_n_combinations() -> None:
    """Test n_combinations property returns total count."""
    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("a", values=[1, 2]))
    param_grid.add(ParameterSpace("b", values=[10, 20]))
    optimizer = GridSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=["AAPL"],
        start=datetime(2026, 1, 15) - timedelta(days=10),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=DataManager([MockDataProvider({"AAPL": create_test_data("AAPL", 20)})]),
        verbose=False,
    )
    assert optimizer.n_combinations == 4


def _make_grid_search_n_combinations() -> GridSearch:
    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    return GridSearch(strategy_cls=None, param_grid=param_grid)


def test_grid_search_n_combinations_valid_count_is_plain_int() -> None:
    optimizer = _make_grid_search_n_combinations()
    assert optimizer.n_combinations == 2
    assert type(optimizer.n_combinations) is int


@pytest.mark.parametrize("value", [None, 123, "x", {"a": 1}, (1, 2)])
def test_grid_search_n_combinations_mutated_bad_values_return_plain_zero(value: object) -> None:
    optimizer = _make_grid_search_n_combinations()
    optimizer._combinations = value  # type: ignore[assignment]
    assert optimizer.n_combinations == 0
    assert type(optimizer.n_combinations) is int
    # Stored value is never mutated or coerced in place.
    assert optimizer._combinations is value


def test_grid_search_n_combinations_deleted_returns_plain_zero() -> None:
    optimizer = _make_grid_search_n_combinations()
    del optimizer._combinations
    assert optimizer.n_combinations == 0
    assert type(optimizer.n_combinations) is int
    assert not hasattr(optimizer, "_combinations")


def test_grid_search_n_combinations_replacement_list_returns_length() -> None:
    optimizer = _make_grid_search_n_combinations()
    replacement = [{"fast_period": 5}, {"fast_period": 10}, {"fast_period": 15}]
    optimizer._combinations = replacement
    assert optimizer.n_combinations == 3
    assert type(optimizer.n_combinations) is int
    assert optimizer._combinations is replacement


def test_grid_search_pytest_time_cap_respects_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The pytest-time combination cap is read from ``QT_TEST_MAX_GRID_COMBINATIONS``.

    The grid cap is only applied when ``PYTEST_CURRENT_TEST`` is set (i.e. under
    pytest) and the grid is larger than the cap. When the env var overrides the
    default, the sampled combination count matches the override rather than the
    built-in default of 60.
    """
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "test_grid_search_pytest_time_cap_respects_env")
    monkeypatch.setenv("QT_TEST_MAX_GRID_COMBINATIONS", "7")

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("a", values=[1, 2, 3, 4, 5]))
    param_grid.add(ParameterSpace("b", values=[10, 20, 30, 40, 50]))
    param_grid.add(ParameterSpace("c", values=[100, 200, 300, 400, 500]))
    optimizer = GridSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=["AAPL"],
        start=datetime(2026, 1, 15) - timedelta(days=10),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=DataManager([MockDataProvider({"AAPL": create_test_data("AAPL", 20)})]),
        verbose=False,
    )
    assert optimizer.n_combinations == 125
    optimizer.run()
    assert optimizer.n_combinations == 7


def test_random_search_pytest_time_cap_respects_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The pytest-time iteration cap is read from ``QT_TEST_MAX_RANDOM_ITERATIONS``.

    The random-search cap is only applied under pytest (``PYTEST_CURRENT_TEST``
    set) and only when the requested iteration count exceeds the cap. The
    override env var lowers the effective iteration count below the built-in
    default of 30.
    """
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "test_random_search_pytest_time_cap_respects_env")
    monkeypatch.setenv("QT_TEST_MAX_RANDOM_ITERATIONS", "5")

    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", min_val=5, max_val=15, param_type=int))
    param_grid.add(ParameterSpace("slow_period", min_val=20, max_val=30, param_type=int))

    optimizer = RandomSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_iter=200,
        verbose=False,
    )
    assert optimizer.n_iter == 200
    optimizer.run()
    assert optimizer.n_iter == 5


@skip_if_no_skopt
def test_bayesian_pytest_time_cap_respects_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The pytest-time Bayesian caps are read from the env vars.

    Both ``QT_TEST_MAX_BAYESIAN_CALLS`` and ``QT_TEST_MAX_BAYESIAN_INIT`` are
    honored when ``PYTEST_CURRENT_TEST`` is set and the requested values exceed
    the caps, so a run configured with large values still evaluates only the
    capped number of combinations.
    """
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "test_bayesian_pytest_time_cap_respects_env")
    monkeypatch.setenv("QT_TEST_MAX_BAYESIAN_CALLS", "6")
    monkeypatch.setenv("QT_TEST_MAX_BAYESIAN_INIT", "2")

    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", min_val=5, max_val=15, param_type=int))
    param_grid.add(ParameterSpace("slow_period", min_val=20, max_val=30, param_type=int))

    optimizer = BayesianOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_initial_points=50,
        n_calls=200,
        random_state=42,
        verbose=False,
    )
    assert optimizer.n_calls == 200
    assert optimizer.n_initial_points == 50
    result = optimizer.run()
    assert optimizer.n_calls == 6
    assert optimizer.n_initial_points == 2
    assert len(result.all_results) == 6


@skip_if_no_skopt
def test_bayesian_pytest_time_cap_disabled_outside_pytest(monkeypatch: pytest.MonkeyPatch) -> None:
    """When ``PYTEST_CURRENT_TEST`` is unset the caps are not applied.

    pytest itself sets ``PYTEST_CURRENT_TEST`` for every test, so the
    cap-ignoring branch (``if os.environ.get("PYTEST_CURRENT_TEST"):``
    False path) is never hit during a normal pytest run. Unsetting the var
    explicitly exercises that branch and confirms a non-pytest invocation
    honors the full requested ``n_calls`` / ``n_initial_points``.
    """
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", min_val=5, max_val=15, param_type=int))
    param_grid.add(ParameterSpace("slow_period", min_val=20, max_val=30, param_type=int))

    optimizer = BayesianOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_initial_points=3,
        n_calls=8,
        random_state=42,
        verbose=False,
    )
    assert optimizer.n_calls == 8
    assert optimizer.n_initial_points == 3
    result = optimizer.run()
    assert optimizer.n_calls == 8
    assert optimizer.n_initial_points == 3
    assert len(result.all_results) == 8


def test_random_search_verbose(capsys: pytest.CaptureFixture[Any]) -> None:
    """Test RandomSearch verbose prints progress."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", min_val=5, max_val=15, param_type=int))
    param_grid.add(ParameterSpace("slow_period", min_val=20, max_val=30, param_type=int))

    optimizer = RandomSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_iter=3,
        random_state=42,
        verbose=True,
    )

    optimizer.run()
    out = capsys.readouterr().out
    assert "RandomSearch: Evaluating" in out
    assert "New best" in out
    assert "RandomSearch complete" in out


def test_walk_forward_rolling_mode() -> None:
    """Test WalkForwardOptimizer with rolling (non-anchored) windows."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=200)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    optimizer = WalkForwardOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=180),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_windows=3,
        train_size=0.7,
        anchored=False,
        optimizer="grid",
        verbose=False,
    )

    result = optimizer.run()
    assert len(result.windows) >= 1
    for window in result.windows:
        assert window.best_params is not None
        assert window.train_result is not None
        assert window.test_result is not None


def test_walk_forward_step_size_override() -> None:
    """Test WalkForwardOptimizer with explicit step_size override."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=200)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20], param_type=int))

    optimizer = WalkForwardOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=180),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_windows=3,
        train_size=0.5,
        step_size=0.3,
        anchored=False,
        optimizer="grid",
        verbose=False,
    )

    result = optimizer.run()
    assert len(result.windows) >= 1


@pytest.mark.parametrize("anchored", [True, False])
@pytest.mark.parametrize("step_size", [0.3, 0.5, 0.75])
def test_walk_forward_windows_tile_the_full_period_for_sub_window_steps(
    anchored: bool, step_size: float
) -> None:
    """A step smaller than one window still tiles start to end.

    ``--wf-step-size`` is documented as a fraction of a window's span, and the
    README states that the windows tile the requested period exactly so no part
    of it is left untested. The last window's out-of-sample span must therefore
    reach ``end`` even when the step is smaller than a full window, otherwise the
    tail of the period is silently never evaluated out of sample.
    """
    optimizer = _walk_forward_optimizer(
        n_windows=4, train_size=0.6, step_size=step_size, anchored=anchored
    )
    windows = optimizer._generate_windows()

    assert windows, "expected at least one window"
    assert optimizer.start is not None
    assert optimizer.end is not None
    assert windows[0].test_start >= optimizer.start
    # The out-of-sample spans tile the requested period: the last window's test
    # span reaches the end, and consecutive test spans never overlap.
    assert windows[-1].test_end == optimizer.end
    for previous, current in itertools.pairwise(windows):
        assert current.test_start >= previous.test_end
        assert current.test_start == current.train_end


def test_walk_forward_unknown_optimizer() -> None:
    """Test WalkForwardOptimizer raises for unknown optimizer type."""
    optimizer = WalkForwardOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=ParameterGrid(),
        objective=maximize_sharpe,
        symbols=["AAPL"],
        start=datetime(2026, 1, 15) - timedelta(days=10),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=DataManager([MockDataProvider({"AAPL": create_test_data("AAPL", 20)})]),
        optimizer="unknown",
    )
    with pytest.raises(ValueError, match="Unknown optimizer type"):
        optimizer.run()


def test_walk_forward_no_dates() -> None:
    """Test WalkForwardOptimizer _generate_windows raises when dates not set."""
    optimizer = WalkForwardOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=ParameterGrid(),
        objective=maximize_sharpe,
        symbols=["AAPL"],
        start=None,
        end=None,
        initial_capital=100000.0,
        data_manager=DataManager([MockDataProvider({"AAPL": create_test_data("AAPL", 20)})]),
    )
    with pytest.raises(ValueError, match="start and end dates must be provided"):
        optimizer.run()


def _base_walk_forward_optimizer(**overrides: Any) -> WalkForwardOptimizer:
    kwargs: dict[str, Any] = {
        "strategy_cls": MovingAverageCrossover,
        "param_grid": ParameterGrid().add(
            ParameterSpace("fast_period", values=[5], param_type=int)
        ),
        "objective": maximize_sharpe,
        "symbols": ["AAPL"],
        "start": datetime(2026, 1, 15) - timedelta(days=10),
        "end": datetime(2026, 1, 15),
        "initial_capital": 100000.0,
        "data_manager": DataManager([MockDataProvider({"AAPL": create_test_data("AAPL", 20)})]),
    }
    kwargs.update(overrides)
    return WalkForwardOptimizer(**kwargs)


@pytest.mark.parametrize("step_size", [0.0, -0.5, 1.5])
def test_walk_forward_rejects_invalid_step_size(step_size: float) -> None:
    """WalkForwardOptimizer rejects step sizes outside the documented (0, 1] fraction."""
    with pytest.raises(ValueError, match="invalid step_size"):
        _base_walk_forward_optimizer(step_size=step_size)


@pytest.mark.parametrize("train_size", [0.0, -0.5, 1.5])
def test_walk_forward_rejects_invalid_train_size(train_size: float) -> None:
    """WalkForwardOptimizer rejects train sizes outside the documented (0, 1] range."""
    with pytest.raises(ValueError, match="invalid train_size"):
        _base_walk_forward_optimizer(train_size=train_size)


@pytest.mark.parametrize("n_windows", [0, -1])
def test_walk_forward_rejects_invalid_n_windows(n_windows: int) -> None:
    """WalkForwardOptimizer rejects n_windows below 1."""
    with pytest.raises(ValueError, match="invalid n_windows"):
        _base_walk_forward_optimizer(n_windows=n_windows)


def test_walk_forward_accepts_boundary_values() -> None:
    """Boundary step_size=1.0, train_size=1.0, and n_windows=1 construct cleanly."""
    optimizer = _base_walk_forward_optimizer(step_size=1.0, train_size=1.0, n_windows=1)
    assert optimizer.step_size == 1.0
    assert optimizer.train_size == 1.0
    assert optimizer.n_windows == 1


def test_walk_forward_combine_no_valid_windows() -> None:
    """Test _combine_test_results returns None when no windows have test results."""
    from quant_trading.optimization.walk_forward import WalkForwardOptimizer, WalkForwardWindow

    optimizer = WalkForwardOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=ParameterGrid(),
        objective=maximize_sharpe,
        symbols=["AAPL"],
        start=datetime(2026, 1, 15) - timedelta(days=10),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=DataManager([MockDataProvider({"AAPL": create_test_data("AAPL", 20)})]),
    )

    windows = [
        WalkForwardWindow(
            train_start=datetime(2026, 1, 15) - timedelta(days=5),
            train_end=datetime(2026, 1, 15) - timedelta(days=3),
            test_start=datetime(2026, 1, 15) - timedelta(days=3),
            test_end=datetime(2026, 1, 15),
            best_params={"fast_period": 5, "slow_period": 20},
            test_result=None,
        )
    ]
    combined = optimizer._combine_test_results(windows)
    assert combined is None


def test_walk_forward_combine_no_equity() -> None:
    """Test _combine_test_results returns None when equity curves have no data."""
    from quant_trading.backtest.engine import BacktestResult
    from quant_trading.backtest.metrics import BacktestMetrics
    from quant_trading.optimization.walk_forward import WalkForwardOptimizer, WalkForwardWindow

    optimizer = WalkForwardOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=ParameterGrid(),
        objective=maximize_sharpe,
        symbols=["AAPL"],
        start=datetime(2026, 1, 15) - timedelta(days=10),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=DataManager([MockDataProvider({"AAPL": create_test_data("AAPL", 20)})]),
    )

    # Create test result with single-point equity curve (no returns)
    metrics = BacktestMetrics()
    test_result = BacktestResult(
        equity_curve=pd.Series([100000.0], index=[datetime(2026, 1, 15)]),
        trades=pd.DataFrame(),
        positions={},
        metrics=metrics,
        start_date=datetime(2026, 1, 15) - timedelta(days=1),
        end_date=datetime(2026, 1, 15),
        initial_capital=100000.0,
        final_value=100000.0,
        total_return=0.0,
        total_return_pct=0.0,
    )

    windows = [
        WalkForwardWindow(
            train_start=datetime(2026, 1, 15) - timedelta(days=5),
            train_end=datetime(2026, 1, 15) - timedelta(days=3),
            test_start=datetime(2026, 1, 15) - timedelta(days=3),
            test_end=datetime(2026, 1, 15),
            best_params={"fast_period": 5, "slow_period": 20},
            test_result=test_result,
        )
    ]
    combined = optimizer._combine_test_results(windows)
    assert combined is None


def test_walk_forward_combine_chains_equity_across_windows() -> None:
    """Test _combine_test_results chains window equity curves instead of resetting.

    Each window's backtest starts fresh at initial_capital, so the combined
    out-of-sample curve must scale each subsequent window so it continues from
    the previous windows' final equity. Regression test for a bug where the
    combined curve reset to initial_capital at every window boundary.
    """
    from quant_trading.backtest.engine import BacktestResult
    from quant_trading.backtest.metrics import calculate_backtest_metrics
    from quant_trading.optimization.walk_forward import WalkForwardWindow

    optimizer = WalkForwardOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=ParameterGrid(),
        objective=maximize_sharpe,
        symbols=["AAPL"],
        start=datetime(2024, 1, 1),
        end=datetime(2024, 4, 1),
        initial_capital=100000.0,
        data_manager=DataManager([MockDataProvider({"AAPL": create_test_data("AAPL", 200)})]),
    )

    start_dt = datetime(2024, 1, 1)
    windows = [
        WalkForwardWindow(
            train_start=start_dt,
            train_end=datetime(2024, 2, 1),
            test_start=datetime(2024, 2, 1),
            test_end=datetime(2024, 3, 1),
            best_params={"fast_period": 5, "slow_period": 20},
        ),
        WalkForwardWindow(
            train_start=start_dt,
            train_end=datetime(2024, 3, 1),
            test_start=datetime(2024, 3, 1),
            test_end=datetime(2024, 4, 1),
            best_params={"fast_period": 5, "slow_period": 20},
        ),
    ]

    eq1 = pd.Series(
        [100000.0, 110000.0, 105000.0],
        index=pd.to_datetime(["2024-02-01", "2024-02-15", "2024-03-01"]),
    )
    eq2 = pd.Series(
        [100000.0, 95000.0, 100000.0],
        index=pd.to_datetime(["2024-03-01", "2024-03-15", "2024-04-01"]),
    )
    m1 = calculate_backtest_metrics(eq1)
    m2 = calculate_backtest_metrics(eq2)
    windows[0].test_result = BacktestResult(
        equity_curve=eq1,
        trades=pd.DataFrame(),
        positions={},
        metrics=m1,
        start_date=windows[0].test_start,
        end_date=windows[0].test_end,
        initial_capital=100000.0,
        final_value=eq1.iloc[-1],
        total_return=eq1.iloc[-1] - 100000.0,
        total_return_pct=(eq1.iloc[-1] / 100000.0 - 1) * 100,
    )
    windows[1].test_result = BacktestResult(
        equity_curve=eq2,
        trades=pd.DataFrame(),
        positions={},
        metrics=m2,
        start_date=windows[1].test_start,
        end_date=windows[1].test_end,
        initial_capital=100000.0,
        final_value=eq2.iloc[-1],
        total_return=eq2.iloc[-1] - 100000.0,
        total_return_pct=(eq2.iloc[-1] / 100000.0 - 1) * 100,
    )

    combined = optimizer._combine_test_results(windows)
    assert combined is not None
    # Window 1 ends at 105000; window 2 returns -5% from that base -> 99750,
    # then +5.26% -> 105000. Total chained return is +5.0% from initial capital.
    assert [round(float(v), 2) for v in combined.equity_curve.values] == [
        100000.0,
        110000.0,
        105000.0,
        99750.0,
        105000.0,
    ]
    assert abs(combined.total_return_pct - 5.0) < 1e-9


def test_walk_forward_combine_sums_window_costs() -> None:
    """The combined walk-forward result reports the total costs of all windows.

    Each window pays its own commission and slippage, so the combined result
    must expose their sum rather than zero or one window's costs.
    """
    from quant_trading.backtest.engine import BacktestResult
    from quant_trading.backtest.metrics import calculate_backtest_metrics
    from quant_trading.optimization.walk_forward import WalkForwardWindow

    optimizer = WalkForwardOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=ParameterGrid(),
        objective=maximize_sharpe,
        symbols=["AAPL"],
        start=datetime(2024, 1, 1),
        end=datetime(2024, 4, 1),
        initial_capital=100000.0,
        data_manager=DataManager([MockDataProvider({"AAPL": create_test_data("AAPL", 200)})]),
    )

    start_dt = datetime(2024, 1, 1)
    windows = [
        WalkForwardWindow(
            train_start=start_dt,
            train_end=datetime(2024, 2, 1),
            test_start=datetime(2024, 2, 1),
            test_end=datetime(2024, 3, 1),
            best_params={"fast_period": 5, "slow_period": 20},
        ),
        WalkForwardWindow(
            train_start=start_dt,
            train_end=datetime(2024, 3, 1),
            test_start=datetime(2024, 3, 1),
            test_end=datetime(2024, 4, 1),
            best_params={"fast_period": 5, "slow_period": 20},
        ),
    ]

    eq1 = pd.Series(
        [100000.0, 110000.0, 105000.0],
        index=pd.to_datetime(["2024-02-01", "2024-02-15", "2024-03-01"]),
    )
    eq2 = pd.Series(
        [100000.0, 95000.0, 100000.0],
        index=pd.to_datetime(["2024-03-01", "2024-03-15", "2024-04-01"]),
    )
    windows[0].test_result = BacktestResult(
        equity_curve=eq1,
        trades=pd.DataFrame(),
        positions={},
        metrics=calculate_backtest_metrics(eq1),
        start_date=windows[0].test_start,
        end_date=windows[0].test_end,
        initial_capital=100000.0,
        final_value=eq1.iloc[-1],
        total_return=eq1.iloc[-1] - 100000.0,
        total_return_pct=(eq1.iloc[-1] / 100000.0 - 1) * 100,
        total_costs=12.5,
    )
    windows[1].test_result = BacktestResult(
        equity_curve=eq2,
        trades=pd.DataFrame(),
        positions={},
        metrics=calculate_backtest_metrics(eq2),
        start_date=windows[1].test_start,
        end_date=windows[1].test_end,
        initial_capital=100000.0,
        final_value=eq2.iloc[-1],
        total_return=eq2.iloc[-1] - 100000.0,
        total_return_pct=(eq2.iloc[-1] / 100000.0 - 1) * 100,
        total_costs=7.25,
    )

    combined = optimizer._combine_test_results(windows)
    assert combined is not None
    assert combined.total_costs == pytest.approx(19.75)


WALK_FORWARD_START = datetime(2024, 1, 1)
WALK_FORWARD_END = datetime(2024, 6, 28)


def _walk_forward_optimizer(**overrides: Any) -> WalkForwardOptimizer:
    """Build a walk-forward optimizer over deterministic mock data."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=200, end=WALK_FORWARD_END)}
    data_manager = DataManager([MockDataProvider(mock_data)])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[2], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[5], param_type=int))

    settings: dict[str, Any] = {
        "strategy_cls": MovingAverageCrossover,
        "param_grid": param_grid,
        "objective": maximize_sharpe,
        "symbols": symbols,
        "start": WALK_FORWARD_START,
        "end": WALK_FORWARD_END,
        "initial_capital": 100000.0,
        "data_manager": data_manager,
        "n_windows": 4,
        "train_size": 0.6,
    }
    settings.update(overrides)
    return WalkForwardOptimizer(**settings)


@pytest.mark.parametrize("anchored", [True, False])
def test_walk_forward_test_periods_do_not_overlap(anchored: bool) -> None:
    """The out-of-sample periods of two windows never overlap.

    A period that is evaluated out-of-sample by two windows would be counted
    twice in the combined out-of-sample result, so the test period of a window
    stops where the next window's training period begins.
    """
    optimizer = _walk_forward_optimizer(anchored=anchored)
    windows = optimizer._generate_windows()

    assert len(windows) == optimizer.n_windows
    assert optimizer.start is not None
    assert optimizer.end is not None
    for previous, current in itertools.pairwise(windows):
        # The out-of-sample periods are chronological and never overlap.
        assert current.test_start >= previous.test_end
        # The test period follows the training period of its own window, so the
        # training data never reaches into the period it is scored on.
        assert current.test_start == current.train_end
        # The training period of a window never starts before the training
        # period of the previous window.
        assert current.train_start >= previous.train_start

    # The out-of-sample periods reach the end of the requested period, up to
    # the remainder of the last window.
    window_days = (optimizer.end - optimizer.start).days // optimizer.n_windows
    assert windows[-1].test_end <= optimizer.end
    assert (optimizer.end - windows[-1].test_end).days <= window_days


@pytest.mark.parametrize("anchored", [True, False])
def test_walk_forward_combined_equity_is_strictly_increasing(anchored: bool) -> None:
    """The combined out-of-sample equity curve is a valid time series.

    The combined curve is the chain of the windows' equity curves, so its
    index has to increase strictly: a period that appears twice would put the
    index out of order and break every time-series operation on it.
    """
    optimizer = _walk_forward_optimizer(anchored=anchored)
    result = optimizer.run()

    combined = result.combined_test_result
    assert combined is not None

    index = combined.equity_curve.index
    assert index.is_monotonic_increasing
    assert index.is_unique

    # Every bar of every window is in the combined curve exactly once.
    expected_bars = sum(
        len(w.test_result.equity_curve) - 1
        for w in result.windows
        if w.test_result is not None and len(w.test_result.equity_curve) >= 2
    )
    assert len(combined.equity_curve) == expected_bars + 1


def test_walk_forward_combined_pnl_is_the_chained_realized_pnl() -> None:
    """The combined result's realized PnL is the chained PnL of the windows.

    Every window's backtest starts fresh at the initial capital, so its PnL is
    booked in its own capital base. The combined account is the chain of those
    windows, so the combined PnL is the sum of the windows' PnL, each scaled by
    the factor that scales the window's equity curve.
    """
    optimizer = _walk_forward_optimizer()
    result = optimizer.run()

    combined = result.combined_test_result
    assert combined is not None

    cumulative = optimizer.initial_capital
    expected_pnl = 0.0
    for window in result.windows:
        test_result = window.test_result
        if test_result is None or len(test_result.equity_curve) < 2:
            continue
        scale = cumulative / optimizer.initial_capital
        trades = test_result.trades
        if not trades.empty and "pnl" in trades.columns:
            expected_pnl += scale * float(trades["pnl"].sum())
        cumulative = float(test_result.equity_curve.iloc[-1]) * scale

    assert combined.metrics.total_pnl == pytest.approx(expected_pnl)
    assert combined.final_value == pytest.approx(cumulative)


def test_walk_forward_combined_result_can_be_analyzed() -> None:
    """The combined out-of-sample result can be analyzed like any other result.

    The trade analysis looks equity values up by timestamp, which needs an
    index that increases strictly.
    """
    from quant_trading.backtest.trade_analysis import analyze_trades

    optimizer = _walk_forward_optimizer()
    result = optimizer.run()

    combined = result.combined_test_result
    assert combined is not None

    analysis = analyze_trades(combined)
    assert analysis.total_trades >= 0
    assert analysis.total_pnl == pytest.approx(combined.metrics.total_pnl)


def test_walk_forward_to_dataframe_is_json_safe() -> None:
    """``WalkForwardResult.to_dataframe()`` must be JSON-serializable.

    The frame's four date-boundary columns hold raw ``datetime`` objects, which
    are not JSON-serializable. A consumer that dumps the frame to JSON (for
    example ``examples/cli.py --walk-forward --output out.json``) would raise
    ``TypeError: Object of type Timestamp is not JSON serializable`` unless the
    boundaries are emitted as ISO-8601 strings, matching the contract already
    enforced by :meth:`WalkForwardWindow.to_dict`.
    """
    import json

    optimizer = _walk_forward_optimizer()
    result = optimizer.run()

    df = result.to_dataframe()
    assert not df.empty

    # The frame must round-trip through a JSON encoder with no default hook.
    records = json.loads(json.dumps(df.to_dict(orient="records")))

    # The serialized boundaries are ISO-8601 strings, not raw datetimes.
    first = records[0]
    for column in ("train_start", "train_end", "test_start", "test_end"):
        assert isinstance(
            first[column], str
        ), f"{column} serialized as {type(first[column]).__name__}, expected str"
        # The string must round-trip back to a datetime.
        datetime.fromisoformat(first[column])


def test_walk_forward_combine_drops_overlapping_points() -> None:
    """Overlapping out-of-sample periods are combined into one time series.

    The combined curve is a time series, so a point that is not later than the
    last emitted one is dropped instead of putting the index out of order.
    """
    from quant_trading.backtest.engine import BacktestResult
    from quant_trading.backtest.metrics import calculate_backtest_metrics
    from quant_trading.optimization.walk_forward import WalkForwardWindow

    optimizer = _walk_forward_optimizer()

    # The two windows share the 2024-03-15 bar, so their test periods overlap.
    eq1 = pd.Series(
        [100000.0, 110000.0, 105000.0],
        index=pd.to_datetime(["2024-02-01", "2024-02-15", "2024-03-15"]),
    )
    eq2 = pd.Series(
        [100000.0, 95000.0, 100000.0],
        index=pd.to_datetime(["2024-03-01", "2024-03-15", "2024-04-01"]),
    )
    windows = [
        WalkForwardWindow(
            train_start=WALK_FORWARD_START,
            train_end=datetime(2024, 2, 1),
            test_start=datetime(2024, 2, 1),
            test_end=datetime(2024, 3, 1),
            best_params={"fast_period": 5, "slow_period": 20},
            test_result=BacktestResult(
                equity_curve=eq1,
                trades=pd.DataFrame(),
                positions={},
                metrics=calculate_backtest_metrics(eq1),
                start_date=datetime(2024, 2, 1),
                end_date=datetime(2024, 3, 1),
                initial_capital=100000.0,
                final_value=eq1.iloc[-1],
                total_return=eq1.iloc[-1] - 100000.0,
                total_return_pct=(eq1.iloc[-1] / 100000.0 - 1) * 100,
            ),
        ),
        WalkForwardWindow(
            train_start=WALK_FORWARD_START,
            train_end=datetime(2024, 3, 1),
            test_start=datetime(2024, 3, 1),
            test_end=datetime(2024, 4, 1),
            best_params={"fast_period": 5, "slow_period": 20},
            test_result=BacktestResult(
                equity_curve=eq2,
                trades=pd.DataFrame(),
                positions={},
                metrics=calculate_backtest_metrics(eq2),
                start_date=datetime(2024, 3, 1),
                end_date=datetime(2024, 4, 1),
                initial_capital=100000.0,
                final_value=eq2.iloc[-1],
                total_return=eq2.iloc[-1] - 100000.0,
                total_return_pct=(eq2.iloc[-1] / 100000.0 - 1) * 100,
            ),
        ),
    ]

    combined = optimizer._combine_test_results(windows)
    assert combined is not None
    index = combined.equity_curve.index
    assert index.is_monotonic_increasing
    assert index.is_unique


def test_walk_forward_combine_window_with_no_new_points_does_not_update_cumulative() -> None:
    """A window whose every bar is already covered leaves cumulative_final unchanged.

    When a later window's test period is entirely contained in the previous
    windows' emitted range, every point is dropped by the ``timestamp <=
    last_timestamp`` filter and ``all_equity`` stays empty for that window, so
    the ``if all_equity:`` update at line 796 is skipped and the combined curve
    continues from the previous cumulative final.
    """
    from quant_trading.backtest.engine import BacktestResult
    from quant_trading.backtest.metrics import calculate_backtest_metrics
    from quant_trading.optimization.walk_forward import WalkForwardWindow

    optimizer = _walk_forward_optimizer()

    eq1 = pd.Series(
        [100000.0, 110000.0, 105000.0],
        index=pd.to_datetime(["2024-02-01", "2024-02-15", "2024-03-15"]),
    )
    # The second window's bars are all at or before the last emitted bar
    # (2024-03-15), so none of them survive the overlap filter.
    eq2 = pd.Series(
        [100000.0, 95000.0, 100000.0],
        index=pd.to_datetime(["2024-03-01", "2024-03-10", "2024-03-15"]),
    )
    windows = [
        WalkForwardWindow(
            train_start=WALK_FORWARD_START,
            train_end=datetime(2024, 2, 1),
            test_start=datetime(2024, 2, 1),
            test_end=datetime(2024, 3, 1),
            best_params={"fast_period": 5, "slow_period": 20},
            test_result=BacktestResult(
                equity_curve=eq1,
                trades=pd.DataFrame(),
                positions={},
                metrics=calculate_backtest_metrics(eq1),
                start_date=datetime(2024, 2, 1),
                end_date=datetime(2024, 3, 1),
                initial_capital=100000.0,
                final_value=eq1.iloc[-1],
                total_return=eq1.iloc[-1] - 100000.0,
                total_return_pct=(eq1.iloc[-1] / 100000.0 - 1) * 100,
            ),
        ),
        WalkForwardWindow(
            train_start=WALK_FORWARD_START,
            train_end=datetime(2024, 3, 1),
            test_start=datetime(2024, 3, 1),
            test_end=datetime(2024, 4, 1),
            best_params={"fast_period": 5, "slow_period": 20},
            test_result=BacktestResult(
                equity_curve=eq2,
                trades=pd.DataFrame(),
                positions={},
                metrics=calculate_backtest_metrics(eq2),
                start_date=datetime(2024, 3, 1),
                end_date=datetime(2024, 4, 1),
                initial_capital=100000.0,
                final_value=eq2.iloc[-1],
                total_return=eq2.iloc[-1] - 100000.0,
                total_return_pct=(eq2.iloc[-1] / 100000.0 - 1) * 100,
            ),
        ),
    ]

    combined = optimizer._combine_test_results(windows)
    assert combined is not None
    # The second window contributes nothing, so the combined curve is just the
    # first window's bars and the cumulative final is 105000.0 (unchanged).
    assert [round(float(v), 2) for v in combined.equity_curve.values] == [
        100000.0,
        110000.0,
        105000.0,
    ]


def test_walk_forward_combine_skips_short_curve_before_valid_window() -> None:
    """A single-point window is skipped before a window that contributes data.

    The first window's equity curve has only one bar, so ``len(eq) < 2``
    triggers ``continue`` and ``all_equity`` stays empty; the ``if all_equity:``
    guard at line 796 then skips the ``cumulative_final`` update for that
    window. The second window seeds the combined curve from the initial
    capital instead of from a stale cumulative final.
    """
    from quant_trading.backtest.engine import BacktestResult
    from quant_trading.backtest.metrics import calculate_backtest_metrics
    from quant_trading.optimization.walk_forward import WalkForwardWindow

    optimizer = _walk_forward_optimizer()

    # Single-point curve: skipped by the ``len(eq) < 2`` guard.
    eq_short = pd.Series(
        [100000.0],
        index=pd.to_datetime(["2024-02-01"]),
    )
    eq2 = pd.Series(
        [100000.0, 105000.0, 110000.0],
        index=pd.to_datetime(["2024-03-01", "2024-03-15", "2024-04-01"]),
    )
    windows = [
        WalkForwardWindow(
            train_start=WALK_FORWARD_START,
            train_end=datetime(2024, 2, 1),
            test_start=datetime(2024, 2, 1),
            test_end=datetime(2024, 3, 1),
            best_params={"fast_period": 5, "slow_period": 20},
            test_result=BacktestResult(
                equity_curve=eq_short,
                trades=pd.DataFrame(),
                positions={},
                metrics=calculate_backtest_metrics(eq_short),
                start_date=datetime(2024, 2, 1),
                end_date=datetime(2024, 3, 1),
                initial_capital=100000.0,
                final_value=100000.0,
                total_return=0.0,
                total_return_pct=0.0,
            ),
        ),
        WalkForwardWindow(
            train_start=WALK_FORWARD_START,
            train_end=datetime(2024, 3, 1),
            test_start=datetime(2024, 3, 1),
            test_end=datetime(2024, 4, 1),
            best_params={"fast_period": 5, "slow_period": 20},
            test_result=BacktestResult(
                equity_curve=eq2,
                trades=pd.DataFrame(),
                positions={},
                metrics=calculate_backtest_metrics(eq2),
                start_date=datetime(2024, 3, 1),
                end_date=datetime(2024, 4, 1),
                initial_capital=100000.0,
                final_value=eq2.iloc[-1],
                total_return=eq2.iloc[-1] - 100000.0,
                total_return_pct=(eq2.iloc[-1] / 100000.0 - 1) * 100,
            ),
        ),
    ]

    combined = optimizer._combine_test_results(windows)
    assert combined is not None
    # The short window is skipped, so the combined curve starts at the initial
    # capital and continues from the second window's bars (scale == 1.0).
    assert [round(float(v), 2) for v in combined.equity_curve.values] == [
        100000.0,
        105000.0,
        110000.0,
    ]


def test_walk_forward_verbose(capsys: pytest.CaptureFixture[Any]) -> None:
    """Test WalkForwardOptimizer verbose prints window progress."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=200)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20], param_type=int))

    optimizer = WalkForwardOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=180),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_windows=2,
        train_size=0.7,
        anchored=True,
        optimizer="grid",
        verbose=True,
    )

    optimizer.run()
    out = capsys.readouterr().out
    assert "WalkForwardOptimizer:" in out
    assert "Window 1/" in out
    assert "Train:" in out
    assert "Test:" in out
    assert "Best params" in out
    assert "Test return" in out
    assert "Test Sharpe" in out


def test_walk_forward_random_optimizer() -> None:
    """Test WalkForwardOptimizer with the RandomSearch optimizer branch."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=200)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20], param_type=int))

    optimizer = WalkForwardOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=180),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_windows=3,
        train_size=0.7,
        anchored=True,
        optimizer="random",
        optimizer_kwargs={"n_iter": 2, "random_state": 42},
        verbose=False,
    )

    result = optimizer.run()
    assert len(result.windows) == 3
    for window in result.windows:
        assert window.best_params is not None
        assert window.train_result is not None
        assert window.test_result is not None


def test_walk_forward_degenerate_break() -> None:
    """Test _generate_windows breaks when test_start >= test_end (empty testing window).

    With train_size=1.0, non-anchored, each window's testing period collapses to
    zero length (test_start == test_end), triggering the early break. The result
    is zero windows and a None combined result.
    """
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20], param_type=int))

    optimizer = WalkForwardOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=60),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_windows=3,
        train_size=1.0,
        anchored=False,
        optimizer="grid",
        verbose=False,
    )

    result = optimizer.run()
    assert result.windows == []
    assert result.combined_test_result is None


def test_convert_to_native() -> None:
    """Test _convert_to_native converts numpy/dict/list to native types."""
    from quant_trading.optimization.bayesian import _convert_to_native

    assert _convert_to_native(np.float64(1.5)) == 1.5
    assert _convert_to_native(np.array([1, 2, 3])) == [1, 2, 3]
    assert _convert_to_native([np.int64(1), np.float64(2.0)]) == [1, 2.0]
    assert _convert_to_native({"a": np.float64(3.0)}) == {"a": 3.0}
    assert _convert_to_native("scalar") == "scalar"


def test_bayesian_optimizer_import_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test BayesianOptimizer raises ImportError when scikit-optimize is missing."""
    import sys

    monkeypatch.setitem(sys.modules, "skopt", None)
    monkeypatch.setitem(sys.modules, "skopt.utils", None)
    with pytest.raises(ImportError, match="requires scikit-optimize"):
        BayesianOptimizer(
            strategy_cls=MovingAverageCrossover,
            param_grid=ParameterGrid(),
            objective=maximize_sharpe,
            symbols=["AAPL"],
            start=datetime(2026, 1, 15) - timedelta(days=10),
            end=datetime(2026, 1, 15),
            initial_capital=100000.0,
            data_manager=DataManager([MockDataProvider({"AAPL": create_test_data("AAPL", 20)})]),
        )


@skip_if_no_skopt
def test_bayesian_optimizer_default_objective() -> None:
    """Test BayesianOptimizer defaults to maximize_sharpe when objective is None."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    optimizer = BayesianOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=None,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_initial_points=2,
        n_calls=3,
        random_state=42,
        verbose=False,
    )
    assert optimizer.objective is maximize_sharpe


@skip_if_no_skopt
def test_bayesian_optimizer_log_prior() -> None:
    """Test BayesianOptimizer builds a log-uniform Real space for log distribution."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("scale", min_val=0.1, max_val=10.0, distribution="log"))

    optimizer = BayesianOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_initial_points=2,
        n_calls=3,
        random_state=42,
        verbose=False,
    )
    # The log-distributed float space should produce a Real with log-uniform prior
    space = optimizer._space
    assert len(space) == 2
    scale_dim = next(d for d in space if d.name == "scale")
    assert scale_dim.prior == "log-uniform"


@skip_if_no_skopt
def test_bayesian_optimizer_verbose(capsys: pytest.CaptureFixture[Any]) -> None:
    """Test BayesianOptimizer verbose prints progress."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    optimizer = BayesianOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_initial_points=1,
        n_calls=2,
        random_state=42,
        verbose=True,
    )

    optimizer.run()
    out = capsys.readouterr().out
    assert "BayesianOptimizer:" in out
    assert "BayesianOptimizer complete" in out


@skip_if_no_skopt
def test_bayesian_optimizer_non_finite_score_not_best() -> None:
    """A non-finite objective score is penalized (line 483) and never becomes best.

    The contract is that an all-non-finite evaluation set leaves
    ``best_params == {}`` and ``best_score == -inf`` (GridSearch-consistent),
    with ``all_results`` still populated.
    """
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    def non_finite_objective(result: Any) -> float:
        return float("nan")

    optimizer = BayesianOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=non_finite_objective,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_initial_points=1,
        n_calls=2,
        random_state=42,
        verbose=False,
    )
    result = optimizer.run()
    assert result.best_params == {}
    assert result.best_score == float("-inf")
    assert len(result.all_results) == optimizer.n_calls
    assert all(r["score"] == float("-inf") for r in result.all_results)  # every score penalized


@skip_if_no_skopt
def test_bayesian_optimizer_error_handling(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[Any]
) -> None:
    """Test BayesianOptimizer handles errors from the optimizer gracefully."""
    import skopt

    def raise_error(*args: Any, **kwargs: Any) -> None:
        raise ValueError("simulated skopt failure")

    monkeypatch.setattr(skopt, "gp_minimize", raise_error)

    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    optimizer = BayesianOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_initial_points=1,
        n_calls=2,
        random_state=42,
        verbose=True,
    )

    result = optimizer.run()
    out = capsys.readouterr().out
    assert "Bayesian optimization failed" in out
    assert result.best_score == float("-inf")
    assert result.best_params == {}
    assert result.error is not None
    assert "simulated skopt failure" in result.error


def test_walk_forward_result_to_dataframe_without_best_params() -> None:
    """WalkForwardResult.to_dataframe skips the param update when a window has no
    best_params (the `if w.best_params` False branch, 64->66)."""
    from quant_trading.optimization.walk_forward import WalkForwardResult, WalkForwardWindow

    window = WalkForwardWindow(
        train_start=datetime(2024, 1, 1),
        train_end=datetime(2024, 2, 1),
        test_start=datetime(2024, 2, 1),
        test_end=datetime(2024, 3, 1),
        best_params=None,
    )
    result = WalkForwardResult(windows=[window])
    df = result.to_dataframe()
    assert "window" in df.columns
    assert not any(c.startswith("param_") for c in df.columns)


def test_walk_forward_window_to_dict() -> None:
    """WalkForwardWindow.to_dict returns every field as JSON-safe values.

    The four date boundaries are serialized as ISO-8601 strings (consistent
    with every other ``to_dict`` in the codebase), so the result can be passed
    straight to ``json.dumps`` without a ``default`` hook.
    """
    from quant_trading.optimization.walk_forward import WalkForwardWindow

    window = WalkForwardWindow(
        train_start=datetime(2024, 1, 1),
        train_end=datetime(2024, 2, 1),
        test_start=datetime(2024, 2, 1),
        test_end=datetime(2024, 3, 1),
        best_params={"fast_period": 5},
        train_result=None,
        test_result=None,
    )
    result = window.to_dict()
    assert result == {
        "train_start": "2024-01-01T00:00:00",
        "train_end": "2024-02-01T00:00:00",
        "test_start": "2024-02-01T00:00:00",
        "test_end": "2024-03-01T00:00:00",
        "best_params": {"fast_period": 5},
        "train_result": None,
        "test_result": None,
    }
    # The serialized form must be JSON-safe (no raw datetime objects).
    import json

    json.dumps(result)


def test_walk_forward_with_failing_strategy_skips_test() -> None:
    """When every window's optimization yields an empty best_params dict (the
    strategy raises during backtesting), the test backtest is skipped for every
    window (the `if window.best_params` False branch, 299->279)."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=100)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20], param_type=int))

    optimizer = WalkForwardOptimizer(
        strategy_cls=RaisingStrategy,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=90),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_windows=2,
        train_size=0.5,
        verbose=False,
    )

    result = optimizer.run()
    assert len(result.windows) == 2
    for window in result.windows:
        assert window.best_params == {}
        assert window.test_result is None


def test_walk_forward_risk_free_rate_reaches_combined_metrics() -> None:
    """The configured risk-free rate must reach the combined test result's metrics.

    Regression test: the combined walk-forward result previously hardcoded
    ``risk_free_rate=0.02`` regardless of the configured value.
    """
    from quant_trading.backtest.engine import BacktestResult
    from quant_trading.backtest.metrics import calculate_backtest_metrics
    from quant_trading.optimization.walk_forward import WalkForwardWindow

    start_dt = datetime(2024, 1, 1)
    # Use equity curves with enough up/down moves that both Sharpe and
    # Sortino have non-zero denominators (a single downside bar yields 0.0).
    eq1 = pd.Series(
        [100000.0, 105000.0, 102000.0, 108000.0, 104000.0, 110000.0, 105000.0],
        index=pd.to_datetime(
            [
                "2024-02-01",
                "2024-02-06",
                "2024-02-11",
                "2024-02-16",
                "2024-02-21",
                "2024-02-26",
                "2024-03-01",
            ]
        ),
    )
    eq2 = pd.Series(
        [100000.0, 95000.0, 97000.0, 93000.0, 96000.0, 92000.0, 95000.0],
        index=pd.to_datetime(
            [
                "2024-03-01",
                "2024-03-06",
                "2024-03-11",
                "2024-03-16",
                "2024-03-21",
                "2024-03-26",
                "2024-04-01",
            ]
        ),
    )

    def build_optimizer(risk_free_rate: float) -> WalkForwardOptimizer:
        return WalkForwardOptimizer(
            strategy_cls=MovingAverageCrossover,
            param_grid=ParameterGrid(),
            objective=maximize_sharpe,
            symbols=["AAPL"],
            start=datetime(2024, 1, 1),
            end=datetime(2024, 4, 1),
            initial_capital=100000.0,
            risk_free_rate=risk_free_rate,
            data_manager=DataManager([MockDataProvider({"AAPL": create_test_data("AAPL", 200)})]),
        )

    optimizer_default = build_optimizer(0.02)
    optimizer_high = build_optimizer(0.10)

    def make_windows(optimizer: WalkForwardOptimizer) -> list[WalkForwardWindow]:
        m1 = calculate_backtest_metrics(eq1)
        m2 = calculate_backtest_metrics(eq2)
        return [
            WalkForwardWindow(
                train_start=start_dt,
                train_end=datetime(2024, 2, 1),
                test_start=datetime(2024, 2, 1),
                test_end=datetime(2024, 3, 1),
                best_params={"fast_period": 5, "slow_period": 20},
                test_result=BacktestResult(
                    equity_curve=eq1,
                    trades=pd.DataFrame(),
                    positions={},
                    metrics=m1,
                    start_date=datetime(2024, 2, 1),
                    end_date=datetime(2024, 3, 1),
                    initial_capital=100000.0,
                    final_value=eq1.iloc[-1],
                    total_return=eq1.iloc[-1] - 100000.0,
                    total_return_pct=(eq1.iloc[-1] / 100000.0 - 1) * 100,
                ),
            ),
            WalkForwardWindow(
                train_start=start_dt,
                train_end=datetime(2024, 3, 1),
                test_start=datetime(2024, 3, 1),
                test_end=datetime(2024, 4, 1),
                best_params={"fast_period": 5, "slow_period": 20},
                test_result=BacktestResult(
                    equity_curve=eq2,
                    trades=pd.DataFrame(),
                    positions={},
                    metrics=m2,
                    start_date=datetime(2024, 3, 1),
                    end_date=datetime(2024, 4, 1),
                    initial_capital=100000.0,
                    final_value=eq2.iloc[-1],
                    total_return=eq2.iloc[-1] - 100000.0,
                    total_return_pct=(eq2.iloc[-1] / 100000.0 - 1) * 100,
                ),
            ),
        ]

    combined_default = optimizer_default._combine_test_results(make_windows(optimizer_default))
    combined_high = optimizer_high._combine_test_results(make_windows(optimizer_high))

    assert combined_default is not None
    assert combined_high is not None
    assert combined_default.metrics.sharpe_ratio != 0.0
    assert combined_default.metrics.sortino_ratio != 0.0
    assert combined_high.metrics.sharpe_ratio != pytest.approx(
        combined_default.metrics.sharpe_ratio
    )
    assert combined_high.metrics.sortino_ratio != pytest.approx(
        combined_default.metrics.sortino_ratio
    )


@skip_if_no_skopt
def test_bayesian_optimizer_error_handling_quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    """When skopt fails and verbose is False, the except branch runs without
    printing (the `if self.verbose` False branch, 206->209)."""
    import skopt

    def raise_error(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("simulated skopt failure")

    monkeypatch.setattr(skopt, "gp_minimize", raise_error)

    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10]))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30]))

    optimizer = BayesianOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_initial_points=1,
        n_calls=2,
        random_state=42,
        verbose=False,
    )

    result = optimizer.run()
    assert result.best_score == float("-inf")
    assert result.best_params == {}
    assert result.error is not None
    assert "simulated skopt failure" in result.error


@skip_if_no_skopt
def test_bayesian_create_skopt_space_min_val_without_max() -> None:
    """A parameter space with min_val set but max_val None is skipped in
    _create_skopt_space (the `elif` fall-through, 119->115)."""
    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("slow", min_val=20, param_type=int))  # no max_val

    optimizer = BayesianOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=["AAPL"],
        start=datetime(2026, 1, 15) - timedelta(days=10),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=DataManager([MockDataProvider({"AAPL": create_test_data("AAPL", 20)})]),
    )

    space = optimizer._create_skopt_space()
    assert space == []


@skip_if_no_yfinance
def test_grid_search_parallel_verbose(capsys: pytest.CaptureFixture[Any]) -> None:
    """Test GridSearch parallel path prints progress and 'New best'."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    optimizer = GridSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        verbose=True,
        n_jobs=2,
    )

    result = optimizer.run()
    out = capsys.readouterr().out
    assert "GridSearch: Evaluating" in out
    assert "New best" in out
    assert "GridSearch complete" in out
    assert result.best_params is not None
    assert len(result.all_results) == 4


@skip_if_no_yfinance
def test_grid_search_parallel_integer_valued_float_n_jobs() -> None:
    """GridSearch accepts an integer-valued float n_jobs (e.g. 2.0).

    A float worker count used to reach ``ProcessPoolExecutor(max_workers=...)``
    unchanged and crash with ``TypeError: 'float' object cannot be interpreted
    as an integer``. It is now coerced to ``int`` at construction, so the
    parallel run completes.
    """
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    optimizer = GridSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_jobs=cast(int, 2.0),
    )
    assert optimizer.n_jobs == 2
    assert isinstance(optimizer.n_jobs, int)

    result = optimizer.run()
    assert len(result.all_results) == 4


@skip_if_no_yfinance
def test_grid_search_parallel_error_handling(capsys: pytest.CaptureFixture[Any]) -> None:
    """Test GridSearch parallel path catches worker errors and prints them."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    optimizer = GridSearch(
        strategy_cls=RaisingStrategy,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        verbose=True,
        n_jobs=2,
    )

    result = optimizer.run()
    out = capsys.readouterr().out
    assert "-> Error:" in out
    assert result.best_score == float("-inf")
    assert result.best_params == {}
    assert len(result.all_results) == 4


@skip_if_no_yfinance
def test_random_search_parallel_verbose(capsys: pytest.CaptureFixture[Any]) -> None:
    """Test RandomSearch parallel path prints progress and 'New best'."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", min_val=5, max_val=15, param_type=int))
    param_grid.add(ParameterSpace("slow_period", min_val=20, max_val=30, param_type=int))

    optimizer = RandomSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        verbose=True,
        n_jobs=2,
        n_iter=4,
        random_state=42,
    )

    result = optimizer.run()
    out = capsys.readouterr().out
    assert "RandomSearch: Evaluating" in out
    assert "New best" in out
    assert "RandomSearch complete" in out
    assert result.best_params is not None
    assert len(result.all_results) == 4


@skip_if_no_yfinance
def test_random_search_parallel_error_handling(capsys: pytest.CaptureFixture[Any]) -> None:
    """Test RandomSearch parallel path catches worker errors and prints them."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", min_val=5, max_val=15, param_type=int))
    param_grid.add(ParameterSpace("slow_period", min_val=20, max_val=30, param_type=int))

    optimizer = RandomSearch(
        strategy_cls=RaisingStrategy,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        verbose=True,
        n_jobs=2,
        n_iter=4,
        random_state=42,
    )

    result = optimizer.run()
    out = capsys.readouterr().out
    assert "-> Error:" in out
    assert result.best_score == float("-inf")
    assert result.best_params == {}
    assert len(result.all_results) == 4


def test_random_search_parallel_non_finite_objective_is_sanitized() -> None:
    """A NaN/inf objective score from a worker is recorded as a failure.

    Regression: the parallel worker returned the raw score and ``_run_parallel``
    recorded it in ``all_results`` unchanged, unlike the sequential path (which
    maps any non-finite score to ``-inf`` with a ``None`` result). The raw NaN
    poisoned best selection inputs, sorting, and JSON serialization.
    """
    grid = ParameterGrid().add(ParameterSpace("x", values=[1, 2], param_type=int))

    class _DummyStrategy(Strategy):
        def generate_signals(self, data: Any) -> list[Signal]:
            return []

    optimizer = RandomSearch(
        n_iter=2,
        random_state=42,
        strategy_cls=_DummyStrategy,
        param_grid=grid,
        n_jobs=2,
        verbose=False,
    )
    start = datetime(2024, 1, 1)
    end = datetime(2024, 1, 31)
    combinations = [{"x": 1}, {"x": 2}]

    def run_with(score: Any) -> tuple[list[dict[str, Any]], float, dict[str, Any], Any]:
        good = MagicMock()
        good.result.return_value = ({"x": 1}, 1.0, None)
        bad_result = MagicMock()
        bad_result.total_return_pct = 0.5
        bad_result.metrics.sharpe_ratio = 1.0
        bad = MagicMock()
        bad.result.return_value = ({"x": 2}, score, bad_result)
        with (
            patch("quant_trading.optimization.random_search.ProcessPoolExecutor") as executor,
            patch(
                "quant_trading.optimization.random_search.as_completed", return_value=[good, bad]
            ),
        ):
            executor.return_value.__enter__.return_value.submit.side_effect = [good, bad]
            return optimizer._run_parallel(combinations, [], float("-inf"), {}, None, start, end)

    for score in (float("nan"), float("inf"), float("-inf"), None, "not a number"):
        all_results, best_score, best_params, _ = run_with(score)
        assert [r["score"] for r in all_results] == [1.0, float("-inf")]
        # The failed evaluation contributes no metrics, matching the sequential path.
        assert all_results[1]["total_return_pct"] is None
        assert all_results[1]["sharpe_ratio"] is None
        assert best_score == 1.0
        assert best_params == {"x": 1}


def _nan_objective(_result: BacktestResult) -> float:
    """Module-level NaN objective (must be picklable for the parallel worker)."""
    return float("nan")


def test_random_search_parallel_non_finite_objective_end_to_end() -> None:
    """A real worker returning NaN produces -inf/None entries, not NaN scores."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    optimizer = RandomSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=_nan_objective,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_jobs=2,
        n_iter=4,
        random_state=42,
    )

    result = optimizer.run()
    assert len(result.all_results) == 4
    assert all(r["score"] == float("-inf") for r in result.all_results)
    assert all(r["total_return_pct"] is None for r in result.all_results)
    assert result.best_score == float("-inf")
    assert result.best_params == {}


def test_grid_search_parallel_non_finite_objective_is_sanitized() -> None:
    """A NaN/inf objective score from a worker is recorded as a failure.

    Regression: ``GridSearch._run_parallel`` recorded the raw score and
    result, unlike the sequential path (which maps any non-finite score to
    ``-inf`` with a ``None`` result) and unlike the parallel path after the
    RandomSearch fix. The raw NaN poisoned best selection inputs, sorting, and
    JSON serialization, and ``+inf`` could become ``best_score``.
    """
    grid = ParameterGrid().add(ParameterSpace("x", values=[1, 2], param_type=int))

    class _DummyStrategy(Strategy):
        def generate_signals(self, data: Any) -> list[Signal]:
            return []

    optimizer = GridSearch(
        strategy_cls=_DummyStrategy,
        param_grid=grid,
        n_jobs=2,
        verbose=False,
    )
    start = datetime(2024, 1, 1)
    end = datetime(2024, 1, 31)
    combinations = [{"x": 1}, {"x": 2}]

    def run_with(score: Any) -> tuple[list[dict[str, Any]], float, dict[str, Any], Any]:
        good = MagicMock()
        good.result.return_value = ({"x": 1}, 1.0, None)
        bad_result = MagicMock()
        bad_result.total_return_pct = 0.5
        bad_result.metrics.sharpe_ratio = 1.0
        bad = MagicMock()
        bad.result.return_value = ({"x": 2}, score, bad_result)
        with (
            patch("quant_trading.optimization.grid_search.ProcessPoolExecutor") as executor,
            patch("quant_trading.optimization.grid_search.as_completed", return_value=[good, bad]),
        ):
            executor.return_value.__enter__.return_value.submit.side_effect = [good, bad]
            return optimizer._run_parallel(
                len(combinations), [], float("-inf"), {}, None, start, end
            )

    for score in (float("nan"), float("inf"), float("-inf"), None, "not a number"):
        all_results, best_score, best_params, _ = run_with(score)
        assert [r["score"] for r in all_results] == [1.0, float("-inf")]
        # The failed evaluation contributes no metrics, matching the sequential path.
        assert all_results[1]["total_return_pct"] is None
        assert all_results[1]["sharpe_ratio"] is None
        assert best_score == 1.0
        assert best_params == {"x": 1}


def test_grid_search_parallel_non_finite_objective_end_to_end() -> None:
    """A real worker returning NaN produces -inf/None entries, not NaN scores."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    optimizer = GridSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=_nan_objective,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_jobs=2,
    )

    result = optimizer.run()
    assert len(result.all_results) == 4
    assert all(r["score"] == float("-inf") for r in result.all_results)
    assert all(r["total_return_pct"] is None for r in result.all_results)
    assert result.best_score == float("-inf")
    assert result.best_params == {}


@skip_if_no_yfinance
def test_grid_search_parallel_error_handling_quiet() -> None:
    """Test GridSearch parallel path catches worker errors silently (verbose=False)."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    optimizer = GridSearch(
        strategy_cls=RaisingStrategy,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        verbose=False,
        n_jobs=2,
    )

    result = optimizer.run()
    assert result.best_score == float("-inf")
    assert result.best_params == {}
    assert len(result.all_results) == 4


def test_grid_search_parallel_with_config() -> None:
    """Test GridSearch parallel path unwraps a Config into its DataConfig (line 173)."""
    from quant_trading.config.settings import Config, DataConfig

    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    optimizer = GridSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        config=Config(
            data=DataConfig(
                offline=True,
                provider="synthetic",
                synthetic_seed=42,
                synthetic_days=60,
            )
        ),
        verbose=False,
        n_jobs=2,
    )

    result = optimizer.run()
    assert result.best_params is not None
    assert len(result.all_results) == 4


@skip_if_no_yfinance
def test_random_search_parallel_error_handling_quiet() -> None:
    """Test RandomSearch parallel path catches worker errors silently (verbose=False)."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", min_val=5, max_val=15, param_type=int))
    param_grid.add(ParameterSpace("slow_period", min_val=20, max_val=30, param_type=int))

    optimizer = RandomSearch(
        strategy_cls=RaisingStrategy,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        verbose=False,
        n_jobs=2,
        n_iter=4,
        random_state=42,
    )

    result = optimizer.run()
    assert result.best_score == float("-inf")
    assert result.best_params == {}
    assert len(result.all_results) == 4


def test_random_search_parallel_with_config() -> None:
    """Test RandomSearch parallel path unwraps a Config into its DataConfig (line 185)."""
    from quant_trading.config.settings import Config, DataConfig

    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", min_val=5, max_val=15, param_type=int))
    param_grid.add(ParameterSpace("slow_period", min_val=20, max_val=30, param_type=int))

    optimizer = RandomSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        config=Config(
            data=DataConfig(
                offline=True,
                provider="synthetic",
                synthetic_seed=42,
                synthetic_days=60,
            )
        ),
        verbose=False,
        n_jobs=2,
        n_iter=4,
        random_state=42,
    )

    result = optimizer.run()
    assert result.best_params is not None
    assert len(result.all_results) == 4


def test_evaluate_params_worker_grid() -> None:
    """Test grid_search._evaluate_params_worker with offline DataConfig (lines 30-62)."""
    from quant_trading.config.settings import DataConfig
    from quant_trading.optimization.grid_search import _evaluate_params_worker

    data_config = DataConfig(offline=True, synthetic_seed=42, synthetic_days=60)
    params, _score, result = _evaluate_params_worker(
        MovingAverageCrossover,
        {},
        maximize_sharpe,
        ["AAPL"],
        datetime(2026, 1, 15) - timedelta(days=50),
        datetime(2026, 1, 15),
        100000.0,
        0.001,
        0.0005,
        "1d",
        252,
        data_config,
        {"fast_period": 5, "slow_period": 20},
    )
    assert params == {"fast_period": 5, "slow_period": 20}
    assert result is not None
    assert result.metrics is not None


@patch("quant_trading.backtest.engine.get_default_data_manager")
def test_evaluate_params_worker_grid_none_config(mock_get_default: MagicMock) -> None:
    """Test grid_search._evaluate_params_worker with data_config=None (line 39 False branch)."""
    from quant_trading.data.providers import DataManager
    from quant_trading.data.synthetic import create_synthetic_provider
    from quant_trading.optimization.grid_search import _evaluate_params_worker

    mock_get_default.return_value = DataManager(
        [create_synthetic_provider(["AAPL"], days=60, seed=42, end_date=datetime(2026, 1, 15))]
    )

    _params, _score, result = _evaluate_params_worker(
        MovingAverageCrossover,
        {},
        maximize_sharpe,
        ["AAPL"],
        datetime(2026, 1, 15) - timedelta(days=50),
        datetime(2026, 1, 15),
        100000.0,
        0.001,
        0.0005,
        "1d",
        252,
        None,
        {"fast_period": 5, "slow_period": 20},
    )
    assert result is not None


def test_evaluate_params_worker_grid_config_branch() -> None:
    """Test grid_search._evaluate_params_worker with a Config instance (line 40-41 branch)."""
    from quant_trading.config.settings import Config, DataConfig
    from quant_trading.optimization.grid_search import _evaluate_params_worker

    config = Config(
        data=DataConfig(
            offline=True,
            provider="synthetic",
            synthetic_seed=42,
            synthetic_days=60,
        )
    )
    _params, _score, result = _evaluate_params_worker(
        MovingAverageCrossover,
        {},
        maximize_sharpe,
        ["AAPL"],
        datetime(2026, 1, 15) - timedelta(days=50),
        datetime(2026, 1, 15),
        100000.0,
        0.001,
        0.0005,
        "1d",
        252,
        config,
        {"fast_period": 5, "slow_period": 20},
    )
    assert result is not None


def test_evaluate_params_worker_grid_fallthrough_branch() -> None:
    """Test grid_search._evaluate_params_worker with an unrecognized config object (fall-through branch)."""
    from types import SimpleNamespace

    from quant_trading.optimization.grid_search import _evaluate_params_worker

    data_config = SimpleNamespace(
        offline=True,
        provider="synthetic",
        synthetic_days=60,
        synthetic_seed=42,
        synthetic_end_date=None,
    )
    _params, _score, result = _evaluate_params_worker(
        MovingAverageCrossover,
        {},
        maximize_sharpe,
        ["AAPL"],
        datetime(2026, 1, 15) - timedelta(days=50),
        datetime(2026, 1, 15),
        100000.0,
        0.001,
        0.0005,
        "1d",
        252,
        data_config,
        {"fast_period": 5, "slow_period": 20},
    )
    assert result is not None


@skip_if_no_yfinance
def test_evaluate_params_worker_grid_error() -> None:
    """Test grid_search._evaluate_params_worker propagates worker errors."""
    from quant_trading.optimization.grid_search import _evaluate_params_worker

    with pytest.raises(ValueError, match="boom"):
        _evaluate_params_worker(
            RaisingStrategy,
            {},
            maximize_sharpe,
            ["AAPL"],
            datetime(2026, 1, 15) - timedelta(days=50),
            datetime(2026, 1, 15),
            100000.0,
            0.001,
            0.0005,
            "1d",
            252,
            None,
            {"fast_period": 5, "slow_period": 20},
        )


def test_evaluate_params_worker_random() -> None:
    """Test random_search._evaluate_params_worker with offline DataConfig (lines 32-64)."""
    from quant_trading.config.settings import DataConfig
    from quant_trading.optimization.random_search import _evaluate_params_worker

    data_config = DataConfig(offline=True, synthetic_seed=42, synthetic_days=60)
    params, _score, result = _evaluate_params_worker(
        MovingAverageCrossover,
        {},
        maximize_sharpe,
        ["AAPL"],
        datetime(2026, 1, 15) - timedelta(days=50),
        datetime(2026, 1, 15),
        100000.0,
        0.001,
        0.0005,
        "1d",
        252,
        data_config,
        {"fast_period": 5, "slow_period": 20},
    )
    assert params == {"fast_period": 5, "slow_period": 20}
    assert result is not None


@patch("quant_trading.backtest.engine.get_default_data_manager")
def test_evaluate_params_worker_random_none_config(mock_get_default: MagicMock) -> None:
    """Test random_search._evaluate_params_worker with data_config=None (line 41 False branch)."""
    from quant_trading.data.providers import DataManager
    from quant_trading.data.synthetic import create_synthetic_provider
    from quant_trading.optimization.random_search import _evaluate_params_worker

    mock_get_default.return_value = DataManager(
        [create_synthetic_provider(["AAPL"], days=60, seed=42, end_date=datetime(2026, 1, 15))]
    )

    _params, _score, result = _evaluate_params_worker(
        MovingAverageCrossover,
        {},
        maximize_sharpe,
        ["AAPL"],
        datetime(2026, 1, 15) - timedelta(days=50),
        datetime(2026, 1, 15),
        100000.0,
        0.001,
        0.0005,
        "1d",
        252,
        None,
        {"fast_period": 5, "slow_period": 20},
    )
    assert result is not None


def test_evaluate_params_worker_random_config_branch() -> None:
    """Test random_search._evaluate_params_worker with a Config instance (line 42-43 branch)."""
    from quant_trading.config.settings import Config, DataConfig
    from quant_trading.optimization.random_search import _evaluate_params_worker

    config = Config(
        data=DataConfig(
            offline=True,
            provider="synthetic",
            synthetic_seed=42,
            synthetic_days=60,
        )
    )
    _params, _score, result = _evaluate_params_worker(
        MovingAverageCrossover,
        {},
        maximize_sharpe,
        ["AAPL"],
        datetime(2026, 1, 15) - timedelta(days=50),
        datetime(2026, 1, 15),
        100000.0,
        0.001,
        0.0005,
        "1d",
        252,
        config,
        {"fast_period": 5, "slow_period": 20},
    )
    assert result is not None


def test_evaluate_params_worker_random_fallthrough_branch() -> None:
    """Test random_search._evaluate_params_worker with an unrecognized config object (fall-through branch)."""
    from types import SimpleNamespace

    from quant_trading.optimization.random_search import _evaluate_params_worker

    data_config = SimpleNamespace(
        offline=True,
        provider="synthetic",
        synthetic_days=60,
        synthetic_seed=42,
        synthetic_end_date=None,
    )
    _params, _score, result = _evaluate_params_worker(
        MovingAverageCrossover,
        {},
        maximize_sharpe,
        ["AAPL"],
        datetime(2026, 1, 15) - timedelta(days=50),
        datetime(2026, 1, 15),
        100000.0,
        0.001,
        0.0005,
        "1d",
        252,
        data_config,
        {"fast_period": 5, "slow_period": 20},
    )
    assert result is not None


@skip_if_no_yfinance
def test_evaluate_params_worker_random_error() -> None:
    """Test random_search._evaluate_params_worker propagates worker errors."""
    from quant_trading.optimization.random_search import _evaluate_params_worker

    with pytest.raises(ValueError, match="boom"):
        _evaluate_params_worker(
            RaisingStrategy,
            {},
            maximize_sharpe,
            ["AAPL"],
            datetime(2026, 1, 15) - timedelta(days=50),
            datetime(2026, 1, 15),
            100000.0,
            0.001,
            0.0005,
            "1d",
            252,
            None,
            {"fast_period": 5, "slow_period": 20},
        )


@skip_if_no_yfinance
def test_grid_search_parallel() -> None:
    """Test GridSearch optimization with parallel execution."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    optimizer = GridSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        verbose=False,
        n_jobs=2,
    )

    result = optimizer.run()

    assert result.best_params is not None
    assert "fast_period" in result.best_params
    assert "slow_period" in result.best_params
    assert result.best_score != float("-inf")
    assert len(result.all_results) == 4


class _WorkerDeathExecutor(ProcessPoolExecutor):
    """Executor whose workers die before running any task."""

    def submit(self, fn: Any, *args: Any, **kwargs: Any) -> Future[Any]:  # type: ignore[override]
        future: Future[Any] = _base.Future()
        future.set_exception(BrokenProcessPool("worker died"))
        return future


class _PartialWorkerDeathExecutor(ProcessPoolExecutor):
    """Executor whose first task succeeds but whose workers then die."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._submitted = 0

    def submit(self, fn: Any, *args: Any, **kwargs: Any) -> Future[Any]:  # type: ignore[override]
        self._submitted += 1
        if self._submitted == 1:
            return super().submit(fn, *args, **kwargs)
        future: Future[Any] = _base.Future()
        future.set_exception(BrokenProcessPool("worker died"))
        return future


def _make_parallel_optimizer(
    cls: type[BaseOptimizer], n_iter: int | None = None, verbose: bool = True
) -> BaseOptimizer:
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    param_grid.add(ParameterSpace("slow_period", values=[20, 30], param_type=int))

    kwargs: dict[str, Any] = {}
    if n_iter is not None:
        kwargs["n_iter"] = n_iter
    kwargs["verbose"] = verbose

    return cls(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        n_jobs=2,
        **kwargs,
    )


@skip_if_no_yfinance
def test_random_search_parallel() -> None:
    """Test RandomSearch optimization with parallel execution."""
    symbols = ["AAPL"]
    mock_data = {"AAPL": create_test_data("AAPL", days=60)}
    provider = MockDataProvider(mock_data)
    data_manager = DataManager([provider])

    param_grid = ParameterGrid()
    param_grid.add(ParameterSpace("fast_period", min_val=5, max_val=15, param_type=int))
    param_grid.add(ParameterSpace("slow_period", min_val=20, max_val=30, param_type=int))

    optimizer = RandomSearch(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=datetime(2026, 1, 15) - timedelta(days=50),
        end=datetime(2026, 1, 15),
        initial_capital=100000.0,
        data_manager=data_manager,
        verbose=False,
        n_jobs=2,
        n_iter=4,  # Ensure we have a fixed number of iterations
    )

    result = optimizer.run()

    assert result.best_params is not None
    assert "fast_period" in result.best_params
    assert "slow_period" in result.best_params
    assert result.best_score != float("-inf")
    assert len(result.all_results) == 4


def test_grid_search_parallel_worker_death_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test GridSearch falls back to sequential execution when all workers die."""
    import quant_trading.optimization.grid_search as grid_search_module

    optimizer = _make_parallel_optimizer(GridSearch)
    monkeypatch.setattr(grid_search_module, "ProcessPoolExecutor", _WorkerDeathExecutor)

    result = optimizer.run()

    assert result.best_params is not None
    assert "fast_period" in result.best_params
    assert "slow_period" in result.best_params
    assert result.best_score != float("-inf")
    assert len(result.all_results) == 4


def test_random_search_parallel_worker_death_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test RandomSearch falls back to sequential execution when all workers die."""
    import quant_trading.optimization.random_search as random_search_module

    optimizer = _make_parallel_optimizer(RandomSearch, n_iter=4)
    monkeypatch.setattr(random_search_module, "ProcessPoolExecutor", _WorkerDeathExecutor)

    result = optimizer.run()

    assert result.best_params is not None
    assert "fast_period" in result.best_params
    assert "slow_period" in result.best_params
    assert result.best_score != float("-inf")
    assert len(result.all_results) == 4


@skip_if_no_yfinance
def test_grid_search_parallel_partial_worker_death_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test GridSearch mixes successful parallel results with sequential retries."""
    import quant_trading.optimization.grid_search as grid_search_module

    optimizer = _make_parallel_optimizer(GridSearch)
    monkeypatch.setattr(grid_search_module, "ProcessPoolExecutor", _PartialWorkerDeathExecutor)

    result = optimizer.run()

    assert result.best_params is not None
    assert "fast_period" in result.best_params
    assert "slow_period" in result.best_params
    assert result.best_score != float("-inf")
    assert len(result.all_results) == 4


class _WorkerErrorExecutor(ProcessPoolExecutor):
    """Executor whose workers raise a regular error instead of dying."""

    def submit(self, fn: Any, *args: Any, **kwargs: Any) -> Future[Any]:  # type: ignore[override]
        future: Future[Any] = _base.Future()
        future.set_exception(ValueError("worker error"))
        return future


def _raise_broken_as_completed(fs: Any, *args: Any, **kwargs: Any) -> None:
    raise BrokenProcessPool("as_completed failed")


def test_grid_search_parallel_worker_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[Any]
) -> None:
    """Test GridSearch records worker errors (non-fatal) for every combination."""
    import quant_trading.optimization.grid_search as grid_search_module

    optimizer = _make_parallel_optimizer(GridSearch)
    monkeypatch.setattr(grid_search_module, "ProcessPoolExecutor", _WorkerErrorExecutor)

    result = optimizer.run()
    out = capsys.readouterr().out

    assert result.best_params == {}
    assert result.best_score == float("-inf")
    assert len(result.all_results) == 4
    assert "-> Error:" in out


def test_random_search_parallel_worker_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[Any]
) -> None:
    """Test RandomSearch records worker errors (non-fatal) for every combination."""
    import quant_trading.optimization.random_search as random_search_module

    optimizer = _make_parallel_optimizer(RandomSearch, n_iter=4)
    monkeypatch.setattr(random_search_module, "ProcessPoolExecutor", _WorkerErrorExecutor)

    result = optimizer.run()
    out = capsys.readouterr().out

    assert result.best_params == {}
    assert result.best_score == float("-inf")
    assert len(result.all_results) == 4
    assert "-> Error:" in out


def test_grid_search_parallel_as_completed_broken(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test GridSearch falls back sequentially when as_completed itself fails."""
    import quant_trading.optimization.grid_search as grid_search_module

    optimizer = _make_parallel_optimizer(GridSearch)
    monkeypatch.setattr(grid_search_module, "as_completed", _raise_broken_as_completed)

    result = optimizer.run()

    assert result.best_params is not None
    assert "fast_period" in result.best_params
    assert "slow_period" in result.best_params
    assert result.best_score != float("-inf")
    assert len(result.all_results) == 4


def test_random_search_parallel_as_completed_broken(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test RandomSearch falls back sequentially when as_completed itself fails."""
    import quant_trading.optimization.random_search as random_search_module

    optimizer = _make_parallel_optimizer(RandomSearch, n_iter=4)
    monkeypatch.setattr(random_search_module, "as_completed", _raise_broken_as_completed)

    result = optimizer.run()

    assert result.best_params is not None
    assert "fast_period" in result.best_params
    assert "slow_period" in result.best_params
    assert result.best_score != float("-inf")
    assert len(result.all_results) == 4


def _make_scripted_result(
    params: dict[str, Any], score: float = 1.0
) -> tuple[dict[str, Any], float, SimpleNamespace]:
    return (
        params,
        score,
        SimpleNamespace(
            total_return_pct=10.0,
            metrics=SimpleNamespace(
                sharpe_ratio=1.0,
                max_drawdown_pct=2.0,
                win_rate=0.5,
                profit_factor=1.5,
                num_trades=3,
            ),
        ),
    )


class _ScriptedExecutor:
    """Executor substitute that returns pre-scripted futures without a pool."""

    def __init__(self, scripts: list[tuple[str, Any]]) -> None:
        self._scripts = list(scripts)
        self._calls = 0

    def submit(self, fn: Any, *args: Any, **kwargs: Any) -> Future[Any]:
        kind, value = self._scripts[self._calls]
        self._calls += 1
        future: Future[Any] = _base.Future()
        if kind == "result":
            future.set_result(value)
        else:
            future.set_exception(value)
        return future

    def shutdown(self, wait: bool = True, cancel_futures: bool = False) -> None:
        return None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None


def _scripted_results(
    params_list: list[dict[str, Any]], scripts: list[tuple[Any, ...]]
) -> list[tuple[str, Any]]:
    """Zip params with scripts into (kind, value) pairs for the scripted executor."""
    results = []
    for params, script in zip(params_list, scripts):
        if script[0] == "result":
            score = script[2] if len(script) > 2 else 1.0
            results.append(("result", _make_scripted_result(params, score)))
        else:
            results.append(script)
    return results


def test_grid_search_parallel_scripted(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test GridSearch mixes parallel successes, worker errors, and worker deaths."""
    import quant_trading.optimization.grid_search as grid_search_module

    params_list = [
        {"fast_period": 5, "slow_period": 20},
        {"fast_period": 5, "slow_period": 30},
        {"fast_period": 10, "slow_period": 20},
        {"fast_period": 10, "slow_period": 30},
    ]
    scripts = [
        ("result", None, 1.0),
        ("error", ValueError("boom")),
        ("error", BrokenProcessPool("worker died")),
        ("result", None, 2.0),
    ]
    executor = _ScriptedExecutor(_scripted_results(params_list, scripts))
    optimizer = _make_parallel_optimizer(GridSearch)
    monkeypatch.setattr(grid_search_module, "ProcessPoolExecutor", lambda *a, **k: executor)
    monkeypatch.setattr(grid_search_module, "as_completed", lambda fs, *a, **k: list(fs))

    result = optimizer.run()

    assert result.best_params == {"fast_period": 10, "slow_period": 30}
    assert result.best_score == 2.0
    assert len(result.all_results) == 4


def test_grid_search_parallel_scripted_quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test GridSearch parallel/error paths with verbose=False."""
    import quant_trading.optimization.grid_search as grid_search_module

    params_list = [
        {"fast_period": 5, "slow_period": 20},
        {"fast_period": 5, "slow_period": 30},
        {"fast_period": 10, "slow_period": 20},
        {"fast_period": 10, "slow_period": 30},
    ]
    scripts = [
        ("result", None, 1.0),
        ("error", ValueError("boom")),
        ("result", None, 3.0),
        ("error", ValueError("boom")),
    ]
    executor = _ScriptedExecutor(_scripted_results(params_list, scripts))
    optimizer = _make_parallel_optimizer(GridSearch, verbose=False)
    monkeypatch.setattr(grid_search_module, "ProcessPoolExecutor", lambda *a, **k: executor)
    monkeypatch.setattr(grid_search_module, "as_completed", lambda fs, *a, **k: list(fs))

    result = optimizer.run()

    assert result.best_params == {"fast_period": 10, "slow_period": 20}
    assert result.best_score == 3.0
    assert len(result.all_results) == 4


def test_random_search_parallel_scripted(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test RandomSearch mixes parallel successes, worker errors, and worker deaths."""
    import quant_trading.optimization.random_search as random_search_module

    params_list = [
        {"fast_period": 5, "slow_period": 20},
        {"fast_period": 5, "slow_period": 30},
        {"fast_period": 10, "slow_period": 20},
        {"fast_period": 10, "slow_period": 30},
    ]
    scripts = [
        ("result", None, 1.0),
        ("error", ValueError("boom")),
        ("error", BrokenProcessPool("worker died")),
        ("result", None, 2.0),
    ]
    executor = _ScriptedExecutor(_scripted_results(params_list, scripts))
    optimizer = _make_parallel_optimizer(RandomSearch, n_iter=4)
    monkeypatch.setattr(random_search_module, "ProcessPoolExecutor", lambda *a, **k: executor)
    monkeypatch.setattr(random_search_module, "as_completed", lambda fs, *a, **k: list(fs))

    result = optimizer.run()

    assert result.best_params == {"fast_period": 10, "slow_period": 30}
    assert result.best_score == 2.0
    assert len(result.all_results) == 4


def test_random_search_parallel_scripted_quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test RandomSearch parallel/error paths with verbose=False."""
    import quant_trading.optimization.random_search as random_search_module

    params_list = [
        {"fast_period": 5, "slow_period": 20},
        {"fast_period": 10, "slow_period": 30},
    ]
    scripts = [("result", None, 1.0), ("error", ValueError("boom"))]
    executor = _ScriptedExecutor(_scripted_results(params_list, scripts))
    optimizer = _make_parallel_optimizer(RandomSearch, n_iter=2, verbose=False)
    monkeypatch.setattr(random_search_module, "ProcessPoolExecutor", lambda *a, **k: executor)
    monkeypatch.setattr(random_search_module, "as_completed", lambda fs, *a, **k: list(fs))

    result = optimizer.run()

    assert result.best_params == {"fast_period": 5, "slow_period": 20}
    assert len(result.all_results) == 2


def test_grid_search_parallel_config_quiet_broken(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[Any]
) -> None:
    """GridSearch coerces a ``Config`` to its data section and stays quiet on death.

    Covers the ``isinstance(data_config, Config)`` branch in ``_run_parallel``
    and the verbose=False ``BrokenProcessPool``/sequential-retry branches.
    """
    import quant_trading.optimization.grid_search as grid_search_module
    from quant_trading.config.settings import Config

    params_list = [
        {"fast_period": 5, "slow_period": 20},
        {"fast_period": 5, "slow_period": 30},
        {"fast_period": 10, "slow_period": 20},
        {"fast_period": 10, "slow_period": 30},
    ]
    scripts = [
        ("result", None, 1.0),
        ("error", BrokenProcessPool("worker died")),
        ("result", None, 3.0),
        ("result", None, 2.0),
    ]
    executor = _ScriptedExecutor(_scripted_results(params_list, scripts))
    optimizer = _make_parallel_optimizer(GridSearch, verbose=False)
    optimizer.config = Config()
    monkeypatch.setattr(grid_search_module, "ProcessPoolExecutor", lambda *a, **k: executor)
    monkeypatch.setattr(grid_search_module, "as_completed", lambda fs, *a, **k: list(fs))

    result = optimizer.run()
    out = capsys.readouterr().out

    assert len(result.all_results) == 4
    assert result.best_score == 3.0
    assert out == ""


def test_random_search_parallel_config_quiet_broken(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[Any]
) -> None:
    """RandomSearch coerces a ``Config`` to its data section and stays quiet on death."""
    import quant_trading.optimization.random_search as random_search_module
    from quant_trading.config.settings import Config

    params_list = [
        {"fast_period": 5, "slow_period": 20},
        {"fast_period": 5, "slow_period": 30},
        {"fast_period": 10, "slow_period": 20},
        {"fast_period": 10, "slow_period": 30},
    ]
    scripts = [
        ("result", None, 1.0),
        ("error", BrokenProcessPool("worker died")),
        ("result", None, 3.0),
        ("result", None, 2.0),
    ]
    executor = _ScriptedExecutor(_scripted_results(params_list, scripts))
    optimizer = _make_parallel_optimizer(RandomSearch, n_iter=4, verbose=False)
    optimizer.config = Config()
    monkeypatch.setattr(random_search_module, "ProcessPoolExecutor", lambda *a, **k: executor)
    monkeypatch.setattr(random_search_module, "as_completed", lambda fs, *a, **k: list(fs))

    result = optimizer.run()
    out = capsys.readouterr().out

    assert len(result.all_results) == 4
    assert result.best_score == 3.0
    assert out == ""


def test_grid_search_parallel_as_completed_broken_scripted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GridSearch handles an outer ``BrokenProcessPool`` from ``as_completed``.

    Uses a scripted (no-fork) executor so the outer ``except BrokenProcessPool``
    handler and the full sequential retry loop are exercised without spawning
    worker processes.
    """
    import quant_trading.optimization.grid_search as grid_search_module
    from quant_trading.config.settings import Config

    params_list = [
        {"fast_period": 5, "slow_period": 20},
        {"fast_period": 5, "slow_period": 30},
        {"fast_period": 10, "slow_period": 20},
        {"fast_period": 10, "slow_period": 30},
    ]
    scripts = [("result", None, 1.0)] * 4
    executor = _ScriptedExecutor(_scripted_results(params_list, scripts))
    optimizer = _make_parallel_optimizer(GridSearch)
    optimizer.config = Config()
    monkeypatch.setattr(grid_search_module, "ProcessPoolExecutor", lambda *a, **k: executor)
    monkeypatch.setattr(grid_search_module, "as_completed", _raise_broken_as_completed)

    result = optimizer.run()

    assert len(result.all_results) == 4
    assert result.best_score != float("-inf")


def test_random_search_parallel_as_completed_broken_scripted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """RandomSearch handles an outer ``BrokenProcessPool`` from ``as_completed``."""
    import quant_trading.optimization.random_search as random_search_module
    from quant_trading.config.settings import Config

    params_list = [
        {"fast_period": 5, "slow_period": 20},
        {"fast_period": 5, "slow_period": 30},
        {"fast_period": 10, "slow_period": 20},
        {"fast_period": 10, "slow_period": 30},
    ]
    scripts = [("result", None, 1.0)] * 4
    executor = _ScriptedExecutor(_scripted_results(params_list, scripts))
    optimizer = _make_parallel_optimizer(RandomSearch, n_iter=4)
    optimizer.config = Config()
    monkeypatch.setattr(random_search_module, "ProcessPoolExecutor", lambda *a, **k: executor)
    monkeypatch.setattr(random_search_module, "as_completed", _raise_broken_as_completed)

    result = optimizer.run()

    assert len(result.all_results) == 4
    assert result.best_score != float("-inf")


def test_grid_search_evaluate_params_worker_direct(monkeypatch: pytest.MonkeyPatch) -> None:
    """Call ``_evaluate_params_worker`` directly to cover its in-process body.

    The worker normally executes inside a forked child process (which the
    coverage tracer cannot follow), so it is exercised here in-process with
    ``run_backtest`` stubbed out. Covers the ``None``/``Config``/``DataConfig``
    data-config branches.
    """
    import quant_trading.optimization.grid_search as grid_search_module
    from quant_trading.backtest import engine
    from quant_trading.config.settings import Config, DataConfig

    fake_result = SimpleNamespace(metrics=SimpleNamespace(sharpe_ratio=1.5))
    monkeypatch.setattr(engine, "run_backtest", lambda **kwargs: fake_result)

    optimizer = _make_parallel_optimizer(GridSearch)
    assert optimizer.start is not None and optimizer.end is not None
    params = {"fast_period": 5, "slow_period": 20}
    param_grid_dict = {k: v.__dict__ for k, v in optimizer.param_grid.spaces.items()}
    common = (
        MovingAverageCrossover,
        param_grid_dict,
        maximize_sharpe,
        ["AAPL"],
        optimizer.start,
        optimizer.end,
        optimizer.initial_capital,
        optimizer.commission,
        optimizer.slippage,
        optimizer.interval,
        optimizer.periods_per_year,
    )

    for data_config in (None, Config(), DataConfig(), object()):
        out_params, score, result = grid_search_module._evaluate_params_worker(
            *common, data_config, params
        )
        assert out_params == params
        assert score == 1.5
        assert result is fake_result


def test_random_search_evaluate_params_worker_direct(monkeypatch: pytest.MonkeyPatch) -> None:
    """Call RandomSearch's ``_evaluate_params_worker`` directly (in-process)."""
    import quant_trading.optimization.random_search as random_search_module
    from quant_trading.backtest import engine
    from quant_trading.config.settings import Config, DataConfig

    fake_result = SimpleNamespace(metrics=SimpleNamespace(sharpe_ratio=1.5))
    monkeypatch.setattr(engine, "run_backtest", lambda **kwargs: fake_result)

    optimizer = _make_parallel_optimizer(RandomSearch, n_iter=4)
    assert optimizer.start is not None and optimizer.end is not None
    params = {"fast_period": 5, "slow_period": 20}
    param_grid_dict = {k: v.__dict__ for k, v in optimizer.param_grid.spaces.items()}
    common = (
        MovingAverageCrossover,
        param_grid_dict,
        maximize_sharpe,
        ["AAPL"],
        optimizer.start,
        optimizer.end,
        optimizer.initial_capital,
        optimizer.commission,
        optimizer.slippage,
        optimizer.interval,
        optimizer.periods_per_year,
    )

    for data_config in (None, Config(), DataConfig(), object()):
        out_params, score, result = random_search_module._evaluate_params_worker(
            *common, data_config, params
        )
        assert out_params == params
        assert score == 1.5
        assert result is fake_result


def test_grid_search_parallel_worker_death_fallback_quiet(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[Any]
) -> None:
    """Test GridSearch silent fallback when all workers die (verbose=False).

    Exercises the verbose=False branches inside the BrokenProcessPool
    handler and the sequential retry loop.
    """
    import quant_trading.optimization.grid_search as grid_search_module

    optimizer = _make_parallel_optimizer(GridSearch, verbose=False)
    monkeypatch.setattr(grid_search_module, "ProcessPoolExecutor", _WorkerDeathExecutor)

    result = optimizer.run()
    out = capsys.readouterr().out

    assert result.best_params is not None
    assert "fast_period" in result.best_params
    assert "slow_period" in result.best_params
    assert result.best_score != float("-inf")
    assert len(result.all_results) == 4
    assert out == ""  # No output expected in quiet mode


def test_random_search_parallel_worker_death_fallback_quiet(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[Any]
) -> None:
    """Test RandomSearch silent fallback when all workers die (verbose=False).

    Exercises the verbose=False branches inside the BrokenProcessPool
    handler and the sequential retry loop.
    """
    import quant_trading.optimization.random_search as random_search_module

    optimizer = _make_parallel_optimizer(RandomSearch, n_iter=4, verbose=False)
    monkeypatch.setattr(random_search_module, "ProcessPoolExecutor", _WorkerDeathExecutor)

    result = optimizer.run()
    out = capsys.readouterr().out

    assert result.best_params is not None
    assert "fast_period" in result.best_params
    assert "slow_period" in result.best_params
    assert result.best_score != float("-inf")
    assert len(result.all_results) == 4
    assert out == ""  # No output expected in quiet mode


class TestWalkForwardSerialization:
    """Round-trip tests for WalkForwardWindow.to_dict / from_dict and
    WalkForwardResult.to_dict / from_dict.

    Commit ``8502777`` added the ``from_dict`` classmethods alongside the
    existing ``to_dict`` methods but shipped no tests for them. These tests
    guard the round trip so a future change to either direction is caught.
    """

    def test_walk_forward_window_round_trip(self) -> None:
        """from_dict(to_dict(window)) restores every field, including datetimes."""
        from quant_trading.optimization.walk_forward import WalkForwardWindow

        window = WalkForwardWindow(
            train_start=datetime(2024, 1, 1),
            train_end=datetime(2024, 2, 1),
            test_start=datetime(2024, 2, 1),
            test_end=datetime(2024, 3, 1),
            best_params={"fast_period": 5, "slow_period": 20},
        )
        restored = WalkForwardWindow.from_dict(window.to_dict())

        assert restored.train_start == datetime(2024, 1, 1)
        assert restored.train_end == datetime(2024, 2, 1)
        assert restored.test_start == datetime(2024, 2, 1)
        assert restored.test_end == datetime(2024, 3, 1)
        assert restored.best_params == {"fast_period": 5, "slow_period": 20}

    def test_walk_forward_window_round_trip_with_string_datetimes(self) -> None:
        """from_dict accepts ISO-8601 strings, as JSON round-trips would emit.

        ``to_dict`` keeps the raw ``datetime`` objects rather than serializing
        them, so a consumer that round-trips through JSON (which emits ISO
        strings) must be handled by ``from_dict`` as well.
        """
        from quant_trading.optimization.walk_forward import WalkForwardWindow

        window = WalkForwardWindow(
            train_start=datetime(2024, 1, 1),
            train_end=datetime(2024, 2, 1),
            test_start=datetime(2024, 2, 1),
            test_end=datetime(2024, 3, 1),
        )
        data = {
            "train_start": window.train_start.isoformat(),
            "train_end": window.train_end.isoformat(),
            "test_start": window.test_start.isoformat(),
            "test_end": window.test_end.isoformat(),
            "best_params": None,
        }
        restored = WalkForwardWindow.from_dict(data)

        assert restored.train_start == datetime(2024, 1, 1)
        assert restored.test_end == datetime(2024, 3, 1)
        assert restored.best_params is None

    def test_walk_forward_window_from_dict_defaults_missing_fields(self) -> None:
        """from_dict tolerates a dict that omits optional fields."""
        from quant_trading.optimization.walk_forward import WalkForwardWindow

        restored = WalkForwardWindow.from_dict(
            {
                "train_start": datetime(2024, 1, 1),
                "train_end": datetime(2024, 2, 1),
                "test_start": datetime(2024, 2, 1),
                "test_end": datetime(2024, 3, 1),
            }
        )
        assert restored.best_params is None
        assert restored.train_result is None
        assert restored.test_result is None

    def test_walk_forward_window_from_dict_malformed_timestamps_fall_back_to_epoch(self) -> None:
        """Malformed or missing timestamps fall back to epoch for deterministic deserialization.

        ``_coerce_datetime`` returns ``None`` for ``None``, non-string types, and malformed
        ISO strings. ``from_dict`` then applies an epoch fallback (1970-01-01) so that
        deserialization never depends on the wall clock and never raises on bad input.
        """
        from quant_trading.optimization.walk_forward import WalkForwardWindow

        # Explicit None values fall back to epoch
        restored = WalkForwardWindow.from_dict(
            {
                "train_start": None,
                "train_end": None,
                "test_start": None,
                "test_end": None,
            }
        )
        epoch = datetime(1970, 1, 1)
        assert restored.train_start == epoch
        assert restored.train_end == epoch
        assert restored.test_start == epoch
        assert restored.test_end == epoch

        # Malformed ISO strings also fall back to epoch
        restored2 = WalkForwardWindow.from_dict(
            {
                "train_start": "not-a-date",
                "train_end": "2024-13-45T99:99:99",
                "test_start": "2024-02-01",
                "test_end": "2024-03-01",
            }
        )
        assert restored2.train_start == epoch
        assert restored2.train_end == epoch
        assert restored2.test_start == datetime(2024, 2, 1)
        assert restored2.test_end == datetime(2024, 3, 1)

        # Missing keys fall back to epoch
        restored3 = WalkForwardWindow.from_dict(
            {
                "best_params": {"fast_period": 5},
            }
        )
        assert restored3.train_start == epoch
        assert restored3.train_end == epoch
        assert restored3.test_start == epoch
        assert restored3.test_end == epoch

    def test_walk_forward_result_round_trip(self) -> None:
        """from_dict(to_dict(result)) restores windows and the anchored flag."""
        from quant_trading.optimization.walk_forward import (
            WalkForwardResult,
            WalkForwardWindow,
        )

        window = WalkForwardWindow(
            train_start=datetime(2024, 1, 1),
            train_end=datetime(2024, 2, 1),
            test_start=datetime(2024, 2, 1),
            test_end=datetime(2024, 3, 1),
            best_params={"fast_period": 5},
        )
        result = WalkForwardResult(windows=[window], combined_test_result=None, anchored=False)
        restored = WalkForwardResult.from_dict(result.to_dict())

        assert restored.anchored is False
        assert len(restored.windows) == 1
        assert restored.windows[0].train_start == datetime(2024, 1, 1)
        assert restored.windows[0].best_params == {"fast_period": 5}
        assert restored.combined_test_result is None

    def test_walk_forward_result_round_trip_empty(self) -> None:
        """from_dict(to_dict(result)) works for a result with no windows."""
        from quant_trading.optimization.walk_forward import WalkForwardResult

        result = WalkForwardResult(windows=[], combined_test_result=None, anchored=True)
        restored = WalkForwardResult.from_dict(result.to_dict())

        assert restored.windows == []
        assert restored.anchored is True
        assert restored.combined_test_result is None

    def test_walk_forward_result_from_dict_accepts_window_objects(self) -> None:
        """from_dict passes through WalkForwardWindow instances unchanged."""
        from quant_trading.optimization.walk_forward import (
            WalkForwardResult,
            WalkForwardWindow,
        )

        window = WalkForwardWindow(
            train_start=datetime(2024, 1, 1),
            train_end=datetime(2024, 2, 1),
            test_start=datetime(2024, 2, 1),
            test_end=datetime(2024, 3, 1),
        )
        restored = WalkForwardResult.from_dict({"windows": [window], "anchored": True})

        assert restored.windows[0] is window
        assert restored.anchored is True

    def test_walk_forward_result_from_dict_defaults_missing_fields(self) -> None:
        """from_dict tolerates a dict that omits optional fields."""
        from quant_trading.optimization.walk_forward import WalkForwardResult

        restored = WalkForwardResult.from_dict({})
        assert restored.windows == []
        assert restored.anchored is True
        assert restored.combined_test_result is None

    def test_walk_forward_result_from_dict_skips_non_window_entries(self) -> None:
        """from_dict ignores window entries that are neither dicts nor windows.

        A malformed ``windows`` list (e.g. one that round-tripped through a
        non-JSON serializer) must not raise; the bad entries are skipped and
        the valid ones are preserved.
        """
        from quant_trading.optimization.walk_forward import (
            WalkForwardResult,
            WalkForwardWindow,
        )

        window = WalkForwardWindow(
            train_start=datetime(2024, 1, 1),
            train_end=datetime(2024, 2, 1),
            test_start=datetime(2024, 2, 1),
            test_end=datetime(2024, 3, 1),
        )
        restored = WalkForwardResult.from_dict(
            {"windows": ["not-a-window", window, 42], "anchored": False}
        )

        assert len(restored.windows) == 1
        assert restored.windows[0] is window
        assert restored.anchored is False


class TestOptimizationResultSerialization:
    """Round-trip tests for OptimizationResult.to_dict / from_dict.

    ``OptimizationResult`` shipped no ``to_dict``/``from_dict`` pair, so a
    consumer wanting to persist or transmit an optimization result through
    JSON had no supported path. These tests guard the round trip.
    """

    def test_to_dict_contains_all_fields(self) -> None:
        """to_dict exposes every OptimizationResult field."""
        start = datetime(2024, 1, 1, 9, 0, 0)
        end = datetime(2024, 1, 1, 10, 0, 0)
        result = OptimizationResult(
            best_params={"fast_period": 5},
            best_score=1.5,
            all_results=[{"params": {"fast_period": 5}, "score": 1.5}],
            start_time=start,
            end_time=end,
        )
        data = result.to_dict()

        assert data["best_params"] == {"fast_period": 5}
        assert data["best_score"] == 1.5
        assert data["all_results"] == [{"params": {"fast_period": 5}, "score": 1.5}]
        assert data["start_time"] == start.isoformat()
        assert data["end_time"] == end.isoformat()
        assert data["error"] is None

    def test_to_dict_with_error_field(self) -> None:
        """to_dict includes the error field when set."""
        result = OptimizationResult(
            best_params={},
            best_score=float("-inf"),
            error="Bayesian optimization failed: test error",
        )
        data = result.to_dict()
        assert data["error"] == "Bayesian optimization failed: test error"

    def test_round_trip_restores_error_field(self) -> None:
        """from_dict(to_dict(result)) restores the error field."""
        result = OptimizationResult(
            best_params={"fast_period": 5},
            best_score=1.5,
            error="test error",
        )
        restored = OptimizationResult.from_dict(result.to_dict())
        assert restored.error == "test error"

    def test_from_dict_defaults_missing_error(self) -> None:
        """from_dict defaults error to None when omitted."""
        restored = OptimizationResult.from_dict({"best_params": {"x": 1}, "best_score": 0.5})
        assert restored.error is None

    def test_to_dict_none_best_result(self) -> None:
        """to_dict emits None for best_result when absent."""
        result = OptimizationResult(best_params={"x": 1}, best_score=0.0)
        assert result.to_dict()["best_result"] is None

    def test_round_trip_restores_fields(self) -> None:
        """from_dict(to_dict(result)) restores every scalar field."""
        start = datetime(2024, 1, 1, 9, 0, 0)
        end = datetime(2024, 1, 1, 10, 0, 0)
        result = OptimizationResult(
            best_params={"fast_period": 5, "slow_period": 20},
            best_score=1.5,
            all_results=[{"params": {"fast_period": 5}, "score": 1.5}],
            start_time=start,
            end_time=end,
        )
        restored = OptimizationResult.from_dict(result.to_dict())

        assert restored.best_params == {"fast_period": 5, "slow_period": 20}
        assert restored.best_score == 1.5
        assert restored.all_results == [{"params": {"fast_period": 5}, "score": 1.5}]
        assert restored.start_time == start
        assert restored.end_time == end
        assert restored.duration_seconds == 3600.0

    def test_round_trip_json_safe(self) -> None:
        """to_dict output is JSON-serializable and from_dict accepts it."""
        result = OptimizationResult(
            best_params={"fast_period": 5},
            best_score=1.5,
            all_results=[{"params": {"fast_period": 5}, "score": 1.5}],
            start_time=datetime(2024, 1, 1, 9, 0, 0),
            end_time=datetime(2024, 1, 1, 10, 0, 0),
        )
        data = json.loads(json.dumps(result.to_dict()))
        restored = OptimizationResult.from_dict(data)

        assert restored.best_params == {"fast_period": 5}
        assert restored.best_score == 1.5
        assert restored.start_time == datetime(2024, 1, 1, 9, 0, 0)

    def test_from_dict_defaults_missing_fields(self) -> None:
        """from_dict tolerates a dict that omits optional fields."""
        restored = OptimizationResult.from_dict({"best_params": {"x": 1}, "best_score": 0.5})
        assert restored.best_params == {"x": 1}
        assert restored.best_score == 0.5
        assert restored.best_result is None
        assert restored.all_results == []
        assert restored.start_time is None
        assert restored.end_time is None
        assert restored.duration_seconds is None

    def test_from_dict_empty_dict(self) -> None:
        """from_dict({}) yields a fully-defaulted result."""
        restored = OptimizationResult.from_dict({})
        assert restored.best_params == {}
        assert restored.best_score == 0.0
        assert restored.best_result is None
        assert restored.all_results == []

    def test_from_dict_extra_keys_ignored(self) -> None:
        """from_dict ignores unknown keys."""
        restored = OptimizationResult.from_dict(
            {"best_params": {"x": 1}, "best_score": 0.5, "bogus": 99}
        )
        assert restored.best_params == {"x": 1}
        assert restored.best_score == 0.5

    def test_round_trip_with_best_result_dict(self) -> None:
        """A dict best_result is reconstructed via BacktestResult.from_dict."""
        result = OptimizationResult(
            best_params={"x": 1},
            best_score=0.5,
            all_results=[],
        )
        data = result.to_dict()
        data["best_result"] = {"total_return_pct": 5.0, "total_trades": 10}
        restored = OptimizationResult.from_dict(data)

        assert restored.best_result is not None
        assert restored.best_result.total_return_pct == 5.0
        assert restored.best_result.metrics.num_trades == 10

    def test_from_dict_passes_through_non_dict_best_result(self) -> None:
        """A non-dict best_result is passed through unchanged."""
        sentinel = object()
        restored = OptimizationResult.from_dict(
            {"best_params": {}, "best_score": 0.0, "best_result": sentinel}
        )
        assert restored.best_result is sentinel

    def test_round_trip_with_datetimes_as_strings(self) -> None:
        """from_dict accepts ISO-8601 strings, as JSON round-trips emit."""
        restored = OptimizationResult.from_dict(
            {
                "best_params": {"x": 1},
                "best_score": 0.5,
                "start_time": "2024-01-01T09:00:00",
                "end_time": "2024-01-01T10:00:00",
            }
        )
        assert restored.start_time == datetime(2024, 1, 1, 9, 0, 0)
        assert restored.end_time == datetime(2024, 1, 1, 10, 0, 0)

    def test_to_dict_copies_all_results(self) -> None:
        """to_dict copies all_results entries so mutations do not leak."""
        result = OptimizationResult(
            best_params={"x": 1},
            best_score=0.5,
            all_results=[{"params": {"x": 1}, "score": 0.5}],
        )
        data = result.to_dict()
        data["all_results"][0]["score"] = 999.0
        assert result.all_results[0]["score"] == 0.5


class TestBayesianOptimizerConfigSerialization:
    """Round-trip tests for BayesianOptimizerConfig.to_dict / from_dict.

    ``BayesianOptimizerConfig`` shipped no ``to_dict``/``from_dict`` pair, so a
    consumer wanting to persist a Bayesian optimizer setup (e.g. alongside an
    :class:`~quant_trading.optimization.OptimizationResult`) had no supported
    path. These tests guard the round trip.
    """

    def test_to_dict_contains_all_fields(self) -> None:
        """to_dict exposes every BayesianOptimizerConfig field."""
        cfg = BayesianOptimizerConfig(
            n_initial_points=5,
            n_calls=20,
            acq_func="PI",
            acq_optimizer="batch",
            random_state=42,
            noise=1e-5,
        )
        data = cfg.to_dict()

        assert data["n_initial_points"] == 5
        assert data["n_calls"] == 20
        assert data["acq_func"] == "PI"
        assert data["acq_optimizer"] == "batch"
        assert data["random_state"] == 42
        assert data["noise"] == 1e-5

    def test_to_dict_none_random_state(self) -> None:
        """to_dict emits None for random_state when absent."""
        cfg = BayesianOptimizerConfig()
        assert cfg.to_dict()["random_state"] is None

    def test_round_trip_restores_fields(self) -> None:
        """from_dict(to_dict(cfg)) restores every scalar field."""
        cfg = BayesianOptimizerConfig(
            n_initial_points=5,
            n_calls=20,
            acq_func="PI",
            acq_optimizer="batch",
            random_state=42,
            noise=1e-5,
        )
        restored = BayesianOptimizerConfig.from_dict(cfg.to_dict())

        assert restored.n_initial_points == 5
        assert restored.n_calls == 20
        assert restored.acq_func == "PI"
        assert restored.acq_optimizer == "batch"
        assert restored.random_state == 42
        assert restored.noise == 1e-5

    def test_round_trip_json_safe(self) -> None:
        """to_dict output is JSON-serializable and from_dict accepts it."""
        cfg = BayesianOptimizerConfig(n_calls=20, random_state=42, noise=1e-5)
        data = json.loads(json.dumps(cfg.to_dict()))
        restored = BayesianOptimizerConfig.from_dict(data)

        assert restored.n_calls == 20
        assert restored.random_state == 42
        assert restored.noise == 1e-5

    def test_from_dict_defaults_missing_fields(self) -> None:
        """from_dict tolerates a dict that omits optional fields."""
        restored = BayesianOptimizerConfig.from_dict({"n_calls": 20, "random_state": 42})
        assert restored.n_calls == 20
        assert restored.random_state == 42
        assert restored.n_initial_points == 10
        assert restored.acq_func == "EI"
        assert restored.acq_optimizer == "auto"
        assert restored.noise == 1e-6

    def test_from_dict_empty_dict(self) -> None:
        """from_dict({}) yields a fully-defaulted config."""
        restored = BayesianOptimizerConfig.from_dict({})
        assert restored.n_initial_points == 10
        assert restored.n_calls == 50
        assert restored.acq_func == "EI"
        assert restored.acq_optimizer == "auto"
        assert restored.random_state is None
        assert restored.noise == 1e-6

    def test_from_dict_extra_keys_ignored(self) -> None:
        """from_dict ignores unknown keys."""
        restored = BayesianOptimizerConfig.from_dict(
            {"n_calls": 20, "random_state": 42, "bogus": 99}
        )
        assert restored.n_calls == 20
        assert restored.random_state == 42

    def test_from_dict_random_state_none_explicit(self) -> None:
        """from_dict accepts an explicit None for random_state."""
        restored = BayesianOptimizerConfig.from_dict({"random_state": None})
        assert restored.random_state is None


@pytest.mark.skipif(not _HAS_SKOPT, reason="requires scikit-optimize")
class TestBayesianOptimizerNoise:
    """The ``noise`` field of :class:`BayesianOptimizerConfig` was defined,
    serialized, and round-tripped but never wired into :class:`BayesianOptimizer`
    itself: ``gp_minimize`` was called with a hardcoded ``noise=1e-6`` and the
    optimizer constructor rejected ``noise`` as an unexpected keyword
    argument. These tests guard the wiring so a configured noise value actually
    reaches the Gaussian Process kernel.
    """

    def _make_optimizer(self, **overrides: Any) -> BayesianOptimizer:
        from quant_trading.data.synthetic import create_synthetic_provider

        provider = create_synthetic_provider(["AAPL"], days=60, seed=42)
        data_manager = DataManager([provider])
        param_grid = ParameterGrid()
        param_grid.add(ParameterSpace("fast_period", values=[5], param_type=int))
        param_grid.add(ParameterSpace("slow_period", values=[10], param_type=int))
        kwargs = {
            "strategy_cls": MovingAverageCrossover,
            "param_grid": param_grid,
            "objective": maximize_sharpe,
            "symbols": ["AAPL"],
            "start": datetime.now() - timedelta(days=50),
            "end": datetime.now(),
            "data_manager": data_manager,
            "random_state": 42,
            "n_initial_points": 2,
            "n_calls": 3,
        }
        kwargs.update(overrides)
        return BayesianOptimizer(**kwargs)  # type: ignore[arg-type]

    def test_constructor_accepts_noise_kwarg(self) -> None:
        """BayesianOptimizer accepts a ``noise`` keyword argument."""
        optimizer = self._make_optimizer(noise=1e-3)
        assert optimizer.noise == 1e-3

    def test_default_noise_matches_config_default(self) -> None:
        """The optimizer's default noise mirrors BayesianOptimizerConfig."""
        optimizer = self._make_optimizer()
        assert optimizer.noise == BayesianOptimizerConfig().noise

    def test_configured_noise_reaches_gp_minimize(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The configured ``noise`` value is forwarded to ``gp_minimize``.

        Regression test: previously ``gp_minimize`` was called with a hardcoded
        ``noise=1e-6`` regardless of the configured value, so a user setting
        ``noise=1e-3`` on the config had no effect.
        """
        captured: dict[str, Any] = {}

        def fake_gp_minimize(*args: Any, **kwargs: Any) -> SimpleNamespace:
            captured.update(kwargs)
            # gp_minimize returns an OptimizeResult; the optimizer only reads
            # ``x``/``fun`` indirectly through the objective, so an empty stub
            # result is sufficient to let run() complete.
            return SimpleNamespace(
                x=[0],
                fun=0.0,
                x_iters=[[0]],
                fun_iters=[0.0],
                models=[],
            )

        # run() imports gp_minimize lazily via ``from skopt import gp_minimize``,
        # so patch the attribute on the skopt module namespace.
        import skopt

        monkeypatch.setattr(skopt, "gp_minimize", fake_gp_minimize)

        optimizer = self._make_optimizer(noise=1e-3)
        optimizer.run()

        assert captured.get("noise") == 1e-3, (
            f"gp_minimize received noise={captured.get('noise')!r}, " "expected the configured 1e-3"
        )

    def test_default_noise_reaches_gp_minimize(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """When unset, the optimizer's default noise is forwarded."""
        captured: dict[str, Any] = {}

        def fake_gp_minimize(*args: Any, **kwargs: Any) -> SimpleNamespace:
            captured.update(kwargs)
            return SimpleNamespace(
                x=[0],
                fun=0.0,
                x_iters=[[0]],
                fun_iters=[0.0],
                models=[],
            )

        import skopt

        monkeypatch.setattr(skopt, "gp_minimize", fake_gp_minimize)

        optimizer = self._make_optimizer()
        optimizer.run()

        assert captured.get("noise") == optimizer.noise == BayesianOptimizerConfig().noise


class TestBaseOptimizationUtilities:
    """Tests for internal utility functions in optimization.base."""

    def test_coerce_datetime_with_datetime(self) -> None:
        """_coerce_datetime returns datetime objects unchanged."""
        from quant_trading.optimization.base import _coerce_datetime

        dt = datetime(2024, 1, 1, 9, 0, 0)
        result = _coerce_datetime(dt)
        assert result is dt

    def test_coerce_datetime_with_string(self) -> None:
        """_coerce_datetime parses ISO-8601 strings."""
        from quant_trading.optimization.base import _coerce_datetime

        result = _coerce_datetime("2024-01-01T09:00:00")
        assert result == datetime(2024, 1, 1, 9, 0, 0)

    def test_coerce_datetime_with_none(self) -> None:
        """_coerce_datetime returns None for None input."""
        from quant_trading.optimization.base import _coerce_datetime

        result = _coerce_datetime(None)
        assert result is None

    def test_coerce_datetime_with_other_type(self) -> None:
        """_coerce_datetime returns None for unsupported types."""
        from quant_trading.optimization.base import _coerce_datetime

        result = _coerce_datetime(123)
        assert result is None

        result = _coerce_datetime([])
        assert result is None

        result = _coerce_datetime({})
        assert result is None


class TestWalkForwardWindowRestoreResult:
    """Tests for the _restore_result helper in WalkForwardWindow.from_dict."""

    def test_restore_result_with_none(self) -> None:
        """_restore_result returns None for None input."""
        from quant_trading.optimization.walk_forward import WalkForwardWindow

        # Access the private helper via from_dict with a known structure
        window = WalkForwardWindow.from_dict(
            {
                "train_start": datetime(2024, 1, 1),
                "train_end": datetime(2024, 2, 1),
                "test_start": datetime(2024, 2, 1),
                "test_end": datetime(2024, 3, 1),
                "train_result": None,
                "test_result": None,
            }
        )
        assert window.train_result is None
        assert window.test_result is None

    def test_restore_result_with_backtest_result_instance(self) -> None:
        """_restore_result passes BacktestResult instances through unchanged."""
        from quant_trading.backtest.engine import BacktestResult
        from quant_trading.backtest.metrics import BacktestMetrics
        from quant_trading.optimization.walk_forward import WalkForwardWindow

        br = BacktestResult(
            equity_curve=pd.Series([100000, 101000]),
            trades=pd.DataFrame(),
            positions={},
            metrics=cast(BacktestMetrics, None),
            start_date=datetime(2024, 1, 1),
            end_date=datetime(2024, 1, 2),
            initial_capital=100000.0,
            final_value=101000.0,
            total_return=1000.0,
            total_return_pct=1.0,
        )
        window = WalkForwardWindow.from_dict(
            {
                "train_start": datetime(2024, 1, 1),
                "train_end": datetime(2024, 2, 1),
                "test_start": datetime(2024, 2, 1),
                "test_end": datetime(2024, 3, 1),
                "train_result": br,
                "test_result": br,
            }
        )
        assert window.train_result is br
        assert window.test_result is br

    def test_restore_result_with_dict(self) -> None:
        """_restore_result reconstructs BacktestResult from dict."""
        from quant_trading.optimization.walk_forward import WalkForwardWindow

        window = WalkForwardWindow.from_dict(
            {
                "train_start": datetime(2024, 1, 1),
                "train_end": datetime(2024, 2, 1),
                "test_start": datetime(2024, 2, 1),
                "test_end": datetime(2024, 3, 1),
                "train_result": {"total_return_pct": 5.0},
                "test_result": {"total_return_pct": 3.0},
            }
        )
        assert window.train_result is not None
        assert window.train_result.total_return_pct == 5.0
        assert window.test_result is not None
        assert window.test_result.total_return_pct == 3.0

    def test_restore_result_with_other_type(self) -> None:
        """_restore_result returns None for unsupported types."""
        from quant_trading.optimization.walk_forward import WalkForwardWindow

        window = WalkForwardWindow.from_dict(
            {
                "train_start": datetime(2024, 1, 1),
                "train_end": datetime(2024, 2, 1),
                "test_start": datetime(2024, 2, 1),
                "test_end": datetime(2024, 3, 1),
                "train_result": "not-a-dict",
                "test_result": 123,
            }
        )
        assert window.train_result is None
        assert window.test_result is None


class TestWalkForwardResultCombinedRestore:
    """Tests for combined_test_result restoration in WalkForwardResult.from_dict."""

    def test_combined_result_with_dict(self) -> None:
        """from_dict reconstructs combined_test_result from dict."""
        from quant_trading.optimization.walk_forward import WalkForwardResult

        result = WalkForwardResult.from_dict(
            {
                "windows": [],
                "combined_test_result": {"total_return_pct": 10.0},
                "anchored": True,
            }
        )
        assert result.combined_test_result is not None
        assert result.combined_test_result.total_return_pct == 10.0

    def test_combined_result_with_backtest_result_instance(self) -> None:
        """from_dict passes BacktestResult instance through unchanged."""
        from quant_trading.backtest.engine import BacktestResult
        from quant_trading.backtest.metrics import BacktestMetrics
        from quant_trading.optimization.walk_forward import WalkForwardResult

        br = BacktestResult(
            equity_curve=pd.Series([100000, 101000]),
            trades=pd.DataFrame(),
            positions={},
            metrics=cast(BacktestMetrics, None),
            start_date=datetime(2024, 1, 1),
            end_date=datetime(2024, 1, 2),
            initial_capital=100000.0,
            final_value=101000.0,
            total_return=1000.0,
            total_return_pct=1.0,
        )
        result = WalkForwardResult.from_dict(
            {
                "windows": [],
                "combined_test_result": br,
                "anchored": True,
            }
        )
        assert result.combined_test_result is br

    def test_combined_result_with_other_type(self) -> None:
        """from_dict sets combined_test_result to None for unsupported types."""
        from quant_trading.optimization.walk_forward import WalkForwardResult

        result = WalkForwardResult.from_dict(
            {
                "windows": [],
                "combined_test_result": "not-a-dict",
                "anchored": True,
            }
        )
        assert result.combined_test_result is None

        result = WalkForwardResult.from_dict(
            {
                "windows": [],
                "combined_test_result": 123,
                "anchored": True,
            }
        )
        assert result.combined_test_result is None


def _base_optimizer_minimal_kwargs() -> dict[str, Any]:
    """Return a minimal valid set of BaseOptimizer constructor kwargs."""
    grid = ParameterGrid().add(ParameterSpace("fast_period", values=[5], param_type=int))
    return {
        "strategy_cls": None,
        "param_grid": grid,
        "objective": maximize_sharpe,
        "start": None,
        "end": None,
    }


class _ConcreteBaseOptimizer(BaseOptimizer):
    """Concrete subclass used to exercise BaseOptimizer.__init__ validation.

    BaseOptimizer is abstract (it declares an abstract ``run`` method), so it
    cannot be instantiated directly. This subclass only implements ``run`` and
    delegates all constructor behaviour to ``BaseOptimizer.__init__``.
    """

    def run(self) -> OptimizationResult:
        return OptimizationResult(best_params={}, best_score=0.0)


class TestBaseOptimizerInitValidation:
    """Tests for input validation in BaseOptimizer.__init__."""

    @pytest.mark.parametrize(
        "initial_capital", [0.0, -1000.0, -1.0, float("nan"), float("inf"), float("-inf")]
    )
    def test_rejects_invalid_initial_capital(self, initial_capital: float) -> None:
        with pytest.raises(ValueError, match="invalid initial_capital"):
            _ConcreteBaseOptimizer(
                **_base_optimizer_minimal_kwargs(), initial_capital=initial_capital
            )

    @pytest.mark.parametrize(
        "periods_per_year", [0, -1, -252, float("nan"), float("inf"), float("-inf")]
    )
    def test_rejects_invalid_periods_per_year(self, periods_per_year: float) -> None:
        with pytest.raises(ValueError, match="invalid periods_per_year"):
            _ConcreteBaseOptimizer(
                **_base_optimizer_minimal_kwargs(), periods_per_year=cast(int, periods_per_year)
            )

    @pytest.mark.parametrize("periods_per_year", [1])
    def test_accepts_minimal_periods_per_year(self, periods_per_year: float) -> None:
        optimizer = _ConcreteBaseOptimizer(
            **_base_optimizer_minimal_kwargs(), periods_per_year=cast(int, periods_per_year)
        )
        assert optimizer.periods_per_year == periods_per_year

    @pytest.mark.parametrize("periods_per_year", [252.5, 2.5, 1.5, 0.5, 252.0001])
    def test_rejects_fractional_periods_per_year(self, periods_per_year: float) -> None:
        # A fractional annualization factor is rejected at construction: the
        # backtest engine's _validate_periods_per_year would reject it too, but
        # _evaluate_params swallows that ValueError and scores the combination
        # -inf, so without this check every combination would fail silently.
        with pytest.raises(ValueError, match="invalid periods_per_year"):
            _ConcreteBaseOptimizer(
                **_base_optimizer_minimal_kwargs(),
                periods_per_year=cast(int, periods_per_year),
            )

    @pytest.mark.parametrize("periods_per_year", [252.0, 1.0, 4.0])
    def test_coerces_integer_valued_float_periods_per_year(self, periods_per_year: float) -> None:
        # An integer-valued float (e.g. 252.0) is accepted and stored as an int.
        optimizer = _ConcreteBaseOptimizer(
            **_base_optimizer_minimal_kwargs(),
            periods_per_year=cast(int, periods_per_year),
        )
        assert optimizer.periods_per_year == int(periods_per_year)
        assert isinstance(optimizer.periods_per_year, int)

    @pytest.mark.parametrize("commission", [-0.1, 1.5])
    def test_rejects_invalid_commission(self, commission: float) -> None:
        with pytest.raises(ValueError, match="invalid commission"):
            _ConcreteBaseOptimizer(**_base_optimizer_minimal_kwargs(), commission=commission)

    @pytest.mark.parametrize("commission", [0.0, 1.0])
    def test_accepts_commission_boundaries(self, commission: float) -> None:
        optimizer = _ConcreteBaseOptimizer(
            **_base_optimizer_minimal_kwargs(), commission=commission
        )
        assert optimizer.commission == commission

    @pytest.mark.parametrize("slippage", [-0.1, 1.5])
    def test_rejects_invalid_slippage(self, slippage: float) -> None:
        with pytest.raises(ValueError, match="invalid slippage"):
            _ConcreteBaseOptimizer(**_base_optimizer_minimal_kwargs(), slippage=slippage)

    @pytest.mark.parametrize("slippage", [0.0, 1.0])
    def test_accepts_slippage_boundaries(self, slippage: float) -> None:
        optimizer = _ConcreteBaseOptimizer(**_base_optimizer_minimal_kwargs(), slippage=slippage)
        assert optimizer.slippage == slippage

    @pytest.mark.parametrize("n_jobs", [float("nan"), float("inf")])
    def test_rejects_invalid_n_jobs(self, n_jobs: float) -> None:
        with pytest.raises(ValueError, match="invalid n_jobs"):
            _ConcreteBaseOptimizer(**_base_optimizer_minimal_kwargs(), n_jobs=cast(int, n_jobs))

    @pytest.mark.parametrize("initial_capital", [True, False, "100000", None])
    def test_rejects_bool_and_non_numeric_initial_capital(self, initial_capital: Any) -> None:
        with pytest.raises(ValueError, match="invalid initial_capital"):
            _ConcreteBaseOptimizer(
                **_base_optimizer_minimal_kwargs(), initial_capital=initial_capital
            )

    @pytest.mark.parametrize("n_jobs", [True, False, "4", None])
    def test_rejects_bool_and_non_numeric_n_jobs(self, n_jobs: Any) -> None:
        with pytest.raises(ValueError, match="invalid n_jobs"):
            _ConcreteBaseOptimizer(**_base_optimizer_minimal_kwargs(), n_jobs=n_jobs)

    @pytest.mark.parametrize("n_jobs", [1, 2, 4])
    def test_accepts_valid_n_jobs(self, n_jobs: int) -> None:
        optimizer = _ConcreteBaseOptimizer(**_base_optimizer_minimal_kwargs(), n_jobs=n_jobs)
        assert optimizer.n_jobs == n_jobs

    @pytest.mark.parametrize("n_jobs", [0, -1, -2, -5])
    def test_clamps_non_positive_n_jobs_to_one(self, n_jobs: int) -> None:
        optimizer = _ConcreteBaseOptimizer(**_base_optimizer_minimal_kwargs(), n_jobs=n_jobs)
        assert optimizer.n_jobs >= 1

    @pytest.mark.parametrize("n_jobs", [2.5, 1.5, 0.5, -0.5, 3.0001])
    def test_rejects_fractional_n_jobs(self, n_jobs: float) -> None:
        # A fractional worker count cannot be passed to ProcessPoolExecutor and
        # would crash the parallel runner with an opaque TypeError, so it is
        # rejected at construction with a clear message.
        with pytest.raises(ValueError, match="invalid n_jobs"):
            _ConcreteBaseOptimizer(**_base_optimizer_minimal_kwargs(), n_jobs=cast(int, n_jobs))

    @pytest.mark.parametrize("n_jobs", [2.0, 1.0, 4.0])
    def test_coerces_integer_valued_float_n_jobs(self, n_jobs: float) -> None:
        # An integer-valued float (e.g. 2.0) is accepted and stored as an int so
        # it can be used as a ProcessPoolExecutor worker count.
        optimizer = _ConcreteBaseOptimizer(
            **_base_optimizer_minimal_kwargs(), n_jobs=cast(int, n_jobs)
        )
        assert optimizer.n_jobs == int(n_jobs)
        assert isinstance(optimizer.n_jobs, int)

    def test_accepts_all_boundary_valid_values(self) -> None:
        optimizer = _ConcreteBaseOptimizer(
            **_base_optimizer_minimal_kwargs(),
            initial_capital=1.0,
            periods_per_year=1,
            commission=0.0,
            slippage=0.0,
        )
        assert optimizer.initial_capital == 1.0
        assert optimizer.periods_per_year == 1
        assert optimizer.commission == 0.0
        assert optimizer.slippage == 0.0


def _grid_search_minimal_kwargs() -> tuple[dict[str, Any], type[BaseOptimizer]]:
    """Return minimal valid GridSearch constructor kwargs."""
    from quant_trading.optimization.grid_search import GridSearch

    grid = ParameterGrid().add(ParameterSpace("fast_period", values=[5], param_type=int))
    return {
        "strategy_cls": MovingAverageCrossover,
        "param_grid": grid,
        "objective": maximize_sharpe,
        "symbols": ["AAPL"],
        "start": datetime(2024, 1, 1),
        "end": datetime(2024, 1, 31),
        "n_jobs": 1,
    }, GridSearch


def _random_search_minimal_kwargs() -> tuple[dict[str, Any], type[BaseOptimizer]]:
    """Return minimal valid RandomSearch constructor kwargs."""
    from quant_trading.optimization.random_search import RandomSearch

    grid = ParameterGrid().add(ParameterSpace("fast_period", values=[5], param_type=int))
    return {
        "strategy_cls": MovingAverageCrossover,
        "param_grid": grid,
        "objective": maximize_sharpe,
        "symbols": ["AAPL"],
        "start": datetime(2024, 1, 1),
        "end": datetime(2024, 1, 31),
        "n_iter": 1,
        "random_state": 0,
        "n_jobs": 1,
    }, RandomSearch


def _bayesian_optimizer_minimal_kwargs() -> tuple[dict[str, Any], type[BaseOptimizer]]:
    """Return minimal valid BayesianOptimizer constructor kwargs."""
    pytest.importorskip("skopt")
    from quant_trading.optimization.bayesian import BayesianOptimizer

    grid = ParameterGrid().add(ParameterSpace("fast_period", min_val=5, max_val=10, param_type=int))
    return {
        "strategy_cls": MovingAverageCrossover,
        "param_grid": grid,
        "objective": maximize_sharpe,
        "symbols": ["AAPL"],
        "start": datetime(2024, 1, 1),
        "end": datetime(2024, 1, 31),
        "n_initial_points": 1,
        "n_calls": 1,
        "random_state": 0,
    }, BayesianOptimizer


@pytest.mark.parametrize(
    "kwargs_factory",
    [_grid_search_minimal_kwargs, _random_search_minimal_kwargs],
)
class TestSubclassOptimizerInitValidation:
    """Tests confirming GridSearch/RandomSearch inherit BaseOptimizer validation."""

    @pytest.mark.parametrize("initial_capital", [0.0, -1000.0])
    def test_rejects_invalid_initial_capital(
        self,
        kwargs_factory: Callable[[], tuple[dict[str, Any], type[BaseOptimizer]]],
        initial_capital: float,
    ) -> None:
        kwargs, cls = kwargs_factory()
        with pytest.raises(ValueError, match="invalid initial_capital"):
            cls(**kwargs, initial_capital=initial_capital)

    @pytest.mark.parametrize("periods_per_year", [0, -1])
    def test_rejects_invalid_periods_per_year(
        self,
        kwargs_factory: Callable[[], tuple[dict[str, Any], type[BaseOptimizer]]],
        periods_per_year: int,
    ) -> None:
        kwargs, cls = kwargs_factory()
        with pytest.raises(ValueError, match="invalid periods_per_year"):
            cls(**kwargs, periods_per_year=periods_per_year)

    @pytest.mark.parametrize("commission", [-0.1, 1.5])
    def test_rejects_invalid_commission(
        self,
        kwargs_factory: Callable[[], tuple[dict[str, Any], type[BaseOptimizer]]],
        commission: float,
    ) -> None:
        kwargs, cls = kwargs_factory()
        with pytest.raises(ValueError, match="invalid commission"):
            cls(**kwargs, commission=commission)

    @pytest.mark.parametrize("slippage", [-0.1, 1.5])
    def test_rejects_invalid_slippage(
        self,
        kwargs_factory: Callable[[], tuple[dict[str, Any], type[BaseOptimizer]]],
        slippage: float,
    ) -> None:
        kwargs, cls = kwargs_factory()
        with pytest.raises(ValueError, match="invalid slippage"):
            cls(**kwargs, slippage=slippage)

    @pytest.mark.parametrize("n_jobs", [float("nan"), float("inf")])
    def test_rejects_invalid_n_jobs(
        self,
        kwargs_factory: Callable[[], tuple[dict[str, Any], type[BaseOptimizer]]],
        n_jobs: float,
    ) -> None:
        kwargs, cls = kwargs_factory()
        kwargs.pop("n_jobs", None)
        with pytest.raises(ValueError, match="invalid n_jobs"):
            cls(**kwargs, n_jobs=cast(int, n_jobs))

    @pytest.mark.parametrize("n_jobs", [True, False, "4", None])
    def test_rejects_bool_and_non_numeric_n_jobs(
        self,
        kwargs_factory: Callable[[], tuple[dict[str, Any], type[BaseOptimizer]]],
        n_jobs: Any,
    ) -> None:
        kwargs, cls = kwargs_factory()
        kwargs.pop("n_jobs", None)
        with pytest.raises(ValueError, match="invalid n_jobs"):
            cls(**kwargs, n_jobs=n_jobs)

    @pytest.mark.parametrize("n_jobs", [0, -1, -2, -5])
    def test_clamps_non_positive_n_jobs_to_one(
        self,
        kwargs_factory: Callable[[], tuple[dict[str, Any], type[BaseOptimizer]]],
        n_jobs: int,
    ) -> None:
        kwargs, cls = kwargs_factory()
        kwargs.pop("n_jobs", None)
        optimizer = cls(**kwargs, n_jobs=n_jobs)
        assert optimizer.n_jobs >= 1

    def test_accepts_boundary_valid_values(
        self, kwargs_factory: Callable[[], tuple[dict[str, Any], type[BaseOptimizer]]]
    ) -> None:
        kwargs, cls = kwargs_factory()
        optimizer = cls(
            **kwargs, initial_capital=1.0, periods_per_year=1, commission=0.0, slippage=1.0
        )
        assert optimizer.initial_capital == 1.0
        assert optimizer.periods_per_year == 1
        assert optimizer.commission == 0.0
        assert optimizer.slippage == 1.0


class TestRandomSearchInitValidation:
    """Tests for RandomSearch's own ``n_iter`` and ``random_state`` validation."""

    @pytest.mark.parametrize("n_iter", [True, False, 0, -5, "10", None, float("nan")])
    def test_rejects_invalid_n_iter(self, n_iter: Any) -> None:
        kwargs, cls = _random_search_minimal_kwargs()
        cls = cast(type[RandomSearch], cls)
        kwargs.pop("n_iter", None)
        with pytest.raises(ValueError, match="invalid n_iter"):
            cls(**kwargs, n_iter=n_iter)

    @pytest.mark.parametrize("n_iter", [1, 10])
    def test_accepts_valid_n_iter(self, n_iter: int) -> None:
        kwargs, cls = _random_search_minimal_kwargs()
        cls = cast(type[RandomSearch], cls)
        kwargs.pop("n_iter", None)
        optimizer = cls(**kwargs, n_iter=n_iter)
        assert optimizer.n_iter == n_iter

    @pytest.mark.parametrize("random_state", [True, False, "42", float("nan"), float("inf")])
    def test_rejects_invalid_random_state(self, random_state: Any) -> None:
        kwargs, cls = _random_search_minimal_kwargs()
        cls = cast(type[RandomSearch], cls)
        kwargs.pop("random_state", None)
        with pytest.raises(ValueError, match="invalid random_state"):
            cls(**kwargs, random_state=random_state)

    @pytest.mark.parametrize("random_state", [None, 0, 42])
    def test_accepts_valid_random_state(self, random_state: Any) -> None:
        kwargs, cls = _random_search_minimal_kwargs()
        cls = cast(type[RandomSearch], cls)
        kwargs.pop("random_state", None)
        optimizer = cls(**kwargs, random_state=random_state)
        assert optimizer.random_state == random_state

    @pytest.mark.parametrize("n_iter", [2.5, 1.5, 0.5, 3.0001])
    def test_rejects_fractional_n_iter(self, n_iter: float) -> None:
        # A fractional iteration count cannot be used as the sample size passed
        # to numpy's Generator and would crash at run time with an opaque
        # TypeError, so it is rejected at construction with a clear message.
        kwargs, cls = _random_search_minimal_kwargs()
        cls = cast(type[RandomSearch], cls)
        kwargs.pop("n_iter", None)
        with pytest.raises(ValueError, match="invalid n_iter"):
            cls(**kwargs, n_iter=cast(int, n_iter))

    @pytest.mark.parametrize("n_iter", [2.0, 1.0, 4.0])
    def test_coerces_integer_valued_float_n_iter(self, n_iter: float) -> None:
        # An integer-valued float (e.g. 10.0) is accepted and stored as an int
        # so it can be used as the sample size passed to numpy.
        kwargs, cls = _random_search_minimal_kwargs()
        cls = cast(type[RandomSearch], cls)
        kwargs.pop("n_iter", None)
        optimizer = cls(**kwargs, n_iter=cast(int, n_iter))
        assert optimizer.n_iter == int(n_iter)
        assert isinstance(optimizer.n_iter, int)

    @pytest.mark.parametrize("random_state", [2.5, 1.5, 3.0001])
    def test_rejects_fractional_random_state(self, random_state: float) -> None:
        # random_state is forwarded to numpy's default_rng, which requires an
        # integer seed; a fractional float would crash at run time.
        kwargs, cls = _random_search_minimal_kwargs()
        cls = cast(type[RandomSearch], cls)
        kwargs.pop("random_state", None)
        with pytest.raises(ValueError, match="invalid random_state"):
            cls(**kwargs, random_state=cast(int, random_state))

    @pytest.mark.parametrize("random_state", [2.0, 1.0, 4.0])
    def test_coerces_integer_valued_float_random_state(self, random_state: float) -> None:
        # An integer-valued float random_state is accepted and stored as an int
        # so it can be passed to numpy's default_rng.
        kwargs, cls = _random_search_minimal_kwargs()
        cls = cast(type[RandomSearch], cls)
        kwargs.pop("random_state", None)
        optimizer = cls(**kwargs, random_state=cast(int, random_state))
        assert optimizer.random_state == int(random_state)
        assert isinstance(optimizer.random_state, int)


class TestBayesianOptimizerInitValidation:
    """Tests confirming BayesianOptimizer inherits BaseOptimizer validation."""

    @pytest.mark.parametrize("initial_capital", [0.0, -1000.0])
    def test_rejects_invalid_initial_capital(self, initial_capital: float) -> None:
        kwargs, cls = _bayesian_optimizer_minimal_kwargs()
        with pytest.raises(ValueError, match="invalid initial_capital"):
            cls(**kwargs, initial_capital=initial_capital)

    @pytest.mark.parametrize("periods_per_year", [0, -1])
    def test_rejects_invalid_periods_per_year(self, periods_per_year: int) -> None:
        kwargs, cls = _bayesian_optimizer_minimal_kwargs()
        with pytest.raises(ValueError, match="invalid periods_per_year"):
            cls(**kwargs, periods_per_year=periods_per_year)

    @pytest.mark.parametrize("commission", [-0.1, 1.5])
    def test_rejects_invalid_commission(self, commission: float) -> None:
        kwargs, cls = _bayesian_optimizer_minimal_kwargs()
        with pytest.raises(ValueError, match="invalid commission"):
            cls(**kwargs, commission=commission)

    @pytest.mark.parametrize("slippage", [-0.1, 1.5])
    def test_rejects_invalid_slippage(self, slippage: float) -> None:
        kwargs, cls = _bayesian_optimizer_minimal_kwargs()
        with pytest.raises(ValueError, match="invalid slippage"):
            cls(**kwargs, slippage=slippage)

    def test_accepts_boundary_valid_values(self) -> None:
        kwargs, cls = _bayesian_optimizer_minimal_kwargs()
        optimizer = cls(
            **kwargs, initial_capital=1.0, periods_per_year=1, commission=0.0, slippage=1.0
        )
        assert optimizer.initial_capital == 1.0
        assert optimizer.periods_per_year == 1
        assert optimizer.commission == 0.0
        assert optimizer.slippage == 1.0

    @pytest.mark.parametrize("n_initial_points", [True, False, "10", None])
    def test_rejects_bool_and_non_numeric_n_initial_points(self, n_initial_points: Any) -> None:
        kwargs, cls = _bayesian_optimizer_minimal_kwargs()
        cls = cast(type[BayesianOptimizer], cls)
        kwargs.pop("n_initial_points", None)
        with pytest.raises(ValueError, match="invalid n_initial_points"):
            cls(**kwargs, n_initial_points=n_initial_points)

    @pytest.mark.parametrize("n_calls", [True, False, "50", None])
    def test_rejects_bool_and_non_numeric_n_calls(self, n_calls: Any) -> None:
        kwargs, cls = _bayesian_optimizer_minimal_kwargs()
        cls = cast(type[BayesianOptimizer], cls)
        kwargs.pop("n_calls", None)
        with pytest.raises(ValueError, match="invalid n_calls"):
            cls(**kwargs, n_calls=n_calls)

    @pytest.mark.parametrize("random_state", [True, False, "42", float("nan")])
    def test_rejects_bool_and_non_numeric_random_state(self, random_state: Any) -> None:
        kwargs, cls = _bayesian_optimizer_minimal_kwargs()
        cls = cast(type[BayesianOptimizer], cls)
        kwargs.pop("random_state", None)
        with pytest.raises(ValueError, match="invalid random_state"):
            cls(**kwargs, random_state=random_state)

    @pytest.mark.parametrize("noise", [True, False, "1e-6"])
    def test_rejects_bool_and_non_numeric_noise(self, noise: Any) -> None:
        kwargs, cls = _bayesian_optimizer_minimal_kwargs()
        cls = cast(type[BayesianOptimizer], cls)
        with pytest.raises(ValueError, match="invalid noise"):
            cls(**kwargs, noise=noise)

    @pytest.mark.parametrize("acq_func", ["", 123, None, [], {}])
    def test_rejects_invalid_acq_func(self, acq_func: Any) -> None:
        kwargs, cls = _bayesian_optimizer_minimal_kwargs()
        cls = cast(type[BayesianOptimizer], cls)
        with pytest.raises(ValueError, match="invalid acq_func"):
            cls(**kwargs, acq_func=acq_func)

    @pytest.mark.parametrize("n_initial_points", [0, -1])
    def test_rejects_non_positive_n_initial_points(self, n_initial_points: Any) -> None:
        kwargs, cls = _bayesian_optimizer_minimal_kwargs()
        cls = cast(type[BayesianOptimizer], cls)
        kwargs.pop("n_initial_points", None)
        with pytest.raises(ValueError, match="invalid n_initial_points"):
            cls(**kwargs, n_initial_points=n_initial_points)

    @pytest.mark.parametrize("acq_func", ["bogus", "ei", "lcb", "EI ", " gp_hedge"])
    def test_rejects_unknown_acq_func(self, acq_func: str) -> None:
        kwargs, cls = _bayesian_optimizer_minimal_kwargs()
        cls = cast(type[BayesianOptimizer], cls)
        kwargs.pop("acq_func", None)
        with pytest.raises(ValueError, match="invalid acq_func"):
            cls(**kwargs, acq_func=acq_func)

    @pytest.mark.parametrize("acq_optimizer", ["", 123, None, [], {}])
    def test_rejects_invalid_acq_optimizer(self, acq_optimizer: Any) -> None:
        kwargs, cls = _bayesian_optimizer_minimal_kwargs()
        cls = cast(type[BayesianOptimizer], cls)
        with pytest.raises(ValueError, match="invalid acq_optimizer"):
            cls(**kwargs, acq_optimizer=acq_optimizer)

    @pytest.mark.parametrize(
        "acq_func,acq_optimizer",
        [
            ("gp_hedge", "auto"),
            ("EI", "auto"),
            ("LCB", "auto"),
            ("MES", "auto"),
            ("PVRS", "auto"),
            ("PI", "auto"),
            ("EIps", "auto"),
            ("PIps", "auto"),
        ],
    )
    def test_accepts_valid_acq_func_and_acq_optimizer(
        self, acq_func: str, acq_optimizer: str
    ) -> None:
        kwargs, cls = _bayesian_optimizer_minimal_kwargs()
        cls = cast(type[BayesianOptimizer], cls)
        optimizer = cls(**kwargs, acq_func=acq_func, acq_optimizer=acq_optimizer)
        assert optimizer.acq_func == acq_func
        assert optimizer.acq_optimizer == acq_optimizer


class TestObjectiveFunctionNaNHandling:
    """Tests for objective functions handling NaN metrics."""

    def _make_result(self, **metric_overrides: Any) -> BacktestResult:
        from quant_trading.backtest.metrics import BacktestMetrics

        equity_curve = pd.Series(
            [100000, 101000],
            index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")],
        )
        metrics = BacktestMetrics()
        for k, v in metric_overrides.items():
            setattr(metrics, k, v)
        return BacktestResult(
            equity_curve=equity_curve,
            trades=pd.DataFrame(),
            positions={},
            metrics=metrics,
            start_date=pd.Timestamp("2024-01-01"),
            end_date=pd.Timestamp("2024-01-31"),
            initial_capital=100000,
            final_value=101000,
            total_return=1000,
            total_return_pct=1.0,
        )

    def test_maximize_sharpe_with_nan(self) -> None:
        result = self._make_result(sharpe_ratio=float("nan"))
        assert maximize_sharpe(result) == 0.0

    def test_maximize_calmar_with_nan(self) -> None:
        result = self._make_result(calmar_ratio=float("nan"))
        assert maximize_calmar(result) == 0.0

    def test_maximize_sortino_with_nan(self) -> None:
        result = self._make_result(sortino_ratio=float("nan"))
        assert maximize_sortino(result) == 0.0

    def test_maximize_profit_factor_with_nan(self) -> None:
        result = self._make_result(profit_factor=float("nan"))
        assert maximize_profit_factor(result) == 0.0

    def test_maximize_total_return_with_nan(self) -> None:
        result = self._make_result()
        # Override total_return_pct directly on result
        result.total_return_pct = float("nan")
        assert maximize_total_return(result) == 0.0

    def test_minimize_max_drawdown_with_nan(self) -> None:
        result = self._make_result(max_drawdown_pct=float("nan"))
        assert minimize_max_drawdown(result) == 0.0

    def test_maximize_win_rate_with_nan(self) -> None:
        result = self._make_result(win_rate=float("nan"))
        vars(result)["win_rate_pct"] = float("nan")
        assert maximize_win_rate(result) == 0.0


class TestOptimizerNaNScoreHandling:
    """Tests for optimizers handling NaN scores from objective functions."""

    def test_evaluate_params_converts_nan_to_neg_inf(self) -> None:
        from quant_trading.data.providers import DataManager, DataProvider, FetchResult, MarketData
        from quant_trading.optimization.base import BaseOptimizer, ParameterGrid, ParameterSpace

        class DummyStrategy(Strategy):
            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
                return []

        class DummyProvider(DataProvider):
            def __init__(self) -> None:
                self._name = "dummy"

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
                result = FetchResult()
                for symbol in symbols:
                    dates = pd.date_range(end=datetime(2026, 1, 15), periods=10, freq="D")
                    prices = np.ones(len(dates)) * 100
                    result.data[symbol] = MarketData(
                        symbol=symbol,
                        data=pd.DataFrame(
                            {
                                "open": prices,
                                "high": prices,
                                "low": prices,
                                "close": prices,
                                "volume": np.ones(len(dates)) * 1000000,
                            },
                            index=dates,
                        ),
                        source=self.name,
                        fetched_at=datetime(2026, 1, 15),
                    )
                return result

            def fetch_latest(self, symbols: list[str]) -> FetchResult:
                return self.fetch(symbols)

            def fetch_many(self, requests: list[dict[str, Any]]) -> dict[str, FetchResult]:
                return {}

        class TestOptimizer(BaseOptimizer):
            def run(self) -> OptimizationResult:
                return OptimizationResult(best_params={}, best_score=0.0)

        provider = DummyProvider()
        data_manager = DataManager([provider])

        param_grid = ParameterGrid()
        param_grid.add(ParameterSpace("test", values=[1]))

        def nan_objective(result: BacktestResult) -> float:
            return float("nan")

        optimizer = TestOptimizer(
            strategy_cls=DummyStrategy,
            param_grid=param_grid,
            objective=nan_objective,
            symbols=["AAPL"],
            start=datetime(2026, 1, 15) - timedelta(days=5),
            end=datetime(2026, 1, 15),
            initial_capital=100000.0,
            data_manager=data_manager,
            verbose=False,
        )

        _params, score, result = optimizer._evaluate_params({"test": 1})
        assert score == float("-inf")
        assert result is None

    def test_grid_search_nan_score_not_best(self) -> None:
        from quant_trading.data.providers import DataManager, DataProvider, FetchResult, MarketData
        from quant_trading.optimization.grid_search import GridSearch

        class ConditionalNaNStrategy(Strategy):
            def __init__(self, **kwargs: Any) -> None:
                super().__init__("ConditionalNaN", kwargs)

            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
                return []

        class DummyProvider(DataProvider):
            def __init__(self) -> None:
                self._name = "dummy"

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
                result = FetchResult()
                for symbol in symbols:
                    dates = pd.date_range(end=datetime(2026, 1, 15), periods=10, freq="D")
                    prices = np.ones(len(dates)) * 100
                    result.data[symbol] = MarketData(
                        symbol=symbol,
                        data=pd.DataFrame(
                            {
                                "open": prices,
                                "high": prices,
                                "low": prices,
                                "close": prices,
                                "volume": np.ones(len(dates)) * 1000000,
                            },
                            index=dates,
                        ),
                        source=self.name,
                        fetched_at=datetime(2026, 1, 15),
                    )
                return result

            def fetch_latest(self, symbols: list[str]) -> FetchResult:
                return self.fetch(symbols)

            def fetch_many(self, requests: list[dict[str, Any]]) -> dict[str, FetchResult]:
                return {}

        provider = DummyProvider()
        data_manager = DataManager([provider])

        param_grid = ParameterGrid()
        param_grid.add(ParameterSpace("test", values=[1, 2, 3]))

        call_count = {"count": 0}

        def conditional_objective(result: BacktestResult) -> float:
            call_count["count"] += 1
            if call_count["count"] == 2:
                return float("nan")
            return 1.0

        optimizer = GridSearch(
            strategy_cls=ConditionalNaNStrategy,
            param_grid=param_grid,
            objective=conditional_objective,
            symbols=["AAPL"],
            start=datetime(2026, 1, 15) - timedelta(days=5),
            end=datetime(2026, 1, 15),
            initial_capital=100000.0,
            data_manager=data_manager,
            verbose=False,
        )

        result = optimizer.run()
        assert result.best_score == 1.0
        assert result.best_params == {"test": 1.0}
        # NaN score should be converted to -inf and stored in all_results
        scores = [r["score"] for r in result.all_results]
        assert scores.count(1.0) == 2
        assert scores.count(float("-inf")) == 1


@skip_if_no_skopt
class TestBayesianOptimizerCollapsedBounds:
    """Tests for BayesianOptimizer handling collapsed parameter bounds."""

    def _make_provider(self) -> DataManager:
        from quant_trading.data.providers import DataManager, DataProvider, FetchResult, MarketData

        class DummyProvider(DataProvider):
            def __init__(self) -> None:
                self._name = "dummy"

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
                result = FetchResult()
                for symbol in symbols:
                    dates = pd.date_range(end=datetime(2026, 1, 15), periods=60, freq="D")
                    returns = np.random.normal(0.0005, 0.02, len(dates))
                    prices = 100 * np.exp(np.cumsum(returns))
                    result.data[symbol] = MarketData(
                        symbol=symbol,
                        data=pd.DataFrame(
                            {
                                "open": prices,
                                "high": prices * 1.01,
                                "low": prices * 0.99,
                                "close": prices,
                                "volume": np.ones(len(dates)) * 1000000,
                            },
                            index=dates,
                        ),
                        source=self.name,
                        fetched_at=datetime(2026, 1, 15),
                    )
                return result

            def fetch_latest(self, symbols: list[str]) -> FetchResult:
                return self.fetch(symbols)

            def fetch_many(self, requests: list[dict[str, Any]]) -> dict[str, FetchResult]:
                return {}

        provider = DummyProvider()
        return DataManager([provider])

    def test_collapsed_integer_bounds(self) -> None:
        """Integer parameter with min_val == max_val should work."""
        data_manager = self._make_provider()
        param_grid = ParameterGrid()
        param_grid.add(ParameterSpace("fast_period", min_val=10, max_val=10, param_type=int))
        param_grid.add(ParameterSpace("slow_period", min_val=20, max_val=30, param_type=int))

        optimizer = BayesianOptimizer(
            strategy_cls=MovingAverageCrossover,
            param_grid=param_grid,
            objective=lambda r: r.metrics.sharpe_ratio or 0.0,
            symbols=["AAPL"],
            start=datetime(2026, 1, 15) - timedelta(days=50),
            end=datetime(2026, 1, 15),
            initial_capital=100000.0,
            data_manager=data_manager,
            n_initial_points=2,
            n_calls=4,
            random_state=42,
            verbose=False,
        )

        result = optimizer.run()
        assert result.best_params is not None
        assert result.best_params["fast_period"] == 10
        assert 20 <= result.best_params["slow_period"] <= 30
        assert len(result.all_results) == 4

    def test_collapsed_float_bounds(self) -> None:
        """Float parameter with min_val == max_val should work."""
        data_manager = self._make_provider()

        class SimpleStrategy(Strategy):
            def __init__(self, **kwargs: Any) -> None:
                super().__init__("Simple", kwargs)

            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
                return []

        param_grid = ParameterGrid()
        param_grid.add(ParameterSpace("param1", min_val=0.5, max_val=0.5))
        param_grid.add(ParameterSpace("param2", min_val=0.1, max_val=0.9))

        optimizer = BayesianOptimizer(
            strategy_cls=SimpleStrategy,
            param_grid=param_grid,
            objective=lambda r: 1.0,
            symbols=["AAPL"],
            start=datetime(2026, 1, 15) - timedelta(days=50),
            end=datetime(2026, 1, 15),
            initial_capital=100000.0,
            data_manager=data_manager,
            n_initial_points=2,
            n_calls=4,
            random_state=42,
            verbose=False,
        )

        result = optimizer.run()
        assert result.best_params is not None
        assert result.best_params["param1"] == 0.5
        assert 0.1 <= result.best_params["param2"] <= 0.9
        assert len(result.all_results) == 4

    def test_all_collapsed_bounds(self) -> None:
        """All parameters collapsed to single point should work."""
        data_manager = self._make_provider()

        class SimpleStrategy(Strategy):
            def __init__(self, **kwargs: Any) -> None:
                super().__init__("Simple", kwargs)

            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
                return []

        param_grid = ParameterGrid()
        param_grid.add(ParameterSpace("param1", min_val=0.5, max_val=0.5))
        param_grid.add(ParameterSpace("param2", min_val=0.1, max_val=0.1))

        optimizer = BayesianOptimizer(
            strategy_cls=SimpleStrategy,
            param_grid=param_grid,
            objective=lambda r: 1.0,
            symbols=["AAPL"],
            start=datetime(2026, 1, 15) - timedelta(days=50),
            end=datetime(2026, 1, 15),
            initial_capital=100000.0,
            data_manager=data_manager,
            n_initial_points=2,
            n_calls=4,
            random_state=42,
            verbose=False,
        )

        result = optimizer.run()
        assert result.best_params == {"param1": 0.5, "param2": 0.1}
        assert len(result.all_results) == 4


class TestBaseOptimizationFinite:
    """Tests for the _finite utility in optimization.base."""

    def test_finite_accepts_valid_numbers(self) -> None:
        from quant_trading.optimization.base import _finite

        assert _finite(1) == 1.0
        assert _finite(1.5) == 1.5
        assert _finite(0) == 0.0
        assert _finite(-10) == -10.0

    def test_finite_rejects_bool(self) -> None:
        from quant_trading.optimization.base import _finite

        assert _finite(True) == 0.0
        assert _finite(False) == 0.0
        assert _finite(True, default=99.0) == 99.0

    def test_finite_handles_nan_and_inf(self) -> None:
        import math

        from quant_trading.optimization.base import _finite

        assert _finite(float("nan")) == 0.0
        assert _finite(float("inf")) == 0.0
        assert _finite(float("-inf")) == 0.0
        assert math.isnan(_finite(float("nan"), default=float("nan")))

    def test_finite_converts_numeric_strings(self) -> None:
        from quant_trading.optimization.base import _finite

        assert _finite("3.14") == 3.14
        assert _finite("42") == 42.0
        assert _finite("-1.5") == -1.5

    def test_finite_rejects_non_numeric_strings(self) -> None:
        from quant_trading.optimization.base import _finite

        assert _finite("not a number") == 0.0
        assert _finite("") == 0.0
        assert _finite("abc", default=7.0) == 7.0

    def test_finite_rejects_none(self) -> None:
        from quant_trading.optimization.base import _finite

        assert _finite(None) == 0.0
        assert _finite(None, default=5.0) == 5.0

    def test_finite_rejects_other_types(self) -> None:
        from quant_trading.optimization.base import _finite

        assert _finite([1, 2]) == 0.0
        assert _finite({"a": 1}) == 0.0
        assert _finite(object()) == 0.0


class TestParameterSpacePostInitValidation:
    """Tests for ParameterSpace.__post_init__ validation of non-finite values."""

    def test_post_init_rejects_nan_min_val(self) -> None:
        import pytest

        from quant_trading.optimization.base import ParameterSpace

        with pytest.raises(ValueError, match="invalid min_val: must be a finite number"):
            ParameterSpace("test", min_val=float("nan"), max_val=10.0, step=1.0)

    def test_post_init_rejects_inf_max_val(self) -> None:
        import pytest

        from quant_trading.optimization.base import ParameterSpace

        with pytest.raises(ValueError, match="invalid max_val: must be a finite number"):
            ParameterSpace("test", min_val=0.0, max_val=float("inf"), step=1.0)

    def test_post_init_rejects_neg_inf_step(self) -> None:
        import pytest

        from quant_trading.optimization.base import ParameterSpace

        with pytest.raises(ValueError, match="invalid step: must be a finite number"):
            ParameterSpace("test", min_val=0.0, max_val=10.0, step=float("-inf"))

    def test_post_init_rejects_string_min_val(self) -> None:
        """Test the isinstance check (line 256) for non-numeric types."""
        import pytest

        from quant_trading.optimization.base import ParameterSpace

        with pytest.raises(ValueError, match="invalid min_val: must be a finite number"):
            ParameterSpace("test", min_val="not a number", max_val=10.0, step=1.0)  # type: ignore[arg-type]

    def test_post_init_rejects_bool_min_val(self) -> None:
        """Test the isinstance check (line 256) for bool type."""
        import pytest

        from quant_trading.optimization.base import ParameterSpace

        with pytest.raises(ValueError, match="invalid min_val: must be a finite number"):
            ParameterSpace("test", min_val=True, max_val=10.0, step=1.0)

    def test_post_init_rejects_list_min_val(self) -> None:
        """Test the isinstance check (line 256) for list type."""
        import pytest

        from quant_trading.optimization.base import ParameterSpace

        with pytest.raises(ValueError, match="invalid min_val: must be a finite number"):
            ParameterSpace("test", min_val=[1, 2], max_val=10.0, step=1.0)  # type: ignore[arg-type]

    def test_post_init_rejects_dict_min_val(self) -> None:
        """Test the isinstance check (line 256) for dict type."""
        import pytest

        from quant_trading.optimization.base import ParameterSpace

        with pytest.raises(ValueError, match="invalid min_val: must be a finite number"):
            ParameterSpace("test", min_val={"a": 1}, max_val=10.0, step=1.0)  # type: ignore[arg-type]


class TestBaseOptimizerEvaluateParamsException:
    """Tests for BaseOptimizer._evaluate_params exception handling path."""

    def test_evaluate_params_catches_keyerror(self, capsys: pytest.CaptureFixture[Any]) -> None:
        from quant_trading.data.providers import DataManager, DataProvider, FetchResult, MarketData
        from quant_trading.optimization.base import BaseOptimizer, ParameterGrid, ParameterSpace
        from quant_trading.strategies.base import Signal, Strategy

        class KeyErrorStrategy(Strategy):
            def __init__(self, **kwargs: Any) -> None:
                super().__init__("KeyError", kwargs)

            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
                raise KeyError("missing key")

        class DummyProvider(DataProvider):
            def __init__(self) -> None:
                self._name = "dummy"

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
                result = FetchResult()
                for symbol in symbols:
                    dates = pd.date_range(end=datetime(2026, 1, 15), periods=10, freq="D")
                    prices = np.ones(len(dates)) * 100
                    result.data[symbol] = MarketData(
                        symbol=symbol,
                        data=pd.DataFrame(
                            {
                                "open": prices,
                                "high": prices,
                                "low": prices,
                                "close": prices,
                                "volume": np.ones(len(dates)) * 1000000,
                            },
                            index=dates,
                        ),
                        source=self.name,
                        fetched_at=datetime(2026, 1, 15),
                    )
                return result

            def fetch_latest(self, symbols: list[str]) -> FetchResult:
                return self.fetch(symbols)

            def fetch_many(self, requests: list[dict[str, Any]]) -> dict[str, FetchResult]:
                return {}

        class TestOptimizer(BaseOptimizer):
            def run(self) -> OptimizationResult:
                return OptimizationResult(best_params={}, best_score=0.0)

        provider = DummyProvider()
        data_manager = DataManager([provider])

        param_grid = ParameterGrid()
        param_grid.add(ParameterSpace("test", values=[1]))

        optimizer = TestOptimizer(
            strategy_cls=KeyErrorStrategy,
            param_grid=param_grid,
            objective=maximize_sharpe,
            symbols=["AAPL"],
            start=datetime(2026, 1, 15) - timedelta(days=5),
            end=datetime(2026, 1, 15),
            initial_capital=100000.0,
            data_manager=data_manager,
            verbose=True,
        )

        _params, score, result = optimizer._evaluate_params({"test": 1})
        assert score == float("-inf")
        assert result is None
        out = capsys.readouterr().out
        assert "Error evaluating" in out
        assert "missing key" in out


class TestCoerceDateTimeException:
    """Tests for _coerce_datetime exception handling (lines 1066-1067)."""

    def test_coerce_datetime_catches_value_error(self) -> None:
        from quant_trading.optimization.base import _coerce_datetime

        # Invalid ISO format that raises ValueError
        result = _coerce_datetime("not-a-valid-date")
        assert result is None

    def test_coerce_datetime_catches_type_error(self) -> None:
        from quant_trading.optimization.base import _coerce_datetime

        # Type that causes TypeError in fromisoformat
        result = _coerce_datetime(12345)
        assert result is None

    def test_coerce_datetime_with_malformed_iso_string(self) -> None:
        from quant_trading.optimization.base import _coerce_datetime

        # These cause ValueError in fromisoformat
        assert _coerce_datetime("2024-13-45") is None
        assert _coerce_datetime("2024-02-30") is None
        assert _coerce_datetime("not-iso-format") is None


class TestFiniteOrZero:
    """Tests for _finite_or_zero utility (line 565)."""

    def test_finite_or_zero_with_nan(self) -> None:
        from quant_trading.optimization.base import _finite_or_zero

        assert _finite_or_zero(float("nan")) == 0.0

    def test_finite_or_zero_with_inf(self) -> None:
        from quant_trading.optimization.base import _finite_or_zero

        assert _finite_or_zero(float("inf")) == 0.0
        assert _finite_or_zero(float("-inf")) == 0.0

    def test_finite_or_zero_with_none(self) -> None:
        from quant_trading.optimization.base import _finite_or_zero

        assert _finite_or_zero(None) == 0.0

    def test_finite_or_zero_with_valid_number(self) -> None:
        from quant_trading.optimization.base import _finite_or_zero

        assert _finite_or_zero(1.5) == 1.5
        assert _finite_or_zero(0.0) == 0.0
        assert _finite_or_zero(-2.5) == -2.5

    def test_finite_or_zero_rejects_bool(self) -> None:
        from quant_trading.optimization.base import _finite_or_zero

        for value in [True, False, np.bool_(True), np.bool_(False)]:
            result = _finite_or_zero(value)  # type: ignore[arg-type]
            assert result == 0.0
            assert isinstance(result, float)
            assert not isinstance(result, bool)

    def test_finite_or_zero_coerces_finite_to_plain_float(self) -> None:
        from decimal import Decimal
        from fractions import Fraction

        from quant_trading.optimization.base import _finite_or_zero

        # Finite non-float numerics are coerced to plain float, honouring
        # the ``-> float`` contract (Decimal behaves the same: a finite
        # Decimal is converted via float()).
        cases = [
            (2, 2.0),
            (np.int64(2), 2.0),
            (np.float32(1.5), 1.5),
            (np.float16(1.5), 1.5),
            (Fraction(3, 2), 1.5),
            (Decimal("1.5"), 1.5),
        ]
        for value, expected in cases:
            result = _finite_or_zero(value)  # type: ignore[arg-type]
            assert type(result) is float
            assert result == expected

    def test_finite_or_zero_decimal_non_finite_maps_to_zero(self) -> None:
        from decimal import Decimal

        from quant_trading.optimization.base import _finite_or_zero

        for value in [Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")]:
            result = _finite_or_zero(value)  # type: ignore[arg-type]
            assert type(result) is float
            assert result == 0.0

    def test_finite_or_zero_oversized_real_maps_to_zero(self) -> None:
        from fractions import Fraction

        from quant_trading.optimization.base import _finite_or_zero

        # Oversized Real values overflow float conversion at the
        # math.isfinite check / float() coercion; they fall back to 0.0
        # rather than raising OverflowError.
        for value in [10**400, -(10**400), Fraction(10**400, 1)]:
            result = _finite_or_zero(value)  # type: ignore[arg-type]
            assert type(result) is float
            assert result == 0.0


class TestGridSearchParallelRecoveryDemo:
    """Tests for grid_search._test_parallel_recovery (covers lines 741-784)."""

    def test_grid_search_parallel_recovery_demo(self) -> None:
        import quant_trading.optimization.grid_search as grid_search_module

        all_results, best_score, best_params, best_result = (
            grid_search_module._test_parallel_recovery()
        )

        assert len(all_results) == 3
        assert best_score == 3.0
        assert best_params == {"x": 3}
        assert best_result is None
        assert {r["params"]["x"] for r in all_results} == {1, 2, 3}


class TestRandomSearchParallelRecoveryDemo:
    """Tests for random_search._test_parallel_recovery (covers lines 779-831)."""

    def test_random_search_parallel_recovery_demo(self) -> None:
        import quant_trading.optimization.random_search as random_search_module

        all_results, best_score, best_params, best_result = (
            random_search_module._test_parallel_recovery()
        )

        assert len(all_results) == 3
        assert best_score == 3.0
        assert best_params == {"x": 3}
        assert best_result is None
        assert {r["params"]["x"] for r in all_results} == {1, 2, 3}


class TestOptimizationResultDurationSecondsCoercion:
    """The ``duration_seconds`` property sanitizes mutated times instead of leaking.

    ``OptimizationResult.duration_seconds`` reads
    ``start_time``/``end_time`` via ``getattr`` and only subtracts when
    both are ``datetime`` instances (including ``pd.Timestamp``): a
    plain ``float`` seconds value is returned (negative durations
    preserved exactly). A missing/deleted attribute, ``None``, a
    non-``datetime`` mutated value (a mutated ISO string is *not*
    parsed), an aware/naive mismatch, or a ``NaT`` falls back to
    ``None``. Stored fields are never mutated.
    """

    def _make(self) -> OptimizationResult:
        return OptimizationResult(
            best_params={},
            best_score=1.0,
            start_time=datetime(2024, 1, 1),
            end_time=datetime(2024, 1, 2),
        )

    @pytest.mark.parametrize("field_name", ["start_time", "end_time"])
    @pytest.mark.parametrize(
        "value",
        [
            "x",
            "2024-01-01T00:00:00",
            None,
            123,
            Decimal(5),
            [1],
            date(2024, 1, 1),
            pd.NaT,
        ],
    )
    def test_mutated_non_datetime_returns_none(self, field_name: str, value: object) -> None:
        result = self._make()
        setattr(result, field_name, value)
        assert result.duration_seconds is None
        # Stored value is never mutated or coerced in place.
        assert getattr(result, field_name) is value

    @pytest.mark.parametrize(
        "start_time,end_time,expected",
        [
            (datetime(2024, 1, 1), datetime(2024, 1, 2), 86400.0),
            (
                datetime(2024, 1, 1, tzinfo=timezone.utc),
                datetime(2024, 1, 2, tzinfo=timezone.utc),
                86400.0,
            ),
            (pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-02"), 86400.0),
            (datetime(2024, 1, 2), datetime(2024, 1, 1), -86400.0),
            (
                datetime(2024, 1, 1),
                datetime(2024, 1, 1) + timedelta(seconds=1.5),
                1.5,
            ),
        ],
    )
    def test_valid_datetime_pairs_return_exact_seconds(
        self, start_time: object, end_time: object, expected: float
    ) -> None:
        result = self._make()
        result.start_time = start_time  # type: ignore[assignment]
        result.end_time = end_time  # type: ignore[assignment]
        assert result.duration_seconds == expected
        assert type(result.duration_seconds) is float

    @pytest.mark.parametrize(
        "start_time,end_time",
        [
            (datetime(2024, 1, 1), datetime(2024, 1, 2, tzinfo=timezone.utc)),
            (datetime(2024, 1, 1, tzinfo=timezone.utc), datetime(2024, 1, 2)),
        ],
    )
    def test_aware_naive_mismatch_returns_none(
        self, start_time: datetime, end_time: datetime
    ) -> None:
        result = self._make()
        result.start_time = start_time
        result.end_time = end_time
        assert result.duration_seconds is None
        assert result.start_time is start_time
        assert result.end_time is end_time

    @pytest.mark.parametrize("field_name", ["start_time", "end_time"])
    def test_deleted_time_attribute_returns_none(self, field_name: str) -> None:
        result = self._make()
        delattr(result, field_name)
        assert result.duration_seconds is None

    def test_unset_times_return_none(self) -> None:
        result = OptimizationResult(best_params={}, best_score=1.0)
        assert result.duration_seconds is None


def test_optimization_facade_re_exports_walk_forward_types() -> None:
    """The public optimization facade exposes the walk-forward result types.

    ``WalkForwardOptimizer.run`` returns a ``WalkForwardResult`` and each
    window is a ``WalkForwardWindow``. Consumers importing the facade (as the
    CLI and examples do) must be able to import those public types from the
    same module rather than reaching into the submodule path.
    """
    from quant_trading import optimization
    from quant_trading.optimization import WalkForwardResult as FacadeResult
    from quant_trading.optimization import WalkForwardWindow as FacadeWindow
    from quant_trading.optimization.walk_forward import (
        WalkForwardResult as SubmoduleResult,
    )
    from quant_trading.optimization.walk_forward import (
        WalkForwardWindow as SubmoduleWindow,
    )

    assert optimization.WalkForwardResult is SubmoduleResult
    assert optimization.WalkForwardWindow is SubmoduleWindow
    assert FacadeResult is SubmoduleResult
    assert FacadeWindow is SubmoduleWindow
    for name in ("WalkForwardOptimizer", "WalkForwardResult", "WalkForwardWindow"):
        assert name in optimization.__all__
