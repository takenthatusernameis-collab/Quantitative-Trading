"""End-to-end tests that the CLI example commands documented in the README
actually run.

The README's "Command Line Interface" section is a set of copy-pasteable
invocations. :class:`TestReadmeCliFlags` guards that every individual flag
advertised there exists on the parser; this module guards that the documented
*invocations* themselves execute end-to-end (exit code 0) or, for the
documented error-reporting examples, exit with code 1 and a one-line message
instead of a traceback.

Only commands that need no network are executed directly: offline runs (``--offline``
or ``--provider synthetic``) and the info commands (``--list-strategies``,
``--list-providers``, ``--init-config``, ``--validate-config``). Commands that
default to Yahoo Finance or Alpha Vantage are executed too, with the providers
mocked to return deterministic synthetic OHLCV data, so every documented CLI
invocation runs without network access.

Commands are extracted from the README's ``## Command Line Interface`` bash
code blocks, so a newly documented command is covered automatically and a
documented command that breaks at runtime is caught immediately.
"""

import contextlib
import importlib.util
import io
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from examples.cli import main
from quant_trading.data.providers import DataProvider, FetchResult, MarketData
from quant_trading.data.yfinance_provider import AlphaVantageProvider, YFinanceProvider

README_PATH = Path(__file__).resolve().parent.parent / "README.md"

_CODE_BLOCK = re.compile(r"```bash\n(?P<body>.*?)```", re.DOTALL)
_COMMAND = re.compile(r"^(?:python\s+examples/cli\.py|quant-trading)(?P<args>.*)$")


def _readme_section(title: str) -> str:
    """Return the body of the README section with the given level-2 heading."""
    text = README_PATH.read_text(encoding="utf-8")
    start = text.index("## " + title)
    remainder = text[start + 1 :]
    end = remainder.find("\n## ")
    return remainder if end == -1 else remainder[:end]


def _cli_section() -> str:
    """Return the body of the README "Command Line Interface" section."""
    return _readme_section("Command Line Interface")


def _module_available(name: str) -> bool:
    """Return whether the optional dependency ``name`` is importable.

    Used to skip, rather than fail, README commands that require an optional
    extra (``reporting`` for matplotlib, ``bayesian`` for scikit-optimize) when
    that extra is not installed. The README documents these as optional extras,
    so the default test run (which does not install them) must still pass.
    """
    return importlib.util.find_spec(name) is not None


def _requires_matplotlib(args: list[str]) -> bool:
    """Whether a documented command generates a charted report (reporting extra)."""
    return "--report" in args and "--report-no-charts" not in args


def _requires_skopt(args: list[str]) -> bool:
    """Whether a documented command selects the bayesian optimizer (bayesian extra)."""
    for index, arg in enumerate(args):
        if (
            arg in {"--optimizer", "--wf-optimizer"}
            and index + 1 < len(args)
            and args[index + 1] == "bayesian"
        ):
            return True
    return False


def _commands_from_section(
    section_text: str, params: list[pytest.ParameterSet], seen: set[tuple[str, ...]]
) -> None:
    """Append the CLI commands documented in a README section body to ``params``.

    Backslash-continued command lines are joined into a single command.
    Comment lines (``# ...``) are ignored. Commands already seen (by their
    argument tuple) are skipped so the same invocation documented in two
    sections does not produce duplicate parametrize ids.
    """
    for block in _CODE_BLOCK.finditer(section_text):
        logical_lines: list[str] = []
        for raw_line in block.group("body").splitlines():
            line = raw_line.strip()
            # README shell-session examples prefix the command with a shell prompt
            # (``$ python examples/cli.py ...``); strip it so the invocation is
            # extracted and executed like a plain command.
            if line.startswith("$"):
                line = line[1:].strip()
            if not line or line.startswith("#"):
                continue
            if line.endswith("\\"):
                logical_lines.append(line[:-1].rstrip())
                continue
            if logical_lines:
                logical_lines.append(line)
                line = " ".join(logical_lines)
                logical_lines.clear()
            match = _COMMAND.match(line)
            if match:
                args = match.group("args").strip().split()
                key = tuple(args)
                if key in seen:
                    continue
                # Commands that rely on the README pre-creating a broken config
                # file (``cat /tmp/cfg.yaml`` / ``cat /tmp/broken.yaml``) cannot
                # be reproduced by the harness, which writes a valid config in
                # their place; skip them rather than assert the wrong exit code.
                if (
                    "/tmp/cfg.yaml" in args
                    or "/tmp/broken.yaml" in args
                    or ("--strategy-config" in args and "broken.yaml" in args)
                ):
                    continue
                seen.add(key)
                test_id = " ".join(args)[:70]
                marks = [pytest.mark.slow] if "--combined" in args else []
                # Commands that need an optional extra are skipped (not failed)
                # when that extra is not installed, so the default suite passes
                # with only the core dependencies.
                if _requires_matplotlib(args) and not _module_available("matplotlib"):
                    marks.append(
                        pytest.mark.skip(
                            reason="matplotlib not installed; install the optional "
                            "'reporting' extra (pip install quant-trading[reporting])"
                        )
                    )
                if _requires_skopt(args) and not _module_available("skopt"):
                    marks.append(
                        pytest.mark.skip(
                            reason="scikit-optimize not installed; install the optional "
                            "'bayesian' extra (pip install quant-trading[bayesian])"
                        )
                    )
                params.append(pytest.param(args, marks=marks, id=test_id))


def _readme_commands() -> list[pytest.ParameterSet]:
    """Extract the ``examples/cli.py`` argument lists documented in the README.

    Commands are taken from the ``## Command Line Interface`` section and from
    the later top-level sections that document runnable CLI invocations
    (``## Market Regime Analysis``, ``## Monte Carlo Simulation``, ``## Trade
    Analysis``, ``## Annualization Periods``), so every documented CLI command
    is executed end-to-end rather than only the ones in the CLI section.

    Commands that run every builtin strategy (``--combined``) are slow; they are
    marked ``slow`` so they are deselected by default (``-m "not slow"``) and
    excluded from the default coverage run, which otherwise exceeds the session
    timeout on these long-running invocations.
    """
    params: list[pytest.ParameterSet] = []
    seen: set[tuple[str, ...]] = set()
    sections = [
        "Command Line Interface",
        "Market Regime Analysis",
        "Monte Carlo Simulation",
        "Trade Analysis",
        "Annualization Periods",
    ]
    for section in sections:
        _commands_from_section(_readme_section(section), params, seen)
    return params


def _expects_failure(args: list[str]) -> bool:
    """Whether a documented command is one of the error-reporting examples."""
    text = " ".join(args)
    return (
        "nosuchstrategy" in text
        or "--mc-simulations 0" in text
        or "--ma-fast-range 5,20,0" in text
        or "--config missing.yaml" in text
        or "--wf-step-size 0 " in text
        or text.endswith(("--wf-step-size 0", "--wf-train-size 0"))
        or "--wf-windows 0" in text
        or "--synthetic-days 0" in text
        or "--offline --days 0" in text
        or "--synthetic-seed -1" in text
        or "--commission 1.5" in text
        or "--risk-free-rate nan" in text
        or "--initial-capital nan" in text
        or "--periods-per-year 0" in text
        or "--regime-window 1" in text
        or "--regime-vol-threshold nan" in text
        or "--regime-return-threshold nan" in text
        or "--mc-confidence 1.5" in text
        or "--mc-jobs 0" in text
        or "--wf-train-size 0 " in text
        or "--wf-train-size 1.5" in text
        or "--n-iter 0" in text
        or "--bayesian-n-initial 0" in text
        or "--bayesian-n-initial 15" in text
        or "--bayesian-noise 0" in text
        or "--n-jobs 0" in text
        or "--interval nosuchinterval" in text
        or "--initial-capital -1000" in text
        or "--slippage 1.5" in text
        or "--output nonexistent_dir" in text
        or "--synthetic-seed -1" in text
    )


def _make_ohlcv_frame(symbol: str, start: datetime | None, end: datetime | None) -> pd.DataFrame:
    """Return deterministic daily OHLCV data covering ``[start, end]``.

    The window defaults to ~400 days ending today when bounds are omitted, so
    any documented ``--days`` span is covered. Columns mirror the synthetic
    provider (lowercase OHLCV) so strategies compute without error.
    """
    start_ts = pd.Timestamp(start) if start else pd.Timestamp.now() - pd.Timedelta(days=400)
    end_ts = pd.Timestamp(end) if end else pd.Timestamp.now()
    idx = pd.date_range(start=start_ts, end=end_ts, freq="D")
    n = len(idx)
    base = [100.0 + i * 0.25 for i in range(n)]
    data: dict[str, list[float]] = {
        "open": base,
        "high": [b + 1.0 for b in base],
        "low": [b - 1.0 for b in base],
        "close": [b + 0.5 for b in base],
        "volume": [1000] * n,
    }
    return pd.DataFrame(data=data, index=idx)  # type: ignore[no-any-return]


def _mock_fetch(
    self: Any,
    symbols: list[str],
    start: datetime | None = None,
    end: datetime | None = None,
    interval: str = "1d",
) -> FetchResult:
    """Stand-in for provider.fetch that returns synthetic OHLCV for every symbol."""
    result = FetchResult()
    for symbol in symbols:
        df = _make_ohlcv_frame(symbol, start, end)
        result.data[symbol] = MarketData(
            symbol=symbol,
            data=df,
            source="mock",
            fetched_at=end if end else pd.Timestamp.now(),
        )
    return result


def _mock_fetch_many(self: Any, requests: list[dict[str, Any]]) -> dict[str, FetchResult]:
    """Stand-in for provider.fetch_many that delegates to ``_mock_fetch``."""
    out: dict[str, FetchResult] = {}
    for req in requests:
        symbols = req.get("symbols", [])
        start = req.get("start")
        end = req.get("end")
        interval = req.get("interval", "1d")
        key = DataProvider._request_key(symbols, start, end, interval)
        out[key] = _mock_fetch(self, symbols, start, end, interval)
    return out


@pytest.fixture(autouse=True)
def mocked_network_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mock YFinance/AlphaVantage fetch so network README commands run offline."""
    monkeypatch.setattr(YFinanceProvider, "fetch", _mock_fetch)
    monkeypatch.setattr(YFinanceProvider, "fetch_many", _mock_fetch_many)
    monkeypatch.setattr(AlphaVantageProvider, "fetch", _mock_fetch)
    monkeypatch.setattr(AlphaVantageProvider, "fetch_many", _mock_fetch_many)


def _run_cli(args: list[str], tmp_path: Path) -> tuple[int, str]:
    """Run ``main()`` with ``args`` inside ``tmp_path`` and return (rc, output).

    The working directory is temporarily moved to ``tmp_path`` so commands that
    write files (``--init-config``, ``--output-strategy-config``) do not
    pollute the repository, and a valid ``config.yaml`` is created ahead of a
    ``--validate-config`` command.
    """
    args = list(args)
    if "--optimize" in args and "--n-jobs" not in args:
        import multiprocessing

        n_jobs = min(4, multiprocessing.cpu_count() or 1)
        args.append("--n-jobs")
        args.append(str(n_jobs))
    for index, arg in enumerate(args):
        if arg == "--config" and index + 1 < len(args):
            target_path = tmp_path / args[index + 1]
            if not target_path.exists() and Path(args[index + 1]).name != "missing.yaml":
                # The README ``--config config.yaml`` example assumes a config
                # file exists in the working directory; create a valid one so
                # the command runs offline in the temporary directory.
                target_path.write_text(
                    "data:\n  provider: synthetic\n  offline: true\n",
                    encoding="utf-8",
                )
        if arg in {"--validate-config", "--strategy-config"} and index + 1 < len(args):
            target_path = tmp_path / args[index + 1]
            if not target_path.exists():
                if arg == "--validate-config":
                    target_path.write_text(
                        "data:\n  provider: synthetic\n  offline: true\n",
                        encoding="utf-8",
                    )
                else:
                    target_path.write_text(
                        "type: rsi\nname: MyRSI\nparameters:\n  period: 21\n  oversold: 25\n  overbought: 75\n",
                        encoding="utf-8",
                    )

    old_cwd = Path.cwd()
    old_argv = sys.argv
    output = io.StringIO()
    try:
        os.chdir(tmp_path)
        sys.argv = ["cli.py"] + args
        with contextlib.redirect_stdout(output):
            try:
                rc = main()
            except SystemExit as exc:
                rc = exc.code if isinstance(exc.code, int) else 1
    finally:
        os.chdir(old_cwd)
        sys.argv = old_argv
    return rc, output.getvalue()


_COMMANDS = _readme_commands()


@pytest.mark.parametrize("args", _COMMANDS)
class TestReadmeCliCommands:
    """Every documented README CLI command runs end-to-end.

    Offline/error commands execute as documented (exit 0 / exit 1). Network
    commands (Yahoo Finance / Alpha Vantage defaults) run with the providers
    mocked to deterministic synthetic OHLCV data, so they also exit 0 without
    any network access.
    """

    def test_command_runs_with_documented_exit_code(self, args: list[str], tmp_path: Path) -> None:
        """Every README CLI command exits with the documented code, no traceback."""
        expected_rc = 1 if _expects_failure(args) else 0

        rc, output = _run_cli(args, tmp_path)
        assert rc == expected_rc, (
            f"expected exit code {expected_rc} for `python examples/cli.py "
            + " ".join(args)
            + f"`, got {rc}\noutput:\n{output}"
        )
        if expected_rc == 1:
            command = "python examples/cli.py " + " ".join(args)
            assert "Traceback" not in output, (
                "error-reporting command produced a traceback: `"
                + command
                + "`\noutput:\n"
                + output
            )
            assert "Error:" in output or "error" in output.lower(), (
                "error-reporting command did not report an error: `"
                + command
                + "`\noutput:\n"
                + output
            )


class TestExplicitCombinedAndStrategyConfigErrors:
    def test_combined_mc_simulations_zero(self, tmp_path: Path) -> None:
        rc, output = _run_cli(["--combined", "--offline", "--mc-simulations", "0"], tmp_path)
        assert rc == 1
        assert "Traceback" not in output
        assert "error" in output.lower()

    def test_combined_missing_strategy_config_file(self, tmp_path: Path) -> None:
        import contextlib
        import io
        import os
        import sys
        from pathlib import Path

        old_cwd = Path.cwd()
        old_argv = sys.argv
        output = io.StringIO()
        try:
            os.chdir(tmp_path)
            sys.argv = ["cli.py", "--combined", "--offline", "--strategy-config", "missing.yaml"]
            with contextlib.redirect_stdout(output):
                try:
                    rc = main()
                except SystemExit as exc:
                    rc = exc.code if isinstance(exc.code, int) else 1
        finally:
            os.chdir(old_cwd)
            sys.argv = old_argv
        assert rc == 1
        assert "Traceback" not in output.getvalue()
        assert "could not read strategy config" in output.getvalue()

    def test_missing_strategy_config_file(self, tmp_path: Path) -> None:
        import contextlib
        import io
        import os
        import sys
        from pathlib import Path

        old_cwd = Path.cwd()
        old_argv = sys.argv
        output = io.StringIO()
        try:
            os.chdir(tmp_path)
            sys.argv = ["cli.py", "--offline", "--strategy-config", "missing.yaml"]
            with contextlib.redirect_stdout(output):
                try:
                    rc = main()
                except SystemExit as exc:
                    rc = exc.code if isinstance(exc.code, int) else 1
        finally:
            os.chdir(old_cwd)
            sys.argv = old_argv
        assert rc == 1
        assert "Traceback" not in output.getvalue()
        assert "could not read strategy config" in output.getvalue()

    def test_invalid_yaml_config_file_reported(self, tmp_path: Path) -> None:
        """A config file that is not valid YAML is reported as a one-line error.

        The README's "Error Reporting" section documents that a configuration
        file that is not valid YAML is reported the same way as a missing one
        (exit code 1, no traceback). This test keeps that documentation in sync
        with the CLI behavior.
        """
        import contextlib
        import io
        import os
        import sys
        from pathlib import Path

        broken = tmp_path / "broken.yaml"
        broken.write_text("backtest: {initial_capital: 100.0\n")
        old_cwd = Path.cwd()
        old_argv = sys.argv
        output = io.StringIO()
        try:
            os.chdir(tmp_path)
            sys.argv = [
                "cli.py",
                "--config",
                str(broken),
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "30",
            ]
            with contextlib.redirect_stdout(output):
                try:
                    rc = main()
                except SystemExit as exc:
                    rc = exc.code if isinstance(exc.code, int) else 1
        finally:
            os.chdir(old_cwd)
            sys.argv = old_argv
        out = output.getvalue()
        assert rc == 1
        assert "Traceback" not in out
        assert "Invalid YAML" in out

    def test_invalid_yaml_strategy_config_file_reported(self, tmp_path: Path) -> None:
        """A strategy config file that is not valid YAML is reported as a one-line error."""
        import contextlib
        import io
        import os
        import sys
        from pathlib import Path

        broken = tmp_path / "broken.yaml"
        broken.write_text("type: [unclosed\n  bad: : :\n")
        old_cwd = Path.cwd()
        old_argv = sys.argv
        output = io.StringIO()
        try:
            os.chdir(tmp_path)
            sys.argv = [
                "cli.py",
                "--strategy-config",
                str(broken),
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "30",
            ]
            with contextlib.redirect_stdout(output):
                try:
                    rc = main()
                except SystemExit as exc:
                    rc = exc.code if isinstance(exc.code, int) else 1
        finally:
            os.chdir(old_cwd)
            sys.argv = old_argv
        out = output.getvalue()
        assert rc == 1
        assert "Traceback" not in out
        assert "invalid YAML in strategy config" in out

    def test_report_no_charts_runs_without_matplotlib(self, tmp_path: Path) -> None:
        """``--report --report-no-charts`` must succeed even when matplotlib is absent.

        The README documents ``--report-no-charts`` as the chart-free report path
        (README.md:710, 717-719), and separately documents that charted reports
        need the optional ``reporting`` extra (README.md:704-705). The
        end-to-end harness skips charted commands when matplotlib is missing,
        but the chart-free command is not skip-marked — it is only *implicitly*
        covered. This test locks the invariant directly: with matplotlib
        unavailable, the chart-free command still exits 0 and writes the HTML
        file, while a charted command on the same invocation shape exits 1 with
        a one-line error mentioning matplotlib.
        """
        import contextlib
        import io
        import os
        import sys
        from pathlib import Path

        from quant_trading.backtest import report as report_module

        original = report_module.MATPLOTLIB_AVAILABLE
        report_module.MATPLOTLIB_AVAILABLE = False
        try:
            # Chart-free path: no charts, so no matplotlib needed.
            nocharts = tmp_path / "nocharts.html"
            old_cwd = Path.cwd()
            old_argv = sys.argv
            out = io.StringIO()
            try:
                os.chdir(tmp_path)
                sys.argv = [
                    "cli.py",
                    "--offline",
                    "--report",
                    str(nocharts),
                    "--report-no-charts",
                ]
                with contextlib.redirect_stdout(out):
                    try:
                        rc = main()
                    except SystemExit as exc:
                        rc = exc.code if isinstance(exc.code, int) else 1
            finally:
                os.chdir(old_cwd)
                sys.argv = old_argv
            assert rc == 0
            assert nocharts.exists(), "chart-free report file was not written"
            assert "Traceback" not in out.getvalue()

            # Charted path on the same shape: must fail cleanly without matplotlib.
            charted = tmp_path / "charted.html"
            out2 = io.StringIO()
            sys.argv = ["cli.py", "--offline", "--report", str(charted)]
            try:
                os.chdir(tmp_path)
                with contextlib.redirect_stdout(out2):
                    try:
                        rc2 = main()
                    except SystemExit as exc:
                        rc2 = exc.code if isinstance(exc.code, int) else 1
            finally:
                os.chdir(old_cwd)
                sys.argv = old_argv
            assert rc2 == 1
            assert not charted.exists(), "charted report should not be written without matplotlib"
            assert "Traceback" not in out2.getvalue()
            assert "matplotlib" in out2.getvalue().lower()
        finally:
            report_module.MATPLOTLIB_AVAILABLE = original

    def test_report_section_flags_still_require_matplotlib(self, tmp_path: Path) -> None:
        """``--report-no-trades``/``--report-no-monthly``/``--report-no-rolling`` still need matplotlib.

        Only ``--report-no-charts`` makes the report chart-free
        (``quant_trading/backtest/report.py:729-730``). The other section-disable
        flags only remove specific sections while the equity/drawdown/trade
        distribution charts are still generated, so they still require matplotlib
        and fail cleanly with a one-line error when it is unavailable.
        """
        import contextlib
        import io
        import os
        import sys
        from pathlib import Path

        from quant_trading.backtest import report as report_module

        original = report_module.MATPLOTLIB_AVAILABLE
        report_module.MATPLOTLIB_AVAILABLE = False
        try:
            cases = [
                # (extra flags beyond --offline --report, expected rc, file written)
                ([], 1, False),  # plain --report: charts required
                (["--report-no-trades"], 1, False),  # trade table only; charts remain
                (["--report-no-monthly"], 1, False),  # monthly heatmap only; charts remain
                (["--report-no-rolling"], 1, False),  # rolling charts only; charts remain
            ]
            for extra, expected_rc, expects_file in cases:
                report_path = tmp_path / f"report_{'_'.join(extra) or 'plain'}.html"
                out = io.StringIO()
                old_cwd = Path.cwd()
                old_argv = sys.argv
                try:
                    os.chdir(tmp_path)
                    sys.argv = ["cli.py", "--offline", "--report", str(report_path), *extra]
                    with contextlib.redirect_stdout(out):
                        try:
                            rc = main()
                        except SystemExit as exc:
                            rc = exc.code if isinstance(exc.code, int) else 1
                finally:
                    os.chdir(old_cwd)
                    sys.argv = old_argv
                output = out.getvalue()
                assert (
                    rc == expected_rc
                ), f"expected exit {expected_rc} for --report {extra}, got {rc}\noutput:\n{output}"
                assert "Traceback" not in output, f"traceback for --report {extra}:\n{output}"
                assert (
                    "matplotlib" in output.lower()
                ), f"expected matplotlib error for --report {extra}\noutput:\n{output}"
                if expects_file:
                    assert report_path.exists(), f"report file not written for --report {extra}"
                else:
                    assert (
                        not report_path.exists()
                    ), f"report should not be written for --report {extra}"
        finally:
            report_module.MATPLOTLIB_AVAILABLE = original

    def test_wrongly_typed_config_field_reported(self, tmp_path: Path) -> None:
        """A config file whose value has the wrong type is reported as a one-line error.

        The README's "Error Reporting" section documents that
        ``initial_capital: abc`` is reported as
        ``invalid config field BacktestConfig.initial_capital: expected <class 'float'>, got str ('abc')``
        instead of starting a backtest. The end-to-end README command harness
        skips ``/tmp/cfg.yaml`` (it cannot pre-create a broken file), so this
        test locks the documented CLI behavior directly.
        """
        import contextlib
        import io
        import os
        import sys
        from pathlib import Path

        cfg = tmp_path / "cfg.yaml"
        cfg.write_text("backtest:\n  initial_capital: abc\n", encoding="utf-8")
        old_cwd = Path.cwd()
        old_argv = sys.argv
        output = io.StringIO()
        try:
            os.chdir(tmp_path)
            sys.argv = [
                "cli.py",
                "--config",
                str(cfg),
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "30",
            ]
            with contextlib.redirect_stdout(output):
                try:
                    rc = main()
                except SystemExit as exc:
                    rc = exc.code if isinstance(exc.code, int) else 1
        finally:
            os.chdir(old_cwd)
            sys.argv = old_argv
        out = output.getvalue()
        assert rc == 1
        assert "Traceback" not in out
        assert "invalid config field BacktestConfig.initial_capital" in out
        assert "expected <class 'float'>, got str ('abc')" in out

    def test_output_to_nonexistent_directory_reported_pre_run(self, tmp_path: Path) -> None:
        """``--output`` to a directory that does not exist is rejected pre-run.

        The README's "Error Reporting" section lists a ``--output`` path whose
        directory does not exist among the mistakes reported as a one-line
        error with exit code 1 instead of failing deep inside the library (or
        only after a long backtest run has finished).
        """
        import contextlib
        import io
        import os
        import sys
        from pathlib import Path

        old_cwd = Path.cwd()
        old_argv = sys.argv
        output = io.StringIO()
        try:
            os.chdir(tmp_path)
            sys.argv = [
                "cli.py",
                "--offline",
                "--output",
                "nonexistent_dir/results.json",
                "--symbols",
                "AAPL",
                "--days",
                "5",
            ]
            with contextlib.redirect_stdout(output):
                try:
                    rc = main()
                except SystemExit as exc:
                    rc = exc.code if isinstance(exc.code, int) else 1
        finally:
            os.chdir(old_cwd)
            sys.argv = old_argv
        out = output.getvalue()
        assert rc == 1, f"expected exit code 1, got {rc}\noutput:\n{out}"
        assert "Traceback" not in out, f"error-reporting command produced a traceback:\n{out}"
        assert "Error:" in out, f"error-reporting command did not report an error:\n{out}"
        assert not (
            tmp_path / "nonexistent_dir"
        ).exists(), "pre-run validation must not create the missing output directory"


class TestReadmeCliErrorReporting:
    """The README's documented CLI error cases must exit 1 with a one-line message.

    The README's "Error Reporting" section documents several invocations that
    are rejected before any backtest runs, each reported as a one-line
    ``Error:`` message with exit code 1 and no traceback. The end-to-end
    harness in :class:`TestReadmeCliCommands` only extracts commands from
    ```bash``` blocks, so these inline ``$ ``-prompt examples are not covered
    there. This class locks them directly so a future change to the CLI
    validation cannot silently desync the documented behaviour from the code.
    """

    @pytest.mark.parametrize(
        "args,expected_message",
        [
            pytest.param(
                [
                    "--offline",
                    "--strategy",
                    "nosuchstrategy",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                "Unknown strategy",
                id="unknown-strategy",
            ),
            pytest.param(
                [
                    "--offline",
                    "--config",
                    "missing.yaml",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                "could not read config file",
                id="missing-config-file",
            ),
            pytest.param(
                ["--offline", "--commission", "1.5", "--symbols", "AAPL", "--days", "30"],
                "invalid --commission",
                id="commission-out-of-range",
            ),
            pytest.param(
                ["--offline", "--slippage", "1.5", "--symbols", "AAPL", "--days", "30"],
                "invalid --slippage",
                id="slippage-out-of-range",
            ),
            pytest.param(
                [
                    "--offline",
                    "--risk-free-rate",
                    "nan",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                "invalid --risk-free-rate",
                id="risk-free-rate-not-finite",
            ),
            pytest.param(
                [
                    "--offline",
                    "--initial-capital",
                    "nan",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                "invalid --initial-capital",
                id="initial-capital-not-finite",
            ),
            pytest.param(
                ["--periods-per-year", "0", "--symbols", "AAPL", "--days", "30"],
                "invalid --periods-per-year",
                id="periods-per-year-zero",
            ),
            pytest.param(
                ["--offline", "--regime-window", "1", "--symbols", "AAPL", "--days", "30"],
                "invalid --regime-window",
                id="regime-window-too-small",
            ),
            pytest.param(
                [
                    "--offline",
                    "--regime-vol-threshold",
                    "nan",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                "invalid --regime-vol-threshold",
                id="regime-vol-threshold-not-finite",
            ),
            pytest.param(
                [
                    "--offline",
                    "--regime-return-threshold",
                    "nan",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                "invalid --regime-return-threshold",
                id="regime-return-threshold-not-finite",
            ),
            pytest.param(
                ["--offline", "--wf-windows", "0", "--symbols", "AAPL", "--days", "30"],
                "invalid --wf-windows",
                id="walk-forward-windows-zero",
            ),
            pytest.param(
                ["--offline", "--synthetic-seed", "-1", "--symbols", "AAPL", "--days", "30"],
                "invalid --synthetic-seed",
                id="synthetic-seed-negative",
            ),
            pytest.param(
                ["--offline", "--days", "0", "--symbols", "AAPL"],
                "invalid --days",
                id="days-zero",
            ),
            pytest.param(
                ["--offline", "--synthetic-days", "0", "--symbols", "AAPL"],
                "invalid --synthetic-days",
                id="synthetic-days-zero",
            ),
            pytest.param(
                [
                    "--offline",
                    "--monte-carlo",
                    "--mc-seed",
                    "-1",
                    "--symbols",
                    "AAPL",
                ],
                "invalid --mc-seed",
                id="monte-carlo-seed-negative",
            ),
            pytest.param(
                [
                    "--offline",
                    "--monte-carlo",
                    "--mc-jobs",
                    "0",
                    "--symbols",
                    "AAPL",
                ],
                "invalid --mc-jobs",
                id="monte-carlo-jobs-zero",
            ),
            pytest.param(
                [
                    "--offline",
                    "--monte-carlo",
                    "--mc-confidence",
                    "1.5",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                "invalid --mc-confidence",
                id="monte-carlo-confidence-out-of-range",
            ),
            pytest.param(
                [
                    "--offline",
                    "--walk-forward",
                    "--wf-train-size",
                    "0",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                "invalid --wf-train-size",
                id="walk-forward-train-size-zero",
            ),
            pytest.param(
                [
                    "--offline",
                    "--walk-forward",
                    "--wf-train-size",
                    "1.5",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                "invalid --wf-train-size",
                id="walk-forward-train-size-above-one",
            ),
            pytest.param(
                [
                    "--offline",
                    "--optimize",
                    "--optimizer",
                    "random",
                    "--n-iter",
                    "0",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                "invalid --n-iter",
                id="optimize-n-iter-zero",
            ),
            pytest.param(
                [
                    "--offline",
                    "--optimize",
                    "--optimizer",
                    "bayesian",
                    "--bayesian-n-initial",
                    "0",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                "invalid --bayesian-n-initial",
                id="bayesian-n-initial-zero",
            ),
            pytest.param(
                [
                    "--offline",
                    "--optimize",
                    "--optimizer",
                    "bayesian",
                    "--n-iter",
                    "10",
                    "--bayesian-n-initial",
                    "15",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                "invalid --bayesian-n-initial",
                id="bayesian-n-initial-exceeds-n-iter",
            ),
            pytest.param(
                [
                    "--offline",
                    "--optimize",
                    "--optimizer",
                    "bayesian",
                    "--bayesian-noise",
                    "0",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                "invalid --bayesian-noise",
                id="bayesian-noise-zero",
            ),
            pytest.param(
                [
                    "--offline",
                    "--optimize",
                    "--n-jobs",
                    "0",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                "invalid --n-jobs",
                id="optimize-n-jobs-zero",
            ),
            pytest.param(
                [
                    "--interval",
                    "nosuchinterval",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                "invalid --interval",
                id="invalid-interval",
            ),
            pytest.param(
                [
                    "--offline",
                    "--initial-capital",
                    "-1000",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                "invalid --initial-capital",
                id="initial-capital-negative",
            ),
            pytest.param(
                [
                    "--offline",
                    "--output",
                    "nonexistent_dir/results.json",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "5",
                ],
                "invalid --output",
                id="output-nonexistent-dir",
            ),
        ],
    )
    def test_documented_error_case_reported_cleanly(
        self, args: list[str], expected_message: str, tmp_path: Path
    ) -> None:
        """Each documented CLI error exits 1 with a one-line message, no traceback."""
        rc, output = _run_cli(args, tmp_path)
        assert rc == 1, (
            f"expected exit code 1 for `python examples/cli.py {' '.join(args)}`, "
            f"got {rc}\noutput:\n{output}"
        )
        assert "Traceback" not in output, (
            f"error-reporting command produced a traceback: "
            f"`python examples/cli.py {' '.join(args)}`\noutput:\n{output}"
        )
        assert expected_message in output, (
            f"expected '{expected_message}' for `python examples/cli.py "
            f"{' '.join(args)}`\noutput:\n{output}"
        )


class TestReadmeCliStartOverridesDays:
    """README documents that an explicit --start overrides --days 0."""

    def test_start_overrides_days_zero(self, tmp_path: Path) -> None:
        rc, output = _run_cli(
            ["--offline", "--start", "2024-01-01", "--days", "0", "--symbols", "AAPL"],
            tmp_path,
        )
        assert rc == 0, f"expected exit code 0, got {rc}\noutput:\n{output}"
        assert "Traceback" not in output
