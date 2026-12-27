"""End-to-end tests that every example script's documented invocation runs offline.

Each ``examples/run_*.py`` script is documented in the README's "Example Scripts"
section as ``python examples/run_<name>.py`` with no arguments. The scripts use
deterministic synthetic data (seed=42), need no network access, and produce the
same output on every run, so they are safe, fast, and deterministic.

:mod:`tests.test_examples_smoke.py` already import-checks and run-checks every
example script, but its run check is marked ``slow`` and therefore deselected by
the default ``pytest -q`` invocation (``-m "not slow"``). This module locks the
README-documented invocations to live behaviour in the default suite so a
regression in a user-facing example script is caught immediately.
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"


def _example_scripts() -> list[Path]:
    return sorted(EXAMPLES_DIR.glob("run_*.py"))


@pytest.mark.parametrize("script", _example_scripts(), ids=lambda p: p.name)
def test_example_script_runs_documented_invocation(script: Path) -> None:
    """The README-documented ``python examples/run_<name>.py`` exits 0 cleanly."""
    # ``run_backtest.py`` is the repo's networked yfinance example (not part of
    # the offline demo set, see tests/test_repository_integrity.py). It requires
    # live network access, so it is skipped here and covered by the network-marked
    # test in tests/test_yfinance_network.py instead.
    if script.name == "run_backtest.py":
        pytest.skip(
            reason="run_backtest.py requires live network access; covered by the network-marked example test"
        )
    # ``run_sensitivity.py`` renders charts via the optional ``reporting``
    # extra (matplotlib); skip it in core-only environments instead of
    # red-flaging installations that deliberately omit optional extras.
    if script.name == "run_sensitivity.py":
        pytest.importorskip(
            "matplotlib",
            reason="run_sensitivity.py requires the optional 'reporting' extra (matplotlib)",
        )
    # ``run_mean_variance.py`` solves via ``scipy.optimize`` (transitively
    # provided by the dev extra's scikit-optimize); skip it in core-only
    # environments instead of red-flagging installations that deliberately
    # omit optional extras (mirrors the yfinance/matplotlib guards above).
    if script.name == "run_mean_variance.py":
        pytest.importorskip(
            "scipy",
            reason="run_mean_variance.py requires SciPy (pip install quant-trading[dev])",
        )
    completed = subprocess.run(
        [sys.executable, str(script)],
        check=False,
        capture_output=True,
        text=True,
        timeout=300,
        cwd=Path(__file__).resolve().parent.parent,
    )
    output = completed.stdout + completed.stderr
    assert completed.returncode == 0, (
        f"{script.name} exited with code {completed.returncode}\n"
        f"STDOUT:\n{completed.stdout}\n"
        f"STDERR:\n{completed.stderr}"
    )
    assert "Traceback" not in output, (
        f"{script.name} produced a traceback: `python examples/{script.name}`\n"
        f"output:\n{output}"
    )


@pytest.mark.parametrize("script", _example_scripts(), ids=lambda p: p.name)
def test_offline_example_uses_aligned_deterministic_synthetic_window(script: Path) -> None:
    """Synthetic examples pin a fixed ``end_date`` and pass it to the provider.

    ``create_synthetic_provider`` defaults to a fixed end date
    (``quant_trading.data.synthetic.DEFAULT_END_DATE``), so an example that
    derives its backtest window from ``datetime.now()`` without passing
    ``end_date`` asks the engine for a window that contains none of the
    synthetic bars: the script still exits 0, but the backtest silently runs
    with zero trades. Pinning both sides to the same fixed date keeps the
    documented "same output on every run" promise true.
    """
    text = script.read_text()
    calls = re.findall(r"create_synthetic_provider\(([^)]*)\)", text)
    if not calls:
        pytest.skip(reason=f"{script.name} does not use create_synthetic_provider")
    assert "datetime.now()" not in text, (
        f"{script.name} derives its window from datetime.now() while serving "
        "deterministic synthetic data; pin end_date to a fixed datetime instead"
    )
    for call in calls:
        assert "end_date=" in call, (
            f"{script.name} calls create_synthetic_provider without end_date={call!r}; "
            "pass the example's fixed end_date so provider data and the "
            "backtest window stay aligned"
        )


@pytest.mark.parametrize(
    "script",
    [
        EXAMPLES_DIR / "run_mean_variance.py",
        EXAMPLES_DIR / "run_risk_attribution.py",
    ],
    ids=["run_mean_variance.py", "run_risk_attribution.py"],
)
def test_documented_seeded_example_is_deterministic(script: Path) -> None:
    """Re-running a seeded example twice produces identical output.

    These two examples do not use ``create_synthetic_provider``, so the
    aligned-window test above skips them. They still document deterministic
    output (``run_mean_variance.py`` seeds its random covariance matrix, and
    ``run_risk_attribution.py`` seeds its factor-model returns). This test
    locks that property in by executing each twice and comparing the full
    stdout/stderr and exit status.
    """
    outputs: list[tuple[str, str]] = []
    for _ in range(2):
        completed = subprocess.run(
            [sys.executable, str(script)],
            check=False,
            capture_output=True,
            text=True,
            timeout=300,
            cwd=Path(__file__).resolve().parent.parent,
        )
        assert completed.returncode == 0, (
            f"{script.name} exited with code {completed.returncode}\n"
            f"STDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}"
        )
        assert (
            "Traceback" not in completed.stdout + completed.stderr
        ), f"{script.name} produced a traceback:\n{completed.stdout}\n{completed.stderr}"
        outputs.append((completed.stdout, completed.stderr))

    assert outputs[0] == outputs[1], f"{script.name} produced different output on repeated runs"
