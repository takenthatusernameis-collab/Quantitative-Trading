"""Tests for the ``benchmarks`` package API and its documented entry point.

``benchmarks/__init__.py`` re-exports the harness symbols lazily so that
``python -m benchmarks.strategy_benchmarks`` does not trigger a
``RuntimeWarning`` from the package ``__init__`` importing the submodule before
``runpy`` executes it as ``__main__``. These tests lock in both the lazy public
API contract and the warning-free documented workflow.
"""

import importlib
import subprocess
import sys
from pathlib import Path

import pytest

import benchmarks

ROOT = Path(__file__).resolve().parent.parent


def test_public_api_matches_harness_symbols() -> None:
    """The package API exactly mirrors the harness and every name resolves."""
    harness = importlib.import_module("benchmarks.strategy_benchmarks")
    assert benchmarks.__all__
    assert set(benchmarks.__all__) == set(harness.__all__)
    assert len(set(benchmarks.__all__)) == len(benchmarks.__all__)
    for name in harness.__all__:
        assert name in dir(harness), name
        assert getattr(benchmarks, name) is getattr(harness, name), name


def test_unknown_attribute_raises_attribute_error() -> None:
    """Unknown package attributes raise AttributeError naming the package."""
    missing = "definitely_not_a_benchmark_symbol"
    with pytest.raises(AttributeError, match="has no attribute"):
        getattr(benchmarks, missing)


def test_public_api_is_listed_by_dir() -> None:
    """``dir()`` exposes the lazily re-exported public benchmark symbols."""
    harness = importlib.import_module("benchmarks.strategy_benchmarks")
    assert set(harness.__all__) <= set(dir(benchmarks))
    assert "definitely_not_a_benchmark_symbol" not in dir(benchmarks)


def test_package_import_and_public_api_are_runtime_warning_free() -> None:
    """A fresh interpreter can import the package and resolve every public name."""
    code = (
        "import benchmarks\n"
        "for name in benchmarks.__all__:\n"
        "    getattr(benchmarks, name)\n"
        "print('ok')\n"
    )
    completed = subprocess.run(
        [sys.executable, "-W", "error::RuntimeWarning", "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(ROOT),
    )
    assert completed.returncode == 0, (
        f"fresh import exited {completed.returncode}\n"
        f"STDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}"
    )
    assert completed.stdout.strip() == "ok"
    assert "RuntimeWarning" not in completed.stderr


def test_documented_entry_point_is_runtime_warning_free() -> None:
    """``python -m benchmarks.strategy_benchmarks`` exits 0 with no RuntimeWarning."""
    completed = subprocess.run(
        [
            sys.executable,
            "-W",
            "error::RuntimeWarning",
            "-m",
            "benchmarks.strategy_benchmarks",
            "--days",
            "20",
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
    assert completed.returncode == 0, (
        f"entry point exited {completed.returncode}\n"
        f"STDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}"
    )
    assert "Traceback" not in completed.stderr
    assert "RuntimeWarning" not in completed.stderr
    assert "rsi" in completed.stdout
