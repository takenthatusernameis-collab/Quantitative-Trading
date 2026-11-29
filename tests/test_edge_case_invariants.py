"""Regression tests for defensive edge-case invariants in core modules.

The modules under test sanitize non-finite / non-numeric inputs, validate
numeric arguments before use, coerce integer-valued floats to ``int``, and
reconstruct objects from dictionaries that may carry ``datetime`` objects or
``NaN``/``inf`` values. These guards prevent silent ``nan`` poisoning of
portfolio accounting, infinite loops from a zero iteration cap, and opaque
``TypeError`` crashes from a fractional float used as a count.

The behaviours are deterministic and offline (no network, no optional extras),
so they run in the default ``pytest -q`` invocation. Each test pins one of the
previously unexercised defensive branches so a regression that removes a guard
is caught immediately instead of silently passing.
"""

import math
from datetime import datetime
from typing import cast

import numpy as np
import pandas as pd
import pytest

from quant_trading.backtest.engine import (
    BacktestResult,
    Trade,
    _resolve_backtest_config,
)
from quant_trading.backtest.metrics import BacktestMetrics, _finite
from quant_trading.monte_carlo.simulator import MonteCarloResult, MonteCarloSimulator
from quant_trading.optimization.base import _finite_or_zero
from quant_trading.portfolio.portfolio import Portfolio
from quant_trading.risk.metrics import (
    calculate_equal_risk_contribution_weights,
    calculate_risk_budget_weights,
)


def _returns_frame(seed: int = 7, rows: int = 60) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    return cast(
        pd.DataFrame,
        pd.DataFrame(
            {
                "A": rng.normal(0.001, 0.02, rows),
                "B": rng.normal(0.0005, 0.015, rows),
            }
        ),
    )


# ---------------------------------------------------------------------------
# Portfolio: a non-finite value must never poison total_value with nan/inf.
# ---------------------------------------------------------------------------


def test_portfolio_non_finite_cash_and_value_collapse_to_zero() -> None:
    """A NaN/inf cash and total_value reconstruct to all-zero, never nan."""
    portfolio = Portfolio(cash=float("nan"), total_value=float("inf"))
    assert portfolio.cash == 0.0
    assert portfolio.total_value == 0.0
    assert math.isfinite(portfolio.total_value)


def test_portfolio_infinite_cash_does_not_poison_total_value() -> None:
    """An infinite cash balance yields a finite total_value (the cash fallback)."""
    portfolio = Portfolio(cash=float("inf"))
    # cash is sanitized to 0.0 first, so total_value is derived from 0.0 cash.
    assert portfolio.cash == 0.0
    assert portfolio.total_value == 0.0


# ---------------------------------------------------------------------------
# risk.metrics: max_iter must be an integer >= 1 (a zero cap would loop forever
# silently; a fractional float would crash in range()).
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [0, -1, 5.5, float("nan"), float("inf"), True])
def test_equal_risk_contribution_rejects_invalid_max_iter(bad: object) -> None:
    with pytest.raises(ValueError, match="invalid max_iter"):
        calculate_equal_risk_contribution_weights(_returns_frame(), max_iter=bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", [0, -1, 5.5, float("nan"), float("inf"), True])
def test_risk_budget_rejects_invalid_max_iter(bad: object) -> None:
    budget = pd.Series([0.5, 0.5], index=["A", "B"])
    with pytest.raises(ValueError, match="invalid max_iter"):
        calculate_risk_budget_weights(_returns_frame(), budget, max_iter=bad)  # type: ignore[arg-type]


def test_equal_risk_contribution_coerces_integer_valued_float_max_iter() -> None:
    """An integer-valued float (e.g. 5.0) is accepted and coerced to int."""
    weights = calculate_equal_risk_contribution_weights(_returns_frame(), max_iter=5.0)  # type: ignore[arg-type]
    assert weights.sum() == pytest.approx(1.0)


def test_risk_budget_coerces_integer_valued_float_max_iter() -> None:
    budget = pd.Series([0.5, 0.5], index=["A", "B"])
    weights = calculate_risk_budget_weights(_returns_frame(), budget, max_iter=5.0)  # type: ignore[arg-type]
    assert weights.sum() == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# monte_carlo: n_simulations must be a non-negative integer; an integer-valued
# float is coerced, a fractional float is rejected.
# ---------------------------------------------------------------------------


def _result(n_simulations: object) -> MonteCarloResult:
    return MonteCarloResult(
        simulations=[],
        original_metrics=BacktestMetrics(),
        n_simulations=n_simulations,  # type: ignore[arg-type]
        confidence_level=0.95,
        start_time=datetime(2024, 1, 1),
        end_time=datetime(2024, 1, 2),
    )


def test_monte_carlo_result_coerces_integer_valued_float() -> None:
    result = _result(100.0)
    assert result.n_simulations == 100
    assert isinstance(result.n_simulations, int)


def test_monte_carlo_result_rejects_fractional_float() -> None:
    with pytest.raises(ValueError, match="must be an integer"):
        _result(100.5)


def test_monte_carlo_simulator_coerces_integer_valued_float() -> None:
    sim = MonteCarloSimulator(n_simulations=100.0)  # type: ignore[arg-type]
    assert sim.n_simulations == 100
    assert isinstance(sim.n_simulations, int)


def test_monte_carlo_simulator_rejects_fractional_float() -> None:
    with pytest.raises(ValueError, match="must be an integer"):
        MonteCarloSimulator(n_simulations=100.5)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# engine: from_dict must preserve datetime objects and sanitize non-finite
# numerics so a deserialized result never carries nan/inf downstream.
# ---------------------------------------------------------------------------


def test_trade_from_dict_preserves_datetime_timestamp() -> None:
    when = datetime(2024, 3, 15, 9, 30, 0)
    restored = Trade.from_dict(
        {"symbol": "AAPL", "action": "buy", "quantity": 10, "price": 150.0, "timestamp": when}
    )
    assert restored.timestamp == when


def test_backtest_result_from_dict_preserves_datetime_bounds() -> None:
    start = datetime(2024, 1, 2)
    end = datetime(2024, 6, 30)
    restored = BacktestResult.from_dict({"start_date": start, "end_date": end})
    assert restored.start_date == start
    assert restored.end_date == end


def test_backtest_result_from_dict_sanitizes_non_finite_capital() -> None:
    restored = BacktestResult.from_dict(
        {"initial_capital": float("nan"), "final_value": float("inf")}
    )
    assert restored.initial_capital == 0.0
    assert restored.final_value == 0.0


# ---------------------------------------------------------------------------
# Numeric sanitization helpers: bool and None are not valid finite numbers.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", [True, False])
def test_metrics_finite_rejects_bool(value: bool) -> None:
    assert _finite(value) == 0.0
    assert _finite(value, default=1.5) == 1.5


def test_finite_or_zero_maps_none_to_zero() -> None:
    assert _finite_or_zero(None) == 0.0
    assert _finite_or_zero(float("nan")) == 0.0
    assert _finite_or_zero(2.5) == 2.5


# ---------------------------------------------------------------------------
# engine: _resolve_backtest_config applies explicit overrides on a copy.
# ---------------------------------------------------------------------------


def test_resolve_backtest_config_applies_risk_free_rate_override() -> None:
    cfg = _resolve_backtest_config(None, None, None, None, 0.03, None)
    assert cfg.risk_free_rate == 0.03


def test_resolve_backtest_config_applies_periods_per_year_override() -> None:
    cfg = _resolve_backtest_config(None, None, None, None, None, 52)
    assert cfg.periods_per_year == 52


def test_resolve_backtest_config_defaults_without_overrides() -> None:
    cfg = _resolve_backtest_config(None, None, None, None, None, None)
    assert cfg.initial_capital == 100000.0
