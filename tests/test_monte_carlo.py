"""Tests for the Monte Carlo simulator."""

import json
from concurrent.futures import Future
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from typing import Any, cast

import numpy as np
import pandas as pd
import pytest
from typing_extensions import Self

from quant_trading.backtest.engine import BacktestResult
from quant_trading.backtest.metrics import BacktestMetrics, calculate_backtest_metrics
from quant_trading.monte_carlo import (
    MonteCarloResult,
    MonteCarloSimulator,
    run_monte_carlo,
)
from quant_trading.monte_carlo import simulator as simulator_module
from quant_trading.monte_carlo.simulator import _coerce_datetime, _finite


def _make_equity_curve(n: int = 60, seed: int = 0) -> pd.Series:
    """Build a gently rising equity curve of length n."""
    import numpy as np

    rng = np.random.default_rng(seed)
    returns = rng.normal(loc=0.0008, scale=0.01, size=n - 1)
    equity = 100_000.0 * np.cumprod(1 + returns)
    equity = np.concatenate([[100_000.0], equity])
    series: pd.Series = pd.Series(equity)
    return series


def _make_result(equity: pd.Series | None = None) -> BacktestResult:
    equity = equity if equity is not None else _make_equity_curve()
    metrics = calculate_backtest_metrics(equity)
    return BacktestResult(
        equity_curve=equity,
        trades=pd.DataFrame(),
        positions={},
        metrics=metrics,
        start_date=datetime(2024, 1, 1),
        end_date=datetime(2024, 3, 1),
        initial_capital=100_000.0,
        final_value=float(equity.iloc[-1]),
        total_return=float(equity.iloc[-1] - equity.iloc[0]),
        total_return_pct=float((equity.iloc[-1] / equity.iloc[0] - 1) * 100),
    )


def _make_empty_result() -> MonteCarloResult:
    """Build a degenerate MonteCarloResult with no simulations."""
    return MonteCarloResult(
        simulations=[],
        original_metrics=BacktestMetrics(),
        n_simulations=0,
        confidence_level=0.95,
        start_time=datetime.now(),
        end_time=datetime.now(),
    )


def _make_populated_result() -> MonteCarloResult:
    """Build a MonteCarloResult with three known total-return simulations."""
    sims = [BacktestMetrics(total_return_pct=r) for r in (-5.0, 2.0, 10.0)]
    return MonteCarloResult(
        simulations=sims,
        original_metrics=BacktestMetrics(),
        n_simulations=len(sims),
        confidence_level=0.95,
        start_time=datetime(2024, 1, 1),
        end_time=datetime(2024, 1, 2),
    )


def test_monte_carlo_result_runs_n_simulations() -> None:
    result = _make_result()
    mc = MonteCarloSimulator(n_simulations=50, random_state=42)
    sim = mc.run(result, method="bootstrap")

    assert isinstance(sim, MonteCarloResult)
    assert sim.n_simulations == 50
    assert len(sim.simulations) == 50
    for metric in sim.simulations:
        assert isinstance(metric, BacktestMetrics)
    assert sim.original_metrics is result.metrics


def test_run_monte_carlo_convenience_function() -> None:
    result = _make_result()
    sim = run_monte_carlo(result, n_simulations=25, random_state=7)

    assert sim.n_simulations == 25
    assert sim.confidence_level == 0.95
    assert sim.duration_seconds >= 0.0


def test_monte_carlo_periods_per_year_annualizes_simulated_metrics() -> None:
    """The simulated metrics must be annualized with the requested period count."""
    result = _make_result()
    daily = run_monte_carlo(result, n_simulations=10, random_state=7, periods_per_year=252)
    monthly = run_monte_carlo(result, n_simulations=10, random_state=7, periods_per_year=12)

    assert daily.simulations[0].volatility != pytest.approx(monthly.simulations[0].volatility)
    assert daily.simulations[0].sharpe_ratio != pytest.approx(monthly.simulations[0].sharpe_ratio)


def test_monte_carlo_simulator_stores_periods_per_year() -> None:
    result = _make_result()
    simulator = MonteCarloSimulator(n_simulations=5, random_state=7, periods_per_year=52)
    assert simulator.periods_per_year == 52
    sim = simulator.run(result, method="parametric")
    assert len(sim.simulations) == 5


def test_monte_carlo_reproducible_with_seed() -> None:
    result = _make_result()
    a = run_monte_carlo(result, n_simulations=30, random_state=123)
    b = run_monte_carlo(result, n_simulations=30, random_state=123)

    assert a.n_simulations == b.n_simulations
    for ma, mb in zip(a.simulations, b.simulations):
        assert ma.total_return_pct == pytest.approx(mb.total_return_pct)


def test_monte_carlo_confidence_interval_bounds() -> None:
    result = _make_result()
    sim = run_monte_carlo(result, n_simulations=100, random_state=1)

    lower, upper = sim.get_confidence_interval("total_return_pct")
    assert lower <= upper


def test_monte_carlo_probability_of_profit_in_range() -> None:
    result = _make_result()
    sim = run_monte_carlo(result, n_simulations=100, random_state=5)

    p = sim.probability_of_profit()
    assert 0.0 <= p <= 1.0


def test_monte_carlo_probability_of_beat_benchmark() -> None:
    result = _make_result()
    sim = run_monte_carlo(result, n_simulations=100, random_state=5)

    p = sim.probability_of_beat_benchmark(5.0)
    assert 0.0 <= p <= 1.0


def test_monte_carlo_expected_shortfall_is_float() -> None:
    result = _make_result()
    sim = run_monte_carlo(result, n_simulations=100, random_state=5)

    es = sim.expected_shortfall("total_return_pct", confidence=0.95)
    assert isinstance(es, float)


def test_monte_carlo_get_percentile_returns_float() -> None:
    result = _make_result()
    sim = run_monte_carlo(result, n_simulations=50, random_state=9)

    val = sim.get_percentile("sharpe_ratio", 50)
    assert isinstance(val, float)


def test_monte_carlo_to_dataframe_has_rows() -> None:
    result = _make_result()
    sim = run_monte_carlo(result, n_simulations=20, random_state=3)

    df = sim.to_dataframe()
    assert len(df) == 20
    assert "sharpe_ratio" in df.columns


def test_monte_carlo_summary_contains_keys() -> None:
    result = _make_result()
    sim = run_monte_carlo(result, n_simulations=20, random_state=3)

    summary = sim.summary()
    assert summary["n_simulations"] == 20
    assert "probability_of_profit" in summary
    assert "total_return_pct_mean" in summary
    assert "sharpe_ratio_ci_lower" in summary


def test_monte_carlo_unknown_method_raises() -> None:
    result = _make_result()
    sim = MonteCarloSimulator(n_simulations=10, random_state=1)

    with pytest.raises(ValueError):
        sim.run(result, method="bogus")


def test_monte_carlo_insufficient_data_raises() -> None:
    equity = pd.Series([100_000.0])
    result = _make_result(equity=equity)

    sim = MonteCarloSimulator(n_simulations=5, random_state=1)
    with pytest.raises(ValueError):
        sim.run(result)


def test_monte_carlo_parametric_method_runs() -> None:
    result = _make_result()
    sim = run_monte_carlo(result, n_simulations=20, method="parametric", random_state=11)

    assert len(sim.simulations) == 20


def test_monte_carlo_result_to_dataframe_empty() -> None:
    from datetime import datetime

    from quant_trading.backtest.metrics import BacktestMetrics
    from quant_trading.monte_carlo import MonteCarloResult

    metrics = BacktestMetrics()
    res = MonteCarloResult(
        simulations=[],
        original_metrics=metrics,
        n_simulations=0,
        confidence_level=0.95,
        start_time=datetime.now(),
        end_time=datetime.now(),
    )
    df = res.to_dataframe()
    assert df.empty


def test_monte_carlo_result_summary_empty() -> None:
    from datetime import datetime

    from quant_trading.backtest.metrics import BacktestMetrics
    from quant_trading.monte_carlo import MonteCarloResult

    metrics = BacktestMetrics()
    res = MonteCarloResult(
        simulations=[],
        original_metrics=metrics,
        n_simulations=0,
        confidence_level=0.95,
        start_time=datetime.now(),
        end_time=datetime.now(),
    )
    summary = res.summary()
    assert summary == {}


def test_monte_carlo_result_probability_of_profit_empty_raises() -> None:
    """probability_of_profit raises on an empty result instead of dividing by zero."""
    res = _make_empty_result()
    with pytest.raises(ValueError, match="No simulations available"):
        res.probability_of_profit()


def test_monte_carlo_result_probability_of_beat_benchmark_empty_raises() -> None:
    """probability_of_beat_benchmark raises on an empty result."""
    res = _make_empty_result()
    with pytest.raises(ValueError, match="No simulations available"):
        res.probability_of_beat_benchmark(0.0)


def test_monte_carlo_result_get_percentile_empty_raises() -> None:
    """get_percentile raises on an empty result instead of an opaque numpy error."""
    res = _make_empty_result()
    with pytest.raises(ValueError, match="No simulations available"):
        res.get_percentile("total_return_pct", 50)


def test_monte_carlo_result_get_confidence_interval_empty_raises() -> None:
    """get_confidence_interval raises on an empty result."""
    res = _make_empty_result()
    with pytest.raises(ValueError, match="No simulations available"):
        res.get_confidence_interval("total_return_pct")


def test_monte_carlo_result_expected_shortfall_empty_raises() -> None:
    """expected_shortfall raises on an empty result instead of an opaque numpy error."""
    res = _make_empty_result()
    with pytest.raises(ValueError, match="No simulations available"):
        res.expected_shortfall("total_return_pct", confidence=0.95)


@pytest.mark.parametrize("percentile", [-1.0, 101.0, float("nan"), float("inf"), "x", None, True])
def test_monte_carlo_get_percentile_rejects_invalid_percentile(percentile: object) -> None:
    """get_percentile rejects an out-of-range or non-numeric percentile clearly."""
    res = _make_populated_result()
    with pytest.raises(ValueError, match="invalid percentile"):
        res.get_percentile("total_return_pct", cast(float, percentile))


@pytest.mark.parametrize("percentile", [0.0, 50.0, 100.0])
def test_monte_carlo_get_percentile_accepts_boundary_percentiles(percentile: float) -> None:
    """get_percentile accepts the closed [0, 100] boundary percentiles."""
    res = _make_populated_result()
    value = res.get_percentile("total_return_pct", percentile)
    assert isinstance(value, float)


@pytest.mark.parametrize(
    "confidence", [0.0, 1.0, 1.5, -0.5, float("nan"), float("inf"), "x", None, True]
)
def test_monte_carlo_expected_shortfall_rejects_invalid_confidence(confidence: object) -> None:
    """expected_shortfall rejects a non-(0,1) or non-numeric confidence clearly."""
    res = _make_populated_result()
    with pytest.raises(ValueError, match="invalid confidence"):
        res.expected_shortfall("total_return_pct", cast(float, confidence))


def test_monte_carlo_expected_shortfall_accepts_valid_confidence() -> None:
    """expected_shortfall returns a finite float for a valid confidence level."""
    res = _make_populated_result()
    value = res.expected_shortfall("total_return_pct", confidence=0.95)
    assert isinstance(value, float)


def test_monte_carlo_parametric_constant_returns() -> None:
    """Parametric method handles a degenerate (zero-variance) return distribution."""
    # A flat equity curve yields all-zero returns (std == 0).
    equity = pd.Series([100_000.0] * 60)
    result = _make_result(equity=equity)

    sim = run_monte_carlo(result, n_simulations=20, method="parametric", random_state=11)

    assert len(sim.simulations) == 20
    # Constant equity has no change, so every simulated return is 0%.
    assert all(m.total_return_pct == 0.0 for m in sim.simulations)


def test_monte_carlo_parametric_negative_returns() -> None:
    """Parametric method handles an extreme all-negative return distribution."""
    import numpy as np

    # Strictly declining equity curve (-1% daily so all returns are negative).
    daily_returns = np.full(59, -0.01)
    equity_vals = 100_000.0 * np.cumprod(1 + daily_returns)
    equity = pd.Series(np.concatenate([[100_000.0], equity_vals]))
    result = _make_result(equity=equity)

    sim = run_monte_carlo(result, n_simulations=20, method="parametric", random_state=7)

    assert len(sim.simulations) == 20
    # All daily returns are -1%, so every simulated return is negative.
    assert all(m.total_return_pct < 0 for m in sim.simulations)
    assert sim.summary()["probability_of_profit"] == 0.0


def test_monte_carlo_summary_is_json_serializable() -> None:
    """summary() output must be JSON-serializable for result serialization."""
    import json

    result = _make_result()
    sim = run_monte_carlo(result, n_simulations=20, random_state=3)

    summary = sim.summary()
    json.dumps(summary)  # should not raise


def test_monte_carlo_probability_of_beat_benchmark_extremes() -> None:
    """probability_of_beat_benchmark returns 0.0 and 1.0 at extremes."""
    result = _make_result()
    sim = run_monte_carlo(result, n_simulations=50, random_state=5)
    returns = [m.total_return_pct for m in sim.simulations]
    high_benchmark = max(returns) + 1.0
    low_benchmark = min(returns) - 1.0

    assert sim.probability_of_beat_benchmark(high_benchmark) == 0.0
    assert sim.probability_of_beat_benchmark(low_benchmark) == 1.0


def test_monte_carlo_simulator_stores_risk_free_rate() -> None:
    """The simulator stores the configured risk-free rate."""
    simulator = MonteCarloSimulator(n_simulations=5, random_state=7, risk_free_rate=0.05)
    assert simulator.risk_free_rate == 0.05


def test_monte_carlo_default_risk_free_rate_is_002() -> None:
    simulator = MonteCarloSimulator(n_simulations=5, random_state=7)
    assert simulator.risk_free_rate == 0.02


@pytest.mark.parametrize("n_simulations", [0, -1, -5])
def test_monte_carlo_rejects_invalid_n_simulations(n_simulations: int) -> None:
    with pytest.raises(ValueError, match="invalid n_simulations"):
        MonteCarloSimulator(n_simulations=n_simulations, random_state=7)


@pytest.mark.parametrize("n_simulations", [2.5, 1.5, 0.5, -0.5])
def test_monte_carlo_rejects_fractional_float_n_simulations(n_simulations: float) -> None:
    with pytest.raises(ValueError, match="invalid n_simulations"):
        MonteCarloSimulator(n_simulations=n_simulations, random_state=7)  # type: ignore[arg-type]


@pytest.mark.parametrize("n_simulations", [1000.0, 1.0, 4.0])
def test_monte_carlo_coerces_integer_valued_float_n_simulations(n_simulations: float) -> None:
    simulator = MonteCarloSimulator(n_simulations=n_simulations, random_state=7)  # type: ignore[arg-type]
    assert simulator.n_simulations == int(n_simulations)
    assert isinstance(simulator.n_simulations, int)


@pytest.mark.parametrize("n_simulations", [2.5, 1.5, 0.5])
def test_monte_carlo_result_rejects_fractional_float_n_simulations(n_simulations: float) -> None:
    with pytest.raises(ValueError, match="invalid n_simulations"):
        MonteCarloResult(
            simulations=[],
            original_metrics=BacktestMetrics(),
            n_simulations=n_simulations,  # type: ignore[arg-type]
            confidence_level=0.95,
            start_time=datetime(2024, 1, 1),
            end_time=datetime(2024, 1, 2),
        )


@pytest.mark.parametrize("n_simulations", [1000.0, 1.0, 4.0])
def test_monte_carlo_result_coerces_integer_valued_float_n_simulations(
    n_simulations: float,
) -> None:
    mc = MonteCarloResult(
        simulations=[],
        original_metrics=BacktestMetrics(),
        n_simulations=n_simulations,  # type: ignore[arg-type]
        confidence_level=0.95,
        start_time=datetime(2024, 1, 1),
        end_time=datetime(2024, 1, 2),
    )
    assert mc.n_simulations == int(n_simulations)
    assert isinstance(mc.n_simulations, int)


def test_monte_carlo_result_rejects_negative_n_simulations() -> None:
    with pytest.raises(ValueError, match="invalid n_simulations"):
        MonteCarloResult(
            simulations=[],
            original_metrics=BacktestMetrics(),
            n_simulations=-1,
            confidence_level=0.95,
            start_time=datetime(2024, 1, 1),
            end_time=datetime(2024, 1, 2),
        )


@pytest.mark.parametrize("confidence_level", [0.0, -0.5, 1.0, 1.5])
def test_monte_carlo_rejects_invalid_confidence_level(confidence_level: float) -> None:
    with pytest.raises(ValueError, match="invalid confidence_level"):
        MonteCarloSimulator(n_simulations=10, confidence_level=confidence_level, random_state=7)


@pytest.mark.parametrize("periods_per_year", [0, -1, -252])
def test_monte_carlo_rejects_invalid_periods_per_year(periods_per_year: int) -> None:
    with pytest.raises(ValueError, match="invalid periods_per_year"):
        MonteCarloSimulator(n_simulations=10, periods_per_year=periods_per_year, random_state=7)


@pytest.mark.parametrize("periods_per_year", [252.5, 2.5, 1.5, 252.0001])
def test_monte_carlo_rejects_fractional_periods_per_year(periods_per_year: float) -> None:
    # periods_per_year is typed int and is used to annualize simulated
    # metrics; a fractional value silently produces non-integer
    # annualization. Reject it at construction (fail fast).
    with pytest.raises(ValueError, match="invalid periods_per_year: the value must be an integer"):
        MonteCarloSimulator(
            n_simulations=10, periods_per_year=cast(int, periods_per_year), random_state=7
        )


@pytest.mark.parametrize("periods_per_year", [252.0, 1.0, 4.0])
def test_monte_carlo_coerces_integer_valued_float_periods_per_year(periods_per_year: float) -> None:
    # An integer-valued float (e.g. 252.0) is accepted and stored as int.
    simulator = MonteCarloSimulator(
        n_simulations=10,
        periods_per_year=cast(int, periods_per_year),
        random_state=7,
    )
    assert simulator.periods_per_year == int(periods_per_year)
    assert isinstance(simulator.periods_per_year, int)


@pytest.mark.parametrize("risk_free_rate", [float("nan"), float("inf"), float("-inf")])
def test_monte_carlo_rejects_invalid_risk_free_rate(risk_free_rate: float) -> None:
    """A non-finite risk-free rate is rejected at construction time.

    Without this guard the rate flows into ``calculate_sharpe_ratio`` /
    ``calculate_sortino_ratio`` and turns every simulated Sharpe/Sortino into
    NaN, matching the construction-time check ``BacktestConfig`` already applies.
    """
    with pytest.raises(ValueError, match="invalid risk_free_rate"):
        MonteCarloSimulator(n_simulations=10, risk_free_rate=risk_free_rate, random_state=7)


@pytest.mark.parametrize(
    "field,value",
    [
        ("n_simulations", True),
        ("n_simulations", False),
        ("n_simulations", "abc"),
        ("confidence_level", True),
        ("confidence_level", "abc"),
        ("periods_per_year", True),
        ("periods_per_year", "abc"),
        ("risk_free_rate", True),
        ("risk_free_rate", "abc"),
        ("n_jobs", True),
        ("n_jobs", "abc"),
    ],
)
def test_monte_carlo_rejects_bool_and_non_numeric(field: str, value: object) -> None:
    """Booleans and non-numeric values are rejected for every numeric field.

    ``bool`` is a subclass of ``int`` so ``isinstance(True, (int, float))`` is
    ``True``; without an explicit ``isinstance(x, bool)`` guard every such
    value was silently accepted at construction time (the same defect class
    already fixed for ``BaseOptimizer`` and the config/data validation
    chains). The failed construction must not mutate the simulator.
    """
    with pytest.raises(ValueError, match=f"invalid {field}"):
        if field == "n_simulations":
            MonteCarloSimulator(n_simulations=cast(int, value), random_state=7)
        elif field == "n_jobs":
            MonteCarloSimulator(n_simulations=10, n_jobs=cast(int, value), random_state=7)
        elif field == "confidence_level":
            MonteCarloSimulator(
                n_simulations=10, confidence_level=cast(float, value), random_state=7
            )
        elif field == "periods_per_year":
            MonteCarloSimulator(n_simulations=10, periods_per_year=cast(int, value), random_state=7)
        else:  # risk_free_rate
            MonteCarloSimulator(n_simulations=10, risk_free_rate=cast(float, value), random_state=7)


def test_monte_carlo_rejects_non_finite_n_simulations() -> None:
    """A non-finite ``n_simulations`` is rejected at construction time."""
    with pytest.raises(ValueError, match="invalid n_simulations"):
        MonteCarloSimulator(n_simulations=cast(int, float("nan")), random_state=7)


def test_monte_carlo_rejects_non_finite_risk_free_rate() -> None:
    """A non-finite ``risk_free_rate`` is rejected at construction time."""
    with pytest.raises(ValueError, match="invalid risk_free_rate"):
        MonteCarloSimulator(
            n_simulations=10, risk_free_rate=cast(float, float("nan")), random_state=7
        )


def test_monte_carlo_rejects_non_finite_n_jobs() -> None:
    """A non-finite ``n_jobs`` is rejected at construction time."""
    with pytest.raises(ValueError, match="invalid n_jobs"):
        MonteCarloSimulator(n_simulations=10, n_jobs=cast(int, float("nan")), random_state=7)


@pytest.mark.parametrize(
    "random_state",
    [True, False, "abc", 7.0, float("nan"), float("inf"), float("-inf"), -1, -5],
)
def test_monte_carlo_rejects_invalid_random_state(random_state: object) -> None:
    """``random_state`` must be a non-negative finite number or ``None``.

    Booleans, non-numeric values, non-finite numbers, and negative seeds are
    rejected with a clear ``ValueError`` at construction time instead of being
    silently accepted (bool) or raising an opaque error from numpy.
    """
    with pytest.raises(ValueError, match="invalid random_state"):
        MonteCarloSimulator(n_simulations=10, random_state=cast(int, random_state))


@pytest.mark.parametrize("random_state", [None, 0, 1, 42, 100])
def test_monte_carlo_accepts_valid_random_state(random_state: int | None) -> None:
    """``random_state`` of ``None`` or a non-negative int is accepted."""
    simulator = MonteCarloSimulator(n_simulations=10, random_state=random_state)
    assert simulator.random_state == random_state


def test_monte_carlo_accepts_finite_risk_free_rate() -> None:
    simulator = MonteCarloSimulator(n_simulations=10, risk_free_rate=0.05, random_state=7)
    assert simulator.risk_free_rate == 0.05


def test_monte_carlo_accepts_minimal_valid_values() -> None:
    simulator = MonteCarloSimulator(
        n_simulations=1,
        confidence_level=0.5,
        periods_per_year=1,
        random_state=7,
    )
    assert simulator.n_simulations == 1
    assert simulator.confidence_level == 0.5
    assert simulator.periods_per_year == 1


@pytest.mark.parametrize("n_jobs", [float("nan"), float("inf")])
def test_monte_carlo_rejects_invalid_n_jobs(n_jobs: float) -> None:
    """Non-finite n_jobs values are rejected at construction time."""
    with pytest.raises(ValueError, match="invalid n_jobs"):
        MonteCarloSimulator(n_simulations=10, n_jobs=cast(int, n_jobs), random_state=7)


@pytest.mark.parametrize("n_jobs", [0, -1, -2, -5])
def test_monte_carlo_clamps_non_positive_n_jobs_to_one(n_jobs: int) -> None:
    """Non-positive n_jobs values (except -1 for auto) are clamped to 1."""
    simulator = MonteCarloSimulator(n_simulations=10, n_jobs=n_jobs, random_state=7)
    assert simulator.n_jobs >= 1


@pytest.mark.parametrize("n_jobs", [2.5, 1.5, 0.5, -0.5, 3.0001])
def test_monte_carlo_rejects_fractional_n_jobs(n_jobs: float) -> None:
    """A fractional worker count is rejected at construction time.

    A fractional ``n_jobs`` used to reach ``ProcessPoolExecutor(max_workers=...)``
    unchanged and crash the parallel run with an opaque ``TypeError``; it is now
    rejected with a clear ``ValueError``.
    """
    with pytest.raises(ValueError, match="invalid n_jobs"):
        MonteCarloSimulator(n_simulations=10, n_jobs=cast(int, n_jobs), random_state=7)


@pytest.mark.parametrize("n_jobs", [2.0, 1.0, 4.0])
def test_monte_carlo_coerces_integer_valued_float_n_jobs(n_jobs: float) -> None:
    """An integer-valued float n_jobs (e.g. 2.0) is accepted and stored as int."""
    simulator = MonteCarloSimulator(n_simulations=10, n_jobs=cast(int, n_jobs), random_state=7)
    assert simulator.n_jobs == int(n_jobs)
    assert isinstance(simulator.n_jobs, int)


def test_monte_carlo_run_monte_carlo_rejects_invalid_n_simulations() -> None:
    result = _make_result()
    with pytest.raises(ValueError, match="invalid n_simulations"):
        run_monte_carlo(result, n_simulations=0, random_state=7)


def test_monte_carlo_run_monte_carlo_rejects_invalid_risk_free_rate() -> None:
    result = _make_result()
    with pytest.raises(ValueError, match="invalid risk_free_rate"):
        run_monte_carlo(result, n_simulations=10, random_state=7, risk_free_rate=float("nan"))


def test_monte_carlo_risk_free_rate_reaches_simulated_metrics() -> None:
    """A non-default risk-free rate must change the simulated Sharpe/Sortino.

    Regression test: the simulator previously hardcoded ``risk_free_rate=0.02``
    in both the bootstrap and parametric methods.
    """
    result = _make_result()

    default = run_monte_carlo(result, n_simulations=30, random_state=7, risk_free_rate=0.02)
    high = run_monte_carlo(result, n_simulations=30, random_state=7, risk_free_rate=0.10)

    assert len(default.simulations) == 30
    assert len(high.simulations) == 30

    # Same seed => same equity curves, so the only difference is the rate.
    for d, h in zip(default.simulations, high.simulations):
        assert d.total_return_pct == pytest.approx(h.total_return_pct)
        assert h.sharpe_ratio != pytest.approx(d.sharpe_ratio)
        assert h.sortino_ratio != pytest.approx(d.sortino_ratio)


def test_monte_carlo_risk_free_rate_parametric_method() -> None:
    """The risk-free rate is honoured by the parametric method too."""
    result = _make_result()

    default = run_monte_carlo(
        result, n_simulations=20, method="parametric", random_state=7, risk_free_rate=0.02
    )
    high = run_monte_carlo(
        result, n_simulations=20, method="parametric", random_state=7, risk_free_rate=0.10
    )

    for d, h in zip(default.simulations, high.simulations):
        assert d.total_return_pct == pytest.approx(h.total_return_pct)
        assert h.sharpe_ratio != pytest.approx(d.sharpe_ratio)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


class TestMonteCarloResultPlainTypeCoercion:
    """MonteCarloResult coerces validated numerics to plain ``int``/``float``.

    ``__post_init__`` historically validated ``numbers.Real`` inputs without
    coercing ``confidence_level``, so ``np.float32``/``Fraction`` values stayed
    in the ``float`` field and broke ``json.dumps(to_dict())``; an oversized
    ``Fraction`` ``n_simulations`` leaked ``OverflowError`` from
    ``math.isfinite`` instead of the documented ``ValueError``. Its raising
    contract is preserved (unlike ``Holding``'s sanitizing contract).
    """

    def _result(self, **overrides: Any) -> MonteCarloResult:
        kwargs: dict[str, Any] = {
            "simulations": [],
            "original_metrics": BacktestMetrics(),
            "n_simulations": 100,
            "confidence_level": 0.95,
            "start_time": datetime(2024, 1, 1),
            "end_time": datetime(2024, 1, 2),
        }
        kwargs.update(overrides)
        return MonteCarloResult(**kwargs)

    @pytest.mark.parametrize(
        "value,expected",
        [
            (np.float32(0.5), 0.5),
            (np.float64(0.95), 0.95),
            (np.float16(0.5), 0.5),
            (Fraction(19, 20), 0.95),
            (Fraction(1, 2), 0.5),
            (0.5, 0.5),
        ],
    )
    def test_confidence_level_coerced_to_plain_float(self, value: Any, expected: float) -> None:
        mc = self._result(confidence_level=value)
        assert type(mc.confidence_level) is float
        assert mc.confidence_level == expected

    @pytest.mark.parametrize(
        "value,expected",
        [
            (np.int64(100), 100),
            (np.int32(100), 100),
            (np.uint64(100), 100),
            (np.float32(100.0), 100),
            (np.float64(100.0), 100),
            (Fraction(100, 1), 100),
            (100.0, 100),
            (100, 100),
        ],
    )
    def test_n_simulations_coerced_to_plain_int(self, value: Any, expected: int) -> None:
        mc = self._result(n_simulations=value)
        assert type(mc.n_simulations) is int
        assert mc.n_simulations == expected

    def test_all_fields_plain_and_json_round_trip(self) -> None:
        mc = self._result(
            n_simulations=np.int64(7),
            confidence_level=Fraction(19, 20),
        )
        assert type(mc.n_simulations) is int
        assert type(mc.confidence_level) is float
        data = mc.to_dict()
        assert type(data["n_simulations"]) is int
        assert type(data["confidence_level"]) is float
        decoded = json.loads(json.dumps(data))
        reconstructed = MonteCarloResult.from_dict(decoded)
        assert type(reconstructed.n_simulations) is int
        assert type(reconstructed.confidence_level) is float
        assert reconstructed.n_simulations == 7
        assert reconstructed.confidence_level == 0.95

    def test_from_dict_coerces_numpy_and_fraction(self) -> None:
        mc = MonteCarloResult.from_dict(
            {"n_simulations": np.int64(3), "confidence_level": np.float32(0.5)}
        )
        assert type(mc.n_simulations) is int
        assert mc.n_simulations == 3
        assert type(mc.confidence_level) is float
        assert mc.confidence_level == 0.5
        json.dumps(mc.to_dict())

    def test_plain_int_oversized_n_simulations_accepted_as_plain_int(self) -> None:
        # Deliberate smallest-change decision: the plain-int branch skips the
        # finite check, so an oversized Python int is stored as-is (already
        # plain int). Rejecting it would be a separate behaviour change.
        mc = self._result(n_simulations=10**400)
        assert type(mc.n_simulations) is int
        assert mc.n_simulations == 10**400

    @pytest.mark.parametrize(
        "value",
        [Fraction(10**400, 1), Fraction(-(10**400), 1)],
    )
    def test_oversized_fraction_n_simulations_raises_finite_value_error(self, value: Any) -> None:
        with pytest.raises(ValueError, match="invalid n_simulations: the value must be finite"):
            self._result(n_simulations=value)

    def test_oversized_fraction_n_simulations_via_from_dict_raises_finite(self) -> None:
        with pytest.raises(ValueError, match="must be finite"):
            MonteCarloResult.from_dict({"n_simulations": Fraction(10**400, 1)})

    @pytest.mark.parametrize(
        "value",
        [10**400, -(10**400), Fraction(10**400, 1), Fraction(1, 10**400)],
    )
    def test_confidence_level_out_of_range_after_coercion(self, value: Any) -> None:
        # Oversized values fail the pre-coercion range comparison; tiny or
        # near-1 fractions pass it but would coerce to 0.0/1.0, so the
        # post-coercion range recheck rejects them with the same message.
        with pytest.raises(
            ValueError, match=r"invalid confidence_level: the value must be in \(0, 1\)"
        ):
            self._result(confidence_level=value)

    @pytest.mark.parametrize(
        "field,value",
        [
            ("confidence_level", Decimal("0.95")),
            ("confidence_level", True),
            ("confidence_level", False),
            ("confidence_level", np.bool_(True)),
            ("confidence_level", "0.95"),
            ("confidence_level", None),
            ("n_simulations", Decimal(100)),
            ("n_simulations", True),
            ("n_simulations", False),
            ("n_simulations", np.bool_(True)),
            ("n_simulations", "100"),
            ("n_simulations", None),
        ],
    )
    def test_rejects_bool_decimal_str_none(self, field: str, value: Any) -> None:
        with pytest.raises(ValueError, match=f"invalid {field}"):
            self._result(**{field: value})

    @pytest.mark.parametrize(
        "value",
        [100.5, np.float32(100.5), Fraction(201, 2)],
    )
    def test_rejects_fractional_n_simulations(self, value: Any) -> None:
        with pytest.raises(ValueError, match="must be an integer"):
            self._result(n_simulations=value)

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_rejects_non_finite_n_simulations(self, value: float) -> None:
        with pytest.raises(ValueError, match="must be finite"):
            self._result(n_simulations=value)

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), 0.0, 1.0, 1.5, -0.5])
    def test_rejects_out_of_range_confidence_level(self, value: Any) -> None:
        with pytest.raises(ValueError, match="invalid confidence_level"):
            self._result(confidence_level=value)

    def test_rejects_negative_n_simulations(self) -> None:
        with pytest.raises(ValueError, match="must be non-negative"):
            self._result(n_simulations=np.int64(-1))


class TestMonteCarloResultSerialization:
    """Tests for MonteCarloResult.to_dict/from_dict."""

    def test_to_dict_round_trips(self) -> None:
        result = _make_result()
        sim = run_monte_carlo(result, n_simulations=12, random_state=42)
        data = sim.to_dict()
        reconstructed = MonteCarloResult.from_dict(data)

        assert reconstructed.n_simulations == sim.n_simulations
        assert reconstructed.confidence_level == sim.confidence_level
        assert len(reconstructed.simulations) == len(sim.simulations)
        assert reconstructed.start_time == sim.start_time
        assert reconstructed.end_time == sim.end_time
        assert reconstructed.original_metrics.total_return_pct == pytest.approx(
            sim.original_metrics.total_return_pct
        )
        for orig, recon in zip(sim.simulations, reconstructed.simulations):
            assert recon.total_return_pct == pytest.approx(orig.total_return_pct)
            assert recon.sharpe_ratio == pytest.approx(orig.sharpe_ratio)
            assert recon.num_trades == orig.num_trades

    def test_to_dict_is_json_serializable(self) -> None:
        result = _make_result()
        sim = run_monte_carlo(result, n_simulations=5, random_state=1)
        data = sim.to_dict()
        encoded = json.dumps(data)
        decoded = json.loads(encoded)
        reconstructed = MonteCarloResult.from_dict(decoded)
        assert reconstructed.n_simulations == 5
        assert len(reconstructed.simulations) == 5

    def test_from_dict_defaults_missing_keys(self) -> None:
        mc = MonteCarloResult.from_dict({})
        assert mc.n_simulations == 0
        assert mc.confidence_level == 0.95
        assert mc.simulations == []
        assert mc.start_time == datetime(1970, 1, 1)
        assert mc.end_time == datetime(1970, 1, 1)

    def test_from_dict_ignores_extra_keys(self) -> None:
        m = BacktestMetrics(total_return=1.0)
        mc = MonteCarloResult(
            simulations=[m],
            original_metrics=m,
            n_simulations=1,
            confidence_level=0.95,
            start_time=datetime(2024, 1, 1),
            end_time=datetime(2024, 1, 1),
        )
        data = mc.to_dict()
        data["unknown"] = "value"
        reconstructed = MonteCarloResult.from_dict(data)
        assert reconstructed.n_simulations == 1
        assert len(reconstructed.simulations) == 1

    def test_from_dict_empty_simulations(self) -> None:
        m = BacktestMetrics()
        mc = MonteCarloResult([], m, 0, 0.95, datetime(2024, 1, 1), datetime(2024, 1, 1))
        reconstructed = MonteCarloResult.from_dict(mc.to_dict())
        assert reconstructed.simulations == []
        assert reconstructed.n_simulations == 0

    def test_from_dict_malformed_timestamps_fall_back_to_epoch(self) -> None:
        """Malformed or missing timestamps fall back to epoch for deterministic deserialization."""
        epoch = datetime(1970, 1, 1)

        # Malformed ISO strings fall back to epoch
        mc = MonteCarloResult.from_dict(
            {
                "simulations": [],
                "original_metrics": {},
                "n_simulations": 0,
                "confidence_level": 0.95,
                "start_time": "not-a-date",
                "end_time": "2024-13-45T99:99:99",
            }
        )
        assert mc.start_time == epoch
        assert mc.end_time == epoch

        # Missing keys fall back to epoch
        mc2 = MonteCarloResult.from_dict(
            {
                "simulations": [],
                "original_metrics": {},
                "n_simulations": 0,
                "confidence_level": 0.95,
            }
        )
        assert mc2.start_time == epoch
        assert mc2.end_time == epoch

        # Explicit None values fall back to epoch
        mc3 = MonteCarloResult.from_dict(
            {
                "simulations": [],
                "original_metrics": {},
                "n_simulations": 0,
                "confidence_level": 0.95,
                "start_time": None,
                "end_time": None,
            }
        )
        assert mc3.start_time == epoch
        assert mc3.end_time == epoch


class TestMonteCarloResultFromDictValidation:
    """Tests for MonteCarloResult.from_dict input validation."""

    @pytest.mark.parametrize(
        "field,value",
        [
            ("n_simulations", True),
            ("n_simulations", False),
            ("n_simulations", "abc"),
            ("n_simulations", float("nan")),
            ("confidence_level", True),
            ("confidence_level", False),
            ("confidence_level", "abc"),
            ("confidence_level", float("nan")),
            ("confidence_level", 0.0),
            ("confidence_level", 1.0),
            ("confidence_level", 1.5),
            ("confidence_level", -0.5),
        ],
    )
    def test_from_dict_rejects_invalid_inputs(self, field: str, value: object) -> None:
        """Invalid inputs for numeric fields raise ValueError."""
        with pytest.raises(ValueError, match=f"invalid {field}"):
            MonteCarloResult.from_dict({field: value})

    @pytest.mark.parametrize(
        "field,value",
        [
            ("n_simulations", 0),
            ("n_simulations", 10),
            ("confidence_level", 0.5),
            ("confidence_level", 0.95),
            ("confidence_level", 0.99),
        ],
    )
    def test_from_dict_accepts_valid_inputs(self, field: str, value: object) -> None:
        """Valid inputs for numeric fields are accepted."""
        mc = MonteCarloResult.from_dict({field: value})
        if field == "n_simulations":
            assert mc.n_simulations == value
        else:
            assert mc.confidence_level == value


class TestMonteCarloParallelExecution:
    """Tests for parallel Monte Carlo execution."""

    def test_monte_carlo_parallel_bootstrap_runs(self) -> None:
        """Parallel bootstrap execution runs and produces correct number of simulations."""
        result = _make_result()
        sim = MonteCarloSimulator(n_simulations=20, random_state=7, n_jobs=2)
        mc = sim.run(result, method="bootstrap")

        assert mc.n_simulations == 20
        assert len(mc.simulations) == 20
        for metric in mc.simulations:
            assert isinstance(metric, BacktestMetrics)

    def test_monte_carlo_parallel_integer_valued_float_n_jobs(self) -> None:
        """Parallel bootstrap runs with an integer-valued float n_jobs (e.g. 2.0).

        A float worker count used to crash the parallel runner with an opaque
        ``TypeError``; it is now coerced to ``int`` at construction.
        """
        result = _make_result()
        sim = MonteCarloSimulator(n_simulations=20, random_state=7, n_jobs=cast(int, 2.0))
        assert sim.n_jobs == 2
        assert isinstance(sim.n_jobs, int)
        mc = sim.run(result, method="bootstrap")

        assert mc.n_simulations == 20
        assert len(mc.simulations) == 20

    def test_monte_carlo_parallel_parametric_runs(self) -> None:
        """Parallel parametric execution runs and produces correct number of simulations."""
        result = _make_result()
        sim = MonteCarloSimulator(n_simulations=20, random_state=7, n_jobs=2)
        mc = sim.run(result, method="parametric")

        assert mc.n_simulations == 20
        assert len(mc.simulations) == 20
        for metric in mc.simulations:
            assert isinstance(metric, BacktestMetrics)

    def test_monte_carlo_parallel_reproducible_with_seed(self) -> None:
        """Parallel execution is reproducible with the same seed."""
        result = _make_result()
        a = MonteCarloSimulator(n_simulations=30, random_state=123, n_jobs=2).run(
            result, method="bootstrap"
        )
        b = MonteCarloSimulator(n_simulations=30, random_state=123, n_jobs=2).run(
            result, method="bootstrap"
        )

        assert a.n_simulations == b.n_simulations
        for ma, mb in zip(a.simulations, b.simulations):
            assert ma.total_return_pct == pytest.approx(mb.total_return_pct)

    def test_monte_carlo_parametric_parallel_reproducible_with_seed(self) -> None:
        """Parallel parametric execution is reproducible with the same seed."""
        result = _make_result()
        a = MonteCarloSimulator(n_simulations=30, random_state=123, n_jobs=2).run(
            result, method="parametric"
        )
        b = MonteCarloSimulator(n_simulations=30, random_state=123, n_jobs=2).run(
            result, method="parametric"
        )

        assert a.n_simulations == b.n_simulations
        for ma, mb in zip(a.simulations, b.simulations):
            assert ma.total_return_pct == pytest.approx(mb.total_return_pct)

    @pytest.mark.parametrize("method", ["bootstrap", "parametric"])
    def test_monte_carlo_parallel_non_deterministic_without_seed(self, method: str) -> None:
        """Parallel execution is non-deterministic when ``random_state`` is ``None``.

        ``random_state=None`` is documented as non-deterministic; the parallel
        path must honor that (it previously pinned worker seeds to ``0`` and so
        was silently deterministic). Two runs with ``n_jobs>1`` and no seed must
        differ, while an explicit seed stays reproducible (covered above).
        """
        result = _make_result()
        a = MonteCarloSimulator(n_simulations=30, random_state=None, n_jobs=2).run(
            result, method=method
        )
        b = MonteCarloSimulator(n_simulations=30, random_state=None, n_jobs=2).run(
            result, method=method
        )

        assert a.n_simulations == b.n_simulations == 30
        totals_a = [m.total_return_pct for m in a.simulations]
        totals_b = [m.total_return_pct for m in b.simulations]
        assert totals_a != totals_b

    def test_generate_worker_seeds_non_deterministic_without_seed(self) -> None:
        """``_generate_worker_seeds`` draws fresh seeds from OS entropy when unset."""
        sim = MonteCarloSimulator(n_simulations=10, random_state=None, n_jobs=2)
        first = sim._generate_worker_seeds(4)
        second = sim._generate_worker_seeds(4)

        assert len(first) == len(second) == 4
        assert all(isinstance(s, int) and s >= 0 for s in first)
        assert first != second

    def test_generate_worker_seeds_deterministic_with_seed(self) -> None:
        """``_generate_worker_seeds`` is deterministic when ``random_state`` is set."""
        sim = MonteCarloSimulator(n_simulations=10, random_state=123, n_jobs=3)
        first = sim._generate_worker_seeds(3)
        second = sim._generate_worker_seeds(3)

        assert first == second == [123, 10123, 20123]

    def test_run_monte_carlo_convenience_function_with_n_jobs(self) -> None:
        """run_monte_carlo convenience function accepts n_jobs parameter."""
        result = _make_result()
        mc = run_monte_carlo(result, n_simulations=20, random_state=7, n_jobs=2)

        assert mc.n_simulations == 20
        assert len(mc.simulations) == 20

    def test_monte_carlo_parallel_n_jobs_minus_one(self) -> None:
        """n_jobs=-1 uses all available CPUs."""
        import os

        result = _make_result()
        sim = MonteCarloSimulator(n_simulations=10, random_state=7, n_jobs=-1)
        expected_jobs = os.cpu_count() or 1
        assert sim.n_jobs == expected_jobs
        mc = sim.run(result, method="bootstrap")
        assert mc.n_simulations == 10

    def test_monte_carlo_parallel_invalid_n_jobs_clamped(self) -> None:
        """Non-positive n_jobs values are clamped to minimum of 1."""
        sim = MonteCarloSimulator(n_simulations=10, random_state=7, n_jobs=0)
        assert sim.n_jobs == 1
        sim = MonteCarloSimulator(n_simulations=10, random_state=7, n_jobs=-5)
        assert sim.n_jobs == 1

    @pytest.mark.parametrize("method", ["bootstrap", "parametric"])
    def test_monte_carlo_parallel_more_workers_than_simulations(self, method: str) -> None:
        """Workers beyond the simulation count are skipped without error.

        When ``n_jobs`` exceeds ``n_simulations`` some workers are assigned
        zero simulations. They must be skipped (the ``n_sim > 0`` guard in the
        parallel runners) so that exactly ``n_simulations`` results are produced.
        """
        result = _make_result()
        sim = MonteCarloSimulator(n_simulations=2, random_state=7, n_jobs=4)
        assert sim.n_jobs == 4

        mc = sim.run(result, method=method)

        assert mc.n_simulations == 2
        assert len(mc.simulations) == 2
        for metric in mc.simulations:
            assert isinstance(metric, BacktestMetrics)

    def test_monte_carlo_parallel_statistical_properties(self) -> None:
        """Parallel execution produces statistically similar results to sequential."""
        import numpy as np

        result = _make_result()

        seq = MonteCarloSimulator(n_simulations=200, random_state=42, n_jobs=1).run(
            result, method="bootstrap"
        )
        par = MonteCarloSimulator(n_simulations=200, random_state=42, n_jobs=2).run(
            result, method="bootstrap"
        )

        seq_returns = [m.total_return_pct for m in seq.simulations]
        par_returns = [m.total_return_pct for m in par.simulations]

        # Means should be close (within 20% relative difference)
        seq_mean = float(np.mean(seq_returns))
        par_mean = float(np.mean(par_returns))
        assert abs(seq_mean - par_mean) / max(abs(seq_mean), 1e-10) < 0.2

        # Standard deviations should be close
        seq_std = float(np.std(seq_returns))
        par_std = float(np.std(par_returns))
        assert abs(seq_std - par_std) / max(abs(seq_std), 1e-10) < 0.2


class TestCoerceDatetime:
    """Tests for the private ``_coerce_datetime`` helper in monte_carlo.simulator."""

    def test_coerce_datetime_returns_datetime_unchanged(self) -> None:
        """A ``datetime`` input must be returned as-is (covers simulator.py:125)."""
        value = datetime(2024, 6, 15, 12, 0, 0)
        assert _coerce_datetime(value) is value

    def test_coerce_datetime_returns_none_for_none(self) -> None:
        assert _coerce_datetime(None) is None

    def test_coerce_datetime_parses_iso_string(self) -> None:
        assert _coerce_datetime("2024-01-15T12:30:45") == datetime(2024, 1, 15, 12, 30, 45)

    def test_coerce_datetime_returns_none_for_malformed_string(self) -> None:
        assert _coerce_datetime("not-a-date") is None
        assert _coerce_datetime("2024-13-45T99:99:99") is None

    def test_coerce_datetime_returns_none_for_non_string(self) -> None:
        assert _coerce_datetime(123) is None
        assert _coerce_datetime(["2024-01-15"]) is None


class _InlineExecutor:
    """Executor substitute that runs submitted callables inline (no process fork).

    The real parallel runners dispatch to a :class:`ProcessPoolExecutor`, whose
    workers execute in forked children that the coverage tracer cannot observe.
    Running the callables inline keeps the dispatch code tracer-visible while
    exercising the exact same worker functions and result-collection logic.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._args = args
        self._kwargs = kwargs

    def submit(self, fn: Any, *args: Any, **kwargs: Any) -> "Future[Any]":
        future: Future[Any] = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except BaseException as exc:  # noqa: BLE001
            future.set_exception(exc)
        return future

    def shutdown(self, wait: bool = True, cancel_futures: bool = False) -> None:
        return None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None


class TestMonteCarloParallelInline:
    """No-fork coverage for the parallel dispatch paths (tracer-friendly)."""

    @pytest.mark.parametrize("method", ["bootstrap", "parametric"])
    def test_parallel_dispatch_inline(self, monkeypatch: pytest.MonkeyPatch, method: str) -> None:
        """Both parallel runners dispatch, run workers inline, and collect results."""
        monkeypatch.setattr(simulator_module, "ProcessPoolExecutor", _InlineExecutor)
        result = _make_result()
        sim = MonteCarloSimulator(n_simulations=20, random_state=7, n_jobs=2)

        mc = sim.run(result, method=method)

        assert mc.n_simulations == 20
        assert len(mc.simulations) == 20
        for metric in mc.simulations:
            assert isinstance(metric, BacktestMetrics)

    @pytest.mark.parametrize("method", ["bootstrap", "parametric"])
    def test_parallel_more_workers_than_simulations_inline(
        self, monkeypatch: pytest.MonkeyPatch, method: str
    ) -> None:
        """Workers assigned zero simulations are skipped (the ``n_sim > 0`` guard)."""
        monkeypatch.setattr(simulator_module, "ProcessPoolExecutor", _InlineExecutor)
        result = _make_result()
        sim = MonteCarloSimulator(n_simulations=2, random_state=7, n_jobs=4)

        mc = sim.run(result, method=method)

        assert mc.n_simulations == 2
        assert len(mc.simulations) == 2


def test_finite_helper() -> None:
    assert _finite(True) == 0.0
    assert _finite(False) == 0.0
    assert _finite(5) == 5.0
    assert _finite(2.5) == 2.5
    assert _finite(float("nan")) == 0.0
    assert _finite(float("inf")) == 0.0
    assert _finite("3.14") == 3.14
    assert _finite("bad") == 0.0
    assert _finite(None) == 0.0
    assert _finite("nan") == 0.0


class TestMonteCarloSimulatorPlainTypeCoercion:
    """MonteCarloSimulator coerces validated numerics to plain ``int``/``float``.

    ``__init__`` historically validated ``numbers.Real`` inputs without
    coercing ``confidence_level``, ``risk_free_rate``, ``n_simulations``,
    ``periods_per_year``, and ``n_jobs``, so ``np.float32``/``Fraction``
    values stayed in the fields and broke ``json.dumps``; an oversized
    ``Real`` (e.g. ``Fraction(10**400, 1)``) leaked ``OverflowError`` from
    ``math.isfinite`` instead of the documented ``ValueError``. Its raising
    contract is preserved (unlike ``Holding``'s sanitizing contract).

    ``random_state`` is left as the smallest-change behaviour: ``np.int64``
    is accepted and stored as ``int64`` (not coerced to plain ``int``), and
    ``Fraction`` is rejected (not ``numbers.Integral``).
    """

    def _simulator(self, **overrides: Any) -> MonteCarloSimulator:
        kwargs: dict[str, Any] = {
            "n_simulations": 100,
            "confidence_level": 0.95,
            "random_state": 42,
            "periods_per_year": 252,
            "risk_free_rate": 0.02,
            "n_jobs": 1,
        }
        kwargs.update(overrides)
        return MonteCarloSimulator(**kwargs)

    @pytest.mark.parametrize(
        "value,expected",
        [
            (np.float32(0.5), 0.5),
            (np.float64(0.95), 0.95),
            (np.float16(0.5), 0.5),
            (Fraction(19, 20), 0.95),
            (Fraction(1, 2), 0.5),
            (0.5, 0.5),
        ],
    )
    def test_confidence_level_coerced_to_plain_float(self, value: Any, expected: float) -> None:
        sim = self._simulator(confidence_level=value)
        assert type(sim.confidence_level) is float
        assert sim.confidence_level == pytest.approx(expected)

    @pytest.mark.parametrize(
        "value,expected",
        [
            (np.float32(0.02), 0.02),
            (np.float64(0.05), 0.05),
            (Fraction(1, 50), 0.02),
            (Fraction(5, 100), 0.05),
            (0.02, 0.02),
        ],
    )
    def test_risk_free_rate_coerced_to_plain_float(self, value: Any, expected: float) -> None:
        sim = self._simulator(risk_free_rate=value)
        assert type(sim.risk_free_rate) is float
        assert sim.risk_free_rate == pytest.approx(expected)

    @pytest.mark.parametrize(
        "value,expected",
        [
            (np.int64(100), 100),
            (np.int32(100), 100),
            (np.uint64(100), 100),
            (np.float32(100.0), 100),
            (np.float64(100.0), 100),
            (Fraction(100, 1), 100),
            (100.0, 100),
            (100, 100),
        ],
    )
    def test_n_simulations_coerced_to_plain_int(self, value: Any, expected: int) -> None:
        sim = self._simulator(n_simulations=value)
        assert type(sim.n_simulations) is int
        assert sim.n_simulations == expected

    @pytest.mark.parametrize(
        "value,expected",
        [
            (np.int64(252), 252),
            (np.int32(252), 252),
            (np.uint64(252), 252),
            (np.float32(252.0), 252),
            (np.float64(252.0), 252),
            (Fraction(252, 1), 252),
            (252.0, 252),
            (252, 252),
        ],
    )
    def test_periods_per_year_coerced_to_plain_int(self, value: Any, expected: int) -> None:
        sim = self._simulator(periods_per_year=value)
        assert type(sim.periods_per_year) is int
        assert sim.periods_per_year == expected

    @pytest.mark.parametrize(
        "value,expected",
        [
            (np.int64(2), 2),
            (np.int32(2), 2),
            (np.uint64(2), 2),
            (np.float32(2.0), 2),
            (np.float64(2.0), 2),
            (Fraction(2, 1), 2),
            (2.0, 2),
            (2, 2),
        ],
    )
    def test_n_jobs_coerced_to_plain_int(self, value: Any, expected: int) -> None:
        sim = self._simulator(n_jobs=value)
        assert type(sim.n_jobs) is int
        assert sim.n_jobs == expected

    def test_all_fields_plain_types(self) -> None:
        sim = self._simulator(
            n_simulations=np.int64(7),
            confidence_level=Fraction(19, 20),
            periods_per_year=np.int64(252),
            risk_free_rate=np.float32(0.02),
            n_jobs=np.int64(2),
        )
        assert type(sim.n_simulations) is int
        assert type(sim.confidence_level) is float
        assert type(sim.periods_per_year) is int
        assert type(sim.risk_free_rate) is float
        assert type(sim.n_jobs) is int

    @pytest.mark.parametrize(
        "value",
        [Fraction(10**400, 1), Fraction(-(10**400), 1)],
    )
    def test_oversized_fraction_n_simulations_raises_finite_value_error(self, value: Any) -> None:
        with pytest.raises(
            ValueError, match="invalid n_simulations: the value must be at least 1 and finite"
        ):
            self._simulator(n_simulations=value)

    @pytest.mark.parametrize(
        "value",
        [Fraction(10**400, 1), Fraction(-(10**400), 1)],
    )
    def test_oversized_fraction_confidence_level_raises_finite_value_error(
        self, value: Any
    ) -> None:
        with pytest.raises(
            ValueError, match="invalid confidence_level: the value must be in the range \\(0, 1\\)"
        ):
            self._simulator(confidence_level=value)

    @pytest.mark.parametrize(
        "value",
        [Fraction(10**400, 1), Fraction(-(10**400), 1)],
    )
    def test_oversized_fraction_periods_per_year_raises_finite_value_error(
        self, value: Any
    ) -> None:
        with pytest.raises(
            ValueError, match="invalid periods_per_year: the value must be at least 1 and finite"
        ):
            self._simulator(periods_per_year=value)

    @pytest.mark.parametrize(
        "value",
        [Fraction(10**400, 1), Fraction(-(10**400), 1)],
    )
    def test_oversized_fraction_risk_free_rate_raises_finite_value_error(self, value: Any) -> None:
        with pytest.raises(ValueError, match="invalid risk_free_rate: the value must be finite"):
            self._simulator(risk_free_rate=value)

    @pytest.mark.parametrize(
        "value",
        [Fraction(10**400, 1), Fraction(-(10**400), 1)],
    )
    def test_oversized_fraction_n_jobs_raises_finite_value_error(self, value: Any) -> None:
        with pytest.raises(ValueError, match="invalid n_jobs: the value must be a finite number"):
            self._simulator(n_jobs=value)

    def test_oversized_confidence_level_tiny_fraction_raises_range_after_coercion(self) -> None:
        """Tiny fraction passes pre-check but coerces to 0.0, then fails post-coercion range check."""
        with pytest.raises(
            ValueError, match=r"invalid confidence_level: the value must be in the range \(0, 1\)"
        ):
            self._simulator(confidence_level=Fraction(1, 10**400))

    def test_oversized_confidence_level_near_one_fraction_raises_range_after_coercion(self) -> None:
        """Near-1 fraction passes pre-check but coerces to 1.0, then fails post-coercion range check."""
        with pytest.raises(
            ValueError, match=r"invalid confidence_level: the value must be in the range \(0, 1\)"
        ):
            self._simulator(confidence_level=Fraction(10**400 - 1, 10**400))

    @pytest.mark.parametrize(
        "field,value",
        [
            ("confidence_level", Decimal("0.95")),
            ("confidence_level", True),
            ("confidence_level", False),
            ("confidence_level", np.bool_(True)),
            ("confidence_level", "0.95"),
            ("confidence_level", None),
            ("risk_free_rate", Decimal("0.02")),
            ("risk_free_rate", True),
            ("risk_free_rate", False),
            ("risk_free_rate", np.bool_(True)),
            ("risk_free_rate", "0.02"),
            ("risk_free_rate", None),
            ("n_simulations", Decimal(100)),
            ("n_simulations", True),
            ("n_simulations", False),
            ("n_simulations", np.bool_(True)),
            ("n_simulations", "100"),
            ("n_simulations", None),
            ("periods_per_year", Decimal(252)),
            ("periods_per_year", True),
            ("periods_per_year", False),
            ("periods_per_year", np.bool_(True)),
            ("periods_per_year", "252"),
            ("periods_per_year", None),
            ("n_jobs", Decimal(2)),
            ("n_jobs", True),
            ("n_jobs", False),
            ("n_jobs", np.bool_(True)),
            ("n_jobs", "2"),
            ("n_jobs", None),
        ],
    )
    def test_rejects_bool_decimal_str_none(self, field: str, value: Any) -> None:
        with pytest.raises(ValueError, match=f"invalid {field}"):
            self._simulator(**{field: value})

    @pytest.mark.parametrize(
        "field,value",
        [
            ("n_simulations", 100.5),
            ("n_simulations", np.float32(100.5)),
            ("n_simulations", Fraction(201, 2)),
            ("periods_per_year", 252.5),
            ("periods_per_year", np.float32(252.5)),
            ("periods_per_year", Fraction(505, 2)),
            ("n_jobs", 2.5),
            ("n_jobs", np.float32(2.5)),
            ("n_jobs", Fraction(5, 2)),
        ],
    )
    def test_rejects_fractional_int_fields(self, field: str, value: Any) -> None:
        with pytest.raises(ValueError, match="must be an integer"):
            self._simulator(**{field: value})

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_rejects_non_finite_n_simulations(self, value: float) -> None:
        with pytest.raises(ValueError, match="must be at least 1 and finite"):
            self._simulator(n_simulations=value)

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_rejects_non_finite_risk_free_rate(self, value: float) -> None:
        with pytest.raises(ValueError, match="must be finite"):
            self._simulator(risk_free_rate=value)

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_rejects_non_finite_periods_per_year(self, value: float) -> None:
        with pytest.raises(ValueError, match="must be at least 1 and finite"):
            self._simulator(periods_per_year=value)

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_rejects_non_finite_n_jobs(self, value: float) -> None:
        with pytest.raises(ValueError, match="must be a finite number"):
            self._simulator(n_jobs=value)

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), 0.0, 1.0, 1.5, -0.5])
    def test_rejects_out_of_range_confidence_level(self, value: Any) -> None:
        with pytest.raises(ValueError, match="invalid confidence_level"):
            self._simulator(confidence_level=value)

    def test_random_state_numpy_int64_stored_as_int64_smallest_change(self) -> None:
        """Smallest-change decision: np.int64 random_state is accepted and stored as int64."""
        sim = self._simulator(random_state=np.int64(7))
        assert type(sim.random_state) is np.int64
        assert sim.random_state == 7

    def test_random_state_fraction_rejected(self) -> None:
        """Fraction random_state is rejected (not numbers.Integral)."""
        with pytest.raises(ValueError, match="invalid random_state"):
            self._simulator(random_state=Fraction(7, 1))

    def test_plain_int_oversized_n_simulations_accepted_as_plain_int(self) -> None:
        """Deliberate smallest-change decision: plain-int branch skips finite check."""
        sim = self._simulator(n_simulations=10**400)
        assert type(sim.n_simulations) is int
        assert sim.n_simulations == 10**400

    def test_plain_int_oversized_periods_per_year_accepted_as_plain_int(self) -> None:
        """Same deliberate decision as ``n_simulations``: the plain-int branch
        skips the finite check, so a huge plain ``int`` is stored as-is (the
        ``Fraction`` equivalent raises the "at least 1 and finite" ValueError,
        tested above)."""
        sim = self._simulator(periods_per_year=10**400)
        assert type(sim.periods_per_year) is int
        assert sim.periods_per_year == 10**400

    def test_plain_int_oversized_n_jobs_accepted_as_plain_int(self) -> None:
        """Same deliberate decision as ``n_simulations``: the plain-int branch
        skips the finite check, so a huge plain ``int`` is stored as-is (the
        ``Fraction`` equivalent raises the "finite number" ValueError, tested
        above)."""
        sim = self._simulator(n_jobs=10**400)
        assert type(sim.n_jobs) is int
        assert sim.n_jobs == 10**400

    @pytest.mark.parametrize("value", [10**400, -(10**400)])
    def test_plain_int_oversized_confidence_level_raises_range_value_error(
        self, value: int
    ) -> None:
        """``confidence_level`` has no plain-int branch: oversized plain ints
        raise the existing range ``ValueError``, never ``OverflowError``."""
        with pytest.raises(
            ValueError, match=r"invalid confidence_level: the value must be in the range \(0, 1\)"
        ):
            self._simulator(confidence_level=value)

    @pytest.mark.parametrize("value", [10**400, -(10**400)])
    def test_plain_int_oversized_risk_free_rate_raises_finite_value_error(self, value: int) -> None:
        """``risk_free_rate`` has no plain-int branch: oversized plain ints
        raise the existing finite ``ValueError``, never ``OverflowError``."""
        with pytest.raises(ValueError, match="invalid risk_free_rate: the value must be finite"):
            self._simulator(risk_free_rate=value)

    def test_simulator_run_produces_plain_types_in_result(self) -> None:
        """Integration: simulator.run() produces MonteCarloResult with plain types."""
        from datetime import datetime

        import numpy as np
        import pandas as pd

        from quant_trading.backtest.engine import BacktestResult
        from quant_trading.backtest.metrics import calculate_backtest_metrics

        rng = np.random.default_rng(0)
        returns = rng.normal(loc=0.0008, scale=0.01, size=59)
        equity = 100000.0 * np.cumprod(1 + returns)
        equity = np.concatenate([[100000.0], equity])
        equity_series = pd.Series(equity)
        metrics = calculate_backtest_metrics(equity_series)
        result = BacktestResult(
            equity_curve=equity_series,
            trades=pd.DataFrame(),
            positions={},
            metrics=metrics,
            start_date=datetime(2024, 1, 1),
            end_date=datetime(2024, 3, 1),
            initial_capital=100000.0,
            final_value=float(equity_series.iloc[-1]),
            total_return=float(equity_series.iloc[-1] - equity_series.iloc[0]),
            total_return_pct=float((equity_series.iloc[-1] / equity_series.iloc[0] - 1) * 100),
        )

        sim = MonteCarloSimulator(
            n_simulations=cast(int, np.int64(10)),
            confidence_level=cast(float, np.float32(0.95)),
            random_state=42,
            periods_per_year=cast(int, np.int64(252)),
            risk_free_rate=cast(float, np.float32(0.02)),
            n_jobs=cast(int, np.int64(1)),
        )
        mc = sim.run(result, method="bootstrap")

        # MonteCarloResult should have plain types (already tested in its own test class)
        assert type(mc.n_simulations) is int
        assert type(mc.confidence_level) is float
        # The result should be JSON serializable
        import json

        json.dumps(mc.to_dict())  # should not raise


class TestMonteCarloResultToDictPostMutationCoercion:
    """Post-construction mutation of ``MonteCarloResult`` fields is sanitized.

    ``MonteCarloResult.to_dict`` gates every field it reads: ``n_simulations``
    is gated through a plain-``int`` preserving gate, ``confidence_level``
    through the strict local ``_plain``, and the timestamps through ``_iso``.
    A non-list/tuple ``simulations`` serializes as ``[]``, an element without
    a callable ``to_dict`` returning a dict is skipped, and an unusable
    ``original_metrics`` serializes as the default metrics. Numeric strings
    are never parsed, stored fields are never mutated, and range validation
    remains ``__post_init__``/``from_dict``'s job.
    """

    BAD_VALUES = (
        10**400,
        -(10**400),
        Fraction(10**400, 1),
        True,
        False,
        np.bool_(True),
        Decimal(5),
        "100",
        "3.14",
        None,
        [1],
        float("nan"),
        float("inf"),
        -float("inf"),
    )
    FLOAT_FIELDS = ("confidence_level",)
    INT_FIELDS = ("n_simulations",)
    BAD_INT_VALUES = (
        10**400,
        -(10**400),
        Fraction(10**400, 1),
        True,
        False,
        np.bool_(True),
        Decimal(5),
        "5",
        None,
        [1],
        5.5,
        -2.5,
        Fraction(11, 2),
        np.float64(5.5),
        float("nan"),
        float("inf"),
    )
    GOOD_INT_VALUES = (
        (5, 5),
        (0, 0),
        (np.int64(7), 7),
        (np.int32(3), 3),
        (np.uint64(9), 9),
        (5.0, 5),
        (np.float64(5.0), 5),
        (Fraction(5, 1), 5),
        (-3, -3),
    )
    FINITE_VALUES = (
        (100, 100.0),
        (150.0, 150.0),
        (np.float64(2.5), 2.5),
        (np.int64(7), 7.0),
        (Fraction(3, 2), 1.5),
    )

    @staticmethod
    def _make() -> MonteCarloResult:
        sims = [BacktestMetrics(total_return_pct=r) for r in (-5.0, 2.0, 10.0)]
        return MonteCarloResult(
            simulations=sims,
            original_metrics=BacktestMetrics(),
            n_simulations=3,
            confidence_level=0.95,
            start_time=datetime(2024, 1, 1),
            end_time=datetime(2024, 1, 2),
        )

    @pytest.mark.parametrize("field", FLOAT_FIELDS)
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_float_field_unusable_serializes_zero(self, field: str, bad: object) -> None:
        """A mutated unusable float field serializes as plain ``0.0``."""
        mc = self._make()
        setattr(mc, field, bad)
        data = mc.to_dict()
        assert getattr(mc, field) is bad
        assert data[field] == 0.0
        assert type(data[field]) is float
        json.dumps(data)

    @pytest.mark.parametrize("field", INT_FIELDS)
    @pytest.mark.parametrize("bad", BAD_INT_VALUES)
    def test_int_field_unusable_serializes_zero_int(self, field: str, bad: object) -> None:
        """A mutated unusable int field serializes as plain ``0``."""
        mc = self._make()
        setattr(mc, field, bad)
        data = mc.to_dict()
        assert getattr(mc, field) is bad
        assert data[field] == 0
        assert type(data[field]) is int
        json.dumps(data)

    @pytest.mark.parametrize("field", FLOAT_FIELDS)
    @pytest.mark.parametrize("mutated,expected_value", FINITE_VALUES)
    def test_float_field_finite_serializes_plain_float(
        self, field: str, mutated: object, expected_value: float
    ) -> None:
        """A finite mutated float field serializes as a plain ``float``."""
        mc = self._make()
        setattr(mc, field, mutated)
        data = mc.to_dict()
        assert getattr(mc, field) is mutated
        assert data[field] == expected_value
        assert type(data[field]) is float
        json.dumps(data)

    @pytest.mark.parametrize("field", INT_FIELDS)
    @pytest.mark.parametrize("mutated,expected_value", GOOD_INT_VALUES)
    def test_int_field_integral_serializes_plain_int(
        self, field: str, mutated: object, expected_value: int
    ) -> None:
        """A finite integral mutated int field serializes as a plain ``int``."""
        mc = self._make()
        setattr(mc, field, mutated)
        data = mc.to_dict()
        assert getattr(mc, field) is mutated
        assert data[field] == expected_value
        assert type(data[field]) is int
        json.dumps(data)

    def test_timestamp_non_datetime_serializes_none(self) -> None:
        """A mutated non-datetime timestamp serializes as ``None``."""
        mc = self._make()
        mc.start_time = "2024-01-01"  # type: ignore[assignment]
        mc.end_time = Decimal(5)  # type: ignore[assignment]
        data = mc.to_dict()
        assert data["start_time"] is None
        assert data["end_time"] is None
        json.dumps(data)

    def test_constructed_state_serializes_correctly(self) -> None:
        """A freshly constructed result serializes with correct structure."""
        mc = self._make()
        data = mc.to_dict()
        assert len(data["simulations"]) == 3
        assert data["original_metrics"] is not None
        assert data["n_simulations"] == 3
        assert data["confidence_level"] == 0.95
        assert data["start_time"] == "2024-01-01T00:00:00"
        assert data["end_time"] == "2024-01-02T00:00:00"
        json.dumps(data)

    def test_round_trip_constructed(self) -> None:
        """A constructed result round-trips through from_dict/to_dict."""
        mc = self._make()
        data = mc.to_dict()
        restored = MonteCarloResult.from_dict(data)
        restored_data = restored.to_dict()
        assert restored_data["n_simulations"] == data["n_simulations"]
        assert restored_data["confidence_level"] == data["confidence_level"]
        assert len(restored_data["simulations"]) == len(data["simulations"])
        json.dumps(restored_data)

    def test_all_bad_mutation_round_trip_stabilizes_on_cycle_2(self) -> None:
        """Mutating all gated fields to bad values stabilizes on the second cycle.

        Note: ``n_simulations`` must be valid (>=0) and ``confidence_level``
        must be in (0, 1) for ``from_dict`` to succeed. The mutated bad
        ``confidence_level`` serializes as 0.0, which ``from_dict`` rejects.
        So we test round-trip with valid values that differ from defaults.
        Timestamps mutated to bad values serialize as ``None``, which
        ``from_dict`` converts to epoch, so the second cycle has epoch timestamps.
        The round-trip stabilizes with epoch timestamps (not ``None``).
        """
        mc = self._make()
        mc.confidence_level = 0.99
        mc.n_simulations = 7
        mc.start_time = "2024-01-01"  # type: ignore[assignment]
        mc.end_time = Decimal(5)  # type: ignore[assignment]
        data1 = mc.to_dict()
        assert data1["start_time"] is None
        assert data1["end_time"] is None
        restored = MonteCarloResult.from_dict(data1)
        data2 = restored.to_dict()
        # Second cycle: from_dict converts None timestamps to epoch
        assert data2["n_simulations"] == 7
        assert data2["confidence_level"] == 0.99
        assert data2["start_time"] == "1970-01-01T00:00:00"
        assert data2["end_time"] == "1970-01-01T00:00:00"
        # Third cycle should be identical to second (stabilized)
        restored2 = MonteCarloResult.from_dict(data2)
        data3 = restored2.to_dict()
        assert data3 == data2
        # Second cycle: from_dict converts None timestamps to epoch
        assert data2["start_time"] == "1970-01-01T00:00:00"
        assert data2["end_time"] == "1970-01-01T00:00:00"


class TestMonteCarloResultDurationSecondsCoercion:
    """The ``duration_seconds`` property sanitizes mutated times instead of leaking.

    ``MonteCarloResult.duration_seconds`` reads ``start_time``/``end_time``
    via ``getattr`` and only subtracts when both are ``datetime``
    instances (including ``pd.Timestamp``): a plain ``float`` seconds
    value is returned (negative durations preserved exactly). A
    missing/deleted attribute, ``None``, a non-``datetime`` mutated value
    (a mutated ISO string is *not* parsed), an aware/naive mismatch, or
    a ``NaT`` falls back to plain ``0.0``. Stored fields are never mutated.
    """

    def _make(self) -> MonteCarloResult:
        return MonteCarloResult(
            simulations=[],
            original_metrics=BacktestMetrics(),
            n_simulations=0,
            confidence_level=0.95,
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
    def test_mutated_non_datetime_returns_zero(self, field_name: str, value: object) -> None:
        mc = self._make()
        setattr(mc, field_name, value)
        assert mc.duration_seconds == 0.0
        assert type(mc.duration_seconds) is float
        # Stored value is never mutated or coerced in place.
        assert getattr(mc, field_name) is value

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
        mc = self._make()
        mc.start_time = start_time  # type: ignore[assignment]
        mc.end_time = end_time  # type: ignore[assignment]
        assert mc.duration_seconds == expected
        assert type(mc.duration_seconds) is float

    @pytest.mark.parametrize(
        "start_time,end_time",
        [
            (datetime(2024, 1, 1), datetime(2024, 1, 2, tzinfo=timezone.utc)),
            (datetime(2024, 1, 1, tzinfo=timezone.utc), datetime(2024, 1, 2)),
        ],
    )
    def test_aware_naive_mismatch_returns_zero(
        self, start_time: datetime, end_time: datetime
    ) -> None:
        mc = self._make()
        mc.start_time = start_time
        mc.end_time = end_time
        assert mc.duration_seconds == 0.0
        assert type(mc.duration_seconds) is float
        assert mc.start_time is start_time
        assert mc.end_time is end_time

    @pytest.mark.parametrize("field_name", ["start_time", "end_time"])
    def test_deleted_time_attribute_returns_zero(self, field_name: str) -> None:
        mc = self._make()
        delattr(mc, field_name)
        assert mc.duration_seconds == 0.0
        assert type(mc.duration_seconds) is float


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])
