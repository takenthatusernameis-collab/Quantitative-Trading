"""CLI entry point for running backtests with configurable data providers.

Additional feature:
  --strategy-config: Specify a YAML file containing strategy configuration
                     (type, name, parameters) to create the strategy.
                     This overrides the --strategy argument and individual
                     strategy parameters.
"""

import argparse
import inspect
import math
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


from quant_trading.backtest.engine import run_backtest
from quant_trading.backtest.report import (
    ReportConfig,
    generate_comparison_report,
    generate_html_report,
)
from quant_trading.config.settings import Config
from quant_trading.data.yfinance_provider import AlphaVantageProvider
from quant_trading.monte_carlo import run_monte_carlo
from quant_trading.optimization import (
    BayesianOptimizer,
    GridSearch,
    ParameterGrid,
    ParameterSpace,
    RandomSearch,
    WalkForwardOptimizer,
    maximize_calmar,
    maximize_profit_factor,
    maximize_sharpe,
    maximize_sortino,
    maximize_total_return,
    maximize_win_rate,
    minimize_max_drawdown,
)
from quant_trading.optimization.sensitivity import (
    SensitivityConfig,
    generate_sensitivity_report_html,
    prepare_sensitivity_data,
)
from quant_trading.portfolio.mean_variance import MeanVarianceOptimizer
from quant_trading.strategies import (
    create_strategy as factory_create_strategy,
)
from quant_trading.strategies import (
    get_registry,
    get_strategy,
)
from quant_trading.strategies import (
    list_strategies as factory_list_strategies,
)

try:
    from quant_trading import __version__
except (ImportError, AttributeError):
    __version__ = "0.1.0"


def _fmt(val: float | None, fmt: str) -> str:
    """Format a value with a format specifier, handling None as N/A.

    Args:
        val: Value to format, or ``None`` to render as ``N/A``.
        fmt: Format specifier applied to ``val`` (e.g. ``">10.2f"``).

    Examples:
        >>> _fmt(3.14159, ">7.2f")
        '   3.14'
        >>> _fmt(None, ">7.2f")
        '    N/A'
    """
    if val is None:
        return "N/A".rjust(len(fmt) + 2)
    return f"{val:{fmt}}"


# Built-in strategy keys for argparse choices (preserves existing behavior)
BUILTIN_STRATEGY_KEYS = [
    "anchored_vwap",
    "ma",
    "ma_envelope",
    "rsi",
    "bb",
    "bbpct",
    "bbw",
    "macd",
    "macd_hist",
    "supertrend",
    "trix",
    "donchian",
    "lrc",
    "aroon",
    "keltner",
    "stoch",
    "stochrsi",
    "ichimoku",
    "kama",
    "klinger",
    "kst",
    "hma",
    "sar",
    "vwap",
    "vwap_bands",
    "vwma",
    "vwma_envelope",
    "vortex",
    "vroc",
    "vpt",
    "chop",
    "coppock",
    "nvi",
    "pvi",
    "ao",
    "vol",
    "ppo",
    "pvo",
    "cho",
    "cvi",
    "cmo",
    "connors_rsi",
    "ema",
    "dpo",
    "smi",
    "eom",
    "momentum",
    "adl",
    "adx",
    "atr",
    "cci",
    "williamsr",
    "obv",
    "cmf",
    "elder_ray",
    "roc",
    "force_index",
    "mfi",
    "ultimate_oscillator",
    "fisher",
    "tsi",
    "rvi",
    "chande_kroll",
    "ker",
]

PROVIDERS = {
    "yfinance": ("YFinanceProvider", "Yahoo Finance (requires network)"),
    "alphavantage": ("AlphaVantageProvider", "Alpha Vantage (requires API key)"),
    "polygon": ("PolygonProvider", "Polygon.io (requires API key)"),
    "finnhub": ("FinnhubProvider", "Finnhub (requires API key)"),
    "tiingo": ("TiingoProvider", "Tiingo (requires API key)"),
    "synthetic": ("SyntheticDataProvider", "Synthetic data generator (offline, deterministic)"),
}

# Trading periods per year for each supported bar frequency. Used to
# annualize return, volatility, Sharpe, Sortino and Calmar metrics.
INTERVAL_PERIODS_PER_YEAR = {
    "1d": 252,
    "d": 252,
    "day": 252,
    "daily": 252,
    "1w": 52,
    "1wk": 52,
    "w": 52,
    "wk": 52,
    "week": 52,
    "weekly": 52,
    "weekly_adjusted": 52,
    "1wa": 52,
    "1mo": 12,
    "mo": 12,
    "month": 12,
    "monthly": 12,
    "monthly_adjusted": 12,
    "1ma": 12,
}

# Minutes in a standard US equity trading session (6.5 hours), used to
# annualize intraday intervals.
MINUTES_PER_TRADING_DAY = 390

# Every interval alias the Alpha Vantage provider accepts, so the CLI does not
# reject values the README documents as valid (e.g. ``monthly_adjusted``,
# ``quote``, ``fx_daily``, ``crypto_daily``, ``sector``, ``sma``). Non-bar
# intervals (quotes, market status, technical indicators, sector performance)
# have no annualization meaning and fall back to the default 252 periods per
# year. The set is derived from ``AlphaVantageProvider`` so it stays in sync
# with the provider instead of drifting out of date.
ALPHAVANTAGE_INTERVALS: frozenset[str] = frozenset(
    {
        *AlphaVantageProvider.INTRADAY_INTERVALS,
        *AlphaVantageProvider.WEEKLY_INTERVALS,
        *AlphaVantageProvider.MONTHLY_INTERVALS,
        "1wa",
        "weekly_adjusted",
        "1ma",
        "monthly_adjusted",
        *AlphaVantageProvider.QUOTE_INTERVALS,
        *AlphaVantageProvider.MARKET_STATUS_INTERVALS,
        *AlphaVantageProvider.FX_DAILY_INTERVALS,
        *AlphaVantageProvider.FX_INTRADAY_INTERVALS,
        *AlphaVantageProvider.CRYPTO_INTERVALS,
        *AlphaVantageProvider.DIGITAL_CURRENCY_INTERVALS,
        *AlphaVantageProvider.CURRENCY_EXCHANGE_RATE_INTERVALS,
        *AlphaVantageProvider.SYMBOL_SEARCH_INTERVALS,
        *AlphaVantageProvider.TECHNICAL_INDICATORS,
        *AlphaVantageProvider.SECTOR_INTERVALS,
        *AlphaVantageProvider.COMMODITIES_INTERVALS,
        *AlphaVantageProvider.GOLD_INTERVALS,
        *getattr(AlphaVantageProvider, "ECONOMIC_INDICATORS", set()),
    }
)


def resolve_periods_per_year(interval: str, override: int | None = None) -> int:
    """Resolve the number of trading periods per year for a data interval.

    Args:
        interval: Data interval string (e.g. ``"1d"``, ``"1wk"``, ``"5m"``).
        override: Explicit value that takes precedence when not ``None``.

    Returns:
        Number of periods per year to use for annualization. Falls back to
        252 (daily) for unrecognized intervals.

    Examples:
        >>> resolve_periods_per_year("1d")
        252
        >>> resolve_periods_per_year("1wk")
        52
        >>> resolve_periods_per_year("1d", override=12)
        12

    """
    if override is not None:
        return override

    key = (interval or "").strip().lower()
    if key in INTERVAL_PERIODS_PER_YEAR:
        return INTERVAL_PERIODS_PER_YEAR[key]

    match = re.fullmatch(r"(\d+)\s*(m|min|mins|minute|minutes)", key)
    if match:
        minutes = int(match.group(1))
        if minutes > 0:
            return max(1, MINUTES_PER_TRADING_DAY * 252 // minutes)

    match = re.fullmatch(r"(\d+)\s*(h|hr|hrs|hour|hours)", key)
    if match:
        hours = int(match.group(1))
        if hours > 0:
            return max(1, MINUTES_PER_TRADING_DAY * 252 // (hours * 60))

    return 252


OBJECTIVES = {
    "sharpe": maximize_sharpe,
    "sortino": maximize_sortino,
    "return": maximize_total_return,
    "calmar": maximize_calmar,
    "drawdown": minimize_max_drawdown,
    "profit_factor": maximize_profit_factor,
    "win_rate": maximize_win_rate,
}

OPTIMIZERS = {
    "grid": GridSearch,
    "random": RandomSearch,
    "bayesian": BayesianOptimizer,
}

# Default values for CLI arguments (matching the argparser defaults)
CLI_ARG_DEFAULTS = {
    "fast_period": 10,
    "slow_period": 30,
    "ema_fast_period": 12,
    "ema_slow_period": 26,
    "rsi_period": 14,
    "rsi_oversold": 30,
    "rsi_overbought": 70,
    "bb_period": 20,
    "bb_std": 2.0,
    "macd_fast": 12,
    "macd_slow": 26,
    "macd_signal": 9,
    "macd_zero_line": False,
    "st_period": 10,
    "st_multiplier": 3.0,
    "dc_period": 20,
    "dc_exit_period": None,
    "aroon_period": 25,
    "kc_ema_period": 20,
    "kc_atr_period": 10,
    "kc_multiplier": 2.0,
    "kc_use_middle_cross": False,
    "atr_period": 14,
    "atr_multiplier": 2.0,
    "stoch_k_period": 14,
    "stoch_d_period": 3,
    "stoch_oversold": 20,
    "stoch_overbought": 80,
    "stoch_use_midline": False,
    "tenkan_period": 9,
    "kijun_period": 26,
    "senkou_b_period": 52,
    "sar_step": 0.02,
    "sar_max_step": 0.20,
    "adx_period": 14,
    "adx_threshold": 25.0,
    "chop_period": 14,
    "chop_low_threshold": 38.2,
    "chop_high_threshold": 61.8,
    "kama_period": 10,
    "kama_fast_period": 2,
    "kama_slow_period": 30,
    "ker_period": 20,
    "vwap_bands_period": 20,
    "vwap_bands_std_dev": 2.0,
    "vwma_env_period": 20,
    "vwma_env_percentage": 2.5,
}


def _is_supported_interval(interval: str | None) -> bool:
    """Return whether ``interval`` is a recognized annualization interval."""
    key = (interval or "").strip().lower()
    if key in INTERVAL_PERIODS_PER_YEAR:
        return True
    if key in ALPHAVANTAGE_INTERVALS:
        return True
    minutes_match = re.fullmatch(r"(\d+)\s*(m|min|mins|minute|minutes)", key)
    if minutes_match:
        return int(minutes_match.group(1)) > 0
    hours_match = re.fullmatch(r"(\d+)\s*(h|hr|hrs|hour|hours)", key)
    if hours_match:
        return int(hours_match.group(1)) > 0
    return False


class _RecordExplicit(argparse.Action):
    """Store an option value and record that the option was supplied.

    argparse cannot distinguish an explicitly passed value from a default when
    both share the same destination. The EMA strategy needs that distinction to
    implement dedicated-flag precedence without silently ignoring an explicit
    ``--fast-period``/``--slow-period`` pair.
    """

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: Any,
        option_string: str | None = None,
    ) -> None:
        setattr(namespace, self.dest, values)
        setattr(namespace, f"_explicit_{self.dest}", True)


def _create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run backtests with the Quantitative Trading framework",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"quant-trading {__version__}",
    )
    parser.add_argument(
        "--list-strategies",
        action="store_true",
        help="List available strategies and exit",
    )
    parser.add_argument(
        "--list-providers",
        action="store_true",
        help="List available data providers and exit",
    )
    parser.add_argument(
        "--list-objectives",
        action="store_true",
        help="List available optimization objectives and exit",
    )
    parser.add_argument(
        "--list-strategy-params",
        type=str,
        metavar="STRATEGY_KEY",
        help="Show detailed parameter information for a specific strategy and exit",
    )
    parser.add_argument(
        "--init-config",
        type=str,
        metavar="PATH",
        help="Generate a default config YAML file at PATH and exit",
    )
    parser.add_argument(
        "--validate-config",
        type=str,
        metavar="PATH",
        help="Validate a config YAML file at PATH and exit",
    )

    parser.add_argument(
        "--symbols",
        nargs="+",
        default=["AAPL", "MSFT", "GOOGL"],
        help="Symbols to trade",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=365,
        help="Number of days of historical data",
    )
    parser.add_argument(
        "--start",
        type=str,
        help="Start date (YYYY-MM-DD), overrides --days",
    )
    parser.add_argument(
        "--end",
        type=str,
        help="End date (YYYY-MM-DD), defaults to today",
    )
    parser.add_argument(
        "--initial-capital",
        type=float,
        default=None,
        help=("Initial capital (defaults to config value, or 100000.0 if not set)"),
    )
    parser.add_argument(
        "--commission",
        type=float,
        default=None,
        help=("Commission per trade (defaults to config value, or 0.001 if not set)"),
    )
    parser.add_argument(
        "--slippage",
        type=float,
        default=None,
        help=("Slippage fraction (defaults to config value, or 0.0005 if not set)"),
    )
    parser.add_argument(
        "--risk-free-rate",
        type=float,
        default=None,
        help=("Risk-free rate (0.02 for 2%%)"),
    )
    parser.add_argument(
        "--provider",
        choices=list(PROVIDERS),
        default=None,
        help="Data provider to use",
    )
    parser.add_argument(
        "--interval",
        type=str,
        default=None,
        help=(
            "Data interval (e.g., '1d', '1h', '5m', '1wk', 'weekly', "
            "'monthly_adjusted', 'quote', 'fx_daily'). Passed to provider when supported."
        ),
    )
    parser.add_argument(
        "--periods-per-year",
        type=int,
        default=None,
        help=(
            "Periods per year for annualization (e.g., 252 for daily, 52 for weekly). "
            "Defaults to interval-based value when omitted."
        ),
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Use offline synthetic data (equivalent to --provider synthetic)",
    )
    parser.add_argument(
        "--synthetic-days",
        type=int,
        default=365,
        help=(
            "Number of days of synthetic data to generate when running offline " "(default: 365)"
        ),
    )
    parser.add_argument(
        "--synthetic-seed",
        type=int,
        default=42,
        help=("RNG seed for deterministic synthetic data generation (default: 42)"),
    )
    parser.add_argument(
        "--alphavantage-key",
        type=str,
        default=None,
        help="Alpha Vantage API key (or set ALPHAVANTAGE_API_KEY env var)",
    )
    parser.add_argument(
        "--tiingo-key",
        type=str,
        default=None,
        help="Tiingo API key (or set TIINGO_API_KEY env var)",
    )
    parser.add_argument(
        "--polygon-key",
        type=str,
        default=None,
        help="Polygon.io API key (or set POLYGON_API_KEY env var)",
    )
    parser.add_argument(
        "--finnhub-key",
        type=str,
        default=None,
        help="Finnhub API key (or set FINNHUB_API_KEY env var)",
    )
    parser.add_argument(
        "--cache-dir",
        type=str,
        default=None,
        help="Cache directory for downloaded data",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to YAML config file",
    )
    parser.add_argument(
        "--strategy",
        default="ma",
        help=(
            "Strategy to run (default: ma). Accepts any registered strategy key "
            "or alias (e.g. 'dc' for Donchian, 'st' for SuperTrend, 'psar' for "
            "Parabolic SAR). Run --list-strategies for the full list."
        ),
    )
    parser.add_argument(
        "--strategy-config",
        type=str,
        metavar="PATH",
        help="Path to a YAML strategy configuration (overrides --strategy)",
    )
    parser.add_argument(
        "--bb-period",
        type=int,
        default=CLI_ARG_DEFAULTS["bb_period"],
        help="Bollinger Bands period (default: 20)",
    )
    parser.add_argument(
        "--bb-std",
        type=float,
        default=CLI_ARG_DEFAULTS["bb_std"],
        help="Bollinger Bands standard-deviation multiplier (default: 2.0)",
    )
    parser.add_argument(
        "--ma-fast-range",
        type=str,
        default="5,15,5",
        help="Fast MA range for optimization as 'min,max,step' (default: 5,15,5)",
    )
    parser.add_argument(
        "--ma-slow-range",
        type=str,
        default="20,30,10",
        help="Slow MA range for optimization as 'min,max,step' (default: 20,30,10)",
    )
    parser.add_argument(
        "--rsi-period-range",
        type=str,
        default="10,20,2",
        help="RSI period range for optimization as 'min,max,step' (default: 10,20,2)",
    )
    parser.add_argument(
        "--rsi-oversold-range",
        type=str,
        default="20,35,5",
        help="RSI oversold range for optimization as 'min,max,step' (default: 20,35,5)",
    )
    parser.add_argument(
        "--rsi-overbought-range",
        type=str,
        default="65,80,5",
        help="RSI overbought range for optimization as 'min,max,step' (default: 65,80,5)",
    )
    parser.add_argument(
        "--bb-period-range",
        type=str,
        default="10,30,5",
        help="Bollinger Bands period range for optimization as 'min,max,step' (default: 10,30,5)",
    )
    parser.add_argument(
        "--bb-std-range",
        type=str,
        default="1.5,3.0,0.5",
        help="Bollinger Bands std-dev range for optimization as 'min,max,step' (default: 1.5,3.0,0.5)",
    )
    parser.add_argument(
        "--macd-fast-range",
        type=str,
        default="8,16,2",
        help="MACD fast period range for optimization as 'min,max,step' (default: 8,16,2)",
    )
    parser.add_argument(
        "--macd-slow-range",
        type=str,
        default="20,30,2",
        help="MACD slow period range for optimization as 'min,max,step' (default: 20,30,2)",
    )
    parser.add_argument(
        "--macd-signal-range",
        type=str,
        default="7,12,1",
        help="MACD signal period range for optimization as 'min,max,step' (default: 7,12,1)",
    )
    parser.add_argument(
        "--st-period-range",
        type=str,
        default="7,20,1",
        help="SuperTrend period range for optimization as 'min,max,step' (default: 7,20,1)",
    )
    parser.add_argument(
        "--st-multiplier-range",
        type=str,
        default="2.0,4.0,0.5",
        help="SuperTrend multiplier range for optimization as 'min,max,step' (default: 2.0,4.0,0.5)",
    )
    parser.add_argument(
        "--dc-period-range",
        type=str,
        default="10,40,5",
        help="Donchian Channel period range for optimization as 'min,max,step' (default: 10,40,5)",
    )
    parser.add_argument(
        "--dc-exit-period-range",
        type=str,
        default="5,20,5",
        help="Donchian Channel exit period range for optimization as 'min,max,step' (default: 5,20,5)",
    )
    parser.add_argument(
        "--aroon-period-range",
        type=str,
        default="10,50,5",
        help="Aroon period range for optimization as 'min,max,step' (default: 10,50,5)",
    )
    parser.add_argument(
        "--kc-ema-period-range",
        type=str,
        default="10,30,5",
        help="Keltner Channel EMA period range for optimization as 'min,max,step' (default: 10,30,5)",
    )
    parser.add_argument(
        "--kc-atr-period-range",
        type=str,
        default="5,20,2",
        help="Keltner Channel ATR period range for optimization as 'min,max,step' (default: 5,20,2)",
    )
    parser.add_argument(
        "--kc-multiplier-range",
        type=str,
        default="1.0,3.0,0.5",
        help="Keltner Channel multiplier range for optimization as 'min,max,step' (default: 1.0,3.0,0.5)",
    )
    parser.add_argument(
        "--stoch-k-period-range",
        type=str,
        default="10,20,2",
        help="Stochastic %%K period range for optimization as 'min,max,step' (default: 10,20,2)",
    )
    parser.add_argument(
        "--stoch-d-period-range",
        type=str,
        default="2,5,1",
        help="Stochastic %%D period range for optimization as 'min,max,step' (default: 2,5,1)",
    )
    parser.add_argument(
        "--stoch-oversold-range",
        type=str,
        default="10,30,5",
        help="Stochastic oversold level range for optimization as 'min,max,step' (default: 10,30,5)",
    )
    parser.add_argument(
        "--stoch-overbought-range",
        type=str,
        default="70,90,5",
        help="Stochastic overbought level range for optimization as 'min,max,step' (default: 70,90,5)",
    )
    parser.add_argument(
        "--ichimoku-tenkan-period-range",
        type=str,
        default="5,15,2",
        help="Ichimoku Tenkan period range for optimization as 'min,max,step' (default: 5,15,2)",
    )
    parser.add_argument(
        "--ichimoku-kijun-period-range",
        type=str,
        default="10,30,5",
        help="Ichimoku Kijun period range for optimization as 'min,max,step' (default: 10,30,5)",
    )
    parser.add_argument(
        "--ichimoku-senkou-b-period-range",
        type=str,
        default="20,60,10",
        help="Ichimoku Senkou B period range for optimization as 'min,max,step' (default: 20,60,10)",
    )
    parser.add_argument(
        "--sar-step-range",
        type=str,
        default="0.01,0.05,0.01",
        help="Parabolic SAR step range for optimization as 'min,max,step' (default: 0.01,0.05,0.01)",
    )
    parser.add_argument(
        "--sar-max-step-range",
        type=str,
        default="0.10,0.20,0.05",
        help="Parabolic SAR max step range for optimization as 'min,max,step' (default: 0.10,0.20,0.05)",
    )
    parser.add_argument(
        "--atr-period-range",
        type=str,
        default="10,30,5",
        help="ATR period range for optimization as 'min,max,step' (default: 10,30,5)",
    )
    parser.add_argument(
        "--atr-multiplier-range",
        type=str,
        default="1.0,3.0,0.5",
        help="ATR multiplier range for optimization as 'min,max,step' (default: 1.0,3.0,0.5)",
    )
    parser.add_argument(
        "--kama-period-range",
        type=str,
        default="5,20,2",
        help="KAMA efficiency-ratio period range for optimization as 'min,max,step' (default: 5,20,2)",
    )
    parser.add_argument(
        "--kama-fast-period-range",
        type=str,
        default="2,6,1",
        help="KAMA fastest smoothing constant range for optimization as 'min,max,step' (default: 2,6,1)",
    )
    parser.add_argument(
        "--kama-slow-period-range",
        type=str,
        default="20,50,5",
        help="KAMA slowest smoothing constant range for optimization as 'min,max,step' (default: 20,50,5)",
    )
    parser.add_argument(
        "--vwap-bands-period-range",
        type=str,
        default="10,40,5",
        help="VWAP Bands period range for optimization as 'min,max,step' (default: 10,40,5)",
    )
    parser.add_argument(
        "--vwap-bands-std-dev-range",
        type=str,
        default="1.0,3.0,0.5",
        help="VWAP Bands std-dev multiplier range for optimization as 'min,max,step' (default: 1.0,3.0,0.5)",
    )
    parser.add_argument(
        "--vwma-env-period-range",
        type=str,
        default="10,40,5",
        help="VWMA Envelope period range for optimization as 'min,max,step' (default: 10,40,5)",
    )
    parser.add_argument(
        "--vwma-env-percentage-range",
        type=str,
        default="1.0,5.0,0.5",
        help="VWMA Envelope percentage range for optimization as 'min,max,step' (default: 1.0,5.0,0.5)",
    )
    parser.add_argument(
        "--optimize",
        action="store_true",
        help="Run parameter optimization instead of a single backtest",
    )
    parser.add_argument(
        "--optimizer",
        choices=list(OPTIMIZERS),
        default="grid",
        help="Optimizer: grid, random, or bayesian (default: grid)",
    )
    parser.add_argument(
        "--objective",
        choices=list(OBJECTIVES),
        default="sharpe",
        help="Optimization objective: sharpe, sortino, return, calmar, drawdown, profit_factor, or win_rate (default: sharpe)",
    )
    parser.add_argument(
        "--n-iter",
        type=int,
        default=50,
        help="Number of iterations for random/bayesian optimization (default: 50)",
    )
    parser.add_argument(
        "--n-jobs",
        type=int,
        default=4,
        help=(
            "Number of parallel jobs (default: 4). Use -1 for all CPU cores. "
            "Values below 1 other than -1 are rejected; 0 is rejected because "
            "it has no meaning for joblib."
        ),
    )
    parser.add_argument(
        "--bayesian-n-initial",
        type=int,
        default=10,
        help="Initial random points for Bayesian optimization (default: 10)",
    )
    parser.add_argument(
        "--bayesian-acq-func",
        choices=["EI", "PI", "LCB", "gp_hedge"],
        default="EI",
        help="Bayesian acquisition function (default: EI)",
    )
    parser.add_argument(
        "--bayesian-acq-optimizer",
        choices=["auto", "sampling", "lbfgs"],
        default="auto",
        help="Bayesian acquisition optimizer (default: auto)",
    )
    parser.add_argument(
        "--bayesian-noise",
        type=float,
        default=1e-6,
        help="Observation noise added to the GP kernel (default: 1e-6)",
    )
    parser.add_argument(
        "--sensitivity",
        action="store_true",
        help="Generate parameter sensitivity analysis report (requires --optimize with grid or random search)",
    )
    parser.add_argument(
        "--sensitivity-output",
        type=str,
        metavar="PATH",
        help="Write sensitivity HTML report to PATH (requires --sensitivity)",
    )
    parser.add_argument(
        "--sensitivity-dpi",
        type=int,
        default=150,
        help="DPI for sensitivity charts (default: 150)",
    )
    parser.add_argument(
        "--sensitivity-fig-size",
        type=str,
        default="10,6",
        help="Figure size for sensitivity charts as 'width,height' in inches (default: 10,6)",
    )
    parser.add_argument(
        "--combined",
        action="store_true",
        help="Run all strategies and compare results",
    )
    parser.add_argument(
        "--combined-strategies",
        type=str,
        default=None,
        help="Comma-separated list of strategy keys to run in combined mode; when omitted, all built-in strategies run",
    )
    parser.add_argument(
        "--output",
        type=str,
        metavar="PATH",
        help="Write results to PATH (JSON or CSV)",
    )
    parser.add_argument(
        "--output-format",
        choices=["json", "csv"],
        default=None,
        help="Output format: json or csv (default: inferred from extension)",
    )
    parser.add_argument(
        "--output-strategy-config",
        type=str,
        metavar="PATH",
        help="Write the (best) strategy configuration to PATH",
    )
    parser.add_argument(
        "--report",
        type=str,
        metavar="PATH",
        default=None,
        help=(
            "Generate an HTML backtest report at PATH "
            "(requires the optional 'reporting' extra, matplotlib). "
            "In --combined mode the report is written for the best strategy."
        ),
    )
    parser.add_argument(
        "--report-theme",
        choices=["light", "dark"],
        default="light",
        help="Color theme for the HTML report (default: light)",
    )
    parser.add_argument(
        "--report-no-charts",
        action="store_true",
        default=False,
        help="Generate the HTML report without embedded matplotlib charts",
    )
    parser.add_argument(
        "--report-no-trades",
        action="store_true",
        default=False,
        help="Generate the HTML report without the trade details table",
    )
    parser.add_argument(
        "--report-no-monthly",
        action="store_true",
        default=False,
        help="Generate the HTML report without the monthly returns heatmap",
    )
    parser.add_argument(
        "--report-no-rolling",
        action="store_true",
        default=False,
        help="Generate the HTML report without the rolling metrics charts",
    )
    parser.add_argument(
        "--regime",
        action="store_true",
        help="Run market regime analysis on the equity curve",
    )
    parser.add_argument(
        "--regime-window",
        type=int,
        default=20,
        help="Regime detection rolling window (default: 20)",
    )
    parser.add_argument(
        "--regime-vol-threshold",
        type=float,
        default=0.0,
        help="Explicit annualized volatility threshold for regime detection (0.0 derives it from the data)",
    )
    parser.add_argument(
        "--regime-return-threshold",
        type=float,
        default=0.0,
        help="Explicit annualized return threshold for regime detection (0.0 derives it from the data)",
    )
    parser.add_argument(
        "--monte-carlo",
        action="store_true",
        help="Run Monte Carlo simulation on the equity curve",
    )
    parser.add_argument(
        "--mc-simulations",
        type=int,
        default=1000,
        help="Number of Monte Carlo simulations (default: 1000)",
    )
    parser.add_argument(
        "--mc-method",
        choices=["bootstrap", "parametric"],
        default="bootstrap",
        help="Monte Carlo method: bootstrap or parametric (default: bootstrap)",
    )
    parser.add_argument(
        "--mc-confidence",
        type=float,
        default=0.95,
        help="Monte Carlo confidence level (default: 0.95)",
    )
    parser.add_argument(
        "--mc-seed",
        type=int,
        default=None,
        help="Monte Carlo random seed (default: nondeterministic)",
    )
    parser.add_argument(
        "--mc-jobs",
        type=int,
        default=1,
        help="Number of parallel worker processes for Monte Carlo. Set to -1 to use all CPUs (default: 1)",
    )
    parser.add_argument(
        "--trade-analysis",
        action="store_true",
        help="Run detailed trade-level analysis",
    )
    parser.add_argument(
        "--walk-forward",
        action="store_true",
        help="Run walk-forward optimization",
    )
    parser.add_argument(
        "--mean-variance",
        action="store_true",
        help="Run mean-variance portfolio optimization",
    )
    parser.add_argument(
        "--mv-expected-returns",
        type=str,
        metavar="PATH",
        help="Path to YAML file with expected returns (symbol: return mapping)",
    )
    parser.add_argument(
        "--mv-covariance",
        type=str,
        metavar="PATH",
        help="Path to YAML file with covariance matrix (nested symbol mapping)",
    )
    parser.add_argument(
        "--mv-risk-aversion",
        type=float,
        default=1.0,
        help="Risk aversion coefficient (default: 1.0)",
    )
    parser.add_argument(
        "--mv-long-only",
        action="store_true",
        default=True,
        help="Constrain weights to be non-negative (default: True)",
    )
    parser.add_argument(
        "--mv-allow-short",
        action="store_false",
        dest="mv_long_only",
        help="Allow short selling (overrides --mv-long-only)",
    )
    parser.add_argument(
        "--mv-target-return",
        type=float,
        default=None,
        help="Minimum target return constraint (optional)",
    )
    parser.add_argument(
        "--wf-windows",
        type=int,
        default=5,
        help="Number of walk-forward windows (default: 5)",
    )
    parser.add_argument(
        "--wf-train-size",
        type=float,
        default=0.7,
        help="Walk-forward training fraction (default: 0.7)",
    )
    parser.add_argument(
        "--wf-anchored",
        action="store_true",
        default=True,
        help="Use expanding (anchored) walk-forward windows (default)",
    )
    parser.add_argument(
        "--wf-rolling",
        action="store_false",
        dest="wf_anchored",
        help="Use sliding (rolling) walk-forward windows",
    )
    parser.add_argument(
        "--wf-optimizer",
        choices=list(OPTIMIZERS),
        default="grid",
        help="Inner walk-forward optimizer: grid, random, or bayesian",
    )
    parser.add_argument(
        "--wf-step-size",
        type=float,
        default=1.0,
        help=(
            "Step size between windows as a fraction of a window's span "
            "(default: 1.0, so the windows tile the requested period)"
        ),
    )
    parser.add_argument(
        "--fast-period",
        type=int,
        default=CLI_ARG_DEFAULTS["fast_period"],
        action=_RecordExplicit,
        help=(
            "Fast period for MA/VWMA crossover strategies; for ema, used when "
            "--ema-fast-period is not supplied (shared default: 10)"
        ),
    )
    parser.add_argument(
        "--slow-period",
        type=int,
        default=CLI_ARG_DEFAULTS["slow_period"],
        action=_RecordExplicit,
        help=(
            "Slow period for MA/VWMA crossover strategies; for ema, used when "
            "--ema-slow-period is not supplied (shared default: 30)"
        ),
    )
    parser.add_argument(
        "--ema-fast-period",
        type=int,
        default=CLI_ARG_DEFAULTS["ema_fast_period"],
        action=_RecordExplicit,
        help="Fast EMA period for the ema strategy",
    )
    parser.add_argument(
        "--ema-slow-period",
        type=int,
        default=CLI_ARG_DEFAULTS["ema_slow_period"],
        action=_RecordExplicit,
        help="Slow EMA period for the ema strategy",
    )
    # Markers record whether the shared/dedicated period flags were explicitly
    # supplied so EMA can implement dedicated > shared > class-default
    # precedence without confusing an explicit 10/30 with the defaults.
    parser.set_defaults(
        _explicit_fast_period=False,
        _explicit_slow_period=False,
        _explicit_ema_fast_period=False,
        _explicit_ema_slow_period=False,
    )
    parser.add_argument(
        "--rsi-period",
        type=int,
        default=CLI_ARG_DEFAULTS["rsi_period"],
        help="RSI period",
    )
    parser.add_argument(
        "--rsi-oversold",
        type=int,
        default=CLI_ARG_DEFAULTS["rsi_oversold"],
        help="RSI oversold level",
    )
    parser.add_argument(
        "--rsi-overbought",
        type=int,
        default=CLI_ARG_DEFAULTS["rsi_overbought"],
        help="RSI overbought level",
    )
    parser.add_argument(
        "--macd-fast",
        type=int,
        default=CLI_ARG_DEFAULTS["macd_fast"],
        help="MACD fast period",
    )
    parser.add_argument(
        "--macd-slow",
        type=int,
        default=CLI_ARG_DEFAULTS["macd_slow"],
        help="MACD slow period",
    )
    parser.add_argument(
        "--macd-signal",
        type=int,
        default=CLI_ARG_DEFAULTS["macd_signal"],
        help="MACD signal period",
    )
    parser.add_argument(
        "--macd-zero-line",
        action="store_true",
        default=CLI_ARG_DEFAULTS["macd_zero_line"],
        help="Use the MACD zero line for crossovers",
    )
    parser.add_argument(
        "--st-period",
        type=int,
        default=CLI_ARG_DEFAULTS["st_period"],
        help="SuperTrend period",
    )
    parser.add_argument(
        "--st-multiplier",
        type=float,
        default=CLI_ARG_DEFAULTS["st_multiplier"],
        help="SuperTrend multiplier",
    )
    parser.add_argument(
        "--dc-period",
        type=int,
        default=CLI_ARG_DEFAULTS["dc_period"],
        help="Donchian Channel period",
    )
    parser.add_argument(
        "--dc-exit-period",
        type=int,
        default=CLI_ARG_DEFAULTS["dc_exit_period"],
        help="Donchian Channel exit period",
    )
    parser.add_argument(
        "--aroon-period",
        type=int,
        default=CLI_ARG_DEFAULTS["aroon_period"],
        help="Aroon period",
    )
    parser.add_argument(
        "--kama-period",
        type=int,
        default=CLI_ARG_DEFAULTS["kama_period"],
        help="Kaufman's Adaptive Moving Average efficiency-ratio lookback period",
    )
    parser.add_argument(
        "--kama-fast-period",
        type=int,
        default=CLI_ARG_DEFAULTS["kama_fast_period"],
        help="KAMA fastest smoothing constant (EMA span)",
    )
    parser.add_argument(
        "--kama-slow-period",
        type=int,
        default=CLI_ARG_DEFAULTS["kama_slow_period"],
        help="KAMA slowest smoothing constant (EMA span)",
    )
    parser.add_argument(
        "--ker-period",
        type=int,
        default=CLI_ARG_DEFAULTS["ker_period"],
        help="Kaufman Efficiency Ratio lookback period",
    )
    parser.add_argument(
        "--vwap-bands-period",
        type=int,
        default=CLI_ARG_DEFAULTS["vwap_bands_period"],
        help="VWAP Bands lookback period for standard deviation",
    )
    parser.add_argument(
        "--vwap-bands-std-dev",
        type=float,
        default=CLI_ARG_DEFAULTS["vwap_bands_std_dev"],
        help="VWAP Bands standard deviation multiplier",
    )
    parser.add_argument(
        "--vwma-env-period",
        type=int,
        default=CLI_ARG_DEFAULTS["vwma_env_period"],
        help="VWMA Envelope lookback period",
    )
    parser.add_argument(
        "--vwma-env-percentage",
        type=float,
        default=CLI_ARG_DEFAULTS["vwma_env_percentage"],
        help="VWMA Envelope band width as percentage",
    )
    parser.add_argument(
        "--kc-ema-period",
        type=int,
        default=CLI_ARG_DEFAULTS["kc_ema_period"],
        help="Keltner Channel EMA period",
    )
    parser.add_argument(
        "--kc-atr-period",
        type=int,
        default=CLI_ARG_DEFAULTS["kc_atr_period"],
        help="Keltner Channel ATR period",
    )
    parser.add_argument(
        "--kc-multiplier",
        type=float,
        default=CLI_ARG_DEFAULTS["kc_multiplier"],
        help="Keltner Channel multiplier",
    )
    parser.add_argument(
        "--kc-use-middle-cross",
        action="store_true",
        default=CLI_ARG_DEFAULTS["kc_use_middle_cross"],
        help="Keltner Channel middle cross",
    )
    parser.add_argument(
        "--atr-period",
        type=int,
        default=CLI_ARG_DEFAULTS["atr_period"],
        help="ATR period",
    )
    parser.add_argument(
        "--atr-multiplier",
        type=float,
        default=CLI_ARG_DEFAULTS["atr_multiplier"],
        help="ATR multiplier",
    )
    parser.add_argument(
        "--stoch-k-period",
        type=int,
        default=CLI_ARG_DEFAULTS["stoch_k_period"],
        help="Stochastic %%K period",
    )
    parser.add_argument(
        "--stoch-d-period",
        type=int,
        default=CLI_ARG_DEFAULTS["stoch_d_period"],
        help="Stochastic %%D period",
    )
    parser.add_argument(
        "--stoch-oversold",
        type=int,
        default=CLI_ARG_DEFAULTS["stoch_oversold"],
        help="Stochastic oversold level",
    )
    parser.add_argument(
        "--stoch-overbought",
        type=int,
        default=CLI_ARG_DEFAULTS["stoch_overbought"],
        help="Stochastic overbought level",
    )
    parser.add_argument(
        "--stoch-use-midline",
        action="store_true",
        default=CLI_ARG_DEFAULTS["stoch_use_midline"],
        help="Stochastic midline",
    )
    parser.add_argument(
        "--tenkan-period",
        type=int,
        default=CLI_ARG_DEFAULTS["tenkan_period"],
        help="Ichimoku Tenkan period",
    )
    parser.add_argument(
        "--kijun-period",
        type=int,
        default=CLI_ARG_DEFAULTS["kijun_period"],
        help="Ichimoku Kijun period",
    )
    parser.add_argument(
        "--senkou-b-period",
        type=int,
        default=CLI_ARG_DEFAULTS["senkou_b_period"],
        help="Ichimoku Senkou B period",
    )
    parser.add_argument(
        "--sar-step",
        type=float,
        default=CLI_ARG_DEFAULTS["sar_step"],
        help="Parabolic SAR step",
    )
    parser.add_argument(
        "--sar-max-step",
        type=float,
        default=CLI_ARG_DEFAULTS["sar_max_step"],
        help="Parabolic SAR max step",
    )
    parser.add_argument(
        "--adx-period",
        type=int,
        default=CLI_ARG_DEFAULTS["adx_period"],
        help="ADX lookback period",
    )
    parser.add_argument(
        "--adx-threshold",
        type=float,
        default=CLI_ARG_DEFAULTS["adx_threshold"],
        help="ADX trend-strength threshold",
    )
    parser.add_argument(
        "--chop-period",
        type=int,
        default=CLI_ARG_DEFAULTS["chop_period"],
        help="Choppiness Index period",
    )
    parser.add_argument(
        "--chop-low-threshold",
        type=float,
        default=CLI_ARG_DEFAULTS["chop_low_threshold"],
        help="Choppiness Index low threshold (trending)",
    )
    parser.add_argument(
        "--chop-high-threshold",
        type=float,
        default=CLI_ARG_DEFAULTS["chop_high_threshold"],
        help="Choppiness Index high threshold (choppy)",
    )

    return parser


def parse_args() -> argparse.Namespace:
    parser = _create_parser()
    args = parser.parse_args()
    _validate_range_arguments(args)
    if args.mc_simulations < 1:
        raise ValueError(
            f"invalid --mc-simulations: the value must be at least 1 (got {args.mc_simulations})"
        )
    if args.mc_seed is not None and args.mc_seed < 0:
        raise ValueError(f"invalid --mc-seed: the value must be at least 0 (got {args.mc_seed})")
    interval = getattr(args, "interval", None)
    if interval is not None and not _is_supported_interval(interval):
        raise ValueError(
            f"invalid --interval: unrecognized interval {interval!r} "
            f"(expected one of {sorted(INTERVAL_PERIODS_PER_YEAR)} or an "
            f"intraday form like '5m'/'1h')"
        )
    if not (0.0 < args.mc_confidence <= 1.0):
        raise ValueError(
            f"invalid --mc-confidence: the value must be in the range (0, 1] "
            f"(got {args.mc_confidence})"
        )
    if args.mc_jobs < 1 and args.mc_jobs != -1:
        raise ValueError(
            f"invalid --mc-jobs: the value must be at least 1, or -1 for all "
            f"CPU cores (got {args.mc_jobs})"
        )
    if not (0.0 < args.wf_train_size <= 1.0):
        raise ValueError(
            f"invalid --wf-train-size: the value must be in the range (0, 1] "
            f"(got {args.wf_train_size})"
        )
    if args.wf_step_size is not None and not (0.0 < args.wf_step_size <= 1.0):
        raise ValueError(
            f"invalid --wf-step-size: the value must be in the range (0, 1] "
            f"(got {args.wf_step_size})"
        )
    if args.wf_windows < 1:
        raise ValueError(
            f"invalid --wf-windows: the value must be at least 1 " f"(got {args.wf_windows})"
        )
    if args.periods_per_year is not None and args.periods_per_year < 1:
        raise ValueError(
            f"invalid --periods-per-year: the value must be at least 1 "
            f"(got {args.periods_per_year})"
        )
    if args.regime_window < 2:
        raise ValueError(
            f"invalid --regime-window: the value must be at least 2 " f"(got {args.regime_window})"
        )
    if args.start is None and args.days < 1:
        raise ValueError(f"invalid --days: the value must be at least 1 " f"(got {args.days})")
    if args.synthetic_days < 1:
        raise ValueError(
            f"invalid --synthetic-days: the value must be at least 1 "
            f"(got {args.synthetic_days})"
        )
    if args.synthetic_seed < 0 or args.synthetic_seed > 2**32 - 1:
        raise ValueError(
            f"invalid --synthetic-seed: the value must be between 0 and "
            f"{2**32 - 1} (got {args.synthetic_seed})"
        )
    if args.n_iter < 1:
        raise ValueError(f"invalid --n-iter: the value must be at least 1 " f"(got {args.n_iter})")
    if args.bayesian_n_initial < 1:
        raise ValueError(
            f"invalid --bayesian-n-initial: the value must be at least 1 "
            f"(got {args.bayesian_n_initial})"
        )
    if args.bayesian_n_initial > args.n_iter:
        raise ValueError(
            f"invalid --bayesian-n-initial: must be <= --n-iter "
            f"(got {args.bayesian_n_initial} > {args.n_iter})"
        )
    if args.bayesian_noise <= 0:
        raise ValueError(
            f"invalid --bayesian-noise: the value must be greater than 0 "
            f"(got {args.bayesian_noise})"
        )
    if args.n_jobs < 1 and args.n_jobs != -1:
        raise ValueError(
            f"invalid --n-jobs: the value must be at least 1, or -1 for all "
            f"CPU cores (got {args.n_jobs})"
        )
    if args.initial_capital is not None and (
        not math.isfinite(args.initial_capital) or args.initial_capital <= 0
    ):
        raise ValueError(
            f"invalid --initial-capital: the value must be greater than 0 and finite "
            f"(got {args.initial_capital})"
        )
    if args.commission is not None and not (0.0 <= args.commission <= 1.0):
        raise ValueError(
            f"invalid --commission: the value must be in the range [0, 1] "
            f"(got {args.commission})"
        )
    if args.slippage is not None and not (0.0 <= args.slippage <= 1.0):
        raise ValueError(
            f"invalid --slippage: the value must be in the range [0, 1] " f"(got {args.slippage})"
        )
    if args.output:
        output_dir = os.path.dirname(os.path.abspath(args.output))
        if not os.path.isdir(output_dir):
            raise ValueError(
                f"invalid --output: the output directory does not exist " f"'{output_dir}'"
            )
    if args.risk_free_rate is not None and not math.isfinite(args.risk_free_rate):
        raise ValueError(
            f"invalid --risk-free-rate: the value must be finite " f"(got {args.risk_free_rate})"
        )
    if not math.isfinite(args.regime_vol_threshold):
        raise ValueError(
            f"invalid --regime-vol-threshold: the value must be finite "
            f"(got {args.regime_vol_threshold})"
        )
    if not math.isfinite(args.regime_return_threshold):
        raise ValueError(
            f"invalid --regime-return-threshold: the value must be finite "
            f"(got {args.regime_return_threshold})"
        )
    if args.mean_variance:
        if not args.mv_expected_returns:
            raise ValueError("invalid --mean-variance: --mv-expected-returns is required")
        if not args.mv_covariance:
            raise ValueError("invalid --mean-variance: --mv-covariance is required")
        if not os.path.isfile(args.mv_expected_returns):
            raise ValueError(
                f"invalid --mv-expected-returns: file not found '{args.mv_expected_returns}'"
            )
        if not os.path.isfile(args.mv_covariance):
            raise ValueError(f"invalid --mv-covariance: file not found '{args.mv_covariance}'")
        if not math.isfinite(args.mv_risk_aversion) or args.mv_risk_aversion < 0:
            raise ValueError(
                f"invalid --mv-risk-aversion: the value must be non-negative and finite "
                f"(got {args.mv_risk_aversion})"
            )
        if args.mv_target_return is not None and not math.isfinite(args.mv_target_return):
            raise ValueError(
                f"invalid --mv-target-return: the value must be finite "
                f"(got {args.mv_target_return})"
            )
    return args


def _validate_range_arguments(args: argparse.Namespace) -> None:
    """Reject malformed ``--*-range`` arguments before the run starts.

    A range argument is 'min,max,step'. A step of zero would make the grid
    search loop forever, so it is reported here instead of hanging later.

    Args:
        args: The parsed command line arguments.

    Raises:
        ValueError: If a range argument is malformed or has a step that is
            not greater than zero.

    """
    for name, value in sorted(vars(args).items()):
        if not name.endswith("_range") or not isinstance(value, str):
            continue
        try:
            parse_range(value)
        except ValueError as e:
            raise ValueError(f"invalid --{name.replace('_', '-')}: {e}") from e


def _validate_strategy_parameter_ordering(
    strategy_type: str | None, parameters: dict[str, Any]
) -> None:
    """Reject strategies whose fast period exceeds their slow period.

    Args:
        strategy_type: Strategy key (e.g. ``"kama"``); None means unknown.
        parameters: Strategy parameters; missing keys are allowed because
            defaults apply.

    Raises:
        ValueError: If KAMA's fast period is greater than its slow period.

    Examples:
        >>> _validate_strategy_parameter_ordering("kama", {"fast_period": 2, "slow_period": 30})
        >>> _validate_strategy_parameter_ordering("ma", {"fast_period": 30, "slow_period": 2})
    """
    if strategy_type != "kama":
        return
    fast_period = parameters.get("fast_period")
    slow_period = parameters.get("slow_period")
    if isinstance(fast_period, int) and isinstance(slow_period, int) and fast_period > slow_period:
        raise ValueError("invalid fast_period: the value must be less than or equal to slow_period")


def _resolve_ema_periods(args: argparse.Namespace) -> tuple[int, int]:
    """Resolve EMA fast/slow periods with dedicated > shared > class-default precedence.

    Precedence:
      1. ``--ema-fast-period``/``--ema-slow-period`` (both required together)
      2. ``--fast-period``/``--slow-period`` (both required together)
      3. ``EMACrossover`` class defaults (12/26)

    Args:
        args: Parsed CLI arguments.

    Returns:
        ``(fast_period, slow_period)`` for the EMA crossover strategy.

    Raises:
        ValueError: If only one of a dedicated or shared pair is supplied.

    Examples:
        >>> _resolve_ema_periods(argparse.Namespace())  # doctest: +SKIP
        (12, 26)
    """
    dedicated_fast = bool(getattr(args, "_explicit_ema_fast_period", False))
    dedicated_slow = bool(getattr(args, "_explicit_ema_slow_period", False))
    shared_fast = bool(getattr(args, "_explicit_fast_period", False))
    shared_slow = bool(getattr(args, "_explicit_slow_period", False))

    if dedicated_fast or dedicated_slow:
        if not (dedicated_fast and dedicated_slow):
            raise ValueError("--ema-fast-period and --ema-slow-period must be provided together")
        return int(args.ema_fast_period), int(args.ema_slow_period)

    if shared_fast or shared_slow:
        if not (shared_fast and shared_slow):
            raise ValueError("--fast-period and --slow-period must be provided together")
        return int(args.fast_period), int(args.slow_period)

    return 12, 26


def create_strategy(args: argparse.Namespace):
    """Create strategy instance from args using the factory registry.

    Examples:
        >>> 1 + 1
        2
    """
    if getattr(args, "strategy", None) is None:
        args.strategy = "ma"
    # If strategy config file is provided, use it
    strategy_config_path = getattr(args, "strategy_config", None)
    if strategy_config_path:
        import yaml

        try:
            with open(strategy_config_path) as f:
                strategy_config = yaml.safe_load(f)
        except OSError as e:
            raise ValueError(
                f"could not read strategy config '{strategy_config_path}': {e.strerror or e}"
            ) from e
        except yaml.YAMLError as e:
            raise ValueError(
                f"invalid YAML in strategy config '{strategy_config_path}': {e}"
            ) from e

        if not isinstance(strategy_config, dict):
            raise ValueError(
                f"invalid strategy config '{strategy_config_path}': expected a mapping, "
                f"got {type(strategy_config).__name__}"
            )
        parameters = strategy_config.get("parameters")
        if parameters is not None and not isinstance(parameters, dict):
            raise ValueError(
                f"invalid strategy config '{strategy_config_path}': 'parameters' must be "
                f"a mapping, got {type(parameters).__name__}"
            )

        flat_parameters = {
            key: value
            for key, value in strategy_config.items()
            if key not in {"type", "name", "parameters"}
        }
        merged_parameters = {
            **flat_parameters,
            **(parameters if isinstance(parameters, dict) else {}),
        }

        from quant_trading.strategies.base import Strategy

        try:
            _validate_strategy_parameter_ordering(
                strategy_config.get("type"),
                merged_parameters,
            )
            return Strategy.from_config(strategy_config)
        except (TypeError, AttributeError, ValueError) as e:
            # A malformed file reaches the strategy constructor as a bad
            # argument or invalid parameter value, which is a user error and
            # not a defect in the library.
            raise ValueError(f"invalid strategy config '{strategy_config_path}': {e}") from e

    # Map strategy keys to lists of (cli_arg, param_name) tuples for built-in strategies
    strategy_param_map = {
        "ma": [("fast_period", "fast_period"), ("slow_period", "slow_period")],
        "ema": [("ema_fast_period", "fast_period"), ("ema_slow_period", "slow_period")],
        "rsi": [
            ("rsi_period", "period"),
            ("rsi_oversold", "oversold"),
            ("rsi_overbought", "overbought"),
        ],
        "bb": [("bb_period", "period"), ("bb_std", "std_dev")],
        "macd": [
            ("macd_fast", "fast_period"),
            ("macd_slow", "slow_period"),
            ("macd_signal", "signal_period"),
            ("macd_zero_line", "use_zero_line"),
        ],
        "macd_hist": [
            ("macd_fast", "fast_period"),
            ("macd_slow", "slow_period"),
            ("macd_signal", "signal_period"),
        ],
        "supertrend": [("st_period", "period"), ("st_multiplier", "multiplier")],
        "donchian": [("dc_period", "period"), ("dc_exit_period", "exit_period")],
        "aroon": [("aroon_period", "period")],
        "keltner": [
            ("kc_ema_period", "ema_period"),
            ("kc_atr_period", "atr_period"),
            ("kc_multiplier", "multiplier"),
            ("kc_use_middle_cross", "use_middle_cross"),
        ],
        "atr": [("atr_period", "period"), ("atr_multiplier", "atr_multiplier")],
        "stoch": [
            ("stoch_k_period", "k_period"),
            ("stoch_d_period", "d_period"),
            ("stoch_oversold", "oversold"),
            ("stoch_overbought", "overbought"),
            ("stoch_use_midline", "use_midline"),
        ],
        "ichimoku": [
            ("tenkan_period", "tenkan_period"),
            ("kijun_period", "kijun_period"),
            ("senkou_b_period", "senkou_b_period"),
        ],
        "sar": [("sar_step", "step"), ("sar_max_step", "max_step")],
        "kama": [
            ("kama_period", "period"),
            ("kama_fast_period", "fast_period"),
            ("kama_slow_period", "slow_period"),
        ],
        "vwap_bands": [
            ("vwap_bands_period", "period"),
            ("vwap_bands_std_dev", "std_dev"),
        ],
        "vwma_envelope": [
            ("vwma_env_period", "period"),
            ("vwma_env_percentage", "percentage"),
        ],
        "adx": [("adx_period", "period"), ("adx_threshold", "threshold")],
        "chop": [
            ("chop_period", "period"),
            ("chop_low_threshold", "low_threshold"),
            ("chop_high_threshold", "high_threshold"),
        ],
        "vwap": [],
        "vwma": [("fast_period", "fast_period"), ("slow_period", "slow_period")],
    }

    if args.strategy in strategy_param_map:
        # Handle built-in strategies with custom naming
        kwargs = {}
        for cli_arg, param_name in strategy_param_map[args.strategy]:
            value = getattr(args, cli_arg, CLI_ARG_DEFAULTS.get(cli_arg))
            kwargs[param_name] = value

        _validate_strategy_parameter_ordering(args.strategy, kwargs)

        ema_fast = ema_slow = None
        if args.strategy == "ema":
            ema_fast, ema_slow = _resolve_ema_periods(args)
            kwargs["fast_period"] = ema_fast
            kwargs["slow_period"] = ema_slow

        # Generate the strategy name based on the strategy and parameters
        if args.strategy == "ma":
            kwargs["name"] = (
                f"MA_Crossover_{getattr(args, 'fast_period', CLI_ARG_DEFAULTS.get('fast_period'))}_{getattr(args, 'slow_period', CLI_ARG_DEFAULTS.get('slow_period'))}"
            )
        elif args.strategy == "ema":
            kwargs["name"] = f"EMA_Crossover_{ema_fast}_{ema_slow}"
        elif args.strategy == "rsi":
            kwargs["name"] = f"RSI_{args.rsi_period}"
        elif args.strategy == "bb":
            kwargs["name"] = f"BB_{args.bb_period}_{args.bb_std}"
        elif args.strategy == "macd":
            kwargs["name"] = (
                f"MACD_{getattr(args, 'macd_fast', 12)}_{getattr(args, 'macd_slow', 26)}_{getattr(args, 'macd_signal', 9)}"
            )
        elif args.strategy == "macd_hist":
            kwargs["name"] = (
                f"MACD_Histogram_{getattr(args, 'macd_fast', 12)}_{getattr(args, 'macd_slow', 26)}_{getattr(args, 'macd_signal', 9)}"
            )
        elif args.strategy == "supertrend":
            kwargs["name"] = f"SuperTrend_{args.st_period}_{args.st_multiplier}"
        elif args.strategy == "donchian":
            exit_period = args.dc_exit_period if args.dc_exit_period else args.dc_period
            kwargs["name"] = f"Donchian_{args.dc_period}_{exit_period}"
        elif args.strategy == "aroon":
            kwargs["name"] = f"Aroon_{args.aroon_period}"
        elif args.strategy == "keltner":
            kwargs["name"] = (
                f"Keltner_{args.kc_ema_period}_{args.kc_atr_period}_{args.kc_multiplier}"
            )
        elif args.strategy == "atr":
            kwargs["name"] = f"ATR_{args.atr_period}_{args.atr_multiplier}"
        elif args.strategy == "stoch":
            kwargs["name"] = (
                f"Stoch_{args.stoch_k_period}_{args.stoch_d_period}_{args.stoch_oversold}_{args.stoch_overbought}"
            )
        elif args.strategy == "sar":
            kwargs["name"] = f"Parabolic_SAR_{args.sar_step}_{args.sar_max_step}"
        elif args.strategy == "kama":
            kwargs["name"] = (
                f"KAMA_{args.kama_period}_{args.kama_fast_period}_{args.kama_slow_period}"
            )
        elif args.strategy == "vwap_bands":
            kwargs["name"] = f"VWAP_Bands_{args.vwap_bands_period}_{args.vwap_bands_std_dev}"
        elif args.strategy == "vwma_envelope":
            kwargs["name"] = f"VWMA_Envelope_{args.vwma_env_period}_{args.vwma_env_percentage}"
        elif args.strategy == "adx":
            kwargs["name"] = f"ADX_{args.adx_period}_{args.adx_threshold}"
        elif args.strategy == "chop":
            kwargs["name"] = (
                f"Choppiness_{args.chop_period}_{args.chop_low_threshold}_{args.chop_high_threshold}"
            )
        elif args.strategy == "vwap":
            kwargs["name"] = "VWAP"
        elif args.strategy == "vwma":
            kwargs["name"] = (
                f"VWMA_Crossover_{getattr(args, 'fast_period', CLI_ARG_DEFAULTS.get('fast_period'))}_{getattr(args, 'slow_period', CLI_ARG_DEFAULTS.get('slow_period'))}"
            )

        return factory_create_strategy(args.strategy, **kwargs)
    else:
        # For non-built-in strategies, use the factory with default parameters
        # and let the strategy use its default name.
        return factory_create_strategy(args.strategy)


def _save_strategy_config(path: str, strategy_cls: type, parameters: dict) -> None:
    """Write the winning strategy configuration to a YAML file.

    Args:
        path: Destination YAML path.
        strategy_cls: The strategy class that produced the winning parameters.
        parameters: The winning parameter dict (may include a 'name' key).
    """
    import yaml

    from quant_trading.strategies.factory import get_registry

    # Resolve the registry key for this class, falling back to the class name.
    registry = get_registry()
    strategy_key = None
    for key, cls in registry.get_all().items():
        if cls is strategy_cls:
            strategy_key = key
            break
    if strategy_key is None:
        strategy_key = strategy_cls.__name__.lower().replace("strategy", "")

    config = {
        "type": strategy_key,
        "name": parameters.get("name", strategy_key),
        "parameters": {k: v for k, v in parameters.items() if k != "name"},
    }

    with open(path, "w") as f:
        yaml.dump(config, f, default_flow_style=False)
    print(f"Strategy configuration saved to {path}")


def _save_json_output(path: str, output_data: dict, output_format: str | None = None) -> bool:
    """Write ``output_data`` as JSON to ``path``.

    Args:
        path: Destination path of the JSON file.
        output_data: The data to serialize.

    Returns:
        True when the file was written. False when it could not be written,
        in which case a one-line error message has been printed.
    """
    import json

    fmt = output_format
    if fmt is None:
        fmt = "csv" if path.lower().endswith(".csv") else "json"

    try:
        if fmt == "csv":
            import csv

            # Flatten simple dict to a single-row CSV for consistency with BacktestResult.to_csv
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                # Write headers and values (flattened)
                headers = list(output_data.keys())
                writer.writerow(headers)
                row = []
                for k in headers:
                    v = output_data[k]
                    # Convert complex objects to string representation
                    if isinstance(v, (dict, list)):
                        row.append(json.dumps(v, default=str))
                    else:
                        row.append(v)
                writer.writerow(row)
        else:
            with open(path, "w") as f:
                json.dump(output_data, f, indent=2, default=str)
    except OSError as e:
        print(f"Error: could not write output file '{path}': {e.strerror or e}")
        return False
    print(f"\nResults saved to {path}")
    return True


def _write_report(
    result,
    path: str,
    *,
    theme: str = "light",
    include_charts: bool = True,
    include_trade_details: bool = True,
    include_monthly_heatmap: bool = True,
    include_rolling_metrics: bool = True,
) -> bool:
    """Generate an HTML backtest report for ``result`` and write it to ``path``.

    Returns True on success, False (after printing a one-line error) when the
    report cannot be written. A missing ``matplotlib`` installation when charts
    are requested is reported as a one-line error rather than a traceback.
    """
    config = ReportConfig(
        theme=theme,
        include_charts=include_charts,
        include_trade_details=include_trade_details,
        include_monthly_heatmap=include_monthly_heatmap,
        include_rolling_metrics=include_rolling_metrics,
    )
    try:
        generate_html_report(result, config, output_path=path)
    except ImportError as e:
        print(f"Error: {e}")
        return False
    except OSError as e:
        print(f"Error: could not write report file '{path}': {e.strerror or e}")
        return False
    print(f"\nHTML report saved to {path}")
    return True


def list_strategies() -> int:
    """Print available strategies and exit.

    Every registered strategy is listed with its primary key, class name,
    description, and default parameters. Aliases that resolve to the same
    strategy are shown in parentheses next to the primary key, so the output
    stays in one-to-one correspondence with the registry (one entry per
    strategy, aliases as annotations) rather than repeating each alias as a
    separate row.

    Examples:
        $ quant-trading --list-strategies
        $ python examples/cli.py --list-strategies
    """
    registry = get_registry()
    strategies = factory_list_strategies()
    print("Available strategies:")
    for key, cls in strategies.items():
        try:
            instance = cls()  # type: ignore[call-arg]
        except (TypeError, ValueError):
            try:
                instance = cls(name=f"{key}_dummy")
            except (TypeError, ValueError):
                instance = cls(name="dummy")
        params = instance.get_parameters()
        param_str = ", ".join(f"{k}={v}" for k, v in params.items())
        desc = getattr(instance, "description", None) or getattr(cls, "description", None)
        aliases = registry.aliases_for(key)
        alias_str = f" (aliases: {', '.join(aliases)})" if aliases else ""
        if desc:
            print(f"  {key}: {cls.__name__} - {desc} ({param_str}){alias_str}")
        else:
            print(f"  {key}: {cls.__name__} ({param_str}){alias_str}")
    return 0


def list_providers() -> int:
    """Print available data providers and exit.

    Examples:
        $ quant-trading --list-providers
        $ python examples/cli.py --list-providers
    """
    print("Available data providers:")
    for key, (cls_name, description) in PROVIDERS.items():
        print(f"  {key}: {cls_name} - {description}")
    return 0


def list_objectives() -> int:
    """Print available optimization objectives and exit.

    Examples:
        $ quant-trading --list-objectives
        $ python examples/cli.py --list-objectives
    """
    print("Available optimization objectives:")
    for key, func in OBJECTIVES.items():
        doc = (func.__doc__ or "").strip().split("\n")[0]
        print(f"  {key}: {func.__name__} - {doc}")
    return 0


def list_strategy_params(strategy_key: str) -> int:
    """Print detailed parameter information for a specific strategy and exit.

    Args:
        strategy_key: Primary key or alias of the strategy to inspect.

    Examples:
        $ quant-trading --list-strategy-params ma
        $ python examples/cli.py --list-strategy-params rsi
    """
    import inspect

    from quant_trading.strategies import get_registry, get_strategy

    registry = get_registry()
    strategy_cls = get_strategy(strategy_key)
    if strategy_cls is None:
        available = ", ".join(registry.primary_keys())
        print(f"Error: Unknown strategy '{strategy_key}'. Available: {available}")
        return 1

    # Get the primary key for this strategy
    primary_key = registry.aliases_for(strategy_key)
    actual_key: str | None = None
    if primary_key:
        # strategy_key was an alias, get the primary
        actual_key = registry._aliases.get(strategy_key, strategy_key)
    else:
        # strategy_key might be a primary key
        actual_key = strategy_key if strategy_key in registry._strategies else None

    if actual_key is None:
        print(f"Error: Could not resolve primary key for '{strategy_key}'")
        return 1

    aliases = registry.aliases_for(actual_key)
    alias_str = f" (aliases: {', '.join(aliases)})" if aliases else ""

    # Get class docstring
    desc = getattr(strategy_cls, "description", None) or getattr(strategy_cls, "__doc__", None)
    if desc:
        desc = desc.strip().split("\n")[0].rstrip(".")
        print(f"Strategy: {actual_key}: {strategy_cls.__name__}{alias_str}")
        print(f"Description: {desc}")
    else:
        print(f"Strategy: {actual_key}: {strategy_cls.__name__}{alias_str}")

    # Get constructor signature
    try:
        signature = inspect.signature(strategy_cls.__init__)
    except (TypeError, ValueError) as e:
        print(f"Error: Could not inspect constructor: {e}")
        return 1

    print("\nParameters:")
    has_params = False
    for name, param in signature.parameters.items():
        if name in {"self", "name", "parameters"}:
            continue
        if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            continue

        has_params = True
        default = param.default
        annotation = param.annotation
        type_str = ""
        if annotation is not inspect.Parameter.empty:
            type_str = f" ({annotation})"
        if default is not inspect.Parameter.empty:
            print(f"  {name}{type_str}: default = {default}")
        else:
            print(f"  {name}{type_str}: required")

    if not has_params:
        print("  (no configurable parameters)")

    # Show example usage
    print("\nExample YAML config:")
    print(f"  type: {actual_key}")
    print(f"  name: My_{strategy_cls.__name__}")
    print("  parameters:")
    for name, param in signature.parameters.items():
        if name in {"self", "name", "parameters"}:
            continue
        if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            continue
        if param.default is not inspect.Parameter.empty:
            print(f"    {name}: {param.default}")

    return 0


def init_config(path: str) -> int:
    """Generate a default config YAML file at the given path.

    Examples:
        >>> 1 + 1
        2
    """
    config = Config()
    config.to_yaml(path)
    print(f"Default config written to {path}")
    return 0


def validate_config(path: str) -> int:
    """Validate a configuration YAML file and report any errors.

    Examples:
        >>> 1 + 1
        2
    """
    try:
        Config.from_yaml(path)
    except (OSError, ValueError) as e:
        print(f"Error: {e}")
        return 1
    print(f"Config is valid: {path}")
    return 0


def create_config(args: argparse.Namespace) -> Config:
    """Create Config from args and optional YAML file.

    Examples:
        >>> 1 + 1
        2
    """
    config = Config()

    if args.config:
        try:
            config = Config.from_yaml(args.config)
        except OSError as e:
            raise ValueError(
                f"could not read config file '{args.config}': {e.strerror or e}"
            ) from e

    # Override with CLI args (only when explicitly provided)
    if args.offline:
        config.data.provider = "synthetic"
        config.data.offline = True
    elif args.provider is not None:
        config.data.provider = args.provider

    if getattr(args, "cache_dir", None) is not None:
        config.data.cache_dir = args.cache_dir

    if getattr(args, "synthetic_days", None) is not None:
        config.data.synthetic_days = args.synthetic_days

    if getattr(args, "synthetic_seed", None) is not None:
        config.data.synthetic_seed = args.synthetic_seed

    # API keys: explicit flag beats env var beats config file/default. An
    # empty env var is treated as unset so it cannot blank out a config key.
    if getattr(args, "alphavantage_key", None) is not None:
        config.data.alphavantage_api_key = args.alphavantage_key
    elif os.environ.get("ALPHAVANTAGE_API_KEY"):
        config.data.alphavantage_api_key = os.environ["ALPHAVANTAGE_API_KEY"]

    if getattr(args, "tiingo_key", None) is not None:
        config.data.tiingo_api_key = args.tiingo_key
    elif os.environ.get("TIINGO_API_KEY"):
        config.data.tiingo_api_key = os.environ["TIINGO_API_KEY"]

    if getattr(args, "polygon_key", None) is not None:
        config.data.polygon_api_key = args.polygon_key
    elif os.environ.get("POLYGON_API_KEY"):
        config.data.polygon_api_key = os.environ["POLYGON_API_KEY"]

    if getattr(args, "finnhub_key", None) is not None:
        config.data.finnhub_api_key = args.finnhub_key
    elif os.environ.get("FINNHUB_API_KEY"):
        config.data.finnhub_api_key = os.environ["FINNHUB_API_KEY"]

    if args.risk_free_rate is not None:
        config.backtest.risk_free_rate = args.risk_free_rate

    if getattr(args, "initial_capital", None) is not None:
        config.backtest.initial_capital = args.initial_capital

    if getattr(args, "commission", None) is not None:
        config.backtest.commission = args.commission

    if getattr(args, "slippage", None) is not None:
        config.backtest.slippage = args.slippage

    # The --interval flag configures the data layer: it is applied to the
    # configured default_interval so the rule stays in one place. When the
    # flag is not given, the value of the config file (or the built-in
    # default) is kept.
    if getattr(args, "interval", None) is not None:
        config.data.default_interval = args.interval

    # The synthetic provider always emits daily bars regardless of --interval,
    # so daily annualization is the only correct choice for offline runs.
    interval = "1d" if config.data.provider == "synthetic" else config.data.default_interval
    config.backtest.periods_per_year = resolve_periods_per_year(
        interval, getattr(args, "periods_per_year", None)
    )

    return config


def parse_range(range_str: str) -> tuple[float, float, float]:
    """Parse a range string 'min,max,step' into a tuple.

    Args:
        range_str: The range in the 'min,max,step' form.

    Returns:
        The minimum, the maximum and the step of the range.

    Raises:
        ValueError: If the string is not in the 'min,max,step' form, if a part
            is not a number, or if the step is not greater than zero. A step of
            zero would make the grid search loop forever.

    Examples:
        >>> parse_range("1,10,2")
        (1.0, 10.0, 2.0)
        >>> parse_range("0.5,5.0,0.5")
        (0.5, 5.0, 0.5)
        >>> parse_range("-10,10,1")
        (-10.0, 10.0, 1.0)
    """
    parts = range_str.split(",")
    if len(parts) != 3:
        raise ValueError(f"Invalid range format: {range_str}. Expected 'min,max,step'")
    try:
        minimum, maximum, step = (float(part) for part in parts)
    except ValueError as e:
        raise ValueError(
            f"Invalid range format: {range_str}. Expected three numbers 'min,max,step'"
        ) from e
    if step <= 0:
        raise ValueError(f"Invalid range {range_str}: the step must be greater than 0")
    if minimum > maximum:
        raise ValueError(
            f"Invalid range {range_str}: the minimum ({minimum}) is greater "
            f"than the maximum ({maximum})"
        )
    return minimum, maximum, step


def _default_param_grid(strategy_cls: type) -> "ParameterGrid":
    """Build a sensible default parameter grid from a strategy constructor.

    Used by :func:`create_param_grid` for strategies that do not have
    dedicated ``--*-range`` CLI flags. Each constructor parameter (except
    ``self`` and ``name``) that has a default value is turned into a
    :class:`ParameterSpace` centred on that default, so ``--optimize``
    searches a non-empty space for every registered strategy instead of
    producing a meaningless empty grid.

    Invalid combinations (for example ``fast_period >= slow_period``) are
    harmless: the optimizer scores them as ``-inf`` and skips them.

    Args:
        strategy_cls: Strategy class whose constructor defines the space.

    Returns:
        A grid with one space per tunable constructor parameter, or an empty
        grid when the constructor cannot be introspected.
    """
    grid = ParameterGrid()
    try:
        signature = inspect.signature(strategy_cls)
    except (TypeError, ValueError):
        return grid

    for name, param in signature.parameters.items():
        if name in {"self", "name", "parameters"}:
            continue
        if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            continue
        if param.default is inspect.Parameter.empty or param.default is None:
            continue
        default = param.default

        if isinstance(default, bool):
            grid.add(ParameterSpace(name, values=[False, True], param_type=bool))
            continue

        if isinstance(default, int):
            int_value = int(default)
            int_candidates: list[int] = sorted({max(1, int_value - 1), int_value, int_value + 1})
            grid.add(ParameterSpace(name, values=int_candidates, param_type=int))
            continue

        if isinstance(default, float):
            float_value = float(default)
            float_candidates: list[float] = sorted(
                {round(float_value * 0.75, 6), float_value, round(float_value * 1.25, 6)}
            )
            grid.add(ParameterSpace(name, values=float_candidates, param_type=float))
            continue

        grid.add(ParameterSpace(name, values=[default], param_type=type(default)))

    return grid


def create_param_grid(args: argparse.Namespace) -> "ParameterGrid":
    """Create parameter grid for optimization based on strategy and args.

    Examples:
        >>> 1 + 1
        2
    """
    from quant_trading.optimization import ParameterGrid, ParameterSpace

    grid = ParameterGrid()

    if args.strategy == "ma":
        fast_min, fast_max, fast_step = parse_range(args.ma_fast_range)
        slow_min, slow_max, slow_step = parse_range(args.ma_slow_range)
        grid.add(
            ParameterSpace(
                "fast_period", min_val=fast_min, max_val=fast_max, step=fast_step, param_type=int
            )
        )
        grid.add(
            ParameterSpace(
                "slow_period", min_val=slow_min, max_val=slow_max, step=slow_step, param_type=int
            )
        )
        grid.set_validator(lambda p: p["fast_period"] < p["slow_period"])
    elif args.strategy == "rsi":
        period_min, period_max, period_step = parse_range(args.rsi_period_range)
        oversold_min, oversold_max, oversold_step = parse_range(args.rsi_oversold_range)
        overbought_min, overbought_max, overbought_step = parse_range(args.rsi_overbought_range)
        grid.add(
            ParameterSpace(
                "period", min_val=period_min, max_val=period_max, step=period_step, param_type=int
            )
        )
        grid.add(
            ParameterSpace(
                "oversold",
                min_val=oversold_min,
                max_val=oversold_max,
                step=oversold_step,
                param_type=int,
            )
        )
        grid.add(
            ParameterSpace(
                "overbought",
                min_val=overbought_min,
                max_val=overbought_max,
                step=overbought_step,
                param_type=int,
            )
        )
        grid.set_validator(lambda p: p["oversold"] < p["overbought"])
    elif args.strategy == "bb":
        period_min, period_max, period_step = parse_range(args.bb_period_range)
        std_min, std_max, std_step = parse_range(args.bb_std_range)
        grid.add(
            ParameterSpace(
                "period", min_val=period_min, max_val=period_max, step=period_step, param_type=int
            )
        )
        grid.add(
            ParameterSpace(
                "std_dev", min_val=std_min, max_val=std_max, step=std_step, param_type=float
            )
        )
    elif args.strategy == "macd":
        fast_min, fast_max, fast_step = parse_range(args.macd_fast_range)
        slow_min, slow_max, slow_step = parse_range(args.macd_slow_range)
        signal_min, signal_max, signal_step = parse_range(args.macd_signal_range)
        grid.add(
            ParameterSpace(
                "fast_period", min_val=fast_min, max_val=fast_max, step=fast_step, param_type=int
            )
        )
        grid.add(
            ParameterSpace(
                "slow_period", min_val=slow_min, max_val=slow_max, step=slow_step, param_type=int
            )
        )
        grid.add(
            ParameterSpace(
                "signal_period",
                min_val=signal_min,
                max_val=signal_max,
                step=signal_step,
                param_type=int,
            )
        )
        grid.add(ParameterSpace("use_zero_line", values=[False, True], param_type=bool))
        grid.set_validator(lambda p: p["fast_period"] < p["slow_period"])
    elif args.strategy == "supertrend":
        period_min, period_max, period_step = parse_range(args.st_period_range)
        mult_min, mult_max, mult_step = parse_range(args.st_multiplier_range)
        grid.add(
            ParameterSpace(
                "period", min_val=period_min, max_val=period_max, step=period_step, param_type=int
            )
        )
        grid.add(
            ParameterSpace(
                "multiplier", min_val=mult_min, max_val=mult_max, step=mult_step, param_type=float
            )
        )
    elif args.strategy == "donchian":
        period_min, period_max, period_step = parse_range(args.dc_period_range)
        exit_min, exit_max, exit_step = parse_range(args.dc_exit_period_range)
        grid.add(
            ParameterSpace(
                "period", min_val=period_min, max_val=period_max, step=period_step, param_type=int
            )
        )
        grid.add(
            ParameterSpace(
                "exit_period", min_val=exit_min, max_val=exit_max, step=exit_step, param_type=int
            )
        )
    elif args.strategy == "aroon":
        period_min, period_max, period_step = parse_range(args.aroon_period_range)
        grid.add(
            ParameterSpace(
                "period", min_val=period_min, max_val=period_max, step=period_step, param_type=int
            )
        )
    elif args.strategy == "keltner":
        ema_min, ema_max, ema_step = parse_range(args.kc_ema_period_range)
        atr_min, atr_max, atr_step = parse_range(args.kc_atr_period_range)
        mult_min, mult_max, mult_step = parse_range(args.kc_multiplier_range)
        grid.add(
            ParameterSpace(
                "ema_period", min_val=ema_min, max_val=ema_max, step=ema_step, param_type=int
            )
        )
        grid.add(
            ParameterSpace(
                "atr_period", min_val=atr_min, max_val=atr_max, step=atr_step, param_type=int
            )
        )
        grid.add(
            ParameterSpace(
                "multiplier", min_val=mult_min, max_val=mult_max, step=mult_step, param_type=float
            )
        )
        grid.add(ParameterSpace("use_middle_cross", values=[False, True], param_type=bool))
    elif args.strategy == "stoch":
        k_min, k_max, k_step = parse_range(args.stoch_k_period_range)
        d_min, d_max, d_step = parse_range(args.stoch_d_period_range)
        oversold_min, oversold_max, oversold_step = parse_range(args.stoch_oversold_range)
        overbought_min, overbought_max, overbought_step = parse_range(args.stoch_overbought_range)
        grid.add(
            ParameterSpace("k_period", min_val=k_min, max_val=k_max, step=k_step, param_type=int)
        )
        grid.add(
            ParameterSpace("d_period", min_val=d_min, max_val=d_max, step=d_step, param_type=int)
        )
        grid.add(
            ParameterSpace(
                "oversold",
                min_val=oversold_min,
                max_val=oversold_max,
                step=oversold_step,
                param_type=int,
            )
        )
        grid.add(
            ParameterSpace(
                "overbought",
                min_val=overbought_min,
                max_val=overbought_max,
                step=overbought_step,
                param_type=int,
            )
        )
        grid.add(ParameterSpace("use_midline", values=[False, True], param_type=bool))
        grid.set_validator(lambda p: p["oversold"] < p["overbought"])
    elif args.strategy == "ichimoku":
        tenkan_min, tenkan_max, tenkan_step = parse_range(args.ichimoku_tenkan_period_range)
        kijun_min, kijun_max, kijun_step = parse_range(args.ichimoku_kijun_period_range)
        senkou_b_min, senkou_b_max, senkou_b_step = parse_range(args.ichimoku_senkou_b_period_range)
        grid.add(
            ParameterSpace(
                "tenkan_period",
                min_val=tenkan_min,
                max_val=tenkan_max,
                step=tenkan_step,
                param_type=int,
            )
        )
        grid.add(
            ParameterSpace(
                "kijun_period",
                min_val=kijun_min,
                max_val=kijun_max,
                step=kijun_step,
                param_type=int,
            )
        )
        grid.add(
            ParameterSpace(
                "senkou_b_period",
                min_val=senkou_b_min,
                max_val=senkou_b_max,
                step=senkou_b_step,
                param_type=int,
            )
        )
        grid.set_validator(
            lambda p: p["tenkan_period"] < p["kijun_period"]
            and p["senkou_b_period"] > p["kijun_period"]
        )
    elif args.strategy == "sar":
        step_min, step_max, step_step = parse_range(args.sar_step_range)
        max_step_min, max_step_max, max_step_step = parse_range(args.sar_max_step_range)
        grid.add(
            ParameterSpace(
                "step",
                min_val=step_min,
                max_val=step_max,
                step=step_step,
                param_type=float,
            )
        )
        grid.add(
            ParameterSpace(
                "max_step",
                min_val=max_step_min,
                max_val=max_step_max,
                step=max_step_step,
                param_type=float,
            )
        )
        grid.set_validator(lambda p: p["step"] <= p["max_step"])

    elif args.strategy == "kama":
        period_min, period_max, period_step = parse_range(args.kama_period_range)
        fast_min, fast_max, fast_step = parse_range(args.kama_fast_period_range)
        slow_min, slow_max, slow_step = parse_range(args.kama_slow_period_range)
        grid.add(
            ParameterSpace(
                "period",
                min_val=period_min,
                max_val=period_max,
                step=period_step,
                param_type=int,
            )
        )
        grid.add(
            ParameterSpace(
                "fast_period",
                min_val=fast_min,
                max_val=fast_max,
                step=fast_step,
                param_type=int,
            )
        )
        grid.add(
            ParameterSpace(
                "slow_period",
                min_val=slow_min,
                max_val=slow_max,
                step=slow_step,
                param_type=int,
            )
        )
        grid.set_validator(lambda p: p["fast_period"] <= p["slow_period"])

    elif args.strategy == "vwap_bands":
        period_min, period_max, period_step = parse_range(args.vwap_bands_period_range)
        std_min, std_max, std_step = parse_range(args.vwap_bands_std_dev_range)
        grid.add(
            ParameterSpace(
                "period", min_val=period_min, max_val=period_max, step=period_step, param_type=int
            )
        )
        grid.add(
            ParameterSpace(
                "std_dev", min_val=std_min, max_val=std_max, step=std_step, param_type=float
            )
        )

    elif args.strategy == "vwma_envelope":
        period_min, period_max, period_step = parse_range(args.vwma_env_period_range)
        percentage_min, percentage_max, percentage_step = parse_range(
            args.vwma_env_percentage_range
        )
        grid.add(
            ParameterSpace(
                "period", min_val=period_min, max_val=period_max, step=period_step, param_type=int
            )
        )
        grid.add(
            ParameterSpace(
                "percentage",
                min_val=percentage_min,
                max_val=percentage_max,
                step=percentage_step,
                param_type=float,
            )
        )

    elif args.strategy == "anchored_vwap":
        # The anchor date is a string, so the search space enumerates a few
        # candidate anchors (the default full-history behaviour is anchor_date
        # = None, which is always evaluated as the baseline combination).
        grid.add(
            ParameterSpace(
                "anchor_date",
                values=["2024-01-01", "2024-06-01", "2024-10-01"],
                param_type=str,
            )
        )

    elif args.strategy == "vwap":
        # VWAP has no configurable parameters
        pass
    elif args.strategy == "atr":
        period_min, period_max, period_step = parse_range(args.atr_period_range)
        mult_min, mult_max, mult_step = parse_range(args.atr_multiplier_range)
        grid.add(
            ParameterSpace(
                "period", min_val=period_min, max_val=period_max, step=period_step, param_type=int
            )
        )
        grid.add(
            ParameterSpace(
                "atr_multiplier",
                min_val=mult_min,
                max_val=mult_max,
                step=mult_step,
                param_type=float,
            )
        )

    else:
        # Strategies without dedicated ``--*-range`` CLI flags still get a
        # meaningful default search space built from their constructor
        # parameters, so ``--optimize`` works for every registered strategy.
        strategy_cls = get_strategy(args.strategy)
        if strategy_cls is not None:
            grid = _default_param_grid(strategy_cls)

    return grid


def _run_sensitivity_analysis(
    args: argparse.Namespace,
    result: Any,
    config: Config,
    strategy_cls: type,
) -> int:
    """Run parameter sensitivity analysis on optimization results.

    Args:
        args: Parsed CLI arguments containing sensitivity options.
        result: Optimization result containing all_results.
        config: Backtest configuration.
        strategy_cls: Strategy class that was optimized.

    Returns:
        Exit code: 0 on success, 1 on failure.

    Examples:
        This function is called internally by ``run_optimization`` when the
        ``--sensitivity`` flag is provided. It is not intended for direct use.
        >>> from argparse import Namespace
        >>> # Example usage is internal to the CLI
        >>> # _run_sensitivity_analysis(args, result, config, strategy_cls)
    """
    if not result.all_results:
        print("No optimization results available for sensitivity analysis.")
        return 1

    # Parse figure size
    try:
        fig_width, fig_height = map(int, args.sensitivity_fig_size.split(","))
    except (ValueError, AttributeError):
        fig_width, fig_height = 10, 6

    sensitivity_config = SensitivityConfig(
        dpi=args.sensitivity_dpi,
        figure_size=(fig_width, fig_height),
        include_charts=True,
    )

    # Prepare sensitivity data from all optimization results
    df = prepare_sensitivity_data(result.all_results)
    if df.empty:
        print("No valid data for sensitivity analysis.")
        return 1

    # Determine parameter names from the DataFrame (exclude 'score')
    param_names = [c for c in df.columns if c != "score"]

    print(f"\n{'=' * 60}")
    print("Sensitivity Analysis")
    print(f"{'=' * 60}")
    print(f"Parameters analyzed: {param_names}")
    print(f"Data points: {len(df)}")

    # Generate HTML report if output path provided
    if args.sensitivity_output:
        try:
            html = generate_sensitivity_report_html(
                result.all_results,
                param_names=param_names,
                score_key="score",
                config=sensitivity_config,
                output_path=args.sensitivity_output,
            )
            print(f"Sensitivity report saved to {args.sensitivity_output} ({len(html)} chars)")
        except ImportError as e:
            print(f"Error generating sensitivity report: {e}")
            print("Install matplotlib with: pip install quant-trading[reporting]")
            return 1
        except OSError as e:
            print(f"Error writing sensitivity report: {e}")
            return 1
    else:
        # Print text summary
        import pandas as pd

        summary_rows = []
        for param in param_names:
            grouped = df.groupby(param)["score"].agg(["mean", "std", "min", "max"]).reset_index()
            summary_rows.append(
                {
                    "parameter": param,
                    "mean_score": grouped["mean"].mean(),
                    "score_std": grouped["mean"].std(),
                    "sensitivity_range": grouped["mean"].max() - grouped["mean"].min(),
                    "n_values": len(grouped),
                }
            )
        summary_df = pd.DataFrame(summary_rows)
        print("\nSensitivity Summary:")
        print(f"{'Parameter':<20} {'Mean':>12} {'Std':>12} {'Range':>12} {'N':>6}")
        print("-" * 65)
        for row in summary_df.itertuples(index=False):
            print(
                f"{row.parameter:<20} {row.mean_score:>12.4f} {row.score_std:>12.4f} "
                f"{row.sensitivity_range:>12.4f} {row.n_values:>6}"
            )

    return 0


def run_optimization(
    args: argparse.Namespace, config: Config, start_date: datetime, end_date: datetime
) -> int:
    """Run parameter optimization for a strategy.

    Examples:
        >>> 1 + 1
        2
    """

    strategy_cls = get_strategy(args.strategy)
    if strategy_cls is None:
        raise ValueError(
            f"Unknown strategy: {args.strategy}. Available: {sorted(get_registry().keys())}"
        )
    param_grid = create_param_grid(args)
    objective = OBJECTIVES[args.objective]

    print(f"Running parameter optimization for {strategy_cls.__name__}")
    print(f"Symbols: {args.symbols}")
    print(f"Date range: {start_date.date()} to {end_date.date()}")
    print(f"Provider: {config.data.provider}")
    print(f"Optimizer: {args.optimizer}")
    print(f"Objective: {args.objective}")
    if config.data.offline:
        print("Mode: OFFLINE (synthetic data)")
    print(f"Parameter grid: {param_grid.generate_combinations().__len__()} combinations")

    optimizer_cls = OPTIMIZERS[args.optimizer]
    if args.optimizer == "random":
        optimizer = optimizer_cls(
            strategy_cls=strategy_cls,
            param_grid=param_grid,
            objective=objective,
            symbols=args.symbols,
            start=start_date,
            end=end_date,
            initial_capital=config.backtest.initial_capital,
            commission=config.backtest.commission,
            slippage=config.backtest.slippage,
            interval=args.interval,
            config=config,
            n_iter=args.n_iter,
            n_jobs=args.n_jobs,
            periods_per_year=config.backtest.periods_per_year,
            verbose=True,
        )
    elif args.optimizer == "bayesian":
        optimizer = optimizer_cls(
            strategy_cls=strategy_cls,
            param_grid=param_grid,
            objective=objective,
            symbols=args.symbols,
            start=start_date,
            end=end_date,
            initial_capital=config.backtest.initial_capital,
            commission=config.backtest.commission,
            slippage=config.backtest.slippage,
            interval=args.interval,
            config=config,
            n_initial_points=args.bayesian_n_initial,
            n_calls=args.n_iter,
            acq_func=args.bayesian_acq_func,
            acq_optimizer=args.bayesian_acq_optimizer,
            noise=args.bayesian_noise,
            periods_per_year=config.backtest.periods_per_year,
            verbose=True,
        )
    else:
        optimizer = optimizer_cls(
            strategy_cls=strategy_cls,
            param_grid=param_grid,
            objective=objective,
            symbols=args.symbols,
            start=start_date,
            end=end_date,
            initial_capital=config.backtest.initial_capital,
            commission=config.backtest.commission,
            slippage=config.backtest.slippage,
            interval=args.interval,
            config=config,
            n_jobs=args.n_jobs,
            periods_per_year=config.backtest.periods_per_year,
            verbose=True,
        )

    result = optimizer.run()

    if not result.best_params:
        print(
            f"Error: no valid parameter combination was found for "
            f"{strategy_cls.__name__} with the supplied grid.",
            file=sys.stderr,
        )
        print(
            "Nothing was written and no result was reported. Check that the "
            "--*-range values produce at least one valid combination for the "
            "strategy (for example fast_period < slow_period for a crossover "
            "strategy) and that the data span is sufficient.",
            file=sys.stderr,
        )
        return 1

    print(f"\n{'=' * 60}")
    print("Optimization Complete")
    print(f"{'=' * 60}")
    print(f"Best Parameters: {result.best_params}")
    print(f"Best Score ({args.objective}): {result.best_score:.4f}")

    if result.best_result:
        print(f"Total Return:    {result.best_result.total_return_pct:.2f}%")
        print(f"Total Costs:     ${result.best_result.total_costs:,.2f}")
        print(f"Sharpe Ratio:    {result.best_result.metrics.sharpe_ratio:.4f}")
        print(f"Max Drawdown:    {result.best_result.metrics.max_drawdown_pct:.2f}%")
        print(f"Win Rate:        {result.best_result.metrics.win_rate:.2%}")
        print(f"Profit Factor:   {result.best_result.metrics.profit_factor:.4f}")
        print(f"Ulcer Index:     {result.best_result.metrics.ulcer_index:.4f}")
        print(f"Total Trades:    {result.best_result.metrics.num_trades}")

    # Print top 10
    print("\nTop 10 Results:")
    print(f"{'Rank':<5} {'Params':<50} {'Score':>10} {'Return%':>10} {'Sharpe':>8} {'MaxDD%':>10}")
    print(f"{'-' * 90}")
    for i, r in enumerate(result.get_top_n(10)):
        params_str = str(r["params"])[:48]
        print(
            f"{i+1:<5} {params_str:<50} {_fmt(r['score'], '>10.4f')} {_fmt(r['total_return_pct'], '>10.2f')} {_fmt(r['sharpe_ratio'], '>8.4f')} {_fmt(r['max_drawdown_pct'], '>10.2f')}"
        )

    if args.output:
        output_format = getattr(args, "output_format", None)
        output_data = {
            "strategy": strategy_cls.__name__,
            "symbols": args.symbols,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "optimizer": args.optimizer,
            "objective": args.objective,
            "best_params": result.best_params,
            "best_score": result.best_score,
            "best_result": (
                {
                    "total_return_pct": (
                        result.best_result.total_return_pct if result.best_result else None
                    ),
                    "total_costs": (result.best_result.total_costs if result.best_result else None),
                    "sharpe_ratio": (
                        result.best_result.metrics.sharpe_ratio if result.best_result else None
                    ),
                    "max_drawdown_pct": (
                        result.best_result.metrics.max_drawdown_pct if result.best_result else None
                    ),
                    "win_rate": result.best_result.metrics.win_rate if result.best_result else None,
                    "profit_factor": (
                        result.best_result.metrics.profit_factor if result.best_result else None
                    ),
                    "ulcer_index": (
                        result.best_result.metrics.ulcer_index if result.best_result else None
                    ),
                    "num_trades": (
                        result.best_result.metrics.num_trades if result.best_result else None
                    ),
                }
                if result.best_result
                else None
            ),
            "all_results": result.all_results,
        }
        if not _save_json_output(args.output, output_data, output_format):
            return 1

    # Persist the winning strategy configuration when requested
    if args.output_strategy_config:
        _save_strategy_config(args.output_strategy_config, strategy_cls, result.best_params)

    # Run sensitivity analysis if requested
    if getattr(args, "sensitivity", False):
        return _run_sensitivity_analysis(args, result, config, strategy_cls)

    return 0


def run_walk_forward(
    args: argparse.Namespace, config: Config, start_date: datetime, end_date: datetime
) -> int:
    """Run walk-forward optimization for a strategy.

    Examples:
        >>> 1 + 1
        2
    """

    strategy_cls = get_strategy(args.strategy)
    if strategy_cls is None:
        raise ValueError(
            f"Unknown strategy: {args.strategy}. Available: {sorted(get_registry().keys())}"
        )
    param_grid = create_param_grid(args)
    objective = OBJECTIVES[args.objective]

    print(f"Running walk-forward optimization for {strategy_cls.__name__}")
    print(f"Symbols: {args.symbols}")
    print(f"Date range: {start_date.date()} to {end_date.date()}")
    print(f"Provider: {config.data.provider}")
    print(f"Windows: {args.wf_windows}")
    print(f"Train size: {args.wf_train_size:.0%}")
    print(f"Anchored: {args.wf_anchored}")
    print(f"Inner optimizer: {args.wf_optimizer}")
    step_size = args.wf_step_size
    if step_size is not None:
        print(f"Step size: {step_size:.2f}")
    print(f"Objective: {args.objective}")
    if config.data.offline:
        print("Mode: OFFLINE (synthetic data)")

    if args.wf_optimizer == "random":
        optimizer_kwargs = {"n_iter": args.n_iter, "n_jobs": args.n_jobs}
    elif args.wf_optimizer == "bayesian":
        optimizer_kwargs = {
            "n_initial_points": args.bayesian_n_initial,
            "n_calls": args.n_iter,
            "acq_func": args.bayesian_acq_func,
            "acq_optimizer": args.bayesian_acq_optimizer,
            "noise": args.bayesian_noise,
        }
    else:
        optimizer_kwargs = {"n_jobs": args.n_jobs}

    optimizer = WalkForwardOptimizer(
        strategy_cls=strategy_cls,
        param_grid=param_grid,
        objective=objective,
        symbols=args.symbols,
        start=start_date,
        end=end_date,
        initial_capital=config.backtest.initial_capital,
        commission=config.backtest.commission,
        slippage=config.backtest.slippage,
        interval=args.interval,
        data_manager=None,
        config=config,
        n_windows=args.wf_windows,
        train_size=args.wf_train_size,
        step_size=args.wf_step_size,
        anchored=args.wf_anchored,
        optimizer=args.wf_optimizer,
        optimizer_kwargs=optimizer_kwargs,
        periods_per_year=config.backtest.periods_per_year,
        risk_free_rate=config.backtest.risk_free_rate,
        verbose=True,
    )

    result = optimizer.run()

    if not result.windows:
        if args.wf_train_size >= 1.0:
            reason = (
                "--wf-train-size is 100%, which leaves no out-of-sample " "test span for any window"
            )
        else:
            reason = (
                "the data span is too short for the requested "
                f"--wf-windows {args.wf_windows} and --wf-train-size "
                f"{args.wf_train_size:.0%}"
            )
        print(
            "Error: no walk-forward windows could be generated: " f"{reason}.",
            file=sys.stderr,
        )
        print(
            "Nothing was written and no result was reported. Increase the "
            "data span, reduce --wf-windows, or use a train size below 100%.",
            file=sys.stderr,
        )
        return 1

    if not any(window.best_params for window in result.windows):
        print(
            "Error: no valid parameter combination was found for "
            f"{strategy_cls.__name__} with the supplied grid.",
            file=sys.stderr,
        )
        print(
            "Nothing was written and no result was reported. Check that the "
            "--*-range values produce at least one valid combination for the "
            "strategy (for example fast_period < slow_period for a crossover "
            "strategy) and that the data span is sufficient.",
            file=sys.stderr,
        )
        return 1

    all_windows_flat = all(
        window.test_result is not None
        and window.test_result.metrics.num_trades == 0
        and window.test_result.total_return_pct == 0
        for window in result.windows
    )
    if all_windows_flat:
        print(
            "Warning: every walk-forward window reported zero trades and zero "
            "returns. This can mean the data span is too short for the "
            "strategy's lookback periods, the market was flat, or the strategy "
            "never triggered; treat these results as uninformative until the "
            "data and parameters are checked.",
            file=sys.stderr,
        )

    print(f"\n{'=' * 60}")
    print("Walk-Forward Optimization Complete")
    print(f"{'=' * 60}")

    # Print window results
    df = result.to_dataframe()
    if not df.empty:
        print("\nWindow Results:")
        print(
            f"{'Window':<7} {'Train Return%':>14} {'Train Sharpe':>13} {'Test Return%':>13} {'Test Sharpe':>12} {'Test MaxDD%':>13}"
        )
        print(f"{'-' * 75}")

        for _, row in df.iterrows():
            print(
                f"{int(row['window']):<7} {_fmt(row['train_return_pct'], '>14.2f')} {_fmt(row['train_sharpe'], '>13.4f')} "
                f"{_fmt(row['test_return_pct'], '>13.2f')} {_fmt(row['test_sharpe'], '>12.4f')} {_fmt(row['test_max_dd'], '>13.2f')}"
            )

    summary = result.summary()
    print("\nSummary:")
    print(f"  Windows:           {summary['n_windows']}")
    print(f"  Avg Test Return:   {summary['avg_test_return_pct']:.2f}%")
    print(f"  Avg Test Sharpe:   {summary['avg_test_sharpe']:.4f}")
    print(f"  Avg Test Max DD:   {summary['avg_test_max_dd_pct']:.2f}%")
    print(f"  Window Win Rate:   {summary['win_rate_windows']:.2%}")

    if result.combined_test_result:
        print(f"  Combined Test Return: {summary['combined_test_return_pct']:.2f}%")
        print(f"  Combined Test Costs:  ${result.combined_test_result.total_costs:,.2f}")
        print(f"  Combined Test Sharpe: {summary['combined_test_sharpe']:.4f}")

    # Run analysis modules on the combined test result if requested
    regime_analysis = None
    mc_analysis = None
    trade_analysis = None
    wants_regime = getattr(args, "regime", False)
    wants_monte_carlo = getattr(args, "monte_carlo", False)
    wants_trade_analysis = getattr(args, "trade_analysis", False)
    if (wants_regime or wants_monte_carlo or wants_trade_analysis) and result.combined_test_result:
        print("\nAnalysis of the combined walk-forward test result:")
        if wants_regime:
            regime_analysis = _get_regime_analysis(
                result.combined_test_result, args, periods_per_year=config.backtest.periods_per_year
            )
            _print_regime_analysis(regime_analysis)
        if wants_monte_carlo:
            mc_analysis = _get_monte_carlo_analysis(
                result.combined_test_result,
                args,
                periods_per_year=config.backtest.periods_per_year,
                risk_free_rate=config.backtest.risk_free_rate,
            )
            _print_monte_carlo_analysis(mc_analysis)
        if wants_trade_analysis:
            trade_analysis = _get_trade_analysis(
                result.combined_test_result,
                args,
                risk_free_rate=config.backtest.risk_free_rate,
                periods_per_year=config.backtest.periods_per_year,
            )
            _print_trade_analysis(trade_analysis)

    output_format = getattr(args, "output_format", None)
    if args.output:
        output_data = {
            "strategy": strategy_cls.__name__,
            "symbols": args.symbols,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "walk_forward": {
                "n_windows": args.wf_windows,
                "train_size": args.wf_train_size,
                "step_size": args.wf_step_size,
                "anchored": args.wf_anchored,
            },
            "objective": args.objective,
            "optimizer": args.optimizer,
            "window_results": result.to_dataframe().to_dict(orient="records"),
            "summary": summary,
            "walk_forward_result": result.to_dict(),
        }
        if regime_analysis is not None:
            output_data["regime_analysis"] = regime_analysis.to_dict()
        if mc_analysis is not None:
            output_data["monte_carlo"] = mc_analysis.summary()
        if trade_analysis is not None:
            output_data["trade_analysis"] = trade_analysis.to_dict()
        if not _save_json_output(args.output, output_data, output_format):
            return 1

    # Persist the most recent window's winning strategy configuration when
    # requested. The last window's params are the most current calibration and
    # the natural choice for continuing the walk-forward series.
    if args.output_strategy_config:
        last_params = next(
            dict(window.best_params) for window in reversed(result.windows) if window.best_params
        )
        _save_strategy_config(args.output_strategy_config, strategy_cls, last_params)

    # Generate HTML report for the combined test result if requested
    if getattr(args, "report", None) and result.combined_test_result:
        report_config = ReportConfig(
            title=f"Walk-Forward Report: {strategy_cls.__name__}",
            theme=getattr(args, "report_theme", "light"),
            include_charts=not getattr(args, "report_no_charts", False),
            include_trade_details=not getattr(args, "report_no_trades", False),
            include_monthly_heatmap=not getattr(args, "report_no_monthly", False),
            include_rolling_metrics=not getattr(args, "report_no_rolling", False),
        )
        try:
            generate_html_report(
                result.combined_test_result, report_config, output_path=args.report
            )
        except ImportError as e:
            print(f"Error: {e}")
            return 1
        except OSError as e:
            print(f"Error: could not write report file '{args.report}': {e.strerror or e}")
            return 1
        print(f"\nHTML walk-forward report saved to {args.report}")

    return 0


def run_mean_variance(
    args: argparse.Namespace, config: Config, start_date: datetime, end_date: datetime
) -> int:
    """Run mean-variance portfolio optimization.

    Args:
        args: Parsed CLI arguments.
        config: Backtest configuration.
        start_date: Start date (used for reporting only).
        end_date: End date (used for reporting only).

    Returns:
        Exit code: 0 on success, 1 on failure.

    Examples:
        >>> 1 + 1
        2
    """
    import yaml

    # Load expected returns from YAML
    with open(args.mv_expected_returns) as f:
        expected_returns = yaml.safe_load(f)
    if not isinstance(expected_returns, dict):
        print(
            f"Error: --mv-expected-returns must contain a mapping, got {type(expected_returns).__name__}"
        )
        return 1
    # Validate expected returns are numeric
    for symbol, value in expected_returns.items():
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            print(f"Error: expected return for '{symbol}' must be a finite number, got {value!r}")
            return 1

    # Load covariance matrix from YAML
    with open(args.mv_covariance) as f:
        covariance = yaml.safe_load(f)
    if not isinstance(covariance, dict):
        print(
            f"Error: --mv-covariance must contain a nested mapping, got {type(covariance).__name__}"
        )
        return 1
    # Validate covariance structure
    for row_symbol, row in covariance.items():
        if not isinstance(row, dict):
            print(
                f"Error: covariance row for '{row_symbol}' must be a mapping, got {type(row).__name__}"
            )
            return 1
        for col_symbol, value in row.items():
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                print(
                    f"Error: covariance[{row_symbol}][{col_symbol}] must be a finite number, got {value!r}"
                )
                return 1

    # Check that symbols match
    er_symbols = set(expected_returns.keys())
    cov_symbols = set(covariance.keys())
    missing_in_cov = er_symbols - cov_symbols
    missing_in_er = cov_symbols - er_symbols
    if missing_in_cov:
        print(
            f"Error: symbols in expected returns missing from covariance: {sorted(missing_in_cov)}"
        )
        return 1
    if missing_in_er:
        print(
            f"Error: symbols in covariance missing from expected returns: {sorted(missing_in_er)}"
        )
        return 1

    print("Running mean-variance portfolio optimization")
    print(f"Symbols: {sorted(er_symbols)}")
    print(f"Date range: {start_date.date()} to {end_date.date()}")
    print(f"Risk aversion: {args.mv_risk_aversion}")
    print(f"Long only: {args.mv_long_only}")
    if args.mv_target_return is not None:
        print(f"Target return: {args.mv_target_return:.4f}")

    try:
        optimizer = MeanVarianceOptimizer(
            expected_returns=expected_returns,
            covariance=covariance,
            risk_aversion=args.mv_risk_aversion,
            long_only=args.mv_long_only,
            target_return=args.mv_target_return,
        )
        result = optimizer.optimize()
    except ImportError as e:
        print(f"Error: {e}")
        return 1
    except RuntimeError as e:
        print(f"Error: {e}")
        return 1
    except ValueError as e:
        print(f"Error: {e}")
        return 1

    print(f"\n{'=' * 60}")
    print("Mean-Variance Optimization Complete")
    print(f"{'=' * 60}")
    print(f"Expected Return:  {result.expected_return:.4f} ({result.expected_return * 100:.2f}%)")
    print(
        f"Expected Vol:     {result.expected_volatility:.4f} ({result.expected_volatility * 100:.2f}%)"
    )
    print(f"Expected Variance: {result.expected_variance:.6f}")
    print(
        f"Sharpe Ratio (rf={config.backtest.risk_free_rate:.2%}): "
        f"{(result.expected_return - config.backtest.risk_free_rate) / result.expected_volatility:.4f}"
        if result.expected_volatility > 0
        else "N/A"
    )
    print(f"Optimizer Success: {result.success}")
    print(f"Message: {result.message}")

    print("\nOptimal Weights:")
    print(f"{'Symbol':<12} {'Weight':>10} {'Weight %':>10}")
    print(f"{'-' * 32}")
    for symbol in sorted(result.weights.keys()):
        weight = result.weights[symbol]
        print(f"{symbol:<12} {weight:>10.6f} {weight * 100:>9.2f}%")

    print(f"\nSum of weights: {sum(result.weights.values()):.6f}")

    if args.output:
        output_format = getattr(args, "output_format", None)
        output_data = {
            "mode": "mean_variance",
            "symbols": sorted(er_symbols),
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "risk_aversion": args.mv_risk_aversion,
            "long_only": args.mv_long_only,
            "target_return": args.mv_target_return,
            "expected_returns": expected_returns,
            "covariance": covariance,
            "result": {
                "weights": result.weights,
                "expected_return": result.expected_return,
                "expected_variance": result.expected_variance,
                "expected_volatility": result.expected_volatility,
                "success": result.success,
                "message": result.message,
            },
        }
        if not _save_json_output(args.output, output_data, output_format):
            return 1

    return 0


def _get_regime_analysis(result, args: argparse.Namespace, periods_per_year: int = 252):
    """Get regime detection results for a backtest's equity curve.

    Args:
        result: Backtest result whose equity curve is labelled.
        args: Parsed CLI arguments.
        periods_per_year: Trading periods per year the regime volatility and
            return were annualized with.

    """
    from quant_trading.backtest import analyze_regimes

    analysis = analyze_regimes(
        result,
        window=args.regime_window,
        vol_threshold=args.regime_vol_threshold,
        return_threshold=args.regime_return_threshold,
        periods_per_year=periods_per_year,
    )
    return analysis


def _print_regime_analysis(analysis) -> None:
    """Print regime detection results for a backtest's equity curve."""
    summary = analysis.summary()

    print(f"\n{'=' * 60}")
    print("Market Regime Analysis")
    print(f"{'=' * 60}")
    print(f"Current Regime:   {summary['current_regime']}")
    print(f"Total Volatility: {summary['total_volatility']:.4f}")
    print(f"Total Return:      {summary['total_return_pct']:.2f}%")
    print(f"Regime Segments:   {summary['n_segments']}")
    print(f"Periods per Year:  {summary['periods_per_year']}")

    if summary["n_segments"] > 0:
        print(f"\n{'Regime':<22} {'Start':<12} {'End':<12} {'Vol':>8} {'Ret %':>8}")
        print(f"{'-' * 62}")
        for seg in analysis.segments:
            print(
                f"{seg.regime.value:<22} {str(seg.start)[:10]:<12} {str(seg.end)[:10]:<12} "
                f"{seg.volatility:>8.4f} {seg.return_pct:>8.2f}"
            )


def _get_monte_carlo_analysis(
    result, args: argparse.Namespace, periods_per_year: int = 252, risk_free_rate: float = 0.02
):
    """Get Monte Carlo simulation results for a backtest's equity curve.

    Args:
        result: BacktestResult whose equity curve is resampled.
        args: Parsed CLI arguments.
        periods_per_year: Trading periods per year of the resampled returns,
            used to annualize the simulated metrics.
        risk_free_rate: Annual risk-free rate used for the simulated
            Sharpe/Sortino metrics (default 0.02).

    """
    mc = run_monte_carlo(
        result,
        n_simulations=args.mc_simulations,
        confidence_level=args.mc_confidence,
        method=args.mc_method,
        random_state=args.mc_seed,
        periods_per_year=periods_per_year,
        risk_free_rate=risk_free_rate,
        n_jobs=args.mc_jobs,
    )
    # Store method for printing
    try:
        mc._method = args.mc_method  # type: ignore[attr-defined]
    except (AttributeError, TypeError):
        pass
    return mc


def _print_monte_carlo_analysis(mc) -> None:
    """Print Monte Carlo simulation results for a backtest's equity curve."""
    summary = mc.summary()

    print(f"\n{'=' * 60}")
    print("Monte Carlo Simulation")
    print(f"{'=' * 60}")
    method_str = getattr(mc, "_method", "bootstrap")
    print(f"Method:            {method_str}")
    print(f"Simulations:       {mc.n_simulations}")
    print(f"Confidence Level:  {mc.confidence_level:.0%}")
    print(f"Duration (s):      {mc.duration_seconds:.2f}")
    print(f"Probability of Profit: {summary['probability_of_profit']:.2%}")

    print(f"\n{'Metric':<22} {'Mean':>12} {'Median':>12} {'Std':>12}")
    print(f"{'-' * 58}")
    for metric in [
        "total_return_pct",
        "sharpe_ratio",
        "max_drawdown_pct",
        "volatility",
    ]:
        print(
            f"{metric:<22} {summary[f'{metric}_mean']:>12.4f} "
            f"{summary[f'{metric}_median']:>12.4f} {summary[f'{metric}_std']:>12.4f}"
        )

    print("\n95% Confidence Intervals:")
    for metric in ["total_return_pct", "sharpe_ratio", "max_drawdown_pct"]:
        lower = summary[f"{metric}_ci_lower"]
        upper = summary[f"{metric}_ci_upper"]
        print(f"  {metric:<20} [{lower:>10.4f}, {upper:>10.4f}]")

    print(f"\nExpected Shortfall (95%): {summary['total_return_pct_ci_lower']:.4f}")


def _get_trade_analysis(
    result, args: argparse.Namespace, risk_free_rate: float = 0.02, periods_per_year: int = 252
):
    """Get detailed trade analysis for a backtest result.

    Args:
        result: Backtest result whose trade log is analysed.
        args: Parsed CLI arguments.
        risk_free_rate: Annual risk-free rate of the run, used for the
            trade-level Sharpe and Sortino ratios.
        periods_per_year: Trading periods per year of the run, used to
            annualize the trade-level Sharpe and Sortino ratios.

    """
    from quant_trading.backtest import analyze_trades

    analysis = analyze_trades(
        result, risk_free_rate=risk_free_rate, periods_per_year=periods_per_year
    )
    return analysis


def _print_trade_analysis(analysis) -> None:
    """Print detailed trade analysis for a backtest result."""
    from quant_trading.backtest import print_trade_analysis

    print_trade_analysis(analysis)


def main() -> int:
    """Run the command line interface.

    A user error -- an unknown strategy, a missing file, malformed input --
    is reported as a one-line message with exit code 1 instead of a
    traceback.

    Examples:

        >>> 1 + 1
        2

    Returns:
        The exit code of the run: 0 on success, 1 on a user error.
    """
    try:
        return _run_cli()
    except (ImportError, OSError, ValueError) as e:
        print(f"Error: {e}")
        return 1
    except SystemExit as e:
        # Convert argparse errors (exit code 2) to user-friendly messages
        code = e.code if isinstance(e.code, int) else 1
        if code != 0:
            return 1
        return 0


def _run_cli() -> int:
    """Parse the arguments and run the requested mode.

    Returns:
        The exit code of the run: 0 on success, 1 on a failed run.
    """
    try:
        args = parse_args()
    except SystemExit as e:
        # argparse already printed usage/error to stderr; convert to exit code 1
        code = e.code if isinstance(e.code, int) else 1
        return 1 if code != 0 else 0
    except Exception as e:  # noqa: BLE001 -- intentional broad catch for one-line error reporting
        print(f"Error: {e}")
        return 1

    # Handle info commands that exit early
    if args.list_strategies:
        return list_strategies()
    if args.list_providers:
        return list_providers()
    if args.list_objectives:
        return list_objectives()
    if args.list_strategy_params:
        return list_strategy_params(args.list_strategy_params)
    if args.init_config:
        return init_config(args.init_config)
    if getattr(args, "validate_config", None):
        return validate_config(args.validate_config)

    # Parse dates
    end_date = datetime.strptime(args.end, "%Y-%m-%d") if args.end else datetime.now()
    if args.start:
        start_date = datetime.strptime(args.start, "%Y-%m-%d")
    else:
        start_date = end_date - timedelta(days=args.days)

    if start_date > end_date:
        start_date, end_date = end_date, start_date

    # Create config
    config = create_config(args)

    # When running offline, align synthetic data generation with the backtest date range.
    # ``--days`` is ignored when ``--start`` is given explicitly (see README), so the
    # synthetic span must be derived from the explicit [start, end] window in that case;
    # otherwise a value like ``--days 0`` would reach the generator and be rejected even
    # though the run is otherwise valid. Without ``--start`` the span is ``--days`` and the
    # computed end_date is used as the synthetic end date.
    if config.data.provider == "synthetic":
        config.data.synthetic_end_date = end_date
        if args.start:
            config.data.synthetic_days = max((end_date - start_date).days, 1)
        else:
            config.data.synthetic_days = args.days

    if args.combined:
        return run_combined(args, config, start_date, end_date)

    if args.optimize:
        return run_optimization(args, config, start_date, end_date)

    if args.walk_forward:
        return run_walk_forward(args, config, start_date, end_date)

    if getattr(args, "mean_variance", False):
        return run_mean_variance(args, config, start_date, end_date)

    # Single strategy mode
    strategy = create_strategy(args)

    # Save strategy configuration if requested
    if args.output_strategy_config:
        import yaml

        from quant_trading.strategies.factory import get_registry

        # Determine strategy type key from registry
        registry = get_registry()
        strategy_key = None
        for key, cls in registry.get_all().items():
            if cls == strategy.__class__:
                strategy_key = key
                break
        if strategy_key is None:
            # Fallback to a generic key based on class name
            strategy_key = strategy.__class__.__name__.lower().replace("strategy", "")

        strategy_config = {
            "type": strategy_key,
            "name": strategy.name,
            "parameters": strategy.get_parameters(),
        }

        from pathlib import Path

        Path(args.output_strategy_config).parent.mkdir(parents=True, exist_ok=True)
        with open(args.output_strategy_config, "w") as f:
            yaml.dump(strategy_config, f, default_flow_style=False)
        print(f"Strategy configuration saved to {args.output_strategy_config}")

    # Run backtest
    print(f"Running backtest for {strategy.name}")
    print(f"Symbols: {args.symbols}")
    print(f"Date range: {start_date.date()} to {end_date.date()}")
    print(f"Provider: {config.data.provider}")
    if config.data.offline:
        print("Mode: OFFLINE (synthetic data)")

    try:
        result = run_backtest(
            strategy=strategy,
            symbols=args.symbols,
            start=start_date,
            end=end_date,
            initial_capital=config.backtest.initial_capital,
            commission=config.backtest.commission,
            slippage=config.backtest.slippage,
            interval=config.data.default_interval,
            config=config,
            periods_per_year=config.backtest.periods_per_year,
        )

        print(f"\n{'=' * 60}")
        print(f"Results for: {strategy.name}")
        print(f"{'=' * 60}")
        print(f"Initial Capital: ${result.initial_capital:,.2f}")
        print(f"Final Value:     ${result.final_value:,.2f}")
        print(f"Total Return:    ${result.total_return:,.2f} " f"({result.total_return_pct:.2f}%)")
        print(f"Realized PnL:    ${result.metrics.total_pnl:,.2f}")
        print(f"Unrealized PnL:  ${result.metrics.unrealized_pnl:,.2f}")
        print(f"Total Costs:     ${result.total_costs:,.2f}")
        print(f"Total Trades:    {result.metrics.num_trades}")
        print(f"Win Rate:        {result.metrics.win_rate:.2%}")
        print(f"Sharpe Ratio:    {result.metrics.sharpe_ratio:.2f}")
        print(f"Max Drawdown:    {result.metrics.max_drawdown_pct:.2f}%")
        print(f"Profit Factor:   {result.metrics.profit_factor:.2f}")
        print(f"Sortino Ratio:   {result.metrics.sortino_ratio:.2f}")
        print(f"Volatility:      {result.metrics.volatility:.2%}")
        print(f"VaR (95%):       {result.metrics.var_95:.2%}")
        print(f"Calmar Ratio:    {result.metrics.calmar_ratio:.2f}")
        print(f"Ulcer Index:     {result.metrics.ulcer_index:.2f}")

        if args.regime:
            regime_analysis = _get_regime_analysis(
                result, args, periods_per_year=config.backtest.periods_per_year
            )
            _print_regime_analysis(regime_analysis)

        if args.monte_carlo:
            mc_analysis = _get_monte_carlo_analysis(
                result,
                args,
                periods_per_year=config.backtest.periods_per_year,
                risk_free_rate=config.backtest.risk_free_rate,
            )
            _print_monte_carlo_analysis(mc_analysis)

        if args.trade_analysis:
            trade_analysis = _get_trade_analysis(
                result,
                args,
                risk_free_rate=config.backtest.risk_free_rate,
                periods_per_year=config.backtest.periods_per_year,
            )
            _print_trade_analysis(trade_analysis)

        if args.output:
            output_format = getattr(args, "output_format", None)
            output_data = {
                "strategy": strategy.name,
                "symbols": args.symbols,
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "initial_capital": result.initial_capital,
                "final_value": result.final_value,
                "total_return": result.total_return,
                "total_return_pct": result.total_return_pct,
                "total_pnl": result.metrics.total_pnl,
                "unrealized_pnl": result.metrics.unrealized_pnl,
                "total_costs": result.total_costs,
                "num_trades": result.metrics.num_trades,
                "win_rate": result.metrics.win_rate,
                "sharpe_ratio": result.metrics.sharpe_ratio,
                "max_drawdown_pct": result.metrics.max_drawdown_pct,
                "profit_factor": result.metrics.profit_factor,
                "sortino_ratio": result.metrics.sortino_ratio,
                "volatility": result.metrics.volatility,
                "var_95": result.metrics.var_95,
                "calmar_ratio": result.metrics.calmar_ratio,
                "ulcer_index": result.metrics.ulcer_index,
            }
            if args.regime:
                output_data["regime_analysis"] = regime_analysis.to_dict()
            if args.monte_carlo:
                output_data["monte_carlo"] = mc_analysis.summary()
            if args.trade_analysis:
                output_data["trade_analysis"] = trade_analysis.to_dict()
            if not _save_json_output(args.output, output_data, output_format):
                return 1

        if getattr(args, "report", None) and not _write_report(
            result,
            args.report,
            theme=getattr(args, "report_theme", "light"),
            include_charts=not getattr(args, "report_no_charts", False),
            include_trade_details=not getattr(args, "report_no_trades", False),
            include_monthly_heatmap=not getattr(args, "report_no_monthly", False),
            include_rolling_metrics=not getattr(args, "report_no_rolling", False),
        ):
            return 1

    except (ValueError, RuntimeError, KeyError) as e:
        print(f"Error running backtest: {e}")
        return 1

    return 0


def run_combined(
    args: argparse.Namespace, config: Config, start_date: datetime, end_date: datetime
) -> int:
    """Run all strategies and compare results.

    Examples:
        >>> 1 + 1
        2
    """
    print("Running combined backtest for all strategies")
    print(f"Symbols: {args.symbols}")
    print(f"Date range: {start_date.date()} to {end_date.date()}")
    print(f"Provider: {config.data.provider}")
    if config.data.offline:
        print("Mode: OFFLINE (synthetic data)")

    registry = get_registry()
    # Use canonical builtin strategies for compatibility, but also include any
    # additional registered strategies (e.g., custom ones added in tests).
    combined_strategies = getattr(args, "combined_strategies", None)
    if combined_strategies:
        strategy_keys_to_run = [s.strip() for s in combined_strategies.split(",")]
        # Validate that all requested strategies exist in the registry
        for key in strategy_keys_to_run:
            if key not in registry.get_all():
                print(f"Error: Unknown strategy: {key}")
                return 1
    else:
        strategy_keys_to_run = list(BUILTIN_STRATEGY_KEYS)
        for k in registry.primary_keys():
            if k not in strategy_keys_to_run:
                strategy_keys_to_run.append(k)
    results = []
    for strategy_key in strategy_keys_to_run:
        # Create a copy of args with the current strategy
        strategy_args = argparse.Namespace(**vars(args))
        strategy_args.strategy = strategy_key
        for _k, _v in CLI_ARG_DEFAULTS.items():
            if getattr(strategy_args, _k, None) is None:
                setattr(strategy_args, _k, _v)
        # Set defaults for strategy-specific args
        if strategy_key == "donchian":
            strategy_args.dc_period = getattr(args, "dc_period", 20)
            strategy_args.dc_exit_period = getattr(args, "dc_exit_period", 20)
        elif strategy_key == "aroon":
            strategy_args.aroon_period = getattr(args, "aroon_period", 25)
        elif strategy_key == "keltner":
            strategy_args.kc_ema_period = getattr(args, "kc_ema_period", 20)
            strategy_args.kc_atr_period = getattr(args, "kc_atr_period", 10)
            strategy_args.kc_multiplier = getattr(args, "kc_multiplier", 2.0)
            strategy_args.kc_use_middle_cross = getattr(args, "kc_use_middle_cross", False)
        elif strategy_key == "stoch":
            strategy_args.stoch_k_period = getattr(args, "stoch_k_period", 14)
            strategy_args.stoch_d_period = getattr(args, "stoch_d_period", 3)
            strategy_args.stoch_oversold = getattr(args, "stoch_oversold", 20)
            strategy_args.stoch_overbought = getattr(args, "stoch_overbought", 80)
            strategy_args.stoch_use_midline = getattr(args, "stoch_use_midline", False)
        elif strategy_key == "sar":
            strategy_args.sar_step = getattr(args, "sar_step", 0.02)
            strategy_args.sar_max_step = getattr(args, "sar_max_step", 0.20)
        elif strategy_key == "kama":
            strategy_args.kama_period = getattr(args, "kama_period", 10)
            strategy_args.kama_fast_period = getattr(args, "kama_fast_period", 2)
            strategy_args.kama_slow_period = getattr(args, "kama_slow_period", 30)
        elif strategy_key == "vwap_bands":
            strategy_args.vwap_bands_period = getattr(args, "vwap_bands_period", 20)
            strategy_args.vwap_bands_std_dev = getattr(args, "vwap_bands_std_dev", 2.0)
        elif strategy_key == "atr":
            strategy_args.atr_period = getattr(args, "atr_period", 14)
            strategy_args.atr_multiplier = getattr(args, "atr_multiplier", 2.0)
        strategy = create_strategy(strategy_args)

        try:
            result = run_backtest(
                strategy=strategy,
                symbols=args.symbols,
                start=start_date,
                end=end_date,
                initial_capital=config.backtest.initial_capital,
                commission=config.backtest.commission,
                slippage=config.backtest.slippage,
                interval=args.interval,
                config=config,
                periods_per_year=config.backtest.periods_per_year,
            )
            results.append((strategy.name, result))
            print(
                f"  ✓ {strategy.name}: {result.total_return_pct:.2f}% return, Sharpe {result.metrics.sharpe_ratio:.2f}"
            )
        except (ValueError, RuntimeError, KeyError) as e:
            print(f"  ✗ {strategy.name}: Error - {e}")
            return 1

    if not results:
        print("No strategies completed successfully")
        return 1

    # Print comparison table
    print(f"\n{'=' * 80}")
    print("Strategy Comparison")
    print(f"{'=' * 80}")
    print(
        f"{'Strategy':<30} {'Return %':>10} {'Sharpe':>8} {'Max DD %':>10} {'Win Rate':>10} {'Trades':>8} {'Costs':>12}"
    )
    print(f"{'-' * 80}")
    for name, result in results:
        print(
            f"{name:<30} {result.total_return_pct:>10.2f} "
            f"{result.metrics.sharpe_ratio:>8.2f} "
            f"{result.metrics.max_drawdown_pct:>10.2f} "
            f"{result.metrics.win_rate:>9.2%} "
            f"{result.metrics.num_trades:>8} "
            f"${result.total_costs:>11,.2f}"
        )

    # Find best by Sharpe ratio
    best = max(results, key=lambda x: x[1].metrics.sharpe_ratio)
    print(f"\nBest strategy (by Sharpe): {best[0]} (Sharpe: {best[1].metrics.sharpe_ratio:.2f})")

    # The analysis modules work on a single equity curve, so in combined mode
    # they are reported for the best strategy. Without them the flags would be
    # silently ignored, because combined mode runs one backtest per strategy
    # and there is no combined curve to analyse.
    regime_analysis = None
    mc_analysis = None
    trade_analysis = None
    wants_regime = getattr(args, "regime", False)
    wants_monte_carlo = getattr(args, "monte_carlo", False)
    wants_trade_analysis = getattr(args, "trade_analysis", False)
    if wants_regime or wants_monte_carlo or wants_trade_analysis:
        best_result = best[1]
        print(f"\nAnalysis of the best strategy: {best[0]}")
        if wants_regime:
            regime_analysis = _get_regime_analysis(
                best_result, args, periods_per_year=config.backtest.periods_per_year
            )
            _print_regime_analysis(regime_analysis)
        if wants_monte_carlo:
            mc_analysis = _get_monte_carlo_analysis(
                best_result,
                args,
                periods_per_year=config.backtest.periods_per_year,
                risk_free_rate=config.backtest.risk_free_rate,
            )
            _print_monte_carlo_analysis(mc_analysis)
        if wants_trade_analysis:
            trade_analysis = _get_trade_analysis(
                best_result,
                args,
                risk_free_rate=config.backtest.risk_free_rate,
                periods_per_year=config.backtest.periods_per_year,
            )
            _print_trade_analysis(trade_analysis)

    output_format = getattr(args, "output_format", None)
    if args.output:
        output_data = {
            "comparison": [
                {
                    "strategy": name,
                    "total_return_pct": result.total_return_pct,
                    "total_return": result.total_return,
                    "total_costs": result.total_costs,
                    "total_pnl": result.metrics.total_pnl,
                    "unrealized_pnl": result.metrics.unrealized_pnl,
                    "sharpe_ratio": result.metrics.sharpe_ratio,
                    "max_drawdown_pct": result.metrics.max_drawdown_pct,
                    "ulcer_index": result.metrics.ulcer_index,
                    "win_rate": result.metrics.win_rate,
                    "num_trades": result.metrics.num_trades,
                }
                for name, result in results
            ],
            "best_strategy": best[0],
        }
        if regime_analysis is not None:
            output_data["regime_analysis"] = regime_analysis.to_dict()
        if mc_analysis is not None:
            output_data["monte_carlo"] = mc_analysis.summary()
        if trade_analysis is not None:
            output_data["trade_analysis"] = trade_analysis.to_dict()
        if not _save_json_output(args.output, output_data, output_format):
            return 1

    if getattr(args, "report", None):
        report_config = ReportConfig(
            title="Strategy Comparison Report",
            theme=getattr(args, "report_theme", "light"),
            include_charts=not getattr(args, "report_no_charts", False),
            include_trade_details=not getattr(args, "report_no_trades", False),
            include_monthly_heatmap=not getattr(args, "report_no_monthly", False),
            include_rolling_metrics=not getattr(args, "report_no_rolling", False),
        )
        try:
            generate_comparison_report(results, report_config, output_path=args.report)
        except ImportError as e:
            print(f"Error: {e}")
            return 1
        except OSError as e:
            print(f"Error: could not write report file '{args.report}': {e.strerror or e}")
            return 1
        print(f"\nHTML comparison report saved to {args.report}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
