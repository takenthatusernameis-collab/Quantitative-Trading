"""CI-scale plumbing tests for the strategy benchmark harness.

These tests exercise :mod:`benchmarks.strategy_benchmarks` at a tiny scale so
the benchmark plumbing is verified by the test suite without slowing CI down.
The heavy, production-scale timing runs live in ``benchmarks/`` and are run
manually as a module (``python -m benchmarks.strategy_benchmarks``).

The package re-exports the harness symbols lazily so the documented module
workflow does not emit a ``RuntimeWarning``; see
``tests/test_benchmarks_package.py`` for that regression and the package API
contract.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd
import pytest

from benchmarks.strategy_benchmarks import (
    DEFAULT_DAYS,
    DEFAULT_NOISE_FLOOR_S,
    DEFAULT_NUMBER,
    DEFAULT_REPEAT,
    DEFAULT_SYMBOLS,
    BenchmarkResult,
    _validate_positive_int,
    benchmark_strategy,
    build_benchmark_data,
    compare_results,
    format_results,
    load_results,
    main,
    run_all_benchmarks,
    save_results,
)
from quant_trading.strategies.factory import create_strategy, get_registry

# Tiny CI scale: few bars, a single timed repetition, a small symbol set.
CI_DAYS = 20
CI_SYMBOLS = ("AAPL", "MSFT")

ROOT = Path(__file__).resolve().parent.parent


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

    def test_benchmark_result_to_dict_and_from_dict(self) -> None:
        """BenchmarkResult serializes to dict and round-trips correctly."""
        result = BenchmarkResult(
            key="rsi",
            name="RSI",
            number=10,
            repeat=3,
            total_best=0.01,
            per_call_best=0.001,
            per_call_mean=0.0012,
            signal_count=4,
        )
        d = result.to_dict()
        assert d["key"] == "rsi"
        assert d["name"] == "RSI"
        assert d["number"] == 10
        assert d["repeat"] == 3
        assert d["total_best"] == 0.01
        assert d["per_call_best"] == 0.001
        assert d["per_call_mean"] == 0.0012
        assert d["signal_count"] == 4

        restored = BenchmarkResult.from_dict(d)
        assert restored == result

    def test_save_and_load_results(self) -> None:
        """save_results and load_results round-trip correctly."""
        results = [
            BenchmarkResult("rsi", "RSI", 10, 3, 0.01, 0.001, 0.0012, 4),
            BenchmarkResult("macd", "MACD", 10, 3, 0.02, 0.002, 0.0025, 2),
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "bench.json"
            save_results(results, path)
            assert path.exists()
            loaded = load_results(path)
            assert len(loaded) == 2
            assert loaded[0] == results[0]
            assert loaded[1] == results[1]

    def test_load_results_rejects_invalid_format(self) -> None:
        """load_results raises ValueError for missing 'results' key."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "bad.json"
            path.write_text(json.dumps({"not_results": []}))
            with pytest.raises(ValueError, match="missing 'results' key"):
                load_results(path)

    def test_compare_results_detects_regression(self) -> None:
        """compare_results flags regression when current exceeds baseline by threshold."""
        current = [BenchmarkResult("rsi", "RSI", 1, 1, 0.01, 0.01, 0.01, 0)]
        baseline = [BenchmarkResult("rsi", "RSI", 1, 1, 0.001, 0.001, 0.001, 0)]
        has_regression, messages = compare_results(current, baseline, threshold=0.2)
        assert has_regression is True
        assert any("REGRESSION" in m for m in messages)
        assert "rsi" in messages[0]

    def test_compare_results_detects_improvement(self) -> None:
        """compare_results reports improvement when current is faster than baseline."""
        current = [BenchmarkResult("rsi", "RSI", 1, 1, 0.001, 0.001, 0.001, 0)]
        baseline = [BenchmarkResult("rsi", "RSI", 1, 1, 0.01, 0.01, 0.01, 0)]
        has_regression, messages = compare_results(current, baseline, threshold=0.2)
        assert has_regression is False
        assert any("IMPROVEMENT" in m for m in messages)

    def test_compare_results_ok_within_threshold(self) -> None:
        """compare_results reports OK when change is within threshold."""
        current = [BenchmarkResult("rsi", "RSI", 1, 1, 0.0011, 0.0011, 0.0011, 0)]
        baseline = [BenchmarkResult("rsi", "RSI", 1, 1, 0.001, 0.001, 0.001, 0)]
        has_regression, messages = compare_results(current, baseline, threshold=0.2)
        assert has_regression is False
        assert any("OK" in m for m in messages)

    def test_compare_results_treats_sub_microsecond_difference_as_noise(self) -> None:
        """compare_results reports OK for differences inside the noise floor.

        A small absolute increase inside DEFAULT_NOISE_FLOOR_S is still 37.5%
        under the ratio threshold, so it must not be flagged as a regression.
        This mirrors the nvi/pvi false positives seen against the committed
        baseline on sub-microsecond strategies.
        """
        floor = DEFAULT_NOISE_FLOOR_S
        current = [
            BenchmarkResult(
                "nvi", "Negative_Volume_Index", 1, 1, floor * 0.55, floor * 0.55, floor * 0.55, 0
            )
        ]
        baseline = [
            BenchmarkResult(
                "nvi", "Negative_Volume_Index", 1, 1, floor * 0.40, floor * 0.40, floor * 0.40, 0
            )
        ]
        has_regression, messages = compare_results(current, baseline, threshold=0.2)
        assert has_regression is False
        assert any("OK" in m and "noise floor" in m for m in messages)

    def test_compare_results_detects_regression_above_noise_floor(self) -> None:
        """compare_results still flags regressions larger than the noise floor."""
        floor = DEFAULT_NOISE_FLOOR_S
        current = [BenchmarkResult("rsi", "RSI", 1, 1, floor * 5.0, floor * 5.0, floor * 5.0, 0)]
        baseline = [BenchmarkResult("rsi", "RSI", 1, 1, floor * 0.5, floor * 0.5, floor * 0.5, 0)]
        has_regression, messages = compare_results(current, baseline, threshold=0.2)
        assert has_regression is True
        assert any("REGRESSION" in m for m in messages)

    def test_compare_results_reports_improvement_above_noise_floor(self) -> None:
        """compare_results reports improvements larger than the noise floor."""
        floor = DEFAULT_NOISE_FLOOR_S
        current = [BenchmarkResult("rsi", "RSI", 1, 1, floor * 0.25, floor * 0.25, floor * 0.25, 0)]
        baseline = [BenchmarkResult("rsi", "RSI", 1, 1, floor * 2.5, floor * 2.5, floor * 2.5, 0)]
        has_regression, messages = compare_results(current, baseline, threshold=0.2)
        assert has_regression is False
        assert any("IMPROVEMENT" in m for m in messages)

    def test_compare_results_missing_baseline_key(self) -> None:
        """compare_results handles missing baseline key gracefully."""
        current = [BenchmarkResult("rsi", "RSI", 1, 1, 0.001, 0.001, 0.001, 0)]
        baseline = [BenchmarkResult("macd", "MACD", 1, 1, 0.001, 0.001, 0.001, 0)]
        has_regression, messages = compare_results(current, baseline, threshold=0.2)
        assert has_regression is False
        assert any("no baseline available" in m for m in messages)

    def test_main_with_output_flag(self) -> None:
        """main() writes JSON output when --output is given."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "out.json"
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
                    "--output",
                    str(path),
                ]
            )
            assert exit_code == 0
            assert path.exists()
            loaded = load_results(path)
            assert len(loaded) == 1
            assert loaded[0].key == "rsi"

    def test_main_with_baseline_no_regression(self) -> None:
        """main() exits 0 when --baseline comparison shows no regression."""
        with tempfile.TemporaryDirectory() as tmpdir:
            base_path = Path(tmpdir) / "base.json"
            # Create a baseline with times similar to actual runs (~1-5ms per call)
            # Use a slightly slower baseline so actual runs pass as OK/improvement
            baseline = [BenchmarkResult("rsi", "RSI", 1, 1, 0.01, 0.01, 0.01, 0)]
            save_results(baseline, base_path)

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
                    "--baseline",
                    str(base_path),
                    "--threshold",
                    "0.5",
                ]
            )
            assert exit_code == 0

    def test_main_with_baseline_regression(self) -> None:
        """main() exits 1 when --baseline comparison detects regression."""
        with tempfile.TemporaryDirectory() as tmpdir:
            base_path = Path(tmpdir) / "base.json"
            # Create a baseline with impossibly fast times to force regression
            baseline = [BenchmarkResult("rsi", "RSI", 1, 1, 1e-12, 1e-12, 1e-12, 0)]
            save_results(baseline, base_path)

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
                    "--baseline",
                    str(base_path),
                    "--threshold",
                    "0.2",
                ]
            )
            assert exit_code == 1

    def test_main_entry_point_runs_as_module(self) -> None:
        """The documented ``python -m benchmarks.strategy_benchmarks`` entry point
        runs end-to-end and exits 0 (locks the ``__main__``/``sys.argv`` shim)."""
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "benchmarks.strategy_benchmarks",
                "--days",
                str(CI_DAYS),
                "--number",
                "1",
                "--repeat",
                "1",
                "--key",
                "rsi",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=300,
            cwd=str(ROOT),
        )
        output = completed.stdout + completed.stderr
        assert completed.returncode == 0, (
            f"entry point exited {completed.returncode}\n"
            f"STDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}"
        )
        assert "Traceback" not in output, f"entry point produced a traceback:\n{output}"
        assert "rsi" in completed.stdout

    def test_main_entry_point_baseline_regression_exits_one(self) -> None:
        """The ``python -m`` entry point propagates a regression exit code 1."""
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir) / "base.json"
            save_results(
                [BenchmarkResult("rsi", "RSI", 1, 1, 1e-12, 1e-12, 1e-12, 0)],
                base,
            )
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "benchmarks.strategy_benchmarks",
                    "--days",
                    str(CI_DAYS),
                    "--number",
                    "1",
                    "--repeat",
                    "1",
                    "--key",
                    "rsi",
                    "--baseline",
                    str(base),
                    "--threshold",
                    "0.2",
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=300,
                cwd=str(ROOT),
            )
            output = completed.stdout + completed.stderr
            assert (
                completed.returncode == 1
            ), f"expected exit 1, got {completed.returncode}\n{output}"
            assert "Traceback" not in output

    def test_validate_positive_int_rejects_bool_float_and_non_int(self) -> None:
        """_validate_positive_int rejects bools, floats, and non-numeric values."""
        for bad in (True, False, 1.5, 0.0, "3", None, ["1"]):
            with pytest.raises(ValueError, match="must be an integer of at least 1"):
                _validate_positive_int("number", bad)  # type: ignore[arg-type]

    def test_benchmark_strategy_rejects_bool_number_and_repeat(self) -> None:
        """Bool number/repeat are rejected even though bool is an int subclass."""
        data = build_benchmark_data(days=CI_DAYS, symbols=CI_SYMBOLS, seed=42)
        with pytest.raises(ValueError, match="must be an integer of at least 1"):
            benchmark_strategy("rsi", data, number=True)
        with pytest.raises(ValueError, match="must be an integer of at least 1"):
            benchmark_strategy("rsi", data, repeat=False)

    def test_run_all_benchmarks_respects_explicit_keys(self) -> None:
        """run_all_benchmarks returns one result per explicit key, in order."""
        results = run_all_benchmarks(
            days=CI_DAYS, symbols=CI_SYMBOLS, number=1, repeat=1, keys=("rsi", "macd")
        )
        assert [result.key for result in results] == ["rsi", "macd"]
        assert len(results) == 2

    def test_compare_results_at_exact_threshold_is_ok(self) -> None:
        """Exactly threshold slower is OK (the regression check is strictly greater)."""
        baseline = [BenchmarkResult("rsi", "RSI", 1, 1, 0.001, 0.001, 0.001, 0)]
        current = [BenchmarkResult("rsi", "RSI", 1, 1, 0.0012, 0.0012, 0.0012, 0)]
        has_regression, messages = compare_results(current, baseline, threshold=0.2)
        assert has_regression is False
        assert any("OK" in m for m in messages)

    def test_format_results_empty_input_renders_header_only(self) -> None:
        """format_results with no results renders the header and separator only."""
        table = format_results([])
        lines = table.splitlines()
        assert lines[0].startswith("key")
        assert all(c == "-" for c in lines[1])
        assert len(lines) == 2

    def test_load_results_rejects_invalid_json(self) -> None:
        """load_results raises ValueError for malformed JSON."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "bad.json"
            path.write_text("{not valid json")
            with pytest.raises(ValueError):
                load_results(path)

    def test_main_exits_nonzero_for_unknown_key(self) -> None:
        """main() propagates ValueError when an unknown --key is requested."""
        with pytest.raises(ValueError, match="Unknown strategy"):
            main(
                [
                    "--days",
                    str(CI_DAYS),
                    "--number",
                    "1",
                    "--repeat",
                    "1",
                    "--key",
                    "no_such_strategy",
                ]
            )


class TestCommittedBaseline:
    """The committed ``baseline.json`` must cover every primary strategy.

    ``baseline.json`` is the reference file for
    ``python -m benchmarks.strategy_benchmarks --baseline baseline.json``;
    when a new strategy becomes a primary key, a stale baseline silently
    reports it as "no baseline available". Guard the key coverage (not the
    machine-dependent timings) so the artifact cannot drift again.
    """

    def test_baseline_covers_all_primary_keys_in_order(self) -> None:
        baseline_path = Path(__file__).resolve().parent.parent / "baseline.json"
        results = load_results(baseline_path)
        keys = [result.key for result in results]
        assert len(keys) == len(set(keys)), "duplicate keys in baseline.json"
        assert keys == list(get_registry().primary_keys())


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
