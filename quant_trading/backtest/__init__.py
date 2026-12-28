"""Backtesting module for strategy validation."""

from .analysis import (
    BacktestRegimeAnalysis,
    Regime,
    RegimeDetector,
    RegimeResult,
    RegimeSegment,
    analyze_regimes,
    detect_regimes,
    regime_for_backtest,
)
from .engine import (
    BacktestEngine,
    BacktestResult,
    Trade,
    get_default_data_manager,
    reset_default_data_manager,
    run_backtest,
)
from .metrics import BacktestMetrics, calculate_backtest_metrics
from .report import (
    MATPLOTLIB_AVAILABLE,
    ReportConfig,
    generate_comparison_report,
    generate_html_report,
    generate_report_from_dict,
)
from .trade_analysis import TradeAnalysis, analyze_trades, print_trade_analysis
from .trade_log import TradeLog, split_trade_log

__all__ = [
    "MATPLOTLIB_AVAILABLE",
    "BacktestEngine",
    "BacktestMetrics",
    "BacktestRegimeAnalysis",
    "BacktestResult",
    "Regime",
    "RegimeDetector",
    "RegimeResult",
    "RegimeSegment",
    "ReportConfig",
    "Trade",
    "TradeAnalysis",
    "TradeLog",
    "analyze_regimes",
    "analyze_trades",
    "calculate_backtest_metrics",
    "detect_regimes",
    "generate_comparison_report",
    "generate_html_report",
    "generate_report_from_dict",
    "get_default_data_manager",
    "print_trade_analysis",
    "regime_for_backtest",
    "reset_default_data_manager",
    "run_backtest",
    "split_trade_log",
]
