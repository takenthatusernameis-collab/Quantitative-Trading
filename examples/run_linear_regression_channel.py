"""Offline Linear Regression Channel backtest example using synthetic data.

Runs the ``LinearRegressionChannelStrategy`` against deterministic synthetic
price data, so it needs no network access and produces the same output on
every run.

Linear Regression Channel fits a linear regression line to closing prices over
a lookback period and constructs upper/lower channels at a specified number of
standard deviations. It generates buy signals on pullbacks to the lower channel
in an uptrend (positive slope) and sell signals on rallies to the upper
channel in a downtrend (negative slope).

Note: This strategy is designed for trending markets with pullbacks. The
synthetic data used here is a random walk, which may not produce the specific
trend-with-pullback conditions required for signals. As a result, this example
may show zero trades, demonstrating the strategy's selectivity.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


from datetime import datetime, timedelta

from quant_trading.backtest.engine import BacktestEngine
from quant_trading.config.settings import BacktestConfig
from quant_trading.data.providers import DataManager
from quant_trading.data.synthetic import create_synthetic_provider
from quant_trading.strategies.examples import LinearRegressionChannelStrategy


def _print_summary(name: str, result) -> None:
    print(f"\n{'=' * 60}")
    print(f"Results for: {name}")
    print(f"{'=' * 60}")
    print(f"Initial Capital: ${result.initial_capital:,.2f}")
    print(f"Final Value:     ${result.final_value:,.2f}")
    print(f"Total Return:    ${result.total_return:,.2f} ({result.total_return_pct:.2f}%)")
    print(f"Total Trades:    {result.metrics.num_trades}")
    print(f"Win Rate:        {result.metrics.win_rate:.2%}")
    print(f"Sharpe Ratio:    {result.metrics.sharpe_ratio:.2f}")
    print(f"Max Drawdown:    {result.metrics.max_drawdown_pct:.2f}%")
    print(f"Profit Factor:   {result.metrics.profit_factor:.2f}")


def main() -> None:
    symbols = ["AAPL", "MSFT", "GOOGL", "AMZN", "META"]

    end_date = datetime(2024, 1, 1)
    start_date = end_date - timedelta(days=365)

    provider = create_synthetic_provider(symbols, days=365, seed=42, end_date=end_date)
    data_manager = DataManager([provider])

    config = BacktestConfig(
        initial_capital=100000.0,
        commission=0.001,
        slippage=0.0005,
    )

    strategy = LinearRegressionChannelStrategy(period=20, num_std=2.0, name="LRC_20_2")

    engine = BacktestEngine(config=config, data_manager=data_manager)
    engine.add_strategy(strategy)
    result = engine.run(symbols, start_date, end_date, "1d")
    _print_summary(strategy.name, result)


if __name__ == "__main__":
    main()
