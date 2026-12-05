"""Performance benchmarks for the quant_trading framework.

The :mod:`benchmarks.strategy_benchmarks` module measures how long each
registered trading strategy takes to generate signals over deterministic
synthetic market data. It is a developer tool: it is not part of the installed
package (``pyproject.toml`` only packages ``quant_trading`` and ``examples``)
and depends only on the standard library plus the project's existing
``pandas``/``numpy`` requirements.

Run the full benchmark suite as a module::

    python -m benchmarks.strategy_benchmarks
    python -m benchmarks.strategy_benchmarks --days 504 --number 20 --repeat 5
    python -m benchmarks.strategy_benchmarks --key rsi --key macd

The accompanying ``tests/test_strategy_benchmarks.py`` exercises the harness at
a tiny scale so the plumbing is verified by CI without slowing the suite down.
"""

from .strategy_benchmarks import (
    BenchmarkResult,
    benchmark_strategy,
    build_benchmark_data,
    format_results,
    main,
    run_all_benchmarks,
)

__all__ = [
    "BenchmarkResult",
    "benchmark_strategy",
    "build_benchmark_data",
    "format_results",
    "main",
    "run_all_benchmarks",
]
