"""Walk-forward optimization example using synthetic data.

This script demonstrates the walk-forward optimization module on a
MovingAverageCrossover strategy using deterministic synthetic data (seed=42),
so it needs no network access and produces the same output on every run.

It prints:
  * the walk-forward windows configuration,
  * per-window train/test results (best params, Sharpe, return),
  * a summary with average out-of-sample Sharpe / return and combined test result.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from datetime import datetime, timedelta

from quant_trading.config.settings import BacktestConfig
from quant_trading.data.providers import DataManager
from quant_trading.data.synthetic import create_synthetic_provider
from quant_trading.optimization import (
    ParameterGrid,
    ParameterSpace,
    WalkForwardOptimizer,
    maximize_sharpe,
)
from quant_trading.optimization.walk_forward import WalkForwardResult
from quant_trading.strategies.examples import MovingAverageCrossover


def _print_section(title: str) -> None:
    print(f"\n{'=' * 60}")
    print(title)
    print("=" * 60)


def _print_window_results(wf_result: WalkForwardResult) -> None:
    """Print per-window train/test results.

    Args:
        wf_result: WalkForwardResult object containing window results.

    Examples:
        >>> from quant_trading.optimization.walk_forward import WalkForwardResult
        >>> result = WalkForwardResult(windows=[], anchored=True)
        >>> _print_window_results(result)  # doctest: +SKIP
        Per-Window Results:
        No valid windows.
    """
    df = wf_result.to_dataframe()
    if df.empty:
        print("No valid windows.")
        return

    print("\nPer-Window Results:")
    print(
        f"{'Window':<8} {'Train Start':<12} {'Train End':<12} {'Test Start':<12} {'Test End':<12} "
        f"{'Fast':>5} {'Slow':>5} {'Train Sharpe':>12} {'Test Sharpe':>12} {'Train Ret%':>12} {'Test Ret%':>12}"
    )
    print("-" * 130)
    for _, row in df.iterrows():
        train_start = str(row["train_start"])[:10] if row["train_start"] else "N/A"
        train_end = str(row["train_end"])[:10] if row["train_end"] else "N/A"
        test_start = str(row["test_start"])[:10] if row["test_start"] else "N/A"
        test_end = str(row["test_end"])[:10] if row["test_end"] else "N/A"
        fast = int(row.get("param_fast_period", 0)) if row.get("param_fast_period") else "N/A"
        slow = int(row.get("param_slow_period", 0)) if row.get("param_slow_period") else "N/A"
        train_sharpe = f"{row['train_sharpe']:.4f}" if row["train_sharpe"] is not None else "N/A"
        test_sharpe = f"{row['test_sharpe']:.4f}" if row["test_sharpe"] is not None else "N/A"
        train_ret = (
            f"{row['train_return_pct']:.2f}" if row["train_return_pct"] is not None else "N/A"
        )
        test_ret = f"{row['test_return_pct']:.2f}" if row["test_return_pct"] is not None else "N/A"
        print(
            f"{int(row['window']):<8} {train_start:<12} {train_end:<12} {test_start:<12} {test_end:<12} "
            f"{fast!s:>5} {slow!s:>5} {train_sharpe:>12} {test_sharpe:>12} {train_ret:>12} {test_ret:>12}"
        )


def _print_summary(wf_result: WalkForwardResult) -> None:
    """Print walk-forward summary statistics.

    Args:
        wf_result: WalkForwardResult object containing window results.

    Examples:
        >>> from quant_trading.optimization.walk_forward import WalkForwardResult
        >>> result = WalkForwardResult(windows=[], anchored=True)
        >>> _print_summary(result)  # doctest: +SKIP
        ============================================================
        Walk-Forward Summary
        ============================================================
        Number of Windows:     0
        Anchored (Expanding):  True
        Average Test Sharpe:   0.0000
        Average Test Return:   0.00%
        Average Test Max DD:   0.00%
        Win Rate (windows):    0.00%
    """
    summary = wf_result.summary()

    _print_section("Walk-Forward Summary")
    print(f"Number of Windows:     {summary['n_windows']}")
    print(f"Anchored (Expanding):  {wf_result.anchored}")
    print(f"Average Test Sharpe:   {summary['avg_test_sharpe']:.4f}")
    print(f"Average Test Return:   {summary['avg_test_return_pct']:.2f}%")
    print(f"Average Test Max DD:   {summary['avg_test_max_dd_pct']:.2f}%")
    print(f"Win Rate (windows):    {summary['win_rate_windows']:.2%}")
    if summary["combined_test_return_pct"] is not None:
        print(f"Combined Test Return:  {summary['combined_test_return_pct']:.2f}%")
    if summary["combined_test_sharpe"] is not None:
        print(f"Combined Test Sharpe:  {summary['combined_test_sharpe']:.4f}")


def main() -> None:
    """Run walk-forward optimization against synthetic data.

    Examples:
        >>> main()  # doctest: +SKIP
        ============================================================
        Walk-Forward Optimization: Moving Average Crossover
        ============================================================
        ...
        Example script completed.
    """
    symbols = ["AAPL", "MSFT", "GOOGL"]
    end_date = datetime(2024, 12, 31)
    start_date = end_date - timedelta(days=365)

    # Create synthetic data provider (deterministic, no network)
    provider = create_synthetic_provider(symbols, days=365, seed=42, end_date=end_date)
    data_manager = DataManager([provider])

    config = BacktestConfig(
        initial_capital=100000.0,
        commission=0.001,
        slippage=0.0005,
    )

    _print_section("Walk-Forward Optimization: Moving Average Crossover")
    print(f"Symbols: {symbols}")
    print(f"Period:  {start_date.date()} to {end_date.date()}")
    print(
        f"Config:  Capital=${config.initial_capital:,.0f}, Commission={config.commission:.3%}, Slippage={config.slippage:.4%}"
    )

    # Define parameter grid for optimization (same as run_optimization.py)
    param_grid = ParameterGrid()
    param_grid.add(
        ParameterSpace(
            name="fast_period",
            min_val=5,
            max_val=20,
            step=5,
            param_type=int,
        )
    )
    param_grid.add(
        ParameterSpace(
            name="slow_period",
            min_val=20,
            max_val=50,
            step=5,
            param_type=int,
        )
    )
    # Add validator to ensure fast < slow
    param_grid.set_validator(lambda p: p["fast_period"] < p["slow_period"])

    print(
        "\nParameter Grid: fast_period ∈ [5, 10, 15, 20], slow_period ∈ [20, 25, 30, 35, 40, 45, 50]"
    )
    print("Constraint:     fast_period < slow_period")

    # Walk-forward optimizer with 4 windows, 60% training, anchored (expanding)
    wf_optimizer = WalkForwardOptimizer(
        strategy_cls=MovingAverageCrossover,
        param_grid=param_grid,
        objective=maximize_sharpe,
        symbols=symbols,
        start=start_date,
        end=end_date,
        initial_capital=config.initial_capital,
        commission=config.commission,
        slippage=config.slippage,
        interval="1d",
        data_manager=data_manager,
        config=config,
        n_windows=4,
        train_size=0.6,
        optimizer="grid",  # Use grid search within each window
        verbose=True,
    )

    wf_result = wf_optimizer.run()

    _print_window_results(wf_result)
    _print_summary(wf_result)

    print("\nExample script completed.")


if __name__ == "__main__":
    main()
