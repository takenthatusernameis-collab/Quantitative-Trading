"""Monte Carlo simulation for backtest strategy analysis.

>>> from datetime import datetime
>>> import pandas as pd
>>> from quant_trading.backtest.engine import BacktestResult
>>> from quant_trading.backtest.metrics import calculate_backtest_metrics
>>> from quant_trading.monte_carlo import run_monte_carlo
>>> import numpy as np
>>> rng = np.random.default_rng(0)
>>> returns = rng.normal(loc=0.0008, scale=0.01, size=59)
>>> equity = 100000.0 * np.cumprod(1 + returns)
>>> equity = np.concatenate([[100000.0], equity])
>>> equity_series = pd.Series(equity)
>>> metrics = calculate_backtest_metrics(equity_series)
>>> result = BacktestResult(
...     equity_curve=equity_series,
...     trades=pd.DataFrame(),
...     positions={},
...     metrics=metrics,
...     start_date=datetime(2024, 1, 1),
...     end_date=datetime(2024, 3, 1),
...     initial_capital=100000.0,
...     final_value=float(equity_series.iloc[-1]),
...     total_return=float(equity_series.iloc[-1] - equity_series.iloc[0]),
...     total_return_pct=float((equity_series.iloc[-1] / equity_series.iloc[0] - 1) * 100),
... )
>>> mc = run_monte_carlo(result, n_simulations=25, method="bootstrap", random_state=42)
>>> profit_prob = mc.probability_of_profit()
>>> 0.0 <= profit_prob <= 1.0
True
>>> lower, upper = mc.get_confidence_interval("total_return_pct")
>>> lower <= upper
True
>>> mc2 = run_monte_carlo(result, n_simulations=25, method="parametric", random_state=7)
>>> summary = mc2.summary()
>>> isinstance(summary["sharpe_ratio_mean"], float)
True

"""

import math
import numbers
import os
from collections.abc import Mapping
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from quant_trading.backtest.engine import BacktestResult
from quant_trading.backtest.metrics import BacktestMetrics
from quant_trading.risk.metrics import _validate_confidence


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


def _coerce_finite_float(value: Any) -> float | None:
    """Return ``value`` as a plain ``float`` if it is a finite non-bool Real.

    Booleans (including ``np.bool_``), non-``Real`` values (``Decimal``,
    ``str``, ``None``, ...), non-finite values, and oversized reals whose
    ``float()`` conversion overflows all return ``None`` so callers can
    sanitize them instead of leaking ``TypeError``/``OverflowError``.
    Numeric strings are *not* parsed. Mirrors the local helper in
    ``backtest/metrics.py``.

    Args:
        value: The value to coerce to a finite float.

    Returns:
        A plain ``float`` if ``value`` is a finite non-bool ``Real``, otherwise ``None``.

    Examples:
        >>> _coerce_finite_float(1.5)
        1.5
        >>> _coerce_finite_float(42)
        42.0
        >>> _coerce_finite_float(float("nan"))
        >>> _coerce_finite_float(float("inf"))
        >>> _coerce_finite_float("not a number")
        >>> _coerce_finite_float(None)
        >>> _coerce_finite_float(True)
        >>> _coerce_finite_float(False)
        >>> _coerce_finite_float("3.14")
    """
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, numbers.Real):
        return None
    try:
        result = float(value)
    except OverflowError:
        return None
    return result if math.isfinite(result) else None


def _plain(value: Any) -> float:
    """Coerce a float field value to a plain ``float``, falling back to 0.0.

    A finite non-bool ``Real`` (including ``int``, ``np.float64``, ``np.int64``,
    ``Fraction``) becomes a plain ``float`` equal to the stored value;
    bool/``np.bool_``, ``Decimal``, ``str``, ``None``, list, non-finite, and
    oversized values become plain ``0.0``. Numeric strings are never parsed.

    Args:
        value: The value to coerce to a plain float.

    Returns:
        A plain ``float`` equal to the input if finite and non-bool, otherwise ``0.0``.

    Examples:
        >>> _plain(1.5)
        1.5
        >>> _plain(42)
        42.0
        >>> _plain(float("nan"))
        0.0
        >>> _plain(float("inf"))
        0.0
        >>> _plain("not a number")
        0.0
        >>> _plain(None)
        0.0
        >>> _plain(True)
        0.0
        >>> _plain(False)
        0.0
        >>> _plain("3.14")
        0.0
    """
    coerced = _coerce_finite_float(value)
    return coerced if coerced is not None else 0.0


def _plain_int(value: Any) -> int:
    """Coerce a count field value to a plain ``int``, falling back to 0.

    A finite non-bool integral (including integral floats/``Fraction``/
    ``np.int64``) becomes a plain ``int`` equal to the stored value;
    bool/``np.bool_``, ``Decimal``, ``str``, ``None``, list, non-integral,
    non-finite, and oversized values become plain ``0``.

    Args:
        value: The value to coerce to a plain int.

    Returns:
        A plain ``int`` equal to the input if finite, integral, and non-bool,
        otherwise ``0``.

    Examples:
        >>> _plain_int(42)
        42
        >>> _plain_int(42.0)
        42
        >>> _plain_int(float("nan"))
        0
        >>> _plain_int(float("inf"))
        0
        >>> _plain_int("not a number")
        0
        >>> _plain_int(None)
        0
        >>> _plain_int(True)
        0
        >>> _plain_int(False)
        0
        >>> _plain_int("42")
        0
        >>> _plain_int(3.14)
        0
    """
    if isinstance(value, (bool, np.bool_)):
        return 0
    if isinstance(value, numbers.Integral):
        return int(value) if _coerce_finite_float(value) is not None else 0
    coerced = _coerce_finite_float(value)
    if coerced is None or not coerced.is_integer():
        return 0
    return int(coerced)


def _safe(value: Any, active: tuple[int, ...] = ()) -> Any:
    """Recursively sanitize a serialized nested mapping, preserving ints.

    Mirrors the int-preserving ``_safe`` in ``backtest/engine.py``:
    ``None``/``str`` pass through, bool becomes plain ``bool``, finite
    non-bool integrals stay plain ``int``, other finite reals become plain
    ``float`` via ``_plain``, mappings become dicts with ``str(k)`` for
    non-``str`` keys, lists/tuples become lists, everything else becomes
    ``None``, and a container revisited through a cycle becomes ``None``.

    Args:
        value: The value to sanitize.
        active: Internal cycle-detection marker (tuple of object ids).

    Returns:
        A sanitized value safe for JSON serialization: ``None``, ``bool``,
        ``int``, ``float``, ``str``, ``dict``, or ``list``.

    Examples:
        >>> _safe(1.5)
        1.5
        >>> _safe(42)
        42
        >>> _safe(float("nan"))
        0.0
        >>> _safe("hello")
        'hello'
        >>> _safe(None)
        >>> _safe(True)
        True
        >>> _safe({"a": 1, "b": float("inf")})
        {'a': 1, 'b': 0.0}
        >>> _safe([1, float("nan"), "x"])
        [1, 0.0, 'x']
    """
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        return _plain(value)
    if isinstance(value, Mapping):
        marker = id(value)
        if marker in active:
            return None
        nested = active + (marker,)
        return {(k if isinstance(k, str) else str(k)): _safe(v, nested) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        marker = id(value)
        if marker in active:
            return None
        nested = active + (marker,)
        return [_safe(item, nested) for item in value]
    return None


def _iso(value: Any) -> str | None:
    """Return ISO-8601 string for a datetime, or None for anything else.

    Mirrors ``backtest/engine.py``'s ``_iso``: a ``datetime`` (including
    ``pd.Timestamp``) whose ``isoformat()`` succeeds and returns a ``str``
    serializes to that string; a ``str`` is never parsed at serialization
    time, and every other value serializes as ``None``.

    Args:
        value: A ``datetime`` object (or ``None``) to serialize.

    Returns:
        An ISO-8601 string if ``value`` is a valid ``datetime``, otherwise ``None``.

    Examples:
        >>> from datetime import datetime
        >>> from quant_trading.monte_carlo.simulator import _iso
        >>> _iso(datetime(2024, 1, 15, 12, 30, 45))
        '2024-01-15T12:30:45'
        >>> _iso(None)
        >>> _iso("2024-01-15T12:30:45")
    """
    if not isinstance(value, datetime):
        return None
    try:
        serialized = value.isoformat()
    except Exception:  # noqa: BLE001
        return None
    return serialized if isinstance(serialized, str) else None


def _serialized_metrics(value: Any) -> dict[str, Any] | None:
    """Return ``value.to_dict()`` as a sanitized plain dict, or None.

    Args:
        value: An object with a ``to_dict`` method, or any other value.

    Returns:
        A sanitized dict from ``value.to_dict()`` if it exists and returns
        a dict, otherwise ``None``.

    Examples:
        >>> class FakeMetrics:
        ...     def to_dict(self):
        ...         return {"sharpe": 1.5, "return": float("nan")}
        >>> _serialized_metrics(FakeMetrics())
        {'sharpe': 1.5, 'return': 0.0}
        >>> _serialized_metrics(None)
        >>> _serialized_metrics("not an object")
        >>> class NoToDict:
        ...     pass
        >>> _serialized_metrics(NoToDict())
    """
    to_dict = getattr(value, "to_dict", None)
    if not callable(to_dict):
        return None
    try:
        serialized = to_dict()
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(serialized, dict):
        return None
    sanitized: dict[str, Any] = _safe(serialized)
    return sanitized


def _coerce_datetime(value: Any) -> datetime | None:
    """Coerce a value to a datetime, accepting ISO-8601 strings.

    Args:
        value: A datetime, an ISO-8601 string, or None.

    Returns:
        The parsed datetime, or None when ``value`` is None or not coercible.

    Examples:
        >>> from datetime import datetime
        >>> from quant_trading.monte_carlo.simulator import _coerce_datetime
        >>> _coerce_datetime("2024-01-15")
        datetime.datetime(2024, 1, 15, 0, 0)
        >>> _coerce_datetime("2024-01-15T12:30:45")
        datetime.datetime(2024, 1, 15, 12, 30, 45)
        >>> _coerce_datetime(None)
        >>> _coerce_datetime("not-a-date")
        >>> _coerce_datetime(123)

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


def _validate_percentile(percentile: float) -> float:
    """Validate a percentile argument for :meth:`MonteCarloResult.get_percentile`.

    A percentile must be a finite number in the closed range ``[0, 100]`` so the
    underlying ``numpy.percentile`` call receives a valid quantile. Values
    outside that range (including ``NaN``/``inf``) previously surfaced as an
    opaque third-party ``ValueError``; they are now rejected with a clear
    message, mirroring :func:`quant_trading.risk.metrics._validate_confidence`.

    Args:
        percentile: Percentile to validate.

    Returns:
        The validated percentile as a float.

    Raises:
        ValueError: If ``percentile`` is not a finite number in ``[0, 100]``.

    Examples:
        >>> _validate_percentile(50)
        50.0
        >>> _validate_percentile(101)
        Traceback (most recent call last):
            ...
        ValueError: invalid percentile: the value must be in the range [0, 100] (got 101)
        >>> _validate_percentile(float("nan"))
        Traceback (most recent call last):
            ...
        ValueError: invalid percentile: the value must be in the range [0, 100] (got nan)

    """
    if (
        isinstance(percentile, bool)
        or not isinstance(percentile, numbers.Real)
        or not math.isfinite(percentile)
        or not (0.0 <= percentile <= 100.0)
    ):
        raise ValueError(
            f"invalid percentile: the value must be in the range [0, 100] (got {percentile})"
        )
    return float(percentile)


def _bootstrap_worker(
    returns: np.ndarray,
    initial_capital: float,
    risk_free_rate: float,
    periods_per_year: int,
    n_simulations: int,
    seed: int,
) -> list[BacktestMetrics]:
    """Run bootstrap simulations in a worker process.

    This function must remain at module level so it can be pickled and sent to
    a :class:`concurrent.futures.ProcessPoolExecutor` worker.

    Args:
        returns: Historical daily returns to resample.
        initial_capital: Starting capital for each simulated curve.
        risk_free_rate: Annual risk-free rate for Sharpe/Sortino metrics.
        periods_per_year: Trading periods per year for annualization.
        n_simulations: Number of simulations to run in this worker.
        seed: Random seed for this worker's RNG.

    Returns:
        List of :class:`BacktestMetrics`, one per simulation.

    Examples:
        >>> import numpy as np
        >>> returns = np.array([0.001, -0.002, 0.003, 0.001])
        >>> metrics = _bootstrap_worker(returns, 100000.0, 0.02, 252, 5, 42)
        >>> len(metrics)
        5
        >>> all(isinstance(m, BacktestMetrics) for m in metrics)
        True

    """
    from quant_trading.backtest.metrics import calculate_backtest_metrics

    rng = np.random.default_rng(seed)
    n_days = len(returns)
    simulations = []

    for _ in range(n_simulations):
        # Resample returns with replacement
        sim_returns = rng.choice(returns, size=n_days, replace=True)

        # Build equity curve
        equity = np.concatenate([[initial_capital], initial_capital * np.cumprod(1 + sim_returns)])
        equity_series = pd.Series(equity)

        # Calculate metrics
        metrics = calculate_backtest_metrics(
            equity_series,
            risk_free_rate=risk_free_rate,
            periods_per_year=periods_per_year,
        )
        simulations.append(metrics)

    return simulations


def _parametric_worker(
    returns: np.ndarray,
    initial_capital: float,
    risk_free_rate: float,
    periods_per_year: int,
    n_simulations: int,
    seed: int,
) -> list[BacktestMetrics]:
    """Run parametric simulations in a worker process.

    This function must remain at module level so it can be pickled and sent to
    a :class:`concurrent.futures.ProcessPoolExecutor` worker.

    Args:
        returns: Historical daily returns used to fit the distribution.
        initial_capital: Starting capital for each simulated curve.
        risk_free_rate: Annual risk-free rate for Sharpe/Sortino metrics.
        periods_per_year: Trading periods per year for annualization.
        n_simulations: Number of simulations to run in this worker.
        seed: Random seed for this worker's RNG.

    Returns:
        List of :class:`BacktestMetrics`, one per simulation.

    Examples:
        >>> import numpy as np
        >>> returns = np.array([0.001, -0.002, 0.003, 0.001])
        >>> metrics = _parametric_worker(returns, 100000.0, 0.02, 252, 5, 42)
        >>> len(metrics)
        5
        >>> all(isinstance(m, BacktestMetrics) for m in metrics)
        True

    """
    from quant_trading.backtest.metrics import calculate_backtest_metrics

    rng = np.random.default_rng(seed)
    mean_return = np.mean(returns)
    std_return = np.std(returns)
    n_days = len(returns)
    simulations = []

    for _ in range(n_simulations):
        # Sample from normal distribution
        sim_returns = rng.normal(mean_return, std_return, n_days)

        # Build equity curve
        equity = np.concatenate([[initial_capital], initial_capital * np.cumprod(1 + sim_returns)])
        equity_series = pd.Series(equity)

        # Calculate metrics
        metrics = calculate_backtest_metrics(
            equity_series,
            risk_free_rate=risk_free_rate,
            periods_per_year=periods_per_year,
        )
        simulations.append(metrics)

    return simulations


@dataclass
class MonteCarloResult:
    """Result of a Monte Carlo simulation.

    Attributes:
        simulations: List of metric dataclasses produced by each simulation.
        original_metrics: Metrics computed from the original backtest result.
        n_simulations: Number of simulations that were run.
        confidence_level: Confidence level used for intervals (0-1).
        start_time: When the simulation run started.
        end_time: When the simulation run finished.

    >>> from datetime import datetime
    >>> from quant_trading.monte_carlo import run_monte_carlo
    >>> from quant_trading.backtest.engine import BacktestResult
    >>> from quant_trading.backtest.metrics import calculate_backtest_metrics
    >>> import pandas as pd
    >>> import numpy as np
    >>> rng = np.random.default_rng(123)
    >>> returns = rng.normal(loc=0.0008, scale=0.01, size=59)
    >>> equity = 100000.0 * np.cumprod(1 + returns)
    >>> equity = np.concatenate([[100000.0], equity])
    >>> equity_series = pd.Series(equity)
    >>> metrics = calculate_backtest_metrics(equity_series)
    >>> result = BacktestResult(
    ...     equity_curve=equity_series,
    ...     trades=pd.DataFrame(),
    ...     positions={},
    ...     metrics=metrics,
    ...     start_date=datetime(2024, 1, 1),
    ...     end_date=datetime(2024, 3, 1),
    ...     initial_capital=100000.0,
    ...     final_value=float(equity_series.iloc[-1]),
    ...     total_return=float(equity_series.iloc[-1] - equity_series.iloc[0]),
    ...     total_return_pct=float((equity_series.iloc[-1] / equity_series.iloc[0] - 1) * 100),
    ... )
    >>> mc = run_monte_carlo(result, n_simulations=20, random_state=42)
    >>> profit_prob = mc.probability_of_profit()
    >>> 0.0 <= profit_prob <= 1.0
    True
    >>> lower, upper = mc.get_confidence_interval("max_drawdown_pct")
    >>> lower <= upper
    True

    """

    simulations: list[BacktestMetrics]
    original_metrics: BacktestMetrics
    n_simulations: int
    confidence_level: float
    start_time: datetime
    end_time: datetime

    def __post_init__(self) -> None:
        """Validate construction inputs.

        Raises:
            ValueError: If ``n_simulations`` is not a non-negative integer,
                or if ``confidence_level`` is not in (0, 1).

        Examples:
            >>> from datetime import datetime
            >>> from quant_trading.monte_carlo.simulator import MonteCarloResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> result = MonteCarloResult(simulations=[], original_metrics=BacktestMetrics(), n_simulations=0, confidence_level=0.95, start_time=datetime(2024, 1, 1), end_time=datetime(2024, 1, 2))
            >>> result.confidence_level
            0.95
            >>> MonteCarloResult(simulations=[], original_metrics=BacktestMetrics(), n_simulations=0, confidence_level=1.5, start_time=datetime(2024, 1, 1), end_time=datetime(2024, 1, 2))
            Traceback (most recent call last):
                ...
            ValueError: invalid confidence_level: the value must be in (0, 1) (got 1.5)
        """
        if isinstance(self.n_simulations, bool) or not isinstance(self.n_simulations, numbers.Real):
            raise ValueError(  # noqa: TRY004
                f"invalid n_simulations: the value must be an integer (got {self.n_simulations!r})"
            )
        if not isinstance(self.n_simulations, int):
            try:
                if not math.isfinite(self.n_simulations):
                    raise ValueError(
                        f"invalid n_simulations: the value must be finite (got {self.n_simulations})"
                    )
                if self.n_simulations != int(self.n_simulations):
                    raise ValueError(
                        f"invalid n_simulations: the value must be an integer (got {self.n_simulations})"
                    )
            except OverflowError:
                raise ValueError(
                    f"invalid n_simulations: the value must be finite (got {self.n_simulations})"
                ) from None
            self.n_simulations = int(self.n_simulations)
        if self.n_simulations < 0:
            raise ValueError(
                f"invalid n_simulations: the value must be non-negative (got {self.n_simulations})"
            )
        if isinstance(self.confidence_level, bool) or not isinstance(
            self.confidence_level, numbers.Real
        ):
            raise ValueError(  # noqa: TRY004
                f"invalid confidence_level: the value must be a number (got {self.confidence_level!r})"
            )
        if not (0 < self.confidence_level < 1):
            raise ValueError(
                f"invalid confidence_level: the value must be in (0, 1) (got {self.confidence_level})"
            )
        coerced_confidence = float(self.confidence_level)
        if not (0 < coerced_confidence < 1):
            raise ValueError(
                f"invalid confidence_level: the value must be in (0, 1) (got {self.confidence_level})"
            )
        self.confidence_level = coerced_confidence

    def _ensure_simulations(self) -> None:
        """Raise if no simulation results are available for statistics.

        Raises:
            ValueError: If :attr:`simulations` is empty.

        """
        if not self.simulations:
            raise ValueError("No simulations available")

    @property
    def duration_seconds(self) -> float:
        """Elapsed wall-clock seconds between ``start_time`` and ``end_time``.

        Both times are read via ``getattr`` and must be ``datetime``
        instances (including ``pd.Timestamp``); only then is the
        subtraction attempted and its plain ``float`` ``total_seconds()``
        returned, with negative durations preserved exactly. Every other
        case -- a missing/deleted attribute, ``None``, a non-``datetime``
        mutated value (a mutated ISO string is *not* parsed), an
        aware/naive mismatch raising ``TypeError`` at subtraction, or a
        ``NaT`` whose subtraction yields a non-finite seconds value --
        falls back to plain ``0.0``. Stored fields are never mutated.

        Returns:
            Duration in seconds as a float.

        Examples:
            >>> from quant_trading.monte_carlo.simulator import MonteCarloResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> from datetime import datetime
            >>> metrics = BacktestMetrics()
            >>> mc = MonteCarloResult(simulations=[], original_metrics=metrics, n_simulations=0, confidence_level=0.95, start_time=datetime(2024, 1, 1), end_time=datetime(2024, 1, 2))
            >>> mc.duration_seconds
            86400.0
            >>> mc.end_time = "x"
            >>> mc.duration_seconds
            0.0

        """
        start_time = getattr(self, "start_time", None)
        end_time = getattr(self, "end_time", None)
        if not isinstance(start_time, datetime) or not isinstance(end_time, datetime):
            return 0.0
        try:
            seconds = float((end_time - start_time).total_seconds())
        except (AttributeError, OverflowError, TypeError, ValueError):
            return 0.0
        return seconds if math.isfinite(seconds) else 0.0

    def get_percentile(self, metric: str, percentile: float) -> float:
        """Get the percentile value for a metric across simulations.

        Args:
            metric: Name of the :class:`BacktestMetrics` attribute to read.
            percentile: Percentile in the range 0-100.

        Returns:
            The requested percentile as a float.

        Raises:
            ValueError: If no simulations are available, or if ``percentile`` is
                not a finite number in the range ``[0, 100]``.

        Examples:
            >>> from datetime import datetime
            >>> from quant_trading.monte_carlo.simulator import MonteCarloResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> sims = [BacktestMetrics(total_return_pct=r) for r in (-5.0, 2.0, 10.0)]
            >>> mc = MonteCarloResult(simulations=sims, original_metrics=BacktestMetrics(), n_simulations=3, confidence_level=0.95, start_time=datetime(2024, 1, 1), end_time=datetime(2024, 1, 2))
            >>> mc.get_percentile("total_return_pct", 50.0)
            2.0

        """
        self._ensure_simulations()
        percentile = _validate_percentile(percentile)
        values = [getattr(s, metric) for s in self.simulations]
        return float(np.percentile(values, percentile))

    def get_confidence_interval(self, metric: str) -> tuple[float, float]:
        """Get the confidence interval for a metric across simulations.

        The interval is centered on the configured :attr:`confidence_level`,
        computed via the corresponding percentiles.

        Args:
            metric: Name of the :class:`BacktestMetrics` attribute to read.

        Returns:
            Tuple of ``(lower, upper)`` bounds.

        Raises:
            ValueError: If no simulations are available.

        Examples:
            >>> from datetime import datetime
            >>> from quant_trading.monte_carlo.simulator import MonteCarloResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> sims = [BacktestMetrics(total_return_pct=r) for r in (-5.0, 2.0, 10.0)]
            >>> mc = MonteCarloResult(simulations=sims, original_metrics=BacktestMetrics(), n_simulations=3, confidence_level=0.95, start_time=datetime(2024, 1, 1), end_time=datetime(2024, 1, 2))
            >>> lower, upper = mc.get_confidence_interval("total_return_pct")
            >>> lower <= upper
            True

        """
        self._ensure_simulations()
        alpha = (1 - self.confidence_level) / 2
        lower = self.get_percentile(metric, alpha * 100)
        upper = self.get_percentile(metric, (1 - alpha) * 100)
        return (lower, upper)

    def probability_of_profit(self) -> float:
        """Get the probability that total return is positive.

        Returns:
            Fraction of simulations with a positive ``total_return_pct``,
            in the range 0.0-1.0.

        Raises:
            ValueError: If no simulations are available.

        Examples:
            >>> from datetime import datetime
            >>> from quant_trading.monte_carlo.simulator import MonteCarloResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> sims = [BacktestMetrics(total_return_pct=r) for r in (-5.0, 2.0, 10.0)]
            >>> mc = MonteCarloResult(simulations=sims, original_metrics=BacktestMetrics(), n_simulations=3, confidence_level=0.95, start_time=datetime(2024, 1, 1), end_time=datetime(2024, 1, 2))
            >>> 0.0 <= mc.probability_of_profit() <= 1.0
            True

        """
        self._ensure_simulations()
        returns = [s.total_return_pct for s in self.simulations]
        return sum(1 for r in returns if r > 0) / len(returns)

    def probability_of_beat_benchmark(self, benchmark_return_pct: float) -> float:
        """Get the probability that total return exceeds a benchmark.

        Args:
            benchmark_return_pct: Benchmark total return to compare against.

        Returns:
            Fraction of simulations whose ``total_return_pct`` exceeds the
            benchmark, in the range 0.0-1.0.

        Raises:
            ValueError: If no simulations are available.

        Examples:
            >>> from datetime import datetime
            >>> from quant_trading.monte_carlo.simulator import MonteCarloResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> sims = [BacktestMetrics(total_return_pct=r) for r in (-5.0, 2.0, 10.0)]
            >>> mc = MonteCarloResult(simulations=sims, original_metrics=BacktestMetrics(), n_simulations=3, confidence_level=0.95, start_time=datetime(2024, 1, 1), end_time=datetime(2024, 1, 2))
            >>> 0.0 <= mc.probability_of_beat_benchmark(0.0) <= 1.0
            True

        """
        self._ensure_simulations()
        returns = [s.total_return_pct for s in self.simulations]
        return sum(1 for r in returns if r > benchmark_return_pct) / len(returns)

    def expected_shortfall(self, metric: str, confidence: float = 0.95) -> float:
        """Get expected shortfall (CVaR) for a metric at a given confidence level.

        Expected shortfall is the average of the worst ``1 - confidence``
        fraction of observations, providing a more conservative tail-risk
        measure than Value at Risk.

        Args:
            metric: Name of the :class:`BacktestMetrics` attribute to read.
            confidence: Confidence level (e.g. 0.95 for the 95% ES).

        Returns:
            The expected shortfall value.

        Raises:
            ValueError: If no simulations are available, or if ``confidence`` is
                not a finite number strictly between 0 and 1.

        Examples:
            >>> from datetime import datetime
            >>> from quant_trading.monte_carlo.simulator import MonteCarloResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> sims = [BacktestMetrics(total_return_pct=r) for r in (-5.0, 2.0, 10.0)]
            >>> mc = MonteCarloResult(simulations=sims, original_metrics=BacktestMetrics(), n_simulations=3, confidence_level=0.95, start_time=datetime(2024, 1, 1), end_time=datetime(2024, 1, 2))
            >>> isinstance(mc.expected_shortfall("total_return_pct"), float)
            True

        """
        self._ensure_simulations()
        confidence = _validate_confidence(confidence)
        values = [getattr(s, metric) for s in self.simulations]
        var = np.percentile(values, (1 - confidence) * 100)
        tail_values = [v for v in values if v <= var]
        return float(np.mean(tail_values)) if tail_values else var

    def to_dataframe(self) -> pd.DataFrame:
        """Convert simulation results to a DataFrame for analysis.

        Returns:
            DataFrame with one row per simulation, or an empty DataFrame
            when no simulations were run.

        Examples:
            >>> from datetime import datetime
            >>> from quant_trading.monte_carlo.simulator import MonteCarloResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> sims = [BacktestMetrics(total_return_pct=r) for r in (-5.0, 2.0, 10.0)]
            >>> mc = MonteCarloResult(simulations=sims, original_metrics=BacktestMetrics(), n_simulations=3, confidence_level=0.95, start_time=datetime(2024, 1, 1), end_time=datetime(2024, 1, 2))
            >>> len(mc.to_dataframe())
            3

        """
        if not self.simulations:
            empty: pd.DataFrame = pd.DataFrame()
            return empty
        data = [s.to_dict() for s in self.simulations]
        frame: pd.DataFrame = pd.DataFrame(data)
        return frame

    def to_dict(self) -> dict[str, Any]:
        """Convert the Monte Carlo result to a JSON-serializable dictionary.

        Returns:
            Dictionary containing simulation metrics, original metrics, run
            metadata, and ISO-formatted timestamps. Simulation and original
            metrics are serialized via :meth:`BacktestMetrics.to_dict`.

        A post-construction mutation is sanitized: ``n_simulations`` is
        gated through a plain-``int`` preserving gate, ``confidence_level``
        through the strict local ``_plain``, and the timestamps through
        ``_iso`` (a non-datetime serializes as ``None``, which
        :meth:`from_dict` reads back as the epoch, mirroring
        ``backtest/engine.py``). A non-list/tuple ``simulations`` serializes
        as ``[]``, an element without a callable ``to_dict`` returning a
        dict is skipped (mirroring ``from_dict`` dropping non-dict
        simulations; a returned metrics mapping is recursively sanitized,
        see ``_safe``), and an unusable ``original_metrics`` serializes as
        the default metrics (mirroring ``from_dict``'s ``{}`` fallback).
        Numeric strings are never parsed and stored fields are never
        mutated; range validation remains ``__post_init__``/``from_dict``'s
        job.

        Examples:
            >>> from datetime import datetime
            >>> from decimal import Decimal
            >>> from quant_trading.monte_carlo.simulator import MonteCarloResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> sims = [BacktestMetrics(total_return_pct=r) for r in (-5.0, 2.0, 10.0)]
            >>> mc = MonteCarloResult(simulations=sims, original_metrics=BacktestMetrics(), n_simulations=3, confidence_level=0.95, start_time=datetime(2024, 1, 1), end_time=datetime(2024, 1, 2))
            >>> mc.to_dict()["n_simulations"]
            3
            >>> mc.confidence_level = Decimal("0.5")
            >>> mc.n_simulations = "x"
            >>> mc.start_time = "2024-01-01"
            >>> mc.to_dict()["confidence_level"], mc.to_dict()["n_simulations"], mc.to_dict()["start_time"]
            (0.0, 0, None)

        """
        raw_simulations = getattr(self, "simulations", None)
        if not isinstance(raw_simulations, (list, tuple)):
            raw_simulations = []
        simulations = [
            serialized
            for simulation in raw_simulations
            if (serialized := _serialized_metrics(simulation)) is not None
        ]
        original = _serialized_metrics(getattr(self, "original_metrics", None))
        return {
            "simulations": simulations,
            "original_metrics": original if original is not None else BacktestMetrics().to_dict(),
            "n_simulations": _plain_int(getattr(self, "n_simulations", None)),
            "confidence_level": _plain(getattr(self, "confidence_level", None)),
            "start_time": _iso(getattr(self, "start_time", None)),
            "end_time": _iso(getattr(self, "end_time", None)),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MonteCarloResult":
        """Deserialize a Monte Carlo result from a dictionary.

        Missing keys fall back to safe defaults, so a dictionary produced by
        :meth:`to_dict` (for example after a JSON round-trip) can be
        reconstructed. Extra keys are ignored. Non-finite numeric values
        (NaN/inf) are sanitized to safe defaults.

        Args:
            data: Dictionary whose keys match the serialized field names.

        Returns:
            MonteCarloResult populated from the dictionary.

        Raises:
            ValueError: If ``n_simulations`` or ``confidence_level`` are invalid
                (bool, non-numeric, NaN, out of range), matching direct construction.

        Examples:
            >>> from datetime import datetime
            >>> from quant_trading.monte_carlo.simulator import MonteCarloResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> sims = [BacktestMetrics(total_return_pct=r) for r in (-5.0, 2.0, 10.0)]
            >>> mc = MonteCarloResult(simulations=sims, original_metrics=BacktestMetrics(), n_simulations=3, confidence_level=0.95, start_time=datetime(2024, 1, 1), end_time=datetime(2024, 1, 2))
            >>> MonteCarloResult.from_dict(mc.to_dict()).n_simulations
            3

        """
        raw_sims = data.get("simulations")
        if not isinstance(raw_sims, (list, tuple)):
            raw_sims = []
        simulations = [BacktestMetrics.from_dict(s) for s in raw_sims if isinstance(s, dict)]
        original = data.get("original_metrics")
        if not isinstance(original, dict):
            original = {}
        start_raw = data.get("start_time")
        end_raw = data.get("end_time")
        epoch = datetime(1970, 1, 1)
        start = _coerce_datetime(start_raw) or epoch
        end = _coerce_datetime(end_raw) or epoch
        return cls(
            simulations=simulations,
            original_metrics=BacktestMetrics.from_dict(original),
            n_simulations=data.get("n_simulations", len(simulations)),
            confidence_level=data.get("confidence_level", 0.95),
            start_time=start,
            end_time=end,
        )

    def summary(self) -> dict[str, Any]:
        """Get summary statistics for the simulation distribution.

        Returns:
            Dictionary with ``n_simulations``, ``confidence_level``,
            ``probability_of_profit``, and mean/std/median/confidence-interval
            entries for each tracked metric. Empty when no simulations ran.

        Examples:
            >>> from datetime import datetime
            >>> from quant_trading.monte_carlo.simulator import MonteCarloResult
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> sims = [BacktestMetrics(total_return_pct=r) for r in (-5.0, 2.0, 10.0)]
            >>> mc = MonteCarloResult(simulations=sims, original_metrics=BacktestMetrics(), n_simulations=3, confidence_level=0.95, start_time=datetime(2024, 1, 1), end_time=datetime(2024, 1, 2))
            >>> mc.summary()["n_simulations"]
            3

        """
        if not self.simulations:
            return {}

        metrics_names = [
            "total_return_pct",
            "annual_return_pct",
            "volatility",
            "max_drawdown_pct",
            "sharpe_ratio",
            "sortino_ratio",
            "calmar_ratio",
            "win_rate",
            "profit_factor",
            "num_trades",
            "var_95",
        ]

        summary = {
            "n_simulations": self.n_simulations,
            "confidence_level": self.confidence_level,
            "probability_of_profit": self.probability_of_profit(),
        }

        for metric in metrics_names:
            values = [getattr(s, metric) for s in self.simulations]
            summary[f"{metric}_mean"] = float(np.mean(values))
            summary[f"{metric}_std"] = float(np.std(values))
            summary[f"{metric}_median"] = float(np.median(values))
            ci = self.get_confidence_interval(metric)
            summary[f"{metric}_ci_lower"] = ci[0]
            summary[f"{metric}_ci_upper"] = ci[1]

        return summary


class MonteCarloSimulator:
    """Monte Carlo simulator for backtest strategy analysis.

    Simulates alternative equity curves by resampling the backtest's daily
    returns, then aggregates the distribution of performance metrics across
    simulations. Two methods are supported:

    * ``"bootstrap"`` - non-parametric resampling with replacement.
    * ``"parametric"`` - sampling from a fitted normal distribution.

    Execution is sequential by default; set ``n_jobs > 1`` to parallelize across
    worker processes.

    Attributes:
        n_simulations: Number of alternative equity curves to generate.
        confidence_level: Confidence level used for intervals (0-1).
        random_state: Seed for reproducible simulation runs.
        risk_free_rate: Annual risk-free rate used for the simulated
            Sharpe/Sortino metrics (default 0.02).
        n_jobs: Number of parallel worker processes (default 1).
        _rng: Internal numpy random generator.

    Examples:
        >>> from quant_trading.monte_carlo.simulator import MonteCarloSimulator
        >>> sim = MonteCarloSimulator(n_simulations=10, random_state=0)
        >>> sim.n_simulations
        10
        >>> sim.confidence_level
        0.95
        >>> sim.n_jobs
        1

    """

    n_simulations: int
    confidence_level: float
    random_state: int | None
    periods_per_year: int
    risk_free_rate: float
    n_jobs: int
    _rng: np.random.Generator

    def __init__(
        self,
        n_simulations: int = 1000,
        confidence_level: float = 0.95,
        random_state: int | None = None,
        periods_per_year: int = 252,
        risk_free_rate: float = 0.02,
        n_jobs: int = 1,
    ) -> None:
        """Initialize the Monte Carlo simulator.

        Args:
            n_simulations: Number of simulations to run.
            confidence_level: Confidence level for intervals (default 0.95).
            random_state: Random seed for reproducibility.
            periods_per_year: Trading periods per year of the resampled
                returns, used to annualize the simulated metrics (default 252
                for daily data). Must be an integer, finite, and at least 1.
                A fractional float raises ``ValueError``; an integer-valued
                float (e.g. ``252.0``) is coerced to ``int``.
            risk_free_rate: Annual risk-free rate used for the simulated
                Sharpe/Sortino metrics (default 0.02).
            n_jobs: Number of parallel worker processes. Must be
                integer-valued (a fractional float such as ``2.5`` is rejected).
                Set to -1 to use all available CPUs. Default is 1 (sequential
                execution).

        Raises:
            ValueError: If ``n_simulations`` is below 1, ``confidence_level`` is
                outside ``(0, 1)``, ``periods_per_year`` is not an integer,
                finite, and at least 1, or ``risk_free_rate`` is not finite. Booleans and non-numeric
                values are also rejected for every parameter (bool is a
                subclass of int but is not accepted here). ``random_state``
                must be a non-negative integer or ``None``; booleans,
                non-integer values, and negative seeds raise ``ValueError``.

        """
        # Validate all parameters before assignment (fail fast, consistent with
        # RiskManager and RegimeDetector patterns). Booleans are explicitly
        # rejected because bool is a subclass of int and would otherwise pass
        # isinstance(x, (int, float)); the same convention used by
        # BaseOptimizer.__init__ and the config/data validation chains.

        # n_simulations: check int first (skip finite check for plain int),
        # then validate/coerce non-int Real with OverflowError handling
        if isinstance(n_simulations, bool) or not isinstance(n_simulations, numbers.Real):
            raise ValueError(  # noqa: TRY004
                f"invalid n_simulations: the value must be at least 1 and finite "
                f"(got {n_simulations})"
            )
        if not isinstance(n_simulations, int):
            try:
                if not math.isfinite(n_simulations):
                    raise ValueError(
                        f"invalid n_simulations: the value must be at least 1 and finite "
                        f"(got {n_simulations})"
                    )
                if n_simulations < 1:
                    raise ValueError(
                        f"invalid n_simulations: the value must be at least 1 and finite "
                        f"(got {n_simulations})"
                    )
            except OverflowError:
                raise ValueError(
                    f"invalid n_simulations: the value must be at least 1 and finite "
                    f"(got {n_simulations})"
                ) from None
            if n_simulations != int(n_simulations):
                raise ValueError(
                    f"invalid n_simulations: the value must be an integer (got {n_simulations})"
                )
            n_simulations = int(n_simulations)
        else:
            if n_simulations < 1:
                raise ValueError(
                    f"invalid n_simulations: the value must be at least 1 and finite "
                    f"(got {n_simulations})"
                )

        # confidence_level: split guard from finite/range check, coerce to float
        if isinstance(confidence_level, bool) or not isinstance(confidence_level, numbers.Real):
            raise ValueError(  # noqa: TRY004
                f"invalid confidence_level: the value must be in the range (0, 1) "
                f"(got {confidence_level})"
            )
        try:
            if not math.isfinite(confidence_level):
                raise ValueError(
                    f"invalid confidence_level: the value must be in the range (0, 1) "
                    f"(got {confidence_level})"
                )
            if not (0.0 < confidence_level < 1.0):
                raise ValueError(
                    f"invalid confidence_level: the value must be in the range (0, 1) "
                    f"(got {confidence_level})"
                )
        except OverflowError:
            raise ValueError(
                f"invalid confidence_level: the value must be in the range (0, 1) "
                f"(got {confidence_level})"
            ) from None
        coerced_confidence = float(confidence_level)
        if not (0.0 < coerced_confidence < 1.0):
            raise ValueError(
                f"invalid confidence_level: the value must be in the range (0, 1) "
                f"(got {confidence_level})"
            )
        confidence_level = coerced_confidence

        # periods_per_year: check int first (skip finite check for plain int),
        # then validate/coerce non-int Real with OverflowError handling
        if isinstance(periods_per_year, bool) or not isinstance(periods_per_year, numbers.Real):
            raise ValueError(  # noqa: TRY004
                f"invalid periods_per_year: the value must be at least 1 and finite "
                f"(got {periods_per_year})"
            )
        if not isinstance(periods_per_year, int):
            try:
                if not math.isfinite(periods_per_year):
                    raise ValueError(
                        f"invalid periods_per_year: the value must be at least 1 and finite "
                        f"(got {periods_per_year})"
                    )
                if periods_per_year < 1:
                    raise ValueError(
                        f"invalid periods_per_year: the value must be at least 1 and finite "
                        f"(got {periods_per_year})"
                    )
            except OverflowError:
                raise ValueError(
                    f"invalid periods_per_year: the value must be at least 1 and finite "
                    f"(got {periods_per_year})"
                ) from None
            if periods_per_year != int(periods_per_year):
                raise ValueError(
                    f"invalid periods_per_year: the value must be an integer (got {periods_per_year})"
                )
            periods_per_year = int(periods_per_year)
        else:
            if periods_per_year < 1:
                raise ValueError(
                    f"invalid periods_per_year: the value must be at least 1 and finite "
                    f"(got {periods_per_year})"
                )

        # risk_free_rate: split guard from finite check, coerce to float
        if isinstance(risk_free_rate, bool) or not isinstance(risk_free_rate, numbers.Real):
            raise ValueError(  # noqa: TRY004
                f"invalid risk_free_rate: the value must be finite " f"(got {risk_free_rate})"
            )
        try:
            if not math.isfinite(risk_free_rate):
                raise ValueError(
                    f"invalid risk_free_rate: the value must be finite " f"(got {risk_free_rate})"
                )
        except OverflowError:
            raise ValueError(
                f"invalid risk_free_rate: the value must be finite " f"(got {risk_free_rate})"
            ) from None
        risk_free_rate = float(risk_free_rate)

        # n_jobs: check int first (skip finite check for plain int),
        # then validate/coerce non-int Real with OverflowError handling
        if isinstance(n_jobs, bool) or not isinstance(n_jobs, numbers.Real):
            raise ValueError(  # noqa: TRY004
                f"invalid n_jobs: the value must be a finite number (got {n_jobs})"
            )
        if not isinstance(n_jobs, int):
            try:
                if not math.isfinite(n_jobs):
                    raise ValueError(
                        f"invalid n_jobs: the value must be a finite number (got {n_jobs})"
                    )
            except OverflowError:
                raise ValueError(
                    f"invalid n_jobs: the value must be a finite number (got {n_jobs})"
                ) from None
            if n_jobs != int(n_jobs):
                raise ValueError(f"invalid n_jobs: the value must be an integer (got {n_jobs})")
            n_jobs = int(n_jobs)
        if n_jobs == -1:
            n_jobs = os.cpu_count() or 1
        n_jobs = max(n_jobs, 1)

        if random_state is not None and (
            isinstance(random_state, bool)
            or not isinstance(random_state, numbers.Integral)
            or random_state < 0
        ):
            raise ValueError(
                f"invalid random_state: the value must be a non-negative integer "
                f"or None (got {random_state})"
            )

        # All validation passed; now assign.
        self.n_simulations = n_simulations
        self.confidence_level = confidence_level
        self.random_state = random_state
        self.periods_per_year = periods_per_year
        self.risk_free_rate = risk_free_rate
        self.n_jobs = n_jobs
        self._rng = np.random.default_rng(random_state)

    def run(
        self,
        result: BacktestResult,
        method: str = "bootstrap",
    ) -> MonteCarloResult:
        """Run Monte Carlo simulation on backtest result.

        Args:
            result: BacktestResult to analyze.
            method: Simulation method ("bootstrap" or "parametric").

        Returns:
            MonteCarloResult with simulation statistics.

        Examples:
            >>> from datetime import datetime
            >>> from quant_trading.monte_carlo.simulator import MonteCarloSimulator
            >>> from quant_trading.backtest.engine import BacktestResult
            >>> from quant_trading.backtest.metrics import calculate_backtest_metrics
            >>> import pandas as pd
            >>> import numpy as np
            >>> rng = np.random.default_rng(5)
            >>> returns = rng.normal(loc=0.0008, scale=0.01, size=59)
            >>> equity = 100000.0 * np.cumprod(1 + returns)
            >>> equity = np.concatenate([[100000.0], equity])
            >>> equity_series = pd.Series(equity)
            >>> metrics = calculate_backtest_metrics(equity_series)
            >>> result = BacktestResult(
            ...     equity_curve=equity_series,
            ...     trades=pd.DataFrame(),
            ...     positions={},
            ...     metrics=metrics,
            ...     start_date=datetime(2024, 1, 1),
            ...     end_date=datetime(2024, 3, 1),
            ...     initial_capital=100000.0,
            ...     final_value=float(equity_series.iloc[-1]),
            ...     total_return=float(equity_series.iloc[-1] - equity_series.iloc[0]),
            ...     total_return_pct=float((equity_series.iloc[-1] / equity_series.iloc[0] - 1) * 100),
            ... )
            >>> sim = MonteCarloSimulator(n_simulations=50, random_state=0)
            >>> mc = sim.run(result, method="bootstrap")
            >>> mc.summary()["n_simulations"]
            50

        """
        start_time = datetime.now()

        returns = self._extract_returns(result)
        if len(returns) < 2:
            raise ValueError("Insufficient data for Monte Carlo simulation")

        original_metrics = result.metrics

        if method == "bootstrap":
            if self.n_jobs > 1:
                simulations = self._run_bootstrap_parallel(returns, result.initial_capital)
            else:
                simulations = self._run_bootstrap(returns, result.initial_capital, original_metrics)
        elif method == "parametric":
            if self.n_jobs > 1:
                simulations = self._run_parametric_parallel(returns, result.initial_capital)
            else:
                simulations = self._run_parametric(
                    returns, result.initial_capital, original_metrics
                )
        else:
            raise ValueError(f"Unknown method: {method}")

        end_time = datetime.now()

        return MonteCarloResult(
            simulations=simulations,
            original_metrics=original_metrics,
            n_simulations=self.n_simulations,
            confidence_level=self.confidence_level,
            start_time=start_time,
            end_time=end_time,
        )

    def _extract_returns(self, result: BacktestResult) -> np.ndarray:
        """Extract daily returns from the backtest's equity curve.

        Args:
            result: Backtest result whose equity curve is analyzed.

        Returns:
            NumPy array of daily simple returns (one fewer element than the
            equity curve, since the first bar has no prior return).

        """
        equity = result.equity_curve
        returns = equity.pct_change().dropna().values
        return np.asarray(returns)

    def _run_bootstrap(
        self,
        returns: np.ndarray,
        initial_capital: float,
        original_metrics: BacktestMetrics,
    ) -> list[BacktestMetrics]:
        """Run a bootstrap resampling simulation.

        Each simulation resamples the historical returns with replacement,
        rebuilds an equity curve from the resampled returns, and computes
        performance metrics for it.

        Args:
            returns: Historical daily returns to resample.
            initial_capital: Starting capital for each simulated curve.
            original_metrics: Metrics of the original backtest (unused but
                kept for API symmetry with :meth:`_run_parametric`).

        Returns:
            List of :class:`BacktestMetrics`, one per simulation.

        """
        n_days = len(returns)
        simulations = []

        for _ in range(self.n_simulations):
            # Resample returns with replacement
            sim_returns = self._rng.choice(returns, size=n_days, replace=True)

            # Build equity curve
            equity = np.concatenate(
                [[initial_capital], initial_capital * np.cumprod(1 + sim_returns)]
            )
            equity_series = pd.Series(equity)

            # Calculate metrics
            from quant_trading.backtest.metrics import calculate_backtest_metrics

            metrics = calculate_backtest_metrics(
                equity_series,
                risk_free_rate=self.risk_free_rate,
                periods_per_year=self.periods_per_year,
            )
            simulations.append(metrics)

        return simulations

    def _run_parametric(
        self,
        returns: np.ndarray,
        initial_capital: float,
        original_metrics: BacktestMetrics,
    ) -> list[BacktestMetrics]:
        """Run a parametric simulation assuming a normal distribution.

        Each simulation draws returns from a normal distribution fitted to
        the historical returns' mean and standard deviation, then rebuilds
        an equity curve and computes performance metrics.

        Args:
            returns: Historical daily returns used to fit the distribution.
            initial_capital: Starting capital for each simulated curve.
            original_metrics: Metrics of the original backtest (unused but
                kept for API symmetry with :meth:`_run_bootstrap`).

        Returns:
            List of :class:`BacktestMetrics`, one per simulation.

        """
        mean_return = np.mean(returns)
        std_return = np.std(returns)
        n_days = len(returns)

        simulations = []

        for _ in range(self.n_simulations):
            # Sample from normal distribution
            sim_returns = self._rng.normal(mean_return, std_return, n_days)

            # Build equity curve
            equity = np.concatenate(
                [[initial_capital], initial_capital * np.cumprod(1 + sim_returns)]
            )
            equity_series = pd.Series(equity)

            # Calculate metrics
            from quant_trading.backtest.metrics import calculate_backtest_metrics

            metrics = calculate_backtest_metrics(
                equity_series,
                risk_free_rate=self.risk_free_rate,
                periods_per_year=self.periods_per_year,
            )
            simulations.append(metrics)

        return simulations

    def _generate_worker_seeds(self, n_workers: int) -> list[int]:
        """Derive one RNG seed per parallel worker.

        When ``random_state`` is set, seeds are derived deterministically from
        it so a repeated run with the same seed reproduces identical results.
        When ``random_state`` is ``None`` (documented as non-deterministic),
        seeds are drawn from OS entropy via :class:`numpy.random.SeedSequence`
        so the parallel path is non-deterministic, matching the sequential
        path's ``default_rng(None)`` behavior.

        Args:
            n_workers: Number of worker seeds to generate.

        Returns:
            List of ``n_workers`` non-negative integer seeds.

        Examples:
            >>> from quant_trading.monte_carlo.simulator import MonteCarloSimulator
            >>> sim = MonteCarloSimulator(random_state=123)
            >>> sim._generate_worker_seeds(3)
            [123, 10123, 20123]

        """
        if self.random_state is not None:
            return [self.random_state + i * 10000 for i in range(n_workers)]
        return [int(s) for s in np.random.SeedSequence().generate_state(n_workers)]

    def _run_bootstrap_parallel(
        self,
        returns: np.ndarray,
        initial_capital: float,
    ) -> list[BacktestMetrics]:
        """Run bootstrap resampling simulations in parallel.

        Distributes the simulations across worker processes using
        :class:`concurrent.futures.ProcessPoolExecutor`.

        Args:
            returns: Historical daily returns to resample.
            initial_capital: Starting capital for each simulated curve.

        Returns:
            List of :class:`BacktestMetrics`, one per simulation.

        """
        n_workers = self.n_jobs
        simulations_per_worker = self.n_simulations // n_workers
        remainder = self.n_simulations % n_workers

        # Generate seeds for each worker to ensure reproducibility
        worker_seeds = self._generate_worker_seeds(n_workers)

        all_simulations = []

        with ProcessPoolExecutor(max_workers=n_workers) as executor:
            futures = []
            for i in range(n_workers):
                n_sim = simulations_per_worker + (1 if i < remainder else 0)
                if n_sim > 0:
                    future = executor.submit(
                        _bootstrap_worker,
                        returns,
                        initial_capital,
                        self.risk_free_rate,
                        self.periods_per_year,
                        n_sim,
                        worker_seeds[i],
                    )
                    futures.append(future)

            # Collect results in submission order to ensure reproducibility
            for future in futures:
                all_simulations.extend(future.result())

        return all_simulations

    def _run_parametric_parallel(
        self,
        returns: np.ndarray,
        initial_capital: float,
    ) -> list[BacktestMetrics]:
        """Run parametric simulations in parallel.

        Distributes the simulations across worker processes using
        :class:`concurrent.futures.ProcessPoolExecutor`.

        Args:
            returns: Historical daily returns used to fit the distribution.
            initial_capital: Starting capital for each simulated curve.

        Returns:
            List of :class:`BacktestMetrics`, one per simulation.

        """
        n_workers = self.n_jobs
        simulations_per_worker = self.n_simulations // n_workers
        remainder = self.n_simulations % n_workers

        # Generate seeds for each worker to ensure reproducibility
        worker_seeds = self._generate_worker_seeds(n_workers)

        all_simulations = []

        with ProcessPoolExecutor(max_workers=n_workers) as executor:
            futures = []
            for i in range(n_workers):
                n_sim = simulations_per_worker + (1 if i < remainder else 0)
                if n_sim > 0:
                    future = executor.submit(
                        _parametric_worker,
                        returns,
                        initial_capital,
                        self.risk_free_rate,
                        self.periods_per_year,
                        n_sim,
                        worker_seeds[i],
                    )
                    futures.append(future)

            # Collect results in submission order to ensure reproducibility
            for future in futures:
                all_simulations.extend(future.result())

        return all_simulations


def run_monte_carlo(
    result: BacktestResult,
    n_simulations: int = 1000,
    confidence_level: float = 0.95,
    method: str = "bootstrap",
    random_state: int | None = None,
    periods_per_year: int = 252,
    risk_free_rate: float = 0.02,
    n_jobs: int = 1,
) -> MonteCarloResult:
    """Run Monte Carlo simulation for a backtest result.

    Args:
        result: BacktestResult to analyze.
        n_simulations: Number of simulations to run.
        confidence_level: Confidence level for intervals.
        method: Simulation method ("bootstrap" or "parametric").
        random_state: Random seed for reproducibility.
        periods_per_year: Trading periods per year of the resampled returns,
            used to annualize the simulated metrics (default 252 for daily
            data).
        risk_free_rate: Annual risk-free rate used for the simulated
            Sharpe/Sortino metrics (default 0.02).
        n_jobs: Number of parallel worker processes. Set to -1 to use all
            available CPUs. Default is 1 (sequential execution).

    Returns:
        MonteCarloResult with simulation statistics.

    Examples:
        >>> from datetime import datetime
        >>> from quant_trading.monte_carlo import run_monte_carlo
        >>> from quant_trading.backtest.engine import BacktestResult
        >>> from quant_trading.backtest.metrics import calculate_backtest_metrics
        >>> import pandas as pd
        >>> import numpy as np
        >>> rng = np.random.default_rng(9)
        >>> returns = rng.normal(loc=0.0008, scale=0.01, size=59)
        >>> equity = 100000.0 * np.cumprod(1 + returns)
        >>> equity = np.concatenate([[100000.0], equity])
        >>> equity_series = pd.Series(equity)
        >>> metrics = calculate_backtest_metrics(equity_series)
        >>> result = BacktestResult(
        ...     equity_curve=equity_series,
        ...     trades=pd.DataFrame(),
        ...     positions={},
        ...     metrics=metrics,
        ...     start_date=datetime(2024, 1, 1),
        ...     end_date=datetime(2024, 3, 1),
        ...     initial_capital=100000.0,
        ...     final_value=float(equity_series.iloc[-1]),
        ...     total_return=float(equity_series.iloc[-1] - equity_series.iloc[0]),
        ...     total_return_pct=float((equity_series.iloc[-1] / equity_series.iloc[0] - 1) * 100),
        ... )
        >>> mc = run_monte_carlo(result, n_simulations=25, random_state=42)
        >>> profit_prob = mc.probability_of_profit()
        >>> 0.0 <= profit_prob <= 1.0
        True

    """
    simulator = MonteCarloSimulator(
        n_simulations=n_simulations,
        confidence_level=confidence_level,
        random_state=random_state,
        periods_per_year=periods_per_year,
        risk_free_rate=risk_free_rate,
        n_jobs=n_jobs,
    )
    return simulator.run(result, method=method)


__all__ = [
    "MonteCarloResult",
    "MonteCarloSimulator",
    "run_monte_carlo",
]
