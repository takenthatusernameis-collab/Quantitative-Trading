"""Base classes and utilities for parameter optimization.

This module provides the foundational building blocks used by every
concrete optimizer in :mod:`quant_trading.optimization`: a
:class:`ParameterSpace` describing one tunable parameter, a
:class:`ParameterGrid` composing multiple spaces into candidate
combinations, common objective functions, an :class:`OptimizationResult`
container, and the abstract :class:`BaseOptimizer`.

Examples:
    >>> from quant_trading.optimization.base import ParameterSpace, ParameterGrid
    >>> space = ParameterSpace(name="x", values=[1, 2, 3])
    >>> grid = ParameterGrid().add(space)
    >>> grid.generate_combinations()
    [{'x': 1.0}, {'x': 2.0}, {'x': 3.0}]

"""

# mypy: disable-error-code="no-any-return"

from __future__ import annotations

import math
import numbers
import os
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, cast

import numpy as np
import pandas as pd

from quant_trading.backtest.engine import BacktestResult
from quant_trading.strategies.base import Strategy


def _finite(value: Any, default: float = 0.0) -> float:
    """Convert a value to a finite float, falling back to ``default``.

    Non-numeric, non-finite (NaN/inf), and unconvertible values are replaced
    with ``default`` so a corrupted dictionary cannot poison a reconstructed
    object with NaN/inf.

    Args:
        value: The value to sanitize.
        default: The fallback value when ``value`` is not a finite number.

    Returns:
        A finite float.

    Examples:
        >>> _finite(1.5)
        1.5
        >>> _finite(float("nan"))
        0.0
        >>> _finite(float("inf"))
        0.0
        >>> _finite("not a number")
        0.0
        >>> _finite(None)
        0.0
        >>> _finite(True)
        0.0
        >>> _finite(False)
        0.0
        >>> _finite("3.14")
        3.14
    """
    # Explicitly reject bool since bool is a subclass of int but we don't want
    # True/False to be treated as 1.0/0.0
    if isinstance(value, (bool, np.bool_)):
        return default
    if isinstance(value, numbers.Real):
        try:
            if math.isfinite(value):
                return float(value)
        except OverflowError:
            return default
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return result if math.isfinite(result) else default


def _validate_non_negative_int(value: Any, param_name: str = "n") -> int:
    """Validate that a value is a non-negative integer.

    Rejects booleans, non-integer types, negative values, and non-finite
    values (NaN, ±inf) with a clear ``TypeError`` or ``ValueError`` instead of
    letting numpy raise opaque errors.

    Args:
        value: The value to validate.
        param_name: Name of the parameter (used in error messages).

    Returns:
        The validated value as an int.

    Raises:
        TypeError: If ``value`` is a boolean or not an integer.
        ValueError: If ``value`` is negative or non-finite.

    Examples:
        >>> _validate_non_negative_int(5)
        5
        >>> _validate_non_negative_int(0)
        0
        >>> _validate_non_negative_int(-1)
        Traceback (most recent call last):
            ...
        ValueError: invalid n: the value must be a non-negative integer (got -1)
        >>> _validate_non_negative_int(True)
        Traceback (most recent call last):
            ...
        TypeError: invalid n: the value must be a non-negative integer (got True)
        >>> _validate_non_negative_int(1.5)
        Traceback (most recent call last):
            ...
        TypeError: invalid n: the value must be a non-negative integer (got 1.5)
        >>> _validate_non_negative_int(float("nan"))
        Traceback (most recent call last):
            ...
        TypeError: invalid n: the value must be a non-negative integer (got nan)

    """
    if isinstance(value, bool) or not isinstance(value, numbers.Integral):
        raise TypeError(
            f"invalid {param_name}: the value must be a non-negative integer (got {value!r})"
        )
    if value < 0:
        raise ValueError(
            f"invalid {param_name}: the value must be a non-negative integer (got {value})"
        )
    return int(value)


def _validate_rng(rng: Any | None) -> Any:
    """Validate that ``rng`` is either ``None`` or has the required methods.

    The random generator must have ``uniform`` and ``choice`` methods (as used
    by numpy's ``Generator``). If ``None``, a new generator will be created.

    Args:
        rng: Random generator to validate, or ``None``.

    Returns:
        The validated ``rng`` (or a new default generator if ``None``).

    Raises:
        TypeError: If ``rng`` is not ``None`` and lacks required methods.

    Examples:
        >>> import numpy as np
        >>> rng = np.random.default_rng(42)
        >>> _validate_rng(rng) is rng
        True
        >>> _validate_rng(None) is not None
        True
        >>> _validate_rng(5)  # doctest: +ELLIPSIS
        Traceback (most recent call last):
            ...
        TypeError: invalid rng: the value must be a numpy Generator or None (got int)

    """
    import numpy as np

    if rng is None:
        return np.random.default_rng()
    if not (hasattr(rng, "uniform") and hasattr(rng, "choice")):
        raise TypeError(
            f"invalid rng: the value must be a numpy Generator or None "
            f"(got {type(rng).__name__})"
        )
    return rng


_PARAM_TYPE_BY_NAME: dict[str, type] = {"float": float, "int": int, "bool": bool}


@dataclass
class ParameterSpace:
    """Defines a parameter space for optimization.

    Can be used for both grid search (discrete values) and random search
    (distributions).

    Attributes:
        name: Name of the parameter.
        values: Discrete candidate values for grid search.
        min_val: Lower bound for continuous sampling.
        max_val: Upper bound for continuous sampling.
        step: Step size used when generating a grid from bounds.
        distribution: Sampling distribution name (e.g. ``"log"``).
        param_type: Type to cast sampled/generated values to.

    Examples:
        >>> from quant_trading.optimization.base import ParameterSpace
        >>> space = ParameterSpace(name="x", values=[1, 2, 3])
        >>> space.generate_grid()
        [1.0, 2.0, 3.0]
        >>> space = ParameterSpace(name="y", min_val=0.0, max_val=1.0, step=0.5)
        >>> space.generate_grid()
        [0.0, 0.5, 1.0]

    """

    name: str
    values: list[Any] | None = None
    min_val: float | None = None
    max_val: float | None = None
    step: float | None = None
    distribution: str | None = None
    param_type: type = float  # Type to cast values to (int, float, bool)

    def __post_init__(self) -> None:
        """Validate construction inputs.

        Raises:
            ValueError: If both ``values`` and ``min_val`` are None, or if any
                of ``min_val``/``max_val``/``step`` is a boolean, non-numeric,
                or non-finite value.

        Note:
            Validation of ``step > 0`` and ``min_val <= max_val`` is deferred
            to :meth:`generate_grid`, so that a space defined with explicit
            ``values`` can be constructed with an invalid ``step`` (which is
            ignored when ``values`` is present).

        Examples:
            >>> from quant_trading.optimization.base import ParameterSpace
            >>> space = ParameterSpace(name="x", values=[1, 2, 3])
            >>> space.generate_grid()
            [1.0, 2.0, 3.0]
            >>> space = ParameterSpace(name="y", min_val=0.0, max_val=1.0, step=0.5)
            >>> space.generate_grid()
            [0.0, 0.5, 1.0]
            >>> ParameterSpace(name="z")
            Traceback (most recent call last):
                ...
            ValueError: Either values or min_val must be provided
            >>> ParameterSpace(name="x", min_val=True)
            Traceback (most recent call last):
                ...
            ValueError: invalid min_val: must be a finite number (got True)
            >>> ParameterSpace(name="x", min_val=float("nan"))
            Traceback (most recent call last):
                ...
            ValueError: invalid min_val: must be a finite number (got nan)

        """
        if self.values is None and self.min_val is None:
            raise ValueError("Either values or min_val must be provided")
        for attr in ("min_val", "max_val", "step"):
            value = getattr(self, attr)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, numbers.Real):
                raise ValueError(  # noqa: TRY004
                    f"invalid {attr}: must be a finite number (got {value})"
                )
            if not math.isfinite(value):
                raise ValueError(f"invalid {attr}: must be a finite number (got {value})")

    def generate_grid(self) -> list[Any]:
        """Generate all values for grid search.

        Returns:
            List of candidate values for this parameter space. Empty list if
            neither ``values`` nor bounds/step are configured.

        Raises:
            ValueError: If the grid is generated from bounds and ``step`` is
                not greater than zero. The loop would never reach ``max_val``
                and would not terminate.

        """
        if self.values is not None:
            return [self.param_type(v) for v in self.values]
        if self.min_val is not None and self.max_val is not None and self.step is not None:
            if self.step <= 0:
                raise ValueError(
                    f"step must be greater than 0 to generate a grid (got {self.step})"
                )
            if self.min_val > self.max_val:
                raise ValueError(
                    f"minimum ({self.min_val}) is greater than the maximum "
                    f"({self.max_val}) to generate a grid"
                )
            vals = []
            v = self.min_val
            while v <= self.max_val + 1e-10:
                vals.append(self.param_type(v))
                v += self.step
            return vals
        return []

    def sample_random(self, n: int, rng: Any | None = None) -> list[Any]:
        """Sample n random values for random search.

        Args:
            n: Number of values to sample. Must be a non-negative integer.
            rng: Optional numpy random generator. Created if None.

        Returns:
            List of n sampled values.

        Raises:
            TypeError: If ``n`` is a boolean or not an integer, or if ``rng``
                is not ``None`` and lacks required methods.
            ValueError: If ``n`` is negative.

        """
        n = _validate_non_negative_int(n, "n")
        rng = _validate_rng(rng)

        if self.values is not None:
            return [self.param_type(v) for v in rng.choice(self.values, size=n, replace=True)]
        if self.min_val is not None and self.max_val is not None:
            if self.distribution == "log":
                log_min = np.log(self.min_val)
                log_max = np.log(self.max_val)
                return [self.param_type(v) for v in np.exp(rng.uniform(log_min, log_max, n))]
            return [self.param_type(v) for v in rng.uniform(self.min_val, self.max_val, n)]
        return []

    def to_dict(self) -> dict[str, Any]:
        """Convert the space to a plain, JSON-safe dictionary.

        ``param_type`` is serialized by name (``"float"``/``"int"``/``"bool"``)
        and restored by :meth:`from_dict`.

        Returns:
            Dictionary with keys ``name``, ``values``, ``min_val``, ``max_val``,
            ``step``, ``distribution``, and ``param_type``.

        Examples:
            >>> from quant_trading.optimization.base import ParameterSpace
            >>> space = ParameterSpace(name="x", values=[1, 2, 3])
            >>> space.to_dict()["param_type"]
            'float'

        """
        return {
            "name": self.name,
            "values": list(self.values) if self.values is not None else None,
            "min_val": self.min_val,
            "max_val": self.max_val,
            "step": self.step,
            "distribution": self.distribution,
            "param_type": self.param_type.__name__,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ParameterSpace:
        """Deserialize a :class:`ParameterSpace` from a dictionary.

        Non-finite numeric values (NaN/inf) are passed through to the
        constructor, which rejects them via ``__post_init__``.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`ParameterSpace`.

        Examples:
            >>> from quant_trading.optimization.base import ParameterSpace
            >>> restored = ParameterSpace.from_dict(
            ...     {"name": "x", "values": [1, 2, 3], "param_type": "int"}
            ... )
            >>> restored.param_type
            <class 'int'>

        """
        return cls(
            name=str(data.get("name", "")),
            values=list(data["values"]) if data.get("values") is not None else None,
            min_val=data.get("min_val"),
            max_val=data.get("max_val"),
            step=data.get("step"),
            distribution=data.get("distribution"),
            param_type=_PARAM_TYPE_BY_NAME.get(data.get("param_type", "float"), float),
        )


@dataclass
class ParameterGrid:
    """Collection of parameter spaces defining a grid.

    Attributes:
        spaces: Mapping of parameter name to :class:`ParameterSpace`.
        validator: Optional cross-parameter validation callable.

    Examples:
        >>> from quant_trading.optimization.base import ParameterSpace, ParameterGrid
        >>> grid = ParameterGrid()
        >>> grid.add(ParameterSpace(name="x", values=[1, 2]))  # doctest: +ELLIPSIS
        ParameterGrid(...)
        >>> grid.generate_combinations()
        [{'x': 1.0}, {'x': 2.0}]

    """

    spaces: dict[str, ParameterSpace] = field(default_factory=dict)
    validator: Callable[[dict[str, Any]], bool] | None = None

    def add(self, space: ParameterSpace) -> ParameterGrid:
        """Add a parameter space to the grid.

        Args:
            space: The parameter space to add.

        Returns:
            This grid instance (for chaining).

        """
        self.spaces[space.name] = space
        return self

    def set_validator(self, validator: Callable[[dict[str, Any]], bool]) -> ParameterGrid:
        """Set a cross-parameter validation function.

        The validator receives a parameter combination dict and should return
        True if the combination is valid, False otherwise.

        Args:
            validator: Callable taking a params dict and returning bool.

        Returns:
            This grid instance (for chaining).

        """
        self.validator = validator
        return self

    def generate_combinations(self) -> list[dict[str, Any]]:
        """Generate all valid parameter combinations (Cartesian product).

        Returns:
            List of parameter dicts, filtered by the validator if set.

        """
        import itertools

        if not self.spaces:
            return [{}]

        keys = list(self.spaces.keys())
        value_lists = [self.spaces[k].generate_grid() for k in keys]

        combinations = []
        for combo in itertools.product(*value_lists):
            params = dict(zip(keys, combo))
            if self.validator is None or self.validator(params):
                combinations.append(params)
        return combinations

    def sample_random(self, n: int, rng: Any | None = None) -> list[dict[str, Any]]:
        """Sample n random parameter combinations.

        Args:
            n: Number of combinations to sample. Must be a non-negative integer.
            rng: Optional numpy random generator. Created if None.

        Returns:
            List of n parameter dicts.

        Raises:
            TypeError: If ``n`` is a boolean or not an integer, or if ``rng``
                is not ``None`` and lacks required methods.
            ValueError: If ``n`` is negative.

        """
        n = _validate_non_negative_int(n, "n")
        rng = _validate_rng(rng)

        if not self.spaces:
            return [{} for _ in range(n)]

        keys = list(self.spaces.keys())
        combinations = []
        for _ in range(n):
            combo = {}
            for k in keys:
                samples = self.spaces[k].sample_random(1, rng)
                combo[k] = samples[0] if samples else None
            combinations.append(combo)
        return combinations

    def to_dict(self) -> dict[str, Any]:
        """Convert the grid to a plain, JSON-safe dictionary.

        Each :class:`ParameterSpace` is serialized via its
        :meth:`ParameterSpace.to_dict`. The ``validator`` callable is not
        serialized and is not restored by :meth:`from_dict`; rebuild it on the
        deserialized grid when needed.

        Returns:
            Dictionary with key ``spaces`` mapping parameter names to their
            serialized :class:`ParameterSpace` forms.

        Examples:
            >>> from quant_trading.optimization.base import ParameterGrid, ParameterSpace
            >>> grid = ParameterGrid().add(ParameterSpace(name="x", values=[1, 2]))
            >>> grid.to_dict()["spaces"]["x"]["name"]
            'x'

        """
        return {
            "spaces": {name: space.to_dict() for name, space in self.spaces.items()},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ParameterGrid:
        """Deserialize a :class:`ParameterGrid` from a dictionary.

        Missing keys fall back to safe defaults. The ``validator`` callable is
        not serialized and is not restored.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`ParameterGrid`.

        Examples:
            >>> from quant_trading.optimization.base import ParameterGrid, ParameterSpace
            >>> grid = ParameterGrid().add(ParameterSpace(name="x", values=[1, 2]))
            >>> restored = ParameterGrid.from_dict(grid.to_dict())
            >>> restored.spaces["x"].name
            'x'
            >>> restored.generate_combinations()
            [{'x': 1.0}, {'x': 2.0}]

        """
        raw_spaces = data.get("spaces")
        if not isinstance(raw_spaces, dict):
            raw_spaces = {}
        spaces = {
            name: ParameterSpace.from_dict(space_data)
            for name, space_data in raw_spaces.items()
            if isinstance(space_data, dict)
        }
        return cls(spaces=spaces)


ObjectiveFunction = Callable[[BacktestResult], float]


def _finite_or_zero(value: float | None) -> float:
    """Return value if finite, otherwise 0.0.

    Args:
        value: Metric value that may be None, NaN, or infinite.

    Returns:
        ``value`` when it is finite, otherwise ``0.0``.

    Examples:
        >>> _finite_or_zero(float("nan"))
        0.0
        >>> _finite_or_zero(1.5)
        1.5
        >>> _finite_or_zero(2)
        2.0
        >>> _finite_or_zero(True)
        0.0
        >>> _finite_or_zero(10**400)
        0.0

    """
    if isinstance(value, (bool, np.bool_)):
        return 0.0
    if value is None:
        return 0.0
    try:
        if not math.isfinite(value):
            return 0.0
        return float(value)
    except OverflowError:
        return 0.0


def maximize_sharpe(result: BacktestResult) -> float:
    """Objective function that maximizes the Sharpe ratio.

    Args:
        result: Backtest result containing performance metrics.

    Returns:
        Sharpe ratio value, or 0.0 if the Sharpe ratio is None.

    Examples:
        >>> from quant_trading.optimization.base import maximize_sharpe
        >>> from quant_trading.backtest.engine import BacktestResult
        >>> from quant_trading.backtest.metrics import BacktestMetrics
        >>> import pandas as pd
        >>> metrics = BacktestMetrics(sharpe_ratio=1.5)
        >>> eq = pd.Series([100000, 105000], index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")])
        >>> res = BacktestResult(
        ...     equity_curve=eq,
        ...     trades=pd.DataFrame(),
        ...     positions={},
        ...     metrics=metrics,
        ...     start_date=pd.Timestamp("2024-01-01"),
        ...     end_date=pd.Timestamp("2024-01-31"),
        ...     initial_capital=100000,
        ...     final_value=105000,
        ...     total_return=5000,
        ...     total_return_pct=5.0,
        ... )
        >>> maximize_sharpe(res)
        1.5

    """
    return _finite_or_zero(result.metrics.sharpe_ratio)


def maximize_total_return(result: BacktestResult) -> float:
    """Objective function that maximizes total return percentage.

    Args:
        result: Backtest result containing total return information.

    Returns:
        Total return as a percentage.

    Examples:
        >>> from quant_trading.optimization.base import maximize_total_return
        >>> from quant_trading.backtest.engine import BacktestResult
        >>> from quant_trading.backtest.metrics import BacktestMetrics
        >>> import pandas as pd
        >>> metrics = BacktestMetrics(sharpe_ratio=1.0)
        >>> eq = pd.Series([100000, 110000], index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")])
        >>> res = BacktestResult(
        ...     equity_curve=eq,
        ...     trades=pd.DataFrame(),
        ...     positions={},
        ...     metrics=metrics,
        ...     start_date=pd.Timestamp("2024-01-01"),
        ...     end_date=pd.Timestamp("2024-01-31"),
        ...     initial_capital=100000,
        ...     final_value=110000,
        ...     total_return=10000,
        ...     total_return_pct=10.0,
        ... )
        >>> maximize_total_return(res)
        10.0

    """
    return _finite_or_zero(result.total_return_pct)


def maximize_calmar(result: BacktestResult) -> float:
    """Objective function that maximizes the Calmar ratio.

    Args:
        result: Backtest result containing performance metrics.

    Returns:
        Calmar ratio value, or 0.0 if the Calmar ratio is None.

    Examples:
        >>> from quant_trading.optimization.base import maximize_calmar
        >>> from quant_trading.backtest.engine import BacktestResult
        >>> from quant_trading.backtest.metrics import BacktestMetrics
        >>> import pandas as pd
        >>> metrics = BacktestMetrics(sharpe_ratio=1.0, calmar_ratio=2.0)
        >>> eq = pd.Series([100000, 105000], index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")])
        >>> res = BacktestResult(
        ...     equity_curve=eq,
        ...     trades=pd.DataFrame(),
        ...     positions={},
        ...     metrics=metrics,
        ...     start_date=pd.Timestamp("2024-01-01"),
        ...     end_date=pd.Timestamp("2024-01-31"),
        ...     initial_capital=100000,
        ...     final_value=105000,
        ...     total_return=5000,
        ...     total_return_pct=5.0,
        ... )
        >>> maximize_calmar(res)
        2.0

    """
    return _finite_or_zero(result.metrics.calmar_ratio)


def maximize_sortino(result: BacktestResult) -> float:
    """Objective function that maximizes the Sortino ratio.

    The Sortino ratio only penalizes downside deviation, so it is a useful
    objective when large negative returns are more costly than large positive
    ones.

    Args:
        result: Backtest result containing performance metrics.

    Returns:
        Sortino ratio value, or 0.0 if the Sortino ratio is None.

    Examples:
        >>> from quant_trading.optimization.base import maximize_sortino
        >>> from quant_trading.backtest.engine import BacktestResult
        >>> from quant_trading.backtest.metrics import BacktestMetrics
        >>> import pandas as pd
        >>> metrics = BacktestMetrics(sharpe_ratio=1.0, sortino_ratio=2.5)
        >>> eq = pd.Series([100000, 105000], index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")])
        >>> res = BacktestResult(
        ...     equity_curve=eq,
        ...     trades=pd.DataFrame(),
        ...     positions={},
        ...     metrics=metrics,
        ...     start_date=pd.Timestamp("2024-01-01"),
        ...     end_date=pd.Timestamp("2024-01-31"),
        ...     initial_capital=100000,
        ...     final_value=105000,
        ...     total_return=5000,
        ...     total_return_pct=5.0,
        ... )
        >>> maximize_sortino(res)
        2.5

    """
    return _finite_or_zero(result.metrics.sortino_ratio)


def minimize_max_drawdown(result: BacktestResult) -> float:
    """Objective function that minimizes maximum drawdown.

    Returns the negative maximum drawdown so the score increases as drawdown
    decreases (for maximization objective).

    Args:
        result: Backtest result containing performance metrics.

    Returns:
        Negative maximum drawdown value (e.g., -0.05 for 5% drawdown).

    Examples:
        >>> from quant_trading.optimization.base import minimize_max_drawdown
        >>> from quant_trading.backtest.engine import BacktestResult
        >>> from quant_trading.backtest.metrics import BacktestMetrics
        >>> import pandas as pd
        >>> metrics = BacktestMetrics(sharpe_ratio=1.0, max_drawdown_pct=5.0)
        >>> eq = pd.Series([100000, 105000], index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")])
        >>> res = BacktestResult(
        ...     equity_curve=eq,
        ...     trades=pd.DataFrame(),
        ...     positions={},
        ...     metrics=metrics,
        ...     start_date=pd.Timestamp("2024-01-01"),
        ...     end_date=pd.Timestamp("2024-01-31"),
        ...     initial_capital=100000,
        ...     final_value=105000,
        ...     total_return=5000,
        ...     total_return_pct=5.0,
        ... )
        >>> minimize_max_drawdown(res)
        -5.0

    """
    return -_finite_or_zero(result.metrics.max_drawdown_pct)


def maximize_profit_factor(result: BacktestResult) -> float:
    """Objective function that maximizes the profit factor.

    Args:
        result: Backtest result containing performance metrics.

    Returns:
        Profit factor value, or 0.0 if the profit factor is None.

    Examples:
        >>> from quant_trading.optimization.base import maximize_profit_factor
        >>> from quant_trading.backtest.engine import BacktestResult
        >>> from quant_trading.backtest.metrics import BacktestMetrics
        >>> import pandas as pd
        >>> metrics = BacktestMetrics(sharpe_ratio=1.0, profit_factor=2.5)
        >>> eq = pd.Series([100000, 105000], index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")])
        >>> res = BacktestResult(
        ...     equity_curve=eq,
        ...     trades=pd.DataFrame(),
        ...     positions={},
        ...     metrics=metrics,
        ...     start_date=pd.Timestamp("2024-01-01"),
        ...     end_date=pd.Timestamp("2024-01-31"),
        ...     initial_capital=100000,
        ...     final_value=105000,
        ...     total_return=5000,
        ...     total_return_pct=5.0,
        ... )
        >>> maximize_profit_factor(res)
        2.5

    """
    return _finite_or_zero(result.metrics.profit_factor)


def maximize_win_rate(result: BacktestResult) -> float:
    """Objective function that maximizes the win rate.

    Args:
        result: Backtest result containing win rate information.

    Returns:
        Win rate (typically 0-100 if stored as percentage).

    Examples:
        >>> from quant_trading.optimization.base import maximize_win_rate
        >>> from quant_trading.backtest.engine import BacktestResult
        >>> from quant_trading.backtest.metrics import BacktestMetrics
        >>> import pandas as pd
        >>> metrics = BacktestMetrics(sharpe_ratio=1.0, win_rate=0.7)
        >>> eq = pd.Series([100000, 105000], index=[pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-31")])
        >>> res = BacktestResult(
        ...     equity_curve=eq,
        ...     trades=pd.DataFrame(),
        ...     positions={},
        ...     metrics=metrics,
        ...     start_date=pd.Timestamp("2024-01-01"),
        ...     end_date=pd.Timestamp("2024-01-31"),
        ...     initial_capital=100000,
        ...     final_value=105000,
        ...     total_return=5000,
        ...     total_return_pct=5.0,
        ... )
        >>> maximize_win_rate(res)
        0.7

    """
    return _finite_or_zero(
        getattr(result, "win_rate_pct", getattr(result.metrics, "win_rate", 0.0))
    )


@dataclass
class OptimizationResult:
    """Result of a parameter optimization run.

    Attributes:
        best_params: Best parameter combination found.
        best_score: Score achieved by the best combination.
        best_result: Backtest result for the best combination.
        all_results: List of dicts with params/score for all combinations.
        start_time: Optimization start timestamp.
        end_time: Optimization end timestamp.
        error: Error message if an infrastructure failure occurred, otherwise None.

    Examples:
        >>> from quant_trading.optimization.base import OptimizationResult
        >>> r = OptimizationResult(best_params={"x": 1}, best_score=1.0)
        >>> r.duration_seconds is None
        True

    """

    best_params: dict[str, Any]
    best_score: float
    best_result: BacktestResult | None = None
    all_results: list[dict[str, Any]] = field(default_factory=list)
    start_time: datetime | None = None
    end_time: datetime | None = None
    error: str | None = None

    def __post_init__(self) -> None:
        """Validate construction inputs.

        Raises:
            ValueError: If ``best_score`` is a boolean, non-numeric, or NaN value.
                Infinite values (inf, -inf) are accepted as sentinels for
                "no valid result found" or "unbounded optimum".

        Examples:
            >>> from quant_trading.optimization.base import OptimizationResult
            >>> r = OptimizationResult(best_params={"x": 1}, best_score=1.0)
            >>> r.best_params, r.best_score
            ({'x': 1}, 1.0)
            >>> r = OptimizationResult(best_params={}, best_score=float("-inf"))
            >>> r.best_score
            -inf
            >>> OptimizationResult(best_params={}, best_score=True)
            Traceback (most recent call last):
                ...
            ValueError: invalid best_score: the value must be a number (got True)
            >>> OptimizationResult(best_params={}, best_score=float("nan"))
            Traceback (most recent call last):
                ...
            ValueError: invalid best_score: the value must be finite or infinite (got nan)
            >>> OptimizationResult(best_params={}, best_score="not a number")
            Traceback (most recent call last):
                ...
            ValueError: invalid best_score: the value must be a number (got not a number)

        """
        if isinstance(self.best_score, bool) or not isinstance(self.best_score, numbers.Real):
            raise ValueError(  # noqa: TRY004
                f"invalid best_score: the value must be a number (got {self.best_score})"
            )
        if not math.isfinite(self.best_score) and not math.isinf(self.best_score):
            # Only NaN is rejected; inf/-inf are valid sentinels
            raise ValueError(
                f"invalid best_score: the value must be finite or infinite (got {self.best_score})"
            )

    @property
    def duration_seconds(self) -> float | None:
        """Elapsed wall-clock seconds between start and end, or None.

        Both times are read via ``getattr`` and must be ``datetime``
        instances (including ``pd.Timestamp``); only then is the
        subtraction attempted and its plain ``float`` ``total_seconds()``
        returned, with negative durations preserved exactly. Every other
        case -- a missing/deleted attribute, ``None``, a non-``datetime``
        mutated value (a mutated ISO string is *not* parsed), an
        aware/naive mismatch raising ``TypeError`` at subtraction, or a
        ``NaT`` whose subtraction yields a non-finite seconds value --
        falls back to ``None``. Stored fields are never mutated.

        Returns:
            Duration in seconds as a float, or ``None`` when no valid
            pair of times is available.

        Examples:
            >>> from datetime import datetime
            >>> from quant_trading.optimization.base import OptimizationResult
            >>> r = OptimizationResult(
            ...     best_params={"x": 1},
            ...     best_score=1.0,
            ...     start_time=datetime(2024, 1, 1),
            ...     end_time=datetime(2024, 1, 2),
            ... )
            >>> r.duration_seconds
            86400.0
            >>> r.end_time = "x"
            >>> r.duration_seconds is None
            True

        """
        start_time = getattr(self, "start_time", None)
        end_time = getattr(self, "end_time", None)
        if not isinstance(start_time, datetime) or not isinstance(end_time, datetime):
            return None
        try:
            seconds = float((end_time - start_time).total_seconds())
        except (AttributeError, OverflowError, TypeError, ValueError):
            return None
        return seconds if math.isfinite(seconds) else None

    def to_dataframe(self) -> pd.DataFrame:
        """Convert all results to a DataFrame for analysis.

        Returns:
            DataFrame of all recorded results, or empty DataFrame if none.

        """
        if not self.all_results:
            return cast(pd.DataFrame, pd.DataFrame())
        return cast(pd.DataFrame, pd.DataFrame(self.all_results))

    def get_top_n(self, n: int = 10) -> list[dict[str, Any]]:
        """Get top N results by score.

        Args:
            n: Number of top results to return. Must be a non-negative
                integer; ``0`` returns an empty list.

        Returns:
            List of the n highest-scoring result dicts.

        Raises:
            TypeError: If ``n`` is a boolean or not an integer.
            ValueError: If ``n`` is negative. A negative ``n`` would
                otherwise silently drop results from the end of the sorted
                list (``sorted_results[:-1]``) instead of returning the top
                ``n``.

        """
        if isinstance(n, bool) or not isinstance(n, numbers.Integral):
            raise TypeError(f"invalid n: the value must be a non-negative integer (got {n!r})")
        if n < 0:
            raise ValueError(f"invalid n: the value must be a non-negative integer (got {n})")
        sorted_results = sorted(self.all_results, key=lambda x: x["score"], reverse=True)
        return sorted_results[:n]

    def to_dict(self) -> dict[str, Any]:
        """Convert the result to a plain, JSON-safe dictionary.

        The nested ``best_result`` is serialized via
        :meth:`BacktestResult.to_dict` when present; ``all_results`` entries
        are already plain dicts and are copied as-is.

        Returns:
            Dictionary with keys ``best_params``, ``best_score``,
            ``best_result``, ``all_results``, ``start_time``, ``end_time``,
            and ``error`` (datetimes as ISO-8601 strings).

        Examples:
            >>> from quant_trading.optimization.base import OptimizationResult
            >>> r = OptimizationResult(best_params={"x": 1}, best_score=1.0)
            >>> d = r.to_dict()
            >>> d["best_params"], d["best_score"], d["best_result"]
            ({'x': 1}, 1.0, None)

        """
        best_result = self.best_result.to_dict() if self.best_result is not None else None
        return {
            "best_params": dict(self.best_params),
            "best_score": self.best_score,
            "best_result": best_result,
            "all_results": [dict(entry) for entry in self.all_results],
            "start_time": _iso(self.start_time),
            "end_time": _iso(self.end_time),
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> OptimizationResult:
        """Deserialize an :class:`OptimizationResult` from a dictionary.

        Missing keys fall back to safe defaults. The ``best_result`` key is
        reconstructed via :meth:`BacktestResult.from_dict` when it is a dict;
        non-dict values are passed through unchanged. ISO-8601 timestamps
        (as emitted by :meth:`to_dict` through JSON) are accepted.

        Invalid ``best_score`` values (booleans, non-numeric, NaN) are rejected with
        a clear ``ValueError`` rather than silently coerced to defaults.
        ``±inf`` is accepted as a sentinel ("no valid result found" or
        "unbounded optimum"), matching direct construction and ``__post_init__``.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`OptimizationResult`.

        Raises:
            ValueError: If ``best_score`` fails validation.

        Examples:
            >>> from quant_trading.optimization.base import OptimizationResult
            >>> restored = OptimizationResult.from_dict(
            ...     {"best_params": {"x": 1}, "best_score": 1.0}
            ... )
            >>> restored.best_params, restored.best_score
            ({'x': 1}, 1.0)
            >>> restored = OptimizationResult.from_dict(
            ...     {"best_score": float("inf")}
            ... )
            >>> restored.best_score
            inf
            >>> OptimizationResult.from_dict({"best_score": float("nan")})
            Traceback (most recent call last):
                ...
            ValueError: invalid best_score: the value must be finite or infinite (got nan)

        """
        best_result_raw = data.get("best_result")
        best_result: BacktestResult | Any | None
        if isinstance(best_result_raw, dict):
            best_result = BacktestResult.from_dict(best_result_raw)
        else:
            # Preserve pass-through for non-dict values (including None and
            # arbitrary sentinels used by tests/legacy payloads).
            best_result = best_result_raw
        return cls(
            best_params=dict(data.get("best_params") or {}),
            best_score=data.get("best_score", 0.0),
            best_result=best_result,
            all_results=[dict(entry) for entry in (data.get("all_results") or [])],
            start_time=_coerce_datetime(data.get("start_time")),
            end_time=_coerce_datetime(data.get("end_time")),
            error=data.get("error"),
        )


def _iso(value: datetime | None) -> str | None:
    """Return ISO-8601 string for a datetime, or None for None.

    Args:
        value: Datetime to serialize, or None.

    Returns:
        ISO-8601 string, or None when ``value`` is None.

    Examples:
        >>> from datetime import datetime
        >>> from quant_trading.optimization.base import _iso
        >>> _iso(datetime(2024, 1, 15, 12, 30, 45))
        '2024-01-15T12:30:45'
        >>> _iso(None)

    """
    if value is None:
        return None
    return value.isoformat()


def _coerce_datetime(value: Any) -> datetime | None:
    """Coerce a value to a datetime, accepting ISO-8601 strings.

    Args:
        value: A datetime, an ISO-8601 string, or None.

    Returns:
        The parsed datetime, or None when ``value`` is None or not coercible.

    Examples:
        >>> from datetime import datetime
        >>> from quant_trading.optimization.base import _coerce_datetime
        >>> _coerce_datetime("2024-01-15")
        datetime.datetime(2024, 1, 15, 0, 0)
        >>> _coerce_datetime("2024-01-15T12:30:45")
        datetime.datetime(2024, 1, 15, 12, 30, 45)
        >>> _coerce_datetime(None)

    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except (ValueError, TypeError):
            return None
    return None


class BaseOptimizer(ABC):
    """Base class for parameter optimizers.

    Attributes:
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
        periods_per_year: Trading periods per year used for annualization.
        verbose: Whether to print progress.

    Examples:
        >>> from quant_trading.optimization.base import BaseOptimizer, ParameterGrid
        >>> class Dummy(BaseOptimizer):
        ...     def run(self):
        ...         return None
        >>> opt = Dummy(strategy_cls=object, param_grid=ParameterGrid())
        >>> opt.symbols
        ['AAPL']

    """

    strategy_cls: type[Strategy] | None
    param_grid: ParameterGrid
    objective: ObjectiveFunction
    symbols: list[str]
    start: datetime | None
    end: datetime | None
    initial_capital: float
    commission: float
    slippage: float
    interval: str
    data_manager: Any | None
    config: Any | None
    n_jobs: int
    periods_per_year: int
    verbose: bool

    def __init__(
        self,
        strategy_cls: type[Strategy] | None,
        param_grid: ParameterGrid,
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
        """Initialize the base optimizer.

        Args:
            strategy_cls: Strategy class to instantiate per combination, or None
                when only testing parameter grid combinatorics without running
                a backtest.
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
            n_jobs: Number of parallel jobs. Must be integer-valued (a
                fractional float such as ``2.5`` is rejected); ``-1`` uses all
                available CPUs and values below ``1`` are clamped to ``1``.
            periods_per_year: Trading periods per year used to annualize the
                return, volatility, Sharpe, Sortino and Calmar metrics
                (default 252 for daily data). Must be integer-valued (a
                fractional float such as ``252.5`` is rejected); an
                integer-valued float (e.g. ``252.0``) is coerced to ``int``.
            verbose: Whether to print progress.

        """
        # Validate all parameters before assignment (fail fast, consistent with
        # RiskManager and RegimeDetector patterns).
        if (
            isinstance(initial_capital, bool)
            or not isinstance(initial_capital, numbers.Real)
            or not math.isfinite(initial_capital)
            or initial_capital <= 0
        ):
            raise ValueError(
                f"invalid initial_capital: the value must be positive and finite "
                f"(got {initial_capital})"
            )
        if (
            isinstance(periods_per_year, bool)
            or not isinstance(periods_per_year, numbers.Real)
            or not math.isfinite(periods_per_year)
            or periods_per_year < 1
        ):
            raise ValueError(
                f"invalid periods_per_year: the value must be at least 1 and finite "
                f"(got {periods_per_year})"
            )
        # ``periods_per_year`` is typed ``int`` and is forwarded to the backtest
        # engine, where ``_validate_periods_per_year`` rejects a fractional float.
        # Because ``_evaluate_params`` swallows that ``ValueError`` and scores the
        # combination ``-inf``, a fractional value would make every combination
        # fail silently with no clear message. Reject it here (and coerce an
        # integer-valued float such as ``252.0`` to ``int``) so the mistake
        # surfaces at construction, consistent with ``n_jobs`` below.
        if not isinstance(periods_per_year, int):
            if periods_per_year != int(periods_per_year):
                raise ValueError(
                    f"invalid periods_per_year: the value must be an integer (got {periods_per_year})"
                )
            periods_per_year = int(periods_per_year)
        if (
            isinstance(commission, bool)
            or not isinstance(commission, numbers.Real)
            or not math.isfinite(commission)
            or not (0.0 <= commission <= 1.0)
        ):
            raise ValueError(
                f"invalid commission: the value must be in the range [0, 1] " f"(got {commission})"
            )
        if (
            isinstance(slippage, bool)
            or not isinstance(slippage, numbers.Real)
            or not math.isfinite(slippage)
            or not (0.0 <= slippage <= 1.0)
        ):
            raise ValueError(
                f"invalid slippage: the value must be in the range [0, 1] " f"(got {slippage})"
            )
        if (
            isinstance(n_jobs, bool)
            or not isinstance(n_jobs, numbers.Real)
            or not math.isfinite(n_jobs)
        ):
            raise ValueError(f"invalid n_jobs: the value must be a finite number (got {n_jobs})")
        # ``n_jobs`` is used as the worker count of a ProcessPoolExecutor, which
        # requires an integer. A fractional float (e.g. 2.5) would otherwise be
        # accepted here and crash deep inside the parallel runner with an opaque
        # ``TypeError: 'float' object cannot be interpreted as an integer``.
        # Reject fractional floats with a clear message and coerce an
        # integer-valued float (e.g. 2.0) to ``int`` so it works as expected.
        if not isinstance(n_jobs, int):
            if n_jobs != int(n_jobs):
                raise ValueError(f"invalid n_jobs: the value must be an integer (got {n_jobs})")
            n_jobs = int(n_jobs)
        if n_jobs == -1:
            n_jobs = os.cpu_count() or 1
        n_jobs = max(n_jobs, 1)

        # All validation passed; now assign.
        self.objective = objective
        self.strategy_cls = strategy_cls
        self.param_grid = param_grid
        self.symbols = symbols or ["AAPL"]
        self.start = start
        self.end = end
        self.initial_capital = initial_capital
        self.commission = commission
        self.slippage = slippage
        self.interval = interval
        self.data_manager = data_manager
        self.config = config
        self.n_jobs = n_jobs
        self.periods_per_year = periods_per_year
        self.verbose = verbose

    @abstractmethod
    def run(self) -> OptimizationResult:
        """Run the optimization.

        Returns:
            OptimizationResult with best parameters and score.

        """
        ...  # pragma: no cover

    def _assert_dates(self) -> tuple[datetime, datetime]:
        """Assert that start and end dates are set.

        Returns:
            Tuple of (start, end) datetimes.

        Raises:
            AssertionError: If start or end is None.

        """
        assert self.start is not None, "start date must be set"
        assert self.end is not None, "end date must be set"
        return self.start, self.end

    def _create_strategy(self, params: dict[str, Any]) -> Strategy:
        """Create strategy instance with given parameters.

        Args:
            params: Parameter dict passed to strategy constructor.

        Returns:
            Instantiated strategy.

        """
        assert self.strategy_cls is not None, "strategy_cls must be set to run a backtest"
        return self.strategy_cls(**params)

    def _run_single_backtest(self, params: dict[str, Any]) -> BacktestResult:
        """Run a single backtest with given parameters.

        Args:
            params: Parameter dict for the strategy.

        Returns:
            Backtest result.

        """
        from quant_trading.backtest.engine import run_backtest

        strategy = self._create_strategy(params)
        start, end = self._assert_dates()
        return run_backtest(
            strategy=strategy,
            symbols=self.symbols,
            start=start,
            end=end,
            initial_capital=self.initial_capital,
            commission=self.commission,
            slippage=self.slippage,
            interval=self.interval,
            data_manager=self.data_manager,
            config=self.config,
            periods_per_year=self.periods_per_year,
        )

    def _evaluate_params(
        self, params: dict[str, Any]
    ) -> tuple[dict[str, Any], float, BacktestResult | None]:
        """Evaluate a single parameter combination.

        Args:
            params: Parameter dict to evaluate.

        Returns:
            Tuple of (params, score, result or None on failure).

        """
        try:
            result = self._run_single_backtest(params)
            score = self.objective(result)
            # Guard against NaN scores from objective functions
            if not math.isfinite(score):
                if self.verbose:
                    print(f"Non-finite score {score} for {params}, treating as failure")
                return params, float("-inf"), None
            return params, score, result
        except (ValueError, RuntimeError, KeyError, TypeError) as e:
            if self.verbose:
                print(f"Error evaluating {params}: {e}")
            return params, float("-inf"), None


__all__ = [
    "BaseOptimizer",
    "ObjectiveFunction",
    "OptimizationResult",
    "ParameterGrid",
    "ParameterSpace",
    "maximize_calmar",
    "maximize_profit_factor",
    "maximize_sharpe",
    "maximize_sortino",
    "maximize_total_return",
    "maximize_win_rate",
    "minimize_max_drawdown",
]
