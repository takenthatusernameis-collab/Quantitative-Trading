"""Offline market regime analysis example using synthetic data.

Runs a single moving-average crossover backtest against deterministic
synthetic price data, then classifies the resulting equity curve into
market regimes (bull/bear/sideways x low/high volatility). Needs no
network access and produces the same output on every run.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


from datetime import datetime, timedelta

from quant_trading.backtest import analyze_regimes
from quant_trading.backtest.engine import run_backtest
from quant_trading.config.settings import BacktestConfig
from quant_trading.data.providers import DataManager
from quant_trading.data.synthetic import create_synthetic_provider
from quant_trading.strategies.examples import MovingAverageCrossover


def _print_summary(name: str, result) -> None:
    print(f"\n{'=' * 60}")
    print(f"Results for: {name}")
    print(f"{'=' * 60}")
    print(f"Initial Capital: ${result.initial_capital:,.2f}")
    print(f"Final Value:     ${result.final_value:,.2f}")
    print(f"Total Return:    ${result.total_return:,.2f} " f"({result.total_return_pct:.2f}%)")
    print(f"Total Trades:    {result.metrics.num_trades}")
    print(f"Sharpe Ratio:    {result.metrics.sharpe_ratio:.2f}")
    print(f"Max Drawdown:    {result.metrics.max_drawdown_pct:.2f}%")


def _print_regime_analysis(analysis) -> None:
    summary = analysis.summary()
    print(f"\n{'=' * 60}")
    print("Market Regime Analysis")
    print(f"{'=' * 60}")
    print(f"Current Regime:   {summary['current_regime']}")
    print(f"Total Volatility: {summary['total_volatility']:.4f}")
    print(f"Total Return:     {summary['total_return_pct']:.2f}%")
    print(f"Regime Segments:  {summary['n_segments']}")
    print(f"Periods per Year: {summary['periods_per_year']}")
    if summary["n_segments"] > 0:
        print(f"\n{'Regime':<22} {'Start':<12} {'End':<12} {'Vol':>8} {'Ret %':>8}")
        print(f"{'-' * 62}")
        for seg in analysis.segments:
            print(
                f"{seg.regime.value:<22} {str(seg.start)[:10]:<12} {str(seg.end)[:10]:<12} "
                f"{seg.volatility:>8.4f} {seg.return_pct:>8.2f}"
            )


def main() -> None:
    symbols = ["AAPL"]
    end_date = datetime(2024, 1, 1)
    start_date = end_date - timedelta(days=120)

    provider = create_synthetic_provider(symbols, days=120, seed=42, end_date=end_date)
    data_manager = DataManager([provider])

    config = BacktestConfig(
        initial_capital=100000.0,
        commission=0.001,
        slippage=0.0005,
    )

    strategy = MovingAverageCrossover(fast_period=10, slow_period=30, name="MA_Crossover_10_30")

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

    _print_summary(strategy.name, result)

    analysis = analyze_regimes(result, window=20)
    _print_regime_analysis(analysis)


if __name__ == "__main__":
    main()
