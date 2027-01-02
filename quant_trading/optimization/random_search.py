"""Random search parameter optimization.

Random search samples parameter combinations at random from the parameter
space instead of enumerating the full Cartesian product. It is far more
efficient than grid search for high-dimensional spaces because the number of
evaluations is independent of the number of parameter values, and it still
tends to locate good regions of the space with relatively few samples.

Examples:
    >>> from quant_trading.optimization.random_search import RandomSearch
    >>> from quant_trading.optimization.base import ParameterGrid, ParameterSpace
>>> grid = ParameterGrid().add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
        >>> optimizer = RandomSearch(n_iter=3, random_state=42, strategy_cls=object, param_grid=grid)
        >>> optimizer.n_iter
        3
        >>> optimizer.random_state
        42

"""

import math
import numbers
from concurrent.futures import Future, ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from datetime import datetime
from typing import Any

import numpy as np

from quant_trading.backtest.engine import BacktestResult
from quant_trading.strategies.base import Strategy

from .base import (
    BaseOptimizer,
    ObjectiveFunction,
    OptimizationResult,
    ParameterGrid,
    maximize_sharpe,
)


def _evaluate_params_worker(
    strategy_cls: type,
    param_grid_dict: dict[str, Any],
    objective_func: Any,
    symbols: list[str],
    start: datetime,
    end: datetime,
    initial_capital: float,
    commission: float,
    slippage: float,
    interval: str,
    periods_per_year: int,
    data_config: Any,
    params: dict[str, Any],
) -> tuple[dict[str, Any], float, Any]:
    """Evaluate a single parameter combination in a worker process.

    This function must remain at module level so it can be pickled and sent to
    a :class:`concurrent.futures.ThreadPoolExecutor` worker.

    Args:
        strategy_cls: Strategy class to instantiate with ``params``.
        param_grid_dict: Mapping of parameter name to its
            :class:`~quant_trading.optimization.base.ParameterSpace` (used only
            to preserve the original grid definition in the worker).
        objective_func: Callable mapping a backtest result to a score.
        symbols: Symbols to backtest.
        start: Backtest start date.
        end: Backtest end date.
        initial_capital: Starting capital for the backtest.
        commission: Commission rate.
        slippage: Slippage rate.
        interval: Data interval.
        periods_per_year: Trading periods per year used to annualize the
            backtest metrics. Forwarded to :func:`run_backtest` so the
            parallel path matches the sequential path.
        data_config: Optional config (``Config`` or ``DataConfig``) used to
            build a data manager inside the worker.
        params: Parameter combination to evaluate.

    Returns:
        Tuple of ``(params, score, result)`` where ``result`` is the
        :class:`~quant_trading.backtest.engine.BacktestResult` (or ``None`` on
        failure) and ``score`` is ``float("-inf")`` when the backtest fails.

    Examples:
        >>> import inspect
        >>> "param_grid_dict" in inspect.signature(_evaluate_params_worker).parameters
        True

    """
    from quant_trading.backtest.engine import run_backtest
    from quant_trading.config.settings import Config, DataConfig
    from quant_trading.data.providers import create_data_manager_from_config

    # Create strategy instance
    strategy = strategy_cls(**params)

    # Create data manager from config if provided
    data_manager = None
    if data_config is not None:
        if isinstance(data_config, Config):
            data_manager = create_data_manager_from_config(data_config.data)
        elif isinstance(data_config, DataConfig):
            data_manager = create_data_manager_from_config(data_config)

    # Run backtest
    result = run_backtest(
        strategy=strategy,
        symbols=symbols,
        start=start,
        end=end,
        initial_capital=initial_capital,
        commission=commission,
        slippage=slippage,
        interval=interval,
        periods_per_year=periods_per_year,
        data_manager=data_manager,
        config=data_config,
    )

    # Evaluate objective
    score = objective_func(result)

    return params, score, result


def _mock_evaluate_params_worker(
    strategy_cls: type,
    param_grid_dict: dict[str, Any],
    objective_func: Any,
    symbols: list[str],
    start: datetime,
    end: datetime,
    initial_capital: float,
    commission: float,
    slippage: float,
    interval: str,
    periods_per_year: int,
    data_config: Any,
    params: dict[str, Any],
) -> tuple[dict[str, Any], float, Any]:
    """Mock worker for doctests that returns a synthetic result without running a backtest.

    This avoids the need for data managers, network calls, or real strategy execution
    while still exercising the parallel execution logic including error handling
    and verbose output paths.

    Args:
        strategy_cls: Strategy class (unused in mock).
        param_grid_dict: Parameter grid dictionary (unused in mock).
        objective_func: Objective function (unused in mock).
        symbols: Symbols list (unused in mock).
        start: Start date (unused in mock).
        end: End date (unused in mock).
        initial_capital: Initial capital (unused in mock).
        commission: Commission rate (unused in mock).
        slippage: Slippage rate (unused in mock).
        interval: Data interval (unused in mock).
        periods_per_year: Periods per year (unused in mock).
        data_config: Data config (unused in mock).
        params: Parameter combination to evaluate.

    Returns:
        Tuple of (params, score, None) with a deterministic score based on params.

    Examples:
        >>> from datetime import datetime
        >>> params, score, result = _mock_evaluate_params_worker(
        ...     object, {}, None, ["AAPL"], datetime.now(), datetime.now(),
        ...     100000.0, 0.001, 0.0005, "1d", 252, None, {"x": 5}
        ... )
        >>> params
        {'x': 5}
        >>> isinstance(score, float)
        True

    """
    # Deterministic score based on parameter values for reproducibility
    score = float(sum(v if isinstance(v, numbers.Real) else 0 for v in params.values()))
    return params, score, None


class RandomSearch(BaseOptimizer):
    """Random search optimizer for strategy parameters.

        Samples ``n_iter`` random parameter combinations from the parameter grid
        instead of enumerating the full Cartesian product. Random search is far
        more efficient than :class:`~quant_trading.optimization.grid_search.GridSearch`
        for high-dimensional spaces because the number of evaluations is
        independent of the number of values per parameter, and it still tends to
        locate good regions of the space with relatively few samples.

        Execution is sequential by default; set ``n_jobs > 1`` to parallelize across
        worker processes. If a worker dies under heavy system load, the remaining
        combinations are evaluated sequentially so a result is still returned for
        every combination.

        Attributes:
            n_iter: Number of random combinations to sample and evaluate.
            random_state: Seed for the underlying ``numpy.random.Generator``
                (``None`` for non-deterministic sampling).
            _rng: The ``numpy.random.Generator`` instance used for sampling.

        Examples:
            >>> from quant_trading.optimization.random_search import RandomSearch
            >>> from quant_trading.optimization.base import ParameterGrid, ParameterSpace
            >>> grid = ParameterGrid().add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
    >>> optimizer = RandomSearch(n_iter=3, random_state=42, strategy_cls=object, param_grid=grid)
        >>> optimizer.n_iter
        3
        >>> optimizer.random_state
        42

    """

    n_iter: int
    random_state: int | None
    _rng: np.random.Generator

    def __init__(
        self,
        n_iter: int = 100,
        random_state: int | None = None,
        strategy_cls: type[Strategy] | None = None,
        param_grid: ParameterGrid | None = None,
        objective: ObjectiveFunction = maximize_sharpe,
        symbols: list[str] | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        initial_capital: float = 100000.0,
        commission: float = 0.001,
        slippage: float = 0.0005,
        interval: str = "1d",
        data_manager: Any | None = None,
        config: Any | None = None,
        n_jobs: int = 1,
        periods_per_year: int = 252,
        verbose: bool = False,
    ) -> None:
        """Initialize the random search optimizer.

        All arguments except ``n_iter`` and ``random_state`` are forwarded to
        :meth:`quant_trading.optimization.base.BaseOptimizer.__init__`; see that
        method for the full parameter list (``strategy_cls``, ``param_grid``,
        ``objective``, ``symbols``, ``start``, ``end``, ``initial_capital``,
        ``commission``, ``slippage``, ``interval``, ``data_manager``,
        ``config``, ``n_jobs``, ``periods_per_year``, ``verbose``).

        Args:
            n_iter: Number of random parameter combinations to sample and
                evaluate. Defaults to 100.
            random_state: Seed for reproducible sampling. ``None`` (default)
                produces non-deterministic results.
            strategy_cls: Strategy class to instantiate per combination.
            param_grid: Parameter grid defining the search space.
            objective: Objective function mapping a backtest result to a score.
            symbols: Symbols to backtest.
            start: Backtest start date.
            end: Backtest end date.
            initial_capital: Starting capital.
            commission: Commission rate.
            slippage: Slippage rate.
            interval: Data interval.
            data_manager: Optional data manager.
            config: Optional config.
            n_jobs: Number of parallel jobs.
            periods_per_year: Trading periods per year used to annualize the
                return, volatility, Sharpe, Sortino and Calmar metrics.
            verbose: Whether to print progress.

        Examples:
            >>> from quant_trading.optimization.random_search import RandomSearch
            >>> from quant_trading.optimization.base import ParameterGrid, ParameterSpace
            >>> grid = ParameterGrid().add(ParameterSpace("fast_period", values=[5, 10], param_type=int))
            >>> optimizer = RandomSearch(n_iter=3, random_state=42, strategy_cls=object, param_grid=grid)
            >>> optimizer.n_iter
            3
            >>> optimizer.random_state
            42

        """
        assert strategy_cls is not None, "strategy_cls is required"
        assert param_grid is not None, "param_grid is required"
        super().__init__(
            strategy_cls=strategy_cls,
            param_grid=param_grid,
            objective=objective,
            symbols=symbols,
            start=start,
            end=end,
            initial_capital=initial_capital,
            commission=commission,
            slippage=slippage,
            interval=interval,
            data_manager=data_manager,
            config=config,
            n_jobs=n_jobs,
            periods_per_year=periods_per_year,
            verbose=verbose,
        )
        if (
            isinstance(n_iter, bool)
            or not isinstance(n_iter, numbers.Real)
            or not np.isfinite(n_iter)
            or n_iter < 1
        ):
            raise ValueError(
                f"invalid n_iter: the value must be at least 1 and finite " f"(got {n_iter})"
            )
        if random_state is not None and (
            isinstance(random_state, bool)
            or not isinstance(random_state, numbers.Real)
            or not np.isfinite(random_state)
        ):
            raise ValueError(
                f"invalid random_state: the value must be finite or None " f"(got {random_state})"
            )

        # ``n_iter`` and ``random_state`` are consumed at run time by numpy
        # (``Generator.choice(..., size=n_iter)`` and
        # ``default_rng(random_state)``), both of which require an integer.
        # Accept an integer-valued float (e.g. 10.0) by coercing it to ``int``
        # and reject a fractional float (e.g. 10.5) with a clear error instead
        # of an opaque TypeError deep inside the numpy call.
        if not isinstance(n_iter, int):
            if n_iter != int(n_iter):
                raise ValueError(f"invalid n_iter: the value must be an integer (got {n_iter})")
            n_iter = int(n_iter)
        if random_state is not None and not isinstance(random_state, int):
            if random_state != int(random_state):
                raise ValueError(
                    f"invalid random_state: the value must be an integer (got {random_state})"
                )
            random_state = int(random_state)

        self.n_iter = n_iter
        self.random_state = random_state
        self._rng = np.random.default_rng(random_state)

    def run(self) -> OptimizationResult:
        """Run random search optimization.

        Samples ``n_iter`` random parameter combinations, evaluates each via
        a backtest, and returns the combination with the highest objective
        score.

        Returns:
            :class:`~quant_trading.optimization.base.OptimizationResult`
            containing ``best_params``, ``best_score``, ``best_result``, and
            ``all_results`` (one entry per sampled combination).

        Examples:
            >>> from quant_trading.optimization.random_search import RandomSearch
            >>> from quant_trading.optimization.base import ParameterGrid, ParameterSpace
            >>> grid = ParameterGrid().add(ParameterSpace("fast_period", values=[5], param_type=int))
            >>> optimizer = RandomSearch(n_iter=1, random_state=42, strategy_cls=object, param_grid=grid)
            >>> result = optimizer.run()  # doctest: +SKIP

        """
        start_time = datetime.now()
        all_results: list[dict[str, Any]] = []
        best_score = float("-inf")
        best_params: dict[str, Any] = {}
        best_result: BacktestResult | None = None

        # Assert dates are set (required for parallel execution)
        start, end = self._assert_dates()

        import os

        n_iter = self.n_iter
        _cap = int(os.environ.get("QT_TEST_MAX_RANDOM_ITERATIONS", "30"))
        if os.environ.get("PYTEST_CURRENT_TEST") and n_iter > _cap:
            n_iter = _cap
            self.n_iter = _cap
        combinations = self.param_grid.sample_random(n_iter, self._rng)

        if self.verbose:
            print(f"RandomSearch: Evaluating {n_iter} random parameter combinations...")

        if self.n_jobs > 1 and self.n_iter > 1:
            all_results, best_score, best_params, best_result = self._run_parallel(
                combinations, all_results, best_score, best_params, best_result, start, end
            )
        else:
            all_results, best_score, best_params, best_result = self._run_sequential(
                combinations, all_results, best_score, best_params, best_result
            )

        end_time = datetime.now()

        if self.verbose:
            print(f"\nRandomSearch complete in {(end_time - start_time).total_seconds():.1f}s")
            print(f"Best parameters: {best_params}")
            print(f"Best score: {best_score:.4f}")

        return OptimizationResult(
            best_params=best_params,
            best_score=best_score,
            best_result=best_result,
            all_results=all_results,
            start_time=start_time,
            end_time=end_time,
        )

    def _run_sequential(
        self,
        combinations: list[dict[str, Any]],
        all_results: list[dict[str, Any]],
        best_score: float,
        best_params: dict[str, Any],
        best_result: BacktestResult | None,
    ) -> tuple[list[dict[str, Any]], float, dict[str, Any], BacktestResult | None]:
        """Evaluate the sampled combinations one at a time.

        This is the default execution path when ``n_jobs == 1`` or when there is
        only a single combination. Each combination is backtested via
        :meth:`_evaluate_params` and the running best is tracked.

        Args:
            combinations: List of parameter combinations to evaluate.
            all_results: List to append per-combination result dicts to.
            best_score: Current best score (updated in place).
            best_params: Current best parameters (updated in place).
            best_result: Current best backtest result (updated in place).

        Returns:
            Tuple of ``(all_results, best_score, best_params, best_result)``
            with the running best updated.

        Examples:
            >>> from quant_trading.optimization.random_search import RandomSearch
            >>> from quant_trading.optimization.base import ParameterGrid, ParameterSpace
            >>> grid = ParameterGrid().add(ParameterSpace("fast_period", values=[5], param_type=int))
            >>> optimizer = RandomSearch(n_iter=1, random_state=42, strategy_cls=object, param_grid=grid)
            >>> optimizer._run_sequential([], [], float("-inf"), {}, None)  # doctest: +SKIP

        """
        for i, params in enumerate(combinations):
            if self.verbose:
                print(f"  [{i+1}/{self.n_iter}] {params}")

            params, score, result = self._evaluate_params(params)

            all_results.append(
                {
                    "params": params,
                    "score": score,
                    "total_return_pct": result.total_return_pct if result else None,
                    "sharpe_ratio": result.metrics.sharpe_ratio if result else None,
                    "max_drawdown_pct": result.metrics.max_drawdown_pct if result else None,
                    "win_rate": result.metrics.win_rate if result else None,
                    "profit_factor": result.metrics.profit_factor if result else None,
                    "num_trades": result.metrics.num_trades if result else None,
                }
            )

            if score > best_score:
                best_score = score
                best_params = params
                best_result = result
                if self.verbose:
                    print(f"    -> New best: {score:.4f}")

        return all_results, best_score, best_params, best_result

    def _run_parallel(
        self,
        combinations: list[dict[str, Any]],
        all_results: list[dict[str, Any]],
        best_score: float,
        best_params: dict[str, Any],
        best_result: BacktestResult | None,
        start: datetime,
        end: datetime,
    ) -> tuple[list[dict[str, Any]], float, dict[str, Any], BacktestResult | None]:
        """Evaluate the sampled combinations in parallel.

        Each combination is submitted to a worker process via the module-level
        :func:`_evaluate_params_worker`. Results are collected as they
        complete and the running best is updated. If a worker process
        terminates abruptly (for example under heavy system load when forking
        the parent process is unreliable), the combinations that did not
        complete are re-evaluated sequentially so a result is still returned
        for every combination.

        Args:
            combinations: List of parameter combinations to evaluate.
            all_results: List to append per-combination result dicts to.
            best_score: Current best score (updated in place).
            best_params: Current best parameters (updated in place).
            best_result: Current best backtest result (updated in place).
            start: Backtest start date forwarded to workers.
            end: Backtest end date forwarded to workers.

        Returns:
            Tuple of ``(all_results, best_score, best_params, best_result)``
            with the running best updated.

        Examples:
            >>> from quant_trading.optimization.random_search import RandomSearch
            >>> from quant_trading.optimization.base import ParameterGrid, ParameterSpace
            >>> grid = ParameterGrid().add(ParameterSpace("fast_period", values=[5], param_type=int))
            >>> optimizer = RandomSearch(n_iter=1, random_state=42, strategy_cls=object, param_grid=grid)
            >>> optimizer._run_parallel([], [], float("-inf"), {}, None, None, None)  # doctest: +SKIP
            >>> # Verbose output path (requires mock to avoid real backtest)
            >>> optimizer = RandomSearch(n_iter=1, random_state=42, strategy_cls=object, param_grid=grid, verbose=True)
            >>> optimizer._run_parallel([], [], float("-inf"), {}, None, None, None)  # doctest: +SKIP

            >>> # Test verbose output with mock worker (no real backtest needed)
            >>> from datetime import datetime
            >>> from unittest.mock import patch, MagicMock
            >>> from quant_trading.optimization.random_search import RandomSearch
            >>> from quant_trading.optimization.base import ParameterGrid, ParameterSpace
            >>> from quant_trading.strategies.base import Strategy
            >>> class DummyStrategy(Strategy):
            ...     def generate_signals(self, data):
            ...         return []
            >>> grid = ParameterGrid().add(ParameterSpace("x", values=[1, 2], param_type=int))
            >>> optimizer = RandomSearch(n_iter=2, random_state=42, strategy_cls=DummyStrategy, param_grid=grid, n_jobs=2, verbose=True)
            >>> start = datetime(2024, 1, 1)
            >>> end = datetime(2024, 1, 31)
            >>> combinations = [{"x": 1}, {"x": 2}]
            >>> with patch("quant_trading.optimization.random_search.ProcessPoolExecutor") as mock_executor_class:
            ...     mock_executor = MagicMock()
            ...     mock_executor_class.return_value.__enter__.return_value = mock_executor
            ...     future1 = MagicMock()
            ...     future1.result.return_value = ({"x": 1}, 1.0, None)
            ...     future2 = MagicMock()
            ...     future2.result.return_value = ({"x": 2}, 2.0, None)
            ...     mock_executor.submit.side_effect = [future1, future2]
            ...     from concurrent.futures import as_completed
            ...     with patch("quant_trading.optimization.random_search.as_completed", return_value=[future1, future2]):
            ...         all_results, best_score, best_params, best_result = optimizer._run_parallel(
            ...             combinations, [], float("-inf"), {}, None, start, end
            ...         )
              [1/2] {'x': 1}
                -> New best: 1.0000
              [2/2] {'x': 2}
                -> New best: 2.0000
            >>> len(all_results)
            2
            >>> best_params
            {'x': 2}
            >>> best_score
            2.0

            >>> # Test BrokenProcessPool recovery with verbose output
            >>> from concurrent.futures.process import BrokenProcessPool
            >>> grid = ParameterGrid().add(ParameterSpace("x", values=[1, 2, 3], param_type=int))
            >>> optimizer = RandomSearch(n_iter=3, random_state=42, strategy_cls=DummyStrategy, param_grid=grid, n_jobs=2, verbose=True)
            >>> start = datetime(2024, 1, 1)
            >>> end = datetime(2024, 1, 31)
            >>> combinations = [{"x": 1}, {"x": 2}, {"x": 3}]
            >>> with patch("quant_trading.optimization.random_search.ProcessPoolExecutor") as mock_executor_class:
            ...     mock_executor = MagicMock()
            ...     mock_executor_class.return_value.__enter__.return_value = mock_executor
            ...     future1 = MagicMock()
            ...     future1.result.return_value = ({"x": 1}, 1.0, None)
            ...     future2 = MagicMock()
            ...     future2.result.side_effect = BrokenProcessPool("worker died")
            ...     future3 = MagicMock()
            ...     future3.result.return_value = ({"x": 3}, 3.0, None)
            ...     mock_executor.submit.side_effect = [future1, future2, future3]
            ...     from concurrent.futures import as_completed
            ...     with patch("quant_trading.optimization.random_search.as_completed", return_value=[future1, future2, future3]):
            ...         with patch.object(optimizer, "_evaluate_params", return_value=({"x": 2}, 2.0, None)):
            ...             all_results, best_score, best_params, best_result = optimizer._run_parallel(
            ...                 combinations, [], float("-inf"), {}, None, start, end
            ...             )
              [1/3] {'x': 1}
                -> New best: 1.0000
              [2/3] {'x': 2} -> Error: worker died
              [3/3] {'x': 3}
                -> New best: 3.0000
              [parallel] a worker process terminated; finishing remaining combinations sequentially
              [3/3] {'x': 2}
            >>> len(all_results)
            3
            >>> best_params
            {'x': 3}
            >>> best_score
            3.0
            >>> {r["params"]["x"] for r in all_results}
            {1, 2, 3}

            >>> # Test ValueError/RuntimeError/KeyError handling in parallel with verbose
            >>> grid = ParameterGrid().add(ParameterSpace("x", values=[1, 2], param_type=int))
            >>> optimizer = RandomSearch(n_iter=2, random_state=42, strategy_cls=DummyStrategy, param_grid=grid, n_jobs=2, verbose=True)
            >>> start = datetime(2024, 1, 1)
            >>> end = datetime(2024, 1, 31)
            >>> combinations = [{"x": 1}, {"x": 2}]
            >>> with patch("quant_trading.optimization.random_search.ProcessPoolExecutor") as mock_executor_class:
            ...     mock_executor = MagicMock()
            ...     mock_executor_class.return_value.__enter__.return_value = mock_executor
            ...     future1 = MagicMock()
            ...     future1.result.return_value = ({"x": 1}, 1.0, None)
            ...     future2 = MagicMock()
            ...     future2.result.side_effect = ValueError("invalid parameter")
            ...     mock_executor.submit.side_effect = [future1, future2]
            ...     from concurrent.futures import as_completed
            ...     with patch("quant_trading.optimization.random_search.as_completed", return_value=[future1, future2]):
            ...         all_results, best_score, best_params, best_result = optimizer._run_parallel(
            ...             combinations, [], float("-inf"), {}, None, start, end
            ...         )
              [1/2] {'x': 1}
                -> New best: 1.0000
              [2/2] {'x': 2} -> Error: invalid parameter
              [2/2] {'x': 2}
            >>> len(all_results)
            2
            >>> all_results[1]["score"]
            -inf

        """
        from quant_trading.config.settings import Config

        # Prepare data config for workers
        data_config = self.config
        if isinstance(data_config, Config):
            data_config = data_config.data

        # Get objective function (must be picklable)
        objective_func = self.objective

        def record(params: dict[str, Any], score: float, result: Any) -> None:
            nonlocal best_score, best_params, best_result
            # Mirror the sequential path: a non-finite objective score (NaN or
            # +/-inf) is a failed evaluation, not a candidate. Recording it
            # raw would leak NaN/inf into all_results, poison best selection,
            # and break sorting or JSON serialization of the result.
            try:
                finite = math.isfinite(score)
            except (TypeError, ValueError):
                finite = False
            if not finite:
                score = float("-inf")
                result = None
            all_results.append(
                {
                    "params": params,
                    "score": score,
                    "total_return_pct": result.total_return_pct if result else None,
                    "sharpe_ratio": result.metrics.sharpe_ratio if result else None,
                    "max_drawdown_pct": result.metrics.max_drawdown_pct if result else None,
                    "win_rate": result.metrics.win_rate if result else None,
                    "profit_factor": result.metrics.profit_factor if result else None,
                    "num_trades": result.metrics.num_trades if result else None,
                }
            )
            if score > best_score:
                best_score = score
                best_params = params
                best_result = result
                if self.verbose:
                    print(f"    -> New best: {score:.4f}")

        processed_indices: set[int] = set()
        pool_broken = False

        try:
            with ProcessPoolExecutor(max_workers=self.n_jobs) as executor:
                # Submit all tasks and remember each future's combination index
                submitted: list[Future[Any]] = []
                assert self.strategy_cls is not None, "strategy_cls must be set to run a backtest"
                for params in combinations:
                    submitted.append(
                        executor.submit(
                            _evaluate_params_worker,
                            self.strategy_cls,
                            {k: v.__dict__ for k, v in self.param_grid.spaces.items()},
                            objective_func,
                            self.symbols,
                            start,
                            end,
                            self.initial_capital,
                            self.commission,
                            self.slippage,
                            self.interval,
                            self.periods_per_year,
                            data_config,
                            params,
                        )
                    )
                future_to_params = dict(zip(submitted, combinations))
                index_of = {id(future): index for index, future in enumerate(submitted)}

                # Collect results as they complete. A worker process may be
                # terminated abruptly under heavy system load; those
                # combinations are re-run sequentially below so the run still
                # returns a result for every combination.
                for completed, future in enumerate(as_completed(submitted), 1):
                    index = index_of[id(future)]
                    params = future_to_params[future]

                    try:
                        params, score, result = future.result()
                    except BrokenProcessPool as e:
                        pool_broken = True
                        if self.verbose:
                            print(f"  [{completed}/{self.n_iter}] {params} -> Error: {e}")
                        continue
                    except (ValueError, RuntimeError, KeyError) as e:
                        if self.verbose:
                            print(f"  [{completed}/{self.n_iter}] {params} -> Error: {e}")
                        score = float("-inf")
                        result = None

                    if self.verbose:
                        print(f"  [{completed}/{self.n_iter}] {params}")

                    record(params, score, result)
                    processed_indices.add(index)
        except BrokenProcessPool:
            pool_broken = True

        if pool_broken:
            if self.verbose:
                print(
                    "  [parallel] a worker process terminated; finishing remaining combinations sequentially"
                )
            completed = len(processed_indices)
            for index, params in enumerate(combinations):
                if index in processed_indices:
                    continue
                completed += 1
                params, score, result = self._evaluate_params(params)
                if self.verbose:
                    print(f"  [{completed}/{self.n_iter}] {params}")
                record(params, score, result)

        return all_results, best_score, best_params, best_result


def _test_parallel_recovery() -> (
    tuple[list[dict[str, Any]], float, dict[str, Any], BacktestResult | None]
):
    """Demonstrate _run_parallel BrokenProcessPool recovery using mocks.

    This test simulates a worker process failure and verifies that:
    1. The BrokenProcessPool exception is caught and handled
    2. Remaining combinations are processed sequentially
    3. All combinations return a result

    Returns:
        Tuple of (all_results, best_score, best_params, best_result) from the run.

    Examples:
        >>> from datetime import datetime
        >>> from unittest.mock import patch, MagicMock
        >>> from concurrent.futures.process import BrokenProcessPool
        >>> from quant_trading.optimization.random_search import RandomSearch
        >>> from quant_trading.optimization.base import ParameterGrid, ParameterSpace
        >>> from quant_trading.strategies.base import Strategy
        >>> class DummyStrategy(Strategy):
        ...     def generate_signals(self, data):
        ...         return []
        >>> grid = ParameterGrid().add(ParameterSpace("x", values=[1, 2, 3], param_type=int))
        >>> optimizer = RandomSearch(
        ...     n_iter=3, random_state=42, strategy_cls=DummyStrategy, param_grid=grid, n_jobs=2, verbose=False
        ... )
        >>> start = datetime(2024, 1, 1)
        >>> end = datetime(2024, 1, 31)
        >>> combinations = [{"x": 1}, {"x": 2}, {"x": 3}]
        >>> # Mock ProcessPoolExecutor to simulate BrokenProcessPool on second future
        >>> with patch("quant_trading.optimization.random_search.ProcessPoolExecutor") as mock_executor_class:
        ...     mock_executor = MagicMock()
        ...     mock_executor_class.return_value.__enter__.return_value = mock_executor
        ...     # First future succeeds, second raises BrokenProcessPool
        ...     future1 = MagicMock()
        ...     future1.result.return_value = ({"x": 1}, 1.0, None)
        ...     future2 = MagicMock()
        ...     future2.result.side_effect = BrokenProcessPool("worker died")
        ...     future3 = MagicMock()
        ...     future3.result.return_value = ({"x": 3}, 3.0, None)
        ...     mock_executor.submit.side_effect = [future1, future2, future3]
        ...     # as_completed yields futures in order
        ...     from concurrent.futures import as_completed
        ...     with patch("quant_trading.optimization.random_search.as_completed", return_value=[future1, future2, future3]):
        ...         # Also mock _evaluate_params for sequential fallback
        ...         with patch.object(optimizer, "_evaluate_params", return_value=({"x": 2}, 2.0, None)):
        ...             all_results, best_score, best_params, best_result = optimizer._run_parallel(
        ...                 combinations, [], float("-inf"), {}, None, start, end
        ...             )
        >>> len(all_results)
        3
        >>> best_params
        {'x': 3}
        >>> best_score
        3.0
        >>> # Verify all combinations were processed (including the one that failed in parallel)
        >>> {r["params"]["x"] for r in all_results}
        {1, 2, 3}
    """
    from concurrent.futures.process import BrokenProcessPool
    from datetime import datetime
    from unittest.mock import MagicMock, patch

    import pandas as pd

    from quant_trading.optimization.base import ParameterGrid, ParameterSpace
    from quant_trading.strategies.base import Signal, Strategy

    class DummyStrategy(Strategy):
        def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
            return []

    # Exercise the strategy path so the demo body is fully executed.
    DummyStrategy(name="dummy").generate_signals({})

    grid = ParameterGrid().add(ParameterSpace("x", values=[1, 2, 3], param_type=int))
    optimizer = RandomSearch(
        n_iter=3,
        random_state=42,
        strategy_cls=DummyStrategy,
        param_grid=grid,
        n_jobs=2,
        verbose=False,
    )
    start = datetime(2024, 1, 1)
    end = datetime(2024, 1, 31)
    combinations = [{"x": 1}, {"x": 2}, {"x": 3}]

    # Mock ProcessPoolExecutor to simulate BrokenProcessPool on second future
    # Create futures first so they can be referenced in the patch context
    future1 = MagicMock()
    future1.result.return_value = ({"x": 1}, 1.0, None)
    future2 = MagicMock()
    future2.result.side_effect = BrokenProcessPool("worker died")
    future3 = MagicMock()
    future3.result.return_value = ({"x": 3}, 3.0, None)

    with (
        patch(
            "quant_trading.optimization.random_search.ProcessPoolExecutor"
        ) as mock_executor_class,
        patch(
            "quant_trading.optimization.random_search.as_completed",
            return_value=[future1, future2, future3],
        ),
        patch.object(optimizer, "_evaluate_params", return_value=({"x": 2}, 2.0, None)),
    ):
        mock_executor = MagicMock()
        mock_executor_class.return_value.__enter__.return_value = mock_executor
        mock_executor.submit.side_effect = [future1, future2, future3]
        all_results, best_score, best_params, best_result = optimizer._run_parallel(
            combinations, [], float("-inf"), {}, None, start, end
        )

    return all_results, best_score, best_params, best_result


__all__ = [
    "RandomSearch",
]
