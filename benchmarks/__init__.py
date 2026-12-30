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

__all__ = [
    "DEFAULT_SYMBOLS",
    "BenchmarkResult",
    "benchmark_strategy",
    "build_benchmark_data",
    "compare_results",
    "format_results",
    "load_results",
    "main",
    "run_all_benchmarks",
    "save_results",
]


def __getattr__(name: str):
    """Lazily import benchmark symbols so ``python -m benchmarks.strategy_benchmarks``
    does not trigger a ``RuntimeWarning`` from the package ``__init__`` eagerly
    importing the submodule before ``runpy`` executes it as ``__main__``."""
    if name in __all__:
        from .strategy_benchmarks import (
            DEFAULT_SYMBOLS,
            BenchmarkResult,
            benchmark_strategy,
            build_benchmark_data,
            compare_results,
            format_results,
            load_results,
            main,
            run_all_benchmarks,
            save_results,
        )

        return {
            "DEFAULT_SYMBOLS": DEFAULT_SYMBOLS,
            "BenchmarkResult": BenchmarkResult,
            "benchmark_strategy": benchmark_strategy,
            "build_benchmark_data": build_benchmark_data,
            "compare_results": compare_results,
            "format_results": format_results,
            "load_results": load_results,
            "main": main,
            "run_all_benchmarks": run_all_benchmarks,
            "save_results": save_results,
        }[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    """Include the lazily re-exported public names in module discovery.

    Without this, ``dir(benchmarks)`` and IDE/help tooling would not show the
    public API even though ``getattr`` resolves it through ``__getattr__``.
    """
    return sorted(set(__all__) | {name for name in globals() if not name.startswith("_")})
