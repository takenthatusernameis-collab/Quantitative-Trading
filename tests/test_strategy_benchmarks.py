"""CI-scale plumbing tests for the strategy benchmark harness.

These tests exercise :mod:`benchmarks.strategy_benchmarks` at a tiny scale so
the benchmark plumbing is verified by the test suite without slowing CI down.
The heavy, production-scale timing runs live in ``benchmarks/`` and are run
manually as a module (``python -m benchmarks.strategy_benchmarks``).

No production code is modified; changes are confined to this single test file.
"""

import pandas as pd
import pytest

from benchmarks.strategy_benchmarks import (
    DEFAULT_DAYS,
    DEFAULT_NUMBER,
    DEFAULT_REPEAT,
    DEFAULT_SYMBOLS,
    BenchmarkResult,
    benchmark_strategy,
    build_benchmark_data,
    format_results,
    main,
    run_all_benchmarks,
)
from quant_trading.strategies.factory import create_strategy, get_registry

# Tiny CI scale: few bars, a single timed repetition, a small symbol set.
CI_DAYS = 20
CI_SYMBOLS = ("AAPL", "MSFT")


class TestBenchmarkHarness:
    """Tests for the strategy benchmark harness plumbing."""

    def test_build_benchmark_data_returns_deterministic_ohlcv(self) -> None:
        """build_benchmark_data returns symbol-keyed OHLCV frames of the
        requested length, deterministically for a fixed seed."""
        data = build_benchmark_data(days=CI_DAYS, symbols=CI_SYMBOLS, seed=42)
        assert set(data) == set(CI_SYMBOLS)
        for frame in data.values():
            assert isinstance(frame, pd.DataFrame)
            assert len(frame) == CI_DAYS
            for column in ("open", "high", "low", "close", "volume"):
                assert column in frame.columns
        again = build_benchmark_data(days=CI_DAYS, symbols=CI_SYMBOLS, seed=42)
        for symbol in CI_SYMBOLS:
            pd.testing.assert_frame_equal(data[symbol], again[symbol])

    def test_benchmark_strategy_returns_well_formed_result(self) -> None:
        """benchmark_strategy returns a BenchmarkResult with sane field values."""
        data = build_benchmark_data(days=CI_DAYS, symbols=CI_SYMBOLS, seed=42)
        result = benchmark_strategy("rsi", data, number=1, repeat=1)
        assert isinstance(result, BenchmarkResult)
        assert result.key == "rsi"
        assert isinstance(result.name, str) and result.name
        assert result.number == 1
        assert result.repeat == 1
        assert 0.0 <= result.per_call_best <= result.per_call_mean
        assert result.signal_count >= 0

    def test_benchmark_strategy_signal_count_matches_warmup(self) -> None:
        """The reported signal_count equals the warm-up call's signal count."""
        data = build_benchmark_data(days=CI_DAYS, symbols=CI_SYMBOLS, seed=42)
        expected = len(create_strategy("rsi").generate_signals(data))
        result = benchmark_strategy("rsi", data, number=1, repeat=1)
        assert result.signal_count == expected

    def test_benchmark_strategy_rejects_unknown_key(self) -> None:
        """Benchmarking an unknown strategy key raises ValueError."""
        data = build_benchmark_data(days=CI_DAYS, symbols=CI_SYMBOLS, seed=42)
        with pytest.raises(ValueError, match="Unknown strategy"):
            benchmark_strategy("no_such_strategy", data)

    def test_benchmark_strategy_rejects_non_positive_number_and_repeat(self) -> None:
        """Non-positive number/repeat are rejected for every strategy."""
        data = build_benchmark_data(days=CI_DAYS, symbols=CI_SYMBOLS, seed=42)
        for bad_number, bad_repeat in ((0, 1), (1, 0)):
            with pytest.raises(ValueError):
                benchmark_strategy("rsi", data, number=bad_number, repeat=bad_repeat)
            with pytest.raises(ValueError):
                benchmark_strategy("macd", data, number=bad_number, repeat=bad_repeat)

    def test_run_all_benchmarks_covers_every_primary_key(self) -> None:
        """run_all_benchmarks returns one result per primary key at CI scale."""
        results = run_all_benchmarks(days=CI_DAYS, symbols=CI_SYMBOLS, number=1, repeat=1)
        keys = [result.key for result in results]
        assert sorted(keys) == sorted(get_registry().primary_keys())
        for result in results:
            assert isinstance(result, BenchmarkResult)
            assert result.number == 1
            assert result.repeat == 1
            assert result.signal_count >= 0

    def test_format_results_renders_table(self) -> None:
        """format_results renders a table mentioning the key, name and signals."""
        data = build_benchmark_data(days=CI_DAYS, symbols=CI_SYMBOLS, seed=42)
        result = benchmark_strategy("rsi", data, number=1, repeat=1)
        table = format_results([result])
        assert "rsi" in table
        assert result.name in table
        assert "signals" in table

    def test_main_runs_with_cli_args(self) -> None:
        """main() exits 0 when invoked with typical CLI arguments."""
        exit_code = main(
            [
                "--days",
                str(CI_DAYS),
                "--number",
                "1",
                "--repeat",
                "1",
                "--key",
                "rsi",
                "--key",
                "macd",
            ]
        )
        assert exit_code == 0

    def test_module_defaults_match_constants(self) -> None:
        """The module-level defaults are the documented values."""
        assert DEFAULT_DAYS == 252
        assert DEFAULT_NUMBER == 50
        assert DEFAULT_REPEAT == 5
        assert DEFAULT_SYMBOLS == ("AAPL", "MSFT", "GOOG")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
