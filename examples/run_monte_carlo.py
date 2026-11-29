"""Offline Monte Carlo simulation example using synthetic data.

Demonstrates the Monte Carlo simulation module on a backtested strategy,
running both the bootstrap (non-parametric resampling) and parametric
(normal-distribution sampling) methods against deterministic synthetic data,
so it needs no network access and produces the same output on every run.

It prints:

  * the base backtest summary,
  * per-method Monte Carlo results: probability of profit, confidence
    intervals for total return / max drawdown / Sharpe ratio, and expected
    shortfall,
  * a combined summary table comparing the two methods.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from datetime import datetime, timedelta

from quant_trading.backtest.engine import run_backtest
from quant_trading.config.settings import BacktestConfig
from quant_trading.data.providers import DataManager
from quant_trading.data.synthetic import create_synthetic_provider
from quant_trading.monte_carlo import MonteCarloResult, run_monte_carlo
from quant_trading.strategies.examples import MovingAverageCrossover

N_SIMULATIONS = 200
RANDOM_STATE = 42


def _print_section(title: str) -> None:
    print(f"\n{'=' * 60}")
    print(title)
    print("=" * 60)


def _print_backtest_summary(result) -> None:
    print(f"Initial Capital: ${result.initial_capital:,.2f}")
    print(f"Final Value:     ${result.final_value:,.2f}")
    print(f"Total Return:    ${result.total_return:,.2f} ({result.total_return_pct:.2f}%)")
    print(f"Total Trades:    {result.metrics.num_trades}")
    print(f"Win Rate:        {result.metrics.win_rate:.2%}")
    print(f"Sharpe Ratio:    {result.metrics.sharpe_ratio:.4f}")
    print(f"Max Drawdown:    {result.metrics.max_drawdown_pct:.2f}%")
    print(f"Profit Factor:   {result.metrics.profit_factor:.2f}")


def _print_monte_carlo_summary(label: str, mc: MonteCarloResult) -> None:
    summary = mc.summary()
    print(f"Method:          {label}")
    print(f"Simulations:     {summary['n_simulations']}")
    print(f"Confidence:      {summary['confidence_level']:.0%}")
    print(f"Prob of Profit:  {summary['probability_of_profit']:.2%}")
    print(f"Mean Return%:    {summary['total_return_pct_mean']:.2f}%")
    print(f"Mean Max DD%:    {summary['max_drawdown_pct_mean']:.2f}%")
    print(f"Mean Sharpe:     {summary['sharpe_ratio_mean']:.4f}")
    lower, upper = mc.get_confidence_interval("total_return_pct")
    print(f"95% CI Return%:  [{lower:.2f}%, {upper:.2f}%]")
    lower, upper = mc.get_confidence_interval("max_drawdown_pct")
    print(f"95% CI Max DD%:  [{lower:.2f}%, {upper:.2f}%]")
    lower, upper = mc.get_confidence_interval("sharpe_ratio")
    print(f"95% CI Sharpe:   [{lower:.4f}, {upper:.4f}]")
    es = mc.expected_shortfall("total_return_pct", confidence=0.95)
    print(f"Expected Shortfall (95%): {es:.2f}%")


def main() -> None:
    """Run a backtest and Monte Carlo simulations against synthetic data.

    Examples:

        >>> from quant_trading.monte_carlo import run_monte_carlo
        >>> mc = run_monte_carlo(result, n_simulations=200, method="bootstrap", random_state=42)
        >>> summary = mc.summary()
        >>> summary["n_simulations"]
        200
    """
    symbols = ["AAPL", "MSFT", "GOOGL", "AMZN", "META"]
    end_date = datetime.now()
    start_date = end_date - timedelta(days=365)

    provider = create_synthetic_provider(symbols, days=365, seed=42)
    data_manager = DataManager([provider])

    config = BacktestConfig(
        initial_capital=100000.0,
        commission=0.001,
        slippage=0.0005,
    )

    strategy = MovingAverageCrossover(fast_period=10, slow_period=30, name="MA_10_30")

    _print_section("Backtest (MA Crossover, synthetic data)")
    result = run_backtest(
        strategy=strategy,
        symbols=symbols,
        start=start_date,
        end=end_date,
        initial_capital=config.initial_capital,
        commission=config.commission,
        slippage=config.slippage,
        interval="1d",
        data_manager=data_manager,
        periods_per_year=config.periods_per_year,
    )
    _print_backtest_summary(result)

    _print_section("Monte Carlo Simulation")
    results: dict[str, MonteCarloResult] = {}
    for method in ("bootstrap", "parametric"):
        _print_section(f"Monte Carlo: {method}")
        mc = run_monte_carlo(
            result,
            n_simulations=N_SIMULATIONS,
            method=method,
            random_state=RANDOM_STATE,
            periods_per_year=config.periods_per_year,
        )
        results[method] = mc
        _print_monte_carlo_summary(method, mc)

    _print_section("Summary Table")
    print(f"{'Metric':<28} {'Bootstrap':>14} {'Parametric':>14}")
    print("-" * 58)
    rows = [
        ("Probability of Profit", "probability_of_profit", "{:.2%}"),
        ("Mean Total Return %", "total_return_pct_mean", "{:.2f}%"),
        ("Mean Max Drawdown %", "max_drawdown_pct_mean", "{:.2f}%"),
        ("Mean Sharpe Ratio", "sharpe_ratio_mean", "{:.4f}"),
    ]
    for label, key, fmt in rows:
        bootstrap_value = results["bootstrap"].summary()[key]
        parametric_value = results["parametric"].summary()[key]
        print(f"{label:<28} {fmt.format(bootstrap_value):>14} {fmt.format(parametric_value):>14}")

    print("\nExample script completed.")


if __name__ == "__main__":
    main()
