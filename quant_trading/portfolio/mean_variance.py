"""Mean-variance portfolio optimization.

This module provides :class:`MeanVarianceOptimizer`, which solves the classic
Markowitz mean-variance portfolio selection problem: choose asset weights that
balance expected return against portfolio variance (risk).

The optimizer is backed by :mod:`scipy.optimize` (SLSQP). SciPy is an optional
dependency: constructing the optimizer succeeds without it, but calling
:meth:`MeanVarianceOptimizer.optimize` raises a clear ``ImportError`` telling
the caller to install ``scipy`` when it is missing.
"""

from __future__ import annotations

import math
import numbers
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

try:
    from scipy.optimize import minimize

    SCIPY_AVAILABLE = True
except ImportError:  # pragma: no cover - SciPy optional in core-only environments
    minimize = None
    SCIPY_AVAILABLE = False

__all__ = [
    "MeanVarianceOptimizer",
    "MeanVarianceResult",
    "optimize_mean_variance",
]


@dataclass
class MeanVarianceResult:
    """Result of a mean-variance optimization run.

    Attributes:
        weights: Symbol-keyed dictionary of optimal portfolio weights.
        expected_return: Expected portfolio return (weights @ expected returns).
        expected_variance: Expected portfolio variance.
        expected_volatility: Expected portfolio volatility.
        success: Whether the optimizer converged.
        message: Optimizer status message.
    """

    weights: dict[str, float]
    expected_return: float
    expected_variance: float
    expected_volatility: float
    success: bool
    message: str

    def to_dict(self) -> dict[str, Any]:
        """Convert the result to a plain, JSON-safe dictionary.

        Returns:
            Dictionary with keys ``weights``, ``expected_return``,
            ``expected_variance``, ``expected_volatility``, ``success``, and
            ``message``. A shallow copy of ``weights`` is returned so the
            dictionary shares no mutable state with the result.

        Examples:
            >>> from quant_trading.portfolio.mean_variance import MeanVarianceResult
            >>> result = MeanVarianceResult(
            ...     weights={"AAPL": 0.6, "MSFT": 0.4},
            ...     expected_return=0.108,
            ...     expected_variance=0.02,
            ...     expected_volatility=0.1414,
            ...     success=True,
            ...     message="Optimization successful",
            ... )
            >>> d = result.to_dict()
            >>> d["success"], d["message"]
            (True, 'Optimization successful')
            >>> abs(d["expected_return"] - 0.108) < 1e-9
            True

        """
        return {
            "weights": dict(self.weights),
            "expected_return": self.expected_return,
            "expected_variance": self.expected_variance,
            "expected_volatility": self.expected_volatility,
            "success": self.success,
            "message": self.message,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MeanVarianceResult:
        """Deserialize a :class:`MeanVarianceResult` from a dictionary.

        Missing keys fall back to field defaults. Extra keys are ignored.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`MeanVarianceResult`.

        Raises:
            TypeError: If ``data`` or a present field has the wrong type
                (including bool/strings where numbers are expected).
            ValueError: If a numeric field is non-finite.

        Examples:
            >>> from quant_trading.portfolio.mean_variance import MeanVarianceResult
            >>> result = MeanVarianceResult(
            ...     weights={"AAPL": 1.0},
            ...     expected_return=0.10,
            ...     expected_variance=0.04,
            ...     expected_volatility=0.2,
            ...     success=True,
            ...     message="ok",
            ... )
            >>> restored = MeanVarianceResult.from_dict(result.to_dict())
            >>> restored == result
            True

        """
        if not isinstance(data, Mapping):
            raise TypeError(f"data must be a mapping (got {type(data).__name__})")

        def _number(field: str, value: Any) -> float:
            if isinstance(value, bool) or not isinstance(value, numbers.Real):
                raise TypeError(f"{field} must be a number (got {value!r})")
            if not math.isfinite(value):
                raise ValueError(f"{field} must be finite (got {value!r})")
            return float(value)

        raw_weights = data.get("weights", {})
        if not isinstance(raw_weights, Mapping):
            raise TypeError(f"weights must be a mapping (got {type(raw_weights).__name__})")
        weights: dict[str, float] = {}
        for symbol, value in raw_weights.items():
            if not isinstance(symbol, str):
                raise TypeError(f"weights keys must be str (got {type(symbol).__name__})")
            weights[symbol] = _number(f"weights[{symbol!r}]", value)

        success = data.get("success", False)
        if not isinstance(success, bool):
            raise TypeError(f"success must be a bool (got {type(success).__name__})")

        message = data.get("message", "")
        if not isinstance(message, str):
            raise TypeError(f"message must be a str (got {type(message).__name__})")

        return cls(
            weights=weights,
            expected_return=_number("expected_return", data.get("expected_return", 0.0)),
            expected_variance=_number("expected_variance", data.get("expected_variance", 0.0)),
            expected_volatility=_number(
                "expected_volatility", data.get("expected_volatility", 0.0)
            ),
            success=success,
            message=message,
        )


class MeanVarianceOptimizer:
    """Solve the mean-variance portfolio optimization problem.

    Given expected returns for each asset and a covariance matrix of returns,
    the optimizer finds the weight vector that maximizes the risk-adjusted
    utility

        utility = expected_return - 0.5 * risk_aversion * expected_variance

    subject to the budget constraint (weights sum to one) and, when
    ``long_only`` is true, the constraint that every weight is non-negative.

    Alternatively, pass ``target_return`` to minimize variance subject to
    achieving at least that expected return.

    Attributes:
        expected_returns: Symbol-keyed expected returns.
        covariance: Symbol-keyed nested dictionary of covariances.
        risk_aversion: Risk-aversion coefficient (higher = more risk averse).
        long_only: Whether to constrain weights to be non-negative.
        target_return: Optional minimum expected return constraint.

    Raises:
        ImportError: If SciPy is not installed and :meth:`optimize` is called.
        ValueError: If inputs are malformed or inconsistent.

    Examples:
        >>> from quant_trading.portfolio.mean_variance import MeanVarianceOptimizer
        >>> expected_returns = {"AAPL": 0.10, "MSFT": 0.12, "GOOGL": 0.08}
        >>> covariance = {
        ...     "AAPL": {"AAPL": 0.04, "MSFT": 0.01, "GOOGL": 0.005},
        ...     "MSFT": {"AAPL": 0.01, "MSFT": 0.05, "GOOGL": 0.008},
        ...     "GOOGL": {"AAPL": 0.005, "MSFT": 0.008, "GOOGL": 0.03},
        ... }
        >>> opt = MeanVarianceOptimizer(expected_returns, covariance)
        >>> result = opt.optimize()
        >>> round(result.expected_return, 4)
        0.1143
        >>> abs(sum(result.weights.values()) - 1.0) < 1e-6
        True
        >>> all(w >= -1e-9 for w in result.weights.values())
        True

    """

    expected_returns: dict[str, float]
    covariance: dict[str, dict[str, float]]
    risk_aversion: float
    long_only: bool
    target_return: float | None

    def __init__(
        self,
        expected_returns: dict[str, float],
        covariance: dict[str, dict[str, float]],
        *,
        risk_aversion: float = 1.0,
        long_only: bool = True,
        target_return: float | None = None,
    ) -> None:
        if not isinstance(expected_returns, Mapping):
            raise TypeError(
                f"expected_returns must be a mapping (got {type(expected_returns).__name__})"
            )
        if not isinstance(covariance, Mapping):
            raise TypeError(f"covariance must be a mapping (got {type(covariance).__name__})")
        if not expected_returns:
            raise ValueError("expected_returns must not be empty")
        if not covariance:
            raise ValueError("covariance must not be empty")
        if isinstance(risk_aversion, bool) or not isinstance(risk_aversion, numbers.Real):
            raise TypeError(f"risk_aversion must be a number (got {risk_aversion!r})")
        if not math.isfinite(risk_aversion):
            raise ValueError(f"risk_aversion must be finite (got {risk_aversion!r})")
        if risk_aversion < 0:
            raise ValueError(f"risk_aversion must be non-negative (got {risk_aversion})")
        if target_return is not None and (
            isinstance(target_return, bool) or not isinstance(target_return, numbers.Real)
        ):
            raise ValueError(f"target_return must be a number (got {target_return!r})")
        if target_return is not None and not math.isfinite(target_return):
            raise ValueError(f"target_return must be finite (got {target_return!r})")
        if not isinstance(long_only, bool):
            raise TypeError(f"long_only must be a bool (got {type(long_only).__name__})")

        for symbol, value in expected_returns.items():
            if isinstance(value, bool) or not isinstance(value, numbers.Real):
                raise TypeError(f"expected_returns[{symbol!r}] must be a number (got {value!r})")
            if not math.isfinite(value):
                raise ValueError(f"expected_returns[{symbol!r}] must be finite (got {value!r})")
        for row_symbol, row in covariance.items():
            if not isinstance(row, Mapping):
                raise TypeError(
                    f"covariance[{row_symbol!r}] must be a mapping " f"(got {type(row).__name__})"
                )
            for col_symbol, value in row.items():
                if isinstance(value, bool) or not isinstance(value, numbers.Real):
                    raise TypeError(
                        f"covariance[{row_symbol!r}][{col_symbol!r}] must be a number "
                        f"(got {value!r})"
                    )
                if not math.isfinite(value):
                    raise ValueError(
                        f"covariance[{row_symbol!r}][{col_symbol!r}] must be finite "
                        f"(got {value!r})"
                    )

        self.expected_returns = dict(expected_returns)
        self.covariance = {k: dict(v) for k, v in covariance.items()}
        self.risk_aversion = float(risk_aversion)
        self.long_only = bool(long_only)
        self.target_return = None if target_return is None else float(target_return)

    def _matrices(self) -> tuple[list[str], np.ndarray, np.ndarray]:
        """Build ordered symbol list, expected-return vector, and covariance matrix.

        Returns:
            Tuple of (symbols, expected_return_vector, covariance_matrix).

        Examples:
            >>> from quant_trading.portfolio.mean_variance import MeanVarianceOptimizer
            >>> expected_returns = {"AAPL": 0.10, "MSFT": 0.12}
            >>> covariance = {"AAPL": {"AAPL": 0.04}, "MSFT": {"MSFT": 0.05}}
            >>> opt = MeanVarianceOptimizer(expected_returns, covariance)
            >>> symbols, mu, sigma = opt._matrices()
            >>> symbols
            ['AAPL', 'MSFT']
            >>> mu.shape
            (2,)
            >>> sigma.shape
            (2, 2)

        """
        symbols = sorted(self.expected_returns.keys())
        n = len(symbols)
        index = {symbol: position for position, symbol in enumerate(symbols)}

        mu = np.array([float(self.expected_returns[symbol]) for symbol in symbols], dtype=float)
        sigma = np.zeros((n, n), dtype=float)
        for row_symbol, row in self.covariance.items():
            if row_symbol not in index:
                continue
            i = index[row_symbol]
            for col_symbol, value in row.items():
                if col_symbol in index:
                    sigma[i, index[col_symbol]] = float(value)
        sigma = 0.5 * (sigma + sigma.T)

        return symbols, mu, sigma

    def _objective(self, weights: np.ndarray, mu: np.ndarray, sigma: np.ndarray) -> float:
        """Return the negative risk-adjusted utility to minimize.

        Args:
            weights: Portfolio weight vector.
            mu: Expected return vector.
            sigma: Covariance matrix.

        Returns:
            Negative utility (or variance if target_return is set) to minimize.

        Examples:
            >>> import numpy as np
            >>> from quant_trading.portfolio.mean_variance import MeanVarianceOptimizer
            >>> expected_returns = {"AAPL": 0.10, "MSFT": 0.12}
            >>> covariance = {"AAPL": {"AAPL": 0.04}, "MSFT": {"MSFT": 0.05}}
            >>> opt = MeanVarianceOptimizer(expected_returns, covariance)
            >>> _, mu, sigma = opt._matrices()
            >>> weights = np.array([0.5, 0.5])
            >>> val = opt._objective(weights, mu, sigma)
            >>> isinstance(val, float)
            True

        """
        portfolio_return = float(mu @ weights)
        portfolio_variance = float(weights @ sigma @ weights)
        if self.target_return is not None:
            return portfolio_variance
        return -portfolio_return + 0.5 * self.risk_aversion * portfolio_variance

    def optimize(self) -> MeanVarianceResult:
        """Run the optimization and return the result.

        Returns:
            A :class:`MeanVarianceResult` with the optimal weights and metrics.

        Raises:
            ImportError: If SciPy is not installed.
            RuntimeError: If the optimizer fails to converge.

        Examples:
            >>> from quant_trading.portfolio.mean_variance import MeanVarianceOptimizer
            >>> expected_returns = {"AAPL": 0.10, "MSFT": 0.12}
            >>> covariance = {"AAPL": {"AAPL": 0.04}, "MSFT": {"MSFT": 0.05}}
            >>> opt = MeanVarianceOptimizer(expected_returns, covariance)
            >>> result = opt.optimize()
            >>> abs(sum(result.weights.values()) - 1.0) < 1e-6
            True

        """
        if not SCIPY_AVAILABLE or minimize is None:
            raise ImportError(
                "MeanVarianceOptimizer requires SciPy. Install it with "
                "`pip install scipy` or `pip install quant-trading[dev]`."
            )

        symbols, mu, sigma = self._matrices()
        n = len(symbols)

        def variance(weights: np.ndarray) -> float:
            return float(weights @ sigma @ weights)

        constraints: list[dict[str, Any]] = [
            {"type": "eq", "fun": lambda w: float(np.sum(w)) - 1.0}
        ]
        if self.target_return is not None:
            constraints.append(
                {
                    "type": "ineq",
                    "fun": lambda w: float(mu @ w) - self.target_return,
                }
            )

        if self.long_only:
            bounds: list[tuple[float | None, float | None]] = [(0.0, 1.0) for _ in range(n)]
        else:
            bounds = [(None, None) for _ in range(n)]

        initial = np.full(n, 1.0 / n)

        solution = minimize(
            self._objective,
            initial,
            args=(mu, sigma),
            method="SLSQP",
            bounds=bounds,
            constraints=constraints,
            options={"maxiter": 1000, "ftol": 1e-12},
        )

        if not solution.success:
            raise RuntimeError(f"Mean-variance optimization failed to converge: {solution.message}")

        weights = {symbol: float(weight) for symbol, weight in zip(symbols, solution.x)}
        expected_return = float(mu @ solution.x)
        expected_variance = variance(solution.x)
        expected_volatility = float(np.sqrt(max(expected_variance, 0.0)))

        return MeanVarianceResult(
            weights=weights,
            expected_return=expected_return,
            expected_variance=expected_variance,
            expected_volatility=expected_volatility,
            success=bool(solution.success),
            message=str(solution.message),
        )


def optimize_mean_variance(
    expected_returns: dict[str, float],
    covariance: dict[str, dict[str, float]],
    *,
    risk_aversion: float = 1.0,
    long_only: bool = True,
    target_return: float | None = None,
) -> MeanVarianceResult:
    """Convenience wrapper around :class:`MeanVarianceOptimizer`.

    Args:
        expected_returns: Symbol-keyed expected returns.
        covariance: Symbol-keyed nested dictionary of covariances.
        risk_aversion: Risk-aversion coefficient (higher = more risk averse).
        long_only: Whether to constrain weights to be non-negative.
        target_return: Optional minimum expected return constraint.

    Returns:
        A :class:`MeanVarianceResult` with the optimal weights and metrics.

    Examples:
        >>> from quant_trading.portfolio.mean_variance import optimize_mean_variance
        >>> expected_returns = {"AAPL": 0.10, "MSFT": 0.12}
        >>> covariance = {
        ...     "AAPL": {"AAPL": 0.04, "MSFT": 0.01},
        ...     "MSFT": {"AAPL": 0.01, "MSFT": 0.05},
        ... }
        >>> result = optimize_mean_variance(expected_returns, covariance)
        >>> abs(sum(result.weights.values()) - 1.0) < 1e-6
        True

    """
    optimizer = MeanVarianceOptimizer(
        expected_returns,
        covariance,
        risk_aversion=risk_aversion,
        long_only=long_only,
        target_return=target_return,
    )
    return optimizer.optimize()
