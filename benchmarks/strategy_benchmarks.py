"""Performance benchmarks for trading strategy signal generation.

This module provides a small, dependency-free benchmark harness that measures
how long each registered strategy takes to run ``generate_signals`` over
deterministic synthetic market data. It uses only the standard library
(:mod:`timeit`, :mod:`argparse`, :mod:`json`) plus the project's existing
``pandas`` / ``numpy`` dependencies, so it runs anywhere the test suite runs
without extra tooling.

The harness is intentionally simple: it constructs each strategy once, warms it
up with a single call (so one-time lazy setup is excluded and the reported
signal count is known), then times repeated ``generate_signals`` calls with
:func:`timeit.Timer.repeat`. The best (minimum) of the repeated timings is
reported alongside the mean; best-of-N is the conventional statistic for
microbenchmarks because it suppresses scheduler noise while the mean exposes
variance.

Run it as a script::

    python -m benchmarks.strategy_benchmarks
    python -m benchmarks.strategy_benchmarks --days 504 --number 20 --repeat 5
    python -m benchmarks.strategy_benchmarks --key rsi --key macd
    python -m benchmarks.strategy_benchmarks --output baseline.json
    python -m benchmarks.strategy_benchmarks --baseline baseline.json --threshold 0.2

Examples:
    >>> from benchmarks.strategy_benchmarks import benchmark_strategy, build_benchmark_data
    >>> data = build_benchmark_data(days=80, symbols=("AAPL",))
    >>> result = benchmark_strategy("rsi", data, number=1, repeat=1)
    >>> result.key
    'rsi'
    >>> result.per_call_best >= 0.0
    True
"""

import argparse
import json
import sys
import timeit
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd

from quant_trading.data.synthetic import create_synthetic_data
from quant_trading.strategies.factory import create_strategy, get_registry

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

DEFAULT_SYMBOLS: tuple[str, ...] = ("AAPL", "MSFT", "GOOG")
DEFAULT_DAYS = 252
DEFAULT_NUMBER = 50
DEFAULT_REPEAT = 5
DEFAULT_NOISE_FLOOR_S = 2e-6


@dataclass(frozen=True)
class BenchmarkResult:
    """Timing outcome for a single strategy benchmark.

    Attributes:
        key: Registry key of the benchmarked strategy.
        name: Human-readable strategy name.
        number: Calls executed per timed repetition.
        repeat: Number of timed repetitions performed.
        total_best: Fastest total time (seconds) across repetitions.
        per_call_best: ``total_best / number`` in seconds.
        per_call_mean: Mean per-call time (seconds) across repetitions.
        signal_count: Signals emitted by the warm-up call.

    Examples:
        >>> result = BenchmarkResult("rsi", "RSI", 10, 3, 0.01, 0.001, 0.0012, 4)
        >>> result.per_call_best
        0.001
        >>> result.signal_count
        4
    """

    key: str
    name: str
    number: int
    repeat: int
    total_best: float
    per_call_best: float
    per_call_mean: float
    signal_count: int

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "BenchmarkResult":
        """Create a BenchmarkResult from a dictionary."""
        return cls(**data)


def _validate_positive_int(name: str, value: int) -> None:
    """Reject a non-integer or non-positive timing parameter.

    Args:
        name: Parameter name used in the error message.
        value: Value to validate.

    Returns:
        None.

    Raises:
        ValueError: When ``value`` is a bool, not an int, or below 1.

    Examples:
        >>> _validate_positive_int("number", 5)
        >>> _validate_positive_int("number", 0)
        Traceback (most recent call last):
          ...
        ValueError: number must be an integer of at least 1 (got 0)
    """
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be an integer of at least 1 (got {value})")


def build_benchmark_data(
    days: int = DEFAULT_DAYS,
    symbols: Sequence[str] = DEFAULT_SYMBOLS,
    seed: int = 42,
) -> dict[str, pd.DataFrame]:
    """Build deterministic synthetic OHLCV data for benchmarking.

    A thin wrapper around :func:`quant_trading.data.synthetic.create_synthetic_data`
    that fixes the symbol order and seed so benchmark runs are reproducible.

    Args:
        days: Number of daily bars per symbol.
        symbols: Symbols to generate.
        seed: Random seed for reproducibility.

    Returns:
        Mapping of symbol to OHLCV :class:`pandas.DataFrame`.

    Examples:
        >>> data = build_benchmark_data(days=5, symbols=("AAPL",), seed=42)
        >>> list(data)
        ['AAPL']
        >>> len(data["AAPL"])
        5
    """
    return create_synthetic_data(list(symbols), days=days, seed=seed)


def benchmark_strategy(
    key: str,
    data: dict[str, pd.DataFrame],
    number: int = DEFAULT_NUMBER,
    repeat: int = DEFAULT_REPEAT,
) -> BenchmarkResult:
    """Benchmark a single strategy's ``generate_signals`` latency.

    The strategy is created from the registry with default parameters, warmed up
    once, then timed with :func:`timeit.Timer.repeat`. The warm-up call also
    fixes the reported ``signal_count``.

    Args:
        key: Registry key (primary key or alias) of the strategy.
        data: Symbol-keyed OHLCV data passed to ``generate_signals``.
        number: Calls per timed repetition (must be >= 1).
        repeat: Number of timed repetitions (must be >= 1).

    Returns:
        A :class:`BenchmarkResult` describing the timing.

    Raises:
        ValueError: If ``key`` is unknown or ``number`` / ``repeat`` is < 1.

    Examples:
        >>> data = build_benchmark_data(days=80, symbols=("AAPL",), seed=1)
        >>> result = benchmark_strategy("rsi", data, number=1, repeat=1)
        >>> result.key, result.number, result.repeat
        ('rsi', 1, 1)
    """
    _validate_positive_int("number", number)
    _validate_positive_int("repeat", repeat)

    strategy = create_strategy(key)
    signal_count = len(strategy.generate_signals(data))

    timer = timeit.Timer(lambda: strategy.generate_signals(data))
    timings = timer.repeat(repeat=repeat, number=number)
    total_best = min(timings)
    total_mean = sum(timings) / len(timings)

    return BenchmarkResult(
        key=key,
        name=strategy.name,
        number=number,
        repeat=repeat,
        total_best=total_best,
        per_call_best=total_best / number,
        per_call_mean=total_mean / number,
        signal_count=signal_count,
    )


def run_all_benchmarks(
    days: int = DEFAULT_DAYS,
    symbols: Sequence[str] = DEFAULT_SYMBOLS,
    seed: int = 42,
    number: int = DEFAULT_NUMBER,
    repeat: int = DEFAULT_REPEAT,
    keys: Sequence[str] | None = None,
) -> list[BenchmarkResult]:
    """Benchmark every registered strategy (or a selected subset).

    Args:
        days: Number of daily bars per symbol.
        symbols: Symbols to generate.
        seed: Random seed for reproducibility.
        number: Calls per timed repetition.
        repeat: Number of timed repetitions.
        keys: Optional explicit strategy keys. Defaults to all primary keys.

    Returns:
        One :class:`BenchmarkResult` per benchmarked strategy, in ``keys`` order.

    Examples:
        >>> results = run_all_benchmarks(days=80, number=1, repeat=1, keys=("rsi", "macd"))
        >>> [r.key for r in results]
        ['rsi', 'macd']
    """
    data = build_benchmark_data(days=days, symbols=symbols, seed=seed)
    selected = list(keys) if keys is not None else get_registry().primary_keys()
    return [benchmark_strategy(key, data, number=number, repeat=repeat) for key in selected]


def format_results(results: Sequence[BenchmarkResult]) -> str:
    """Render benchmark results as a fixed-width text table.

    Args:
        results: Benchmark results to format.

    Returns:
        A newline-joined table with a header and one row per result. Times are
        shown in milliseconds.

    Examples:
        >>> result = BenchmarkResult("rsi", "RSI", 10, 3, 0.01, 0.001, 0.0012, 4)
        >>> print(format_results([result]))
        key                  name                              calls    best_ms    mean_ms  signals
        -------------------------------------------------------------------------------------------
        rsi                  RSI                                  10     1.0000     1.2000        4
    """
    header = f"{'key':<20} {'name':<32} {'calls':>6} {'best_ms':>10} {'mean_ms':>10} {'signals':>8}"
    lines = [header, "-" * len(header)]
    for result in results:
        lines.append(
            f"{result.key:<20} {result.name:<32} {result.number:>6} "
            f"{result.per_call_best * 1000:>10.4f} {result.per_call_mean * 1000:>10.4f} "
            f"{result.signal_count:>8}"
        )
    return "\n".join(lines)


def save_results(results: Sequence[BenchmarkResult], path: str | Path) -> None:
    """Save benchmark results to a JSON file.

    Args:
        results: Benchmark results to save.
        path: Output file path.

    Returns:
        None.
    """
    data = {
        "results": [r.to_dict() for r in results],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load_results(path: str | Path) -> list[BenchmarkResult]:
    """Load benchmark results from a JSON file.

    Args:
        path: Input file path.

    Returns:
        List of BenchmarkResult objects.

    Raises:
        ValueError: If the file format is invalid.
    """
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if "results" not in data:
        raise ValueError("Invalid benchmark file: missing 'results' key")
    return [BenchmarkResult.from_dict(r) for r in data["results"]]


def compare_results(
    current: Sequence[BenchmarkResult],
    baseline: Sequence[BenchmarkResult],
    threshold: float = 0.2,
) -> tuple[bool, list[str]]:
    """Compare current results against a baseline, detecting regressions.

    A regression is flagged when a strategy's ``per_call_best`` time exceeds
    the baseline by more than ``threshold`` (fractional, e.g. 0.2 = 20%).
    Absolute differences no larger than ``DEFAULT_NOISE_FLOOR_S`` (2
    microseconds) are reported as OK instead, because they are at or below
    benchmark timing noise and would otherwise produce false regressions on
    very fast strategies.

    Args:
        current: Current benchmark results.
        baseline: Baseline benchmark results to compare against.
        threshold: Fractional threshold for regression detection (default 0.2).

    Returns:
        Tuple of (has_regression, messages). ``has_regression`` is True if any
        strategy regressed beyond the threshold and outside the noise floor.
        ``messages`` contains human-readable descriptions of each comparison.
    """
    baseline_map = {r.key: r for r in baseline}
    messages = []
    has_regression = False

    for curr in current:
        base = baseline_map.get(curr.key)
        if base is None:
            messages.append(f"{curr.key}: no baseline available (new strategy)")
            continue

        difference = abs(curr.per_call_best - base.per_call_best)
        if difference <= DEFAULT_NOISE_FLOOR_S:
            messages.append(
                f"{curr.key}: OK - within noise floor "
                f"({base.per_call_best * 1000:.4f}ms -> {curr.per_call_best * 1000:.4f}ms; "
                f"difference {difference * 1e6:.2f}us "
                f"<= {DEFAULT_NOISE_FLOOR_S * 1e6:.1f}us)"
            )
            continue

        ratio = curr.per_call_best / base.per_call_best if base.per_call_best > 0 else float("inf")
        pct_change = (ratio - 1.0) * 100

        if ratio > 1.0 + threshold:
            has_regression = True
            messages.append(
                f"{curr.key}: REGRESSION - {pct_change:.1f}% slower "
                f"({base.per_call_best * 1000:.4f}ms -> {curr.per_call_best * 1000:.4f}ms)"
            )
        elif ratio < 1.0 - threshold:
            messages.append(
                f"{curr.key}: IMPROVEMENT - {abs(pct_change):.1f}% faster "
                f"({base.per_call_best * 1000:.4f}ms -> {curr.per_call_best * 1000:.4f}ms)"
            )
        else:
            messages.append(
                f"{curr.key}: OK - {pct_change:+.1f}% "
                f"({base.per_call_best * 1000:.4f}ms -> {curr.per_call_best * 1000:.4f}ms)"
            )

    return has_regression, messages


def main(argv: Sequence[str] | None = None) -> int:
    """Command-line entry point for the strategy benchmark suite.

    Args:
        argv: Optional argument vector (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code (0 on success, 1 on regression detected).

    Examples:
        >>> main(["--days", "80", "--number", "1", "--repeat", "1", "--key", "rsi"])  # doctest: +ELLIPSIS
        key  ...
    """
    parser = argparse.ArgumentParser(
        description="Benchmark signal-generation latency for all registered strategies."
    )
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS, help="Bars per symbol.")
    parser.add_argument(
        "--symbols", nargs="+", default=list(DEFAULT_SYMBOLS), help="Symbols to generate."
    )
    parser.add_argument("--seed", type=int, default=42, help="Random seed.")
    parser.add_argument("--number", type=int, default=DEFAULT_NUMBER, help="Calls per repetition.")
    parser.add_argument("--repeat", type=int, default=DEFAULT_REPEAT, help="Timed repetitions.")
    parser.add_argument(
        "--key",
        action="append",
        dest="keys",
        default=None,
        help="Restrict to a strategy key (repeatable). Defaults to all primary keys.",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Save results to a JSON file for later comparison.",
    )
    parser.add_argument(
        "--baseline",
        type=str,
        default=None,
        help="Compare results against a baseline JSON file (saved with --output).",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=0.2,
        help="Regression threshold as a fraction (default 0.2 = 20%%).",
    )
    args = parser.parse_args(argv)

    results = run_all_benchmarks(
        days=args.days,
        symbols=tuple(args.symbols),
        seed=args.seed,
        number=args.number,
        repeat=args.repeat,
        keys=args.keys,
    )

    if args.output:
        save_results(results, args.output)
        print(f"Saved benchmark results to {args.output}")

    if args.baseline:
        baseline = load_results(args.baseline)
        has_regression, messages = compare_results(results, baseline, args.threshold)
        for msg in messages:
            print(msg)
        if has_regression:
            print(
                f"\nREGRESSION DETECTED (threshold: {args.threshold * 100:.0f}%)", file=sys.stderr
            )
            return 1
        else:
            print(f"\nNo regressions detected (threshold: {args.threshold * 100:.0f}%)")
            return 0

    print(format_results(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
