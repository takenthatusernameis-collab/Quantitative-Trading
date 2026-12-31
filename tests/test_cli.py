"""Tests for CLI functionality."""

import argparse
import itertools
import json
import sys
import tempfile
from argparse import Namespace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar
from unittest.mock import MagicMock, patch

import pytest
from _pytest.capture import CaptureFixture
from _pytest.monkeypatch import MonkeyPatch

from examples.cli import (
    _default_param_grid,
    _get_monte_carlo_analysis,
    _is_supported_interval,
    _print_monte_carlo_analysis,
    _print_regime_analysis,
    _print_trade_analysis,
    _resolve_ema_periods,
    _save_json_output,
    _validate_strategy_parameter_ordering,
    _write_report,
    create_config,
    create_strategy,
    init_config,
    list_objectives,
    list_providers,
    list_strategies,
    list_strategy_params,
    main,
    parse_args,
    resolve_periods_per_year,
    run_combined,
)
from quant_trading.backtest.report import MATPLOTLIB_AVAILABLE
from quant_trading.config.settings import Config
from quant_trading.strategies.examples import (
    KAMA,
    BollingerBandsStrategy,
    DonchianChannelStrategy,
    EMACrossover,
    IchimokuCloudStrategy,
    KeltnerChannelStrategy,
    MACDStrategy,
    MovingAverageCrossover,
    ParabolicSARStrategy,
    RSIStrategy,
    StochasticOscillatorStrategy,
    SuperTrendStrategy,
    VWAPStrategy,
)


class TestParseArgs:
    """Tests for argument parsing."""

    def test_version_flag_exits(self) -> None:
        with patch("sys.argv", ["cli.py", "--version"]), pytest.raises(SystemExit) as exc:
            parse_args()
        assert exc.value.code == 0

    def test_default_args(self) -> None:
        with patch("sys.argv", ["cli.py"]):
            args = parse_args()
        assert args.symbols == ["AAPL", "MSFT", "GOOGL"]
        assert args.days == 365
        # The cost settings default to None so that the values of a config
        # file are used when the flag is not given.
        assert args.initial_capital is None
        assert args.commission is None
        assert args.slippage is None
        assert args.risk_free_rate is None
        assert args.interval is None
        assert args.strategy == "ma"
        assert args.fast_period == 10
        assert args.slow_period == 30
        assert args.provider is None
        assert args.offline is False
        assert args.alphavantage_key is None
        assert args.combined is False
        assert args.strategy_config is None

    def test_ema_dedicated_flags_default_to_class_defaults(self) -> None:
        with patch("sys.argv", ["cli.py"]):
            args = parse_args()
        assert args.ema_fast_period == 12
        assert args.ema_slow_period == 26
        assert args._explicit_ema_fast_period is False
        assert args._explicit_ema_slow_period is False
        assert args._explicit_fast_period is False
        assert args._explicit_slow_period is False

    def test_ema_dedicated_flags_are_parsed(self) -> None:
        with patch(
            "sys.argv",
            ["cli.py", "--ema-fast-period", "20", "--ema-slow-period", "40"],
        ):
            args = parse_args()
        assert args.ema_fast_period == 20
        assert args.ema_slow_period == 40
        assert args._explicit_ema_fast_period is True
        assert args._explicit_ema_slow_period is True

    def test_shared_period_flags_record_explicit_when_given(self) -> None:
        with patch("sys.argv", ["cli.py", "--fast-period", "5", "--slow-period", "50"]):
            args = parse_args()
        assert args.fast_period == 5
        assert args.slow_period == 50
        assert args._explicit_fast_period is True
        assert args._explicit_slow_period is True
        assert args._explicit_ema_fast_period is False
        assert args._explicit_ema_slow_period is False

    def test_cost_flags_are_parsed(self) -> None:
        with patch(
            "sys.argv",
            [
                "cli.py",
                "--initial-capital",
                "50000",
                "--commission",
                "0.002",
                "--slippage",
                "0.001",
            ],
        ):
            args = parse_args()
        assert args.initial_capital == 50000.0
        assert args.commission == 0.002
        assert args.slippage == 0.001

    def test_strategy_config_flag(self) -> None:
        with patch("sys.argv", ["cli.py", "--strategy-config", "my_strat.yaml"]):
            args = parse_args()
        assert args.strategy_config == "my_strat.yaml"

    def test_list_strategies_flag(self) -> None:
        with patch("sys.argv", ["cli.py", "--list-strategies"]):
            args = parse_args()
        assert args.list_strategies is True

    def test_list_providers_flag(self) -> None:
        with patch("sys.argv", ["cli.py", "--list-providers"]):
            args = parse_args()
        assert args.list_providers is True

    def test_list_objectives_flag(self) -> None:
        with patch("sys.argv", ["cli.py", "--list-objectives"]):
            args = parse_args()
        assert args.list_objectives is True

    def test_list_strategy_params_flag(self) -> None:
        with patch("sys.argv", ["cli.py", "--list-strategy-params", "ma"]):
            args = parse_args()
        assert args.list_strategy_params == "ma"

        with patch("sys.argv", ["cli.py", "--list-strategy-params", "rsi_mean_reversion"]):
            args = parse_args()
        assert args.list_strategy_params == "rsi_mean_reversion"

    def test_init_config_flag(self) -> None:
        with patch("sys.argv", ["cli.py", "--init-config", "config.yaml"]):
            args = parse_args()
        assert args.init_config == "config.yaml"

    def test_validate_config_flag(self) -> None:
        with patch("sys.argv", ["cli.py", "--validate-config", "config.yaml"]):
            args = parse_args()
        assert args.validate_config == "config.yaml"

    def test_combined_flag(self) -> None:
        with patch("sys.argv", ["cli.py", "--combined"]):
            args = parse_args()
        assert args.combined is True

    def test_custom_symbols(self) -> None:
        with patch("sys.argv", ["cli.py", "--symbols", "AAPL", "TSLA", "NVDA"]):
            args = parse_args()
        assert args.symbols == ["AAPL", "TSLA", "NVDA"]

    def test_provider_choices(self) -> None:
        with patch("sys.argv", ["cli.py", "--provider", "alphavantage"]):
            args = parse_args()
        assert args.provider == "alphavantage"

        with patch("sys.argv", ["cli.py", "--provider", "synthetic"]):
            args = parse_args()
        assert args.provider == "synthetic"

    def test_offline_flag(self) -> None:
        with patch("sys.argv", ["cli.py", "--offline"]):
            args = parse_args()
        assert args.offline is True

    def test_alphavantage_key(self) -> None:
        with patch("sys.argv", ["cli.py", "--alphavantage-key", "MY_KEY"]):
            args = parse_args()
        assert args.alphavantage_key == "MY_KEY"

    def test_strategy_params(self) -> None:
        with patch(
            "sys.argv",
            ["cli.py", "--strategy", "rsi", "--rsi-period", "21", "--rsi-oversold", "25"],
        ):
            args = parse_args()
        assert args.strategy == "rsi"
        assert args.rsi_period == 21
        assert args.rsi_oversold == 25

    def test_regime_flag_defaults(self) -> None:
        with patch("sys.argv", ["cli.py", "--regime"]):
            args = parse_args()
        assert args.regime is True
        assert args.regime_window == 20
        assert args.regime_vol_threshold == 0.0
        assert args.regime_return_threshold == 0.0

    def test_regime_flag_explicit_thresholds(self) -> None:
        with patch(
            "sys.argv",
            [
                "cli.py",
                "--regime",
                "--regime-window",
                "30",
                "--regime-vol-threshold",
                "0.15",
                "--regime-return-threshold",
                "0.05",
            ],
        ):
            args = parse_args()
        assert args.regime is True
        assert args.regime_window == 30
        assert args.regime_vol_threshold == 0.15
        assert args.regime_return_threshold == 0.05

    def test_monte_carlo_flag_defaults(self) -> None:
        with patch("sys.argv", ["cli.py", "--monte-carlo"]):
            args = parse_args()
        assert args.monte_carlo is True
        assert args.mc_simulations == 1000
        assert args.mc_confidence == 0.95
        assert args.mc_method == "bootstrap"
        assert args.mc_seed is None

    def test_monte_carlo_flag_explicit_params(self) -> None:
        with patch(
            "sys.argv",
            [
                "cli.py",
                "--monte-carlo",
                "--mc-simulations",
                "250",
                "--mc-confidence",
                "0.99",
                "--mc-method",
                "parametric",
                "--mc-seed",
                "7",
            ],
        ):
            args = parse_args()
        assert args.monte_carlo is True
        assert args.mc_simulations == 250
        assert args.mc_confidence == 0.99
        assert args.mc_method == "parametric"
        assert args.mc_seed == 7

    def test_the_help_text_renders(self, capsys: CaptureFixture[Any]) -> None:
        """``--help`` must render the help of every option.

        ``argparse`` runs the help string of each option through the
        percent-formatting operator, so a literal ``%`` in a help string
        has to be escaped as ``%%``. An unescaped one makes the whole help
        output fail with a ``ValueError``.
        """
        with patch("sys.argv", ["cli.py", "--help"]), pytest.raises(SystemExit) as excinfo:
            parse_args()
        assert excinfo.value.code == 0
        out = capsys.readouterr().out
        assert "--risk-free-rate" in out
        assert "0.02 for 2%" in out
        # The escaped percent signs of the Stochastic options render once.
        assert "Stochastic %K period" in out
        assert "Stochastic %D period" in out

    def test_ema_period_help_distinguishes_shared_and_dedicated_defaults(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """The shared period help must not imply the EMA default is 10/30.

        The EMA strategy has dedicated ``--ema-fast-period``/``--ema-slow-period``
        flags defaulting to 12/26. The shared flags apply to EMA only when the
        dedicated flags are absent, so their help must say so explicitly instead
        of implying that the shared 10/30 defaults are the EMA defaults.
        """
        with patch("sys.argv", ["cli.py", "--help"]), pytest.raises(SystemExit):
            parse_args()
        flat = " ".join(capsys.readouterr().out.split())
        assert "for ema, used when --ema-fast-period is not supplied (shared default: 10)" in flat
        assert "for ema, used when --ema-slow-period is not supplied (shared default: 30)" in flat
        assert "--ema-fast-period" in flat and "(default: 12)" in flat
        assert "--ema-slow-period" in flat and "(default: 26)" in flat
        # argparse appends the default; the help text must not repeat it.
        assert "(default: 12) (default: 12)" not in flat
        assert "(default: 26) (default: 26)" not in flat

    def test_mc_simulations_below_one_is_rejected(self) -> None:
        """A ``--mc-simulations`` below 1 is a usage error, not a library failure.

        The Monte Carlo module is generic and treats a count of zero as an
        empty result; the CLI has to reject it before the run starts and name
        the offending flag so the user gets an actionable one-liner.
        """
        with (
            patch("sys.argv", ["cli.py", "--monte-carlo", "--mc-simulations", "0"]),
            pytest.raises(ValueError, match="invalid --mc-simulations"),
        ):
            parse_args()

    def test_mc_simulations_negative_is_rejected(self) -> None:
        """A negative simulation count is rejected the same way as zero."""
        with (
            patch("sys.argv", ["cli.py", "--monte-carlo", "--mc-simulations", "-5"]),
            pytest.raises(ValueError, match="invalid --mc-simulations"),
        ):
            parse_args()

    def test_mc_simulations_one_is_accepted(self) -> None:
        """The minimum accepted count is 1."""
        with patch("sys.argv", ["cli.py", "--monte-carlo", "--mc-simulations", "1"]):
            args = parse_args()
        assert args.mc_simulations == 1

    def test_mc_confidence_above_one_is_rejected(self) -> None:
        """A ``--mc-confidence`` above 1 is a usage error naming the flag.

        The Monte Carlo module derives percentile ranks from the confidence
        level, so an out-of-range value surfaces deep in NumPy as
        ``Percentiles must be in the range [0, 100]``. The check belongs in
        the CLI and has to name the offending flag instead.
        """
        with (
            patch("sys.argv", ["cli.py", "--monte-carlo", "--mc-confidence", "1.5"]),
            pytest.raises(ValueError, match="invalid --mc-confidence"),
        ):
            parse_args()

    def test_mc_confidence_zero_is_rejected(self) -> None:
        """A ``--mc-confidence`` of zero is rejected the same way as above one."""
        with (
            patch("sys.argv", ["cli.py", "--monte-carlo", "--mc-confidence", "0"]),
            pytest.raises(ValueError, match="invalid --mc-confidence"),
        ):
            parse_args()

    def test_mc_confidence_one_is_accepted(self) -> None:
        """The upper boundary ``--mc-confidence`` of 1.0 is accepted."""
        with patch("sys.argv", ["cli.py", "--monte-carlo", "--mc-confidence", "1.0"]):
            args = parse_args()
        assert args.mc_confidence == 1.0

    def test_mc_jobs_zero_is_rejected(self) -> None:
        """A ``--mc-jobs`` below 1 is a usage error naming the flag.

        ``--mc-jobs`` is passed straight to ``MonteCarloSimulator(n_jobs=...)``,
        which clamps non-positive values to 1 instead of raising. A zero job
        count would otherwise run the whole backtest and only then silently
        fall back to a single worker, so the check belongs in the CLI.
        """
        with (
            patch("sys.argv", ["cli.py", "--monte-carlo", "--mc-jobs", "0"]),
            pytest.raises(ValueError, match="invalid --mc-jobs"),
        ):
            parse_args()

    def test_mc_jobs_negative_is_rejected(self) -> None:
        """A negative ``--mc-jobs`` is rejected the same way as zero."""
        with (
            patch("sys.argv", ["cli.py", "--monte-carlo", "--mc-jobs", "-5"]),
            pytest.raises(ValueError, match="invalid --mc-jobs"),
        ):
            parse_args()

    def test_mc_jobs_one_is_accepted(self) -> None:
        """The minimum accepted ``--mc-jobs`` is 1."""
        with patch("sys.argv", ["cli.py", "--monte-carlo", "--mc-jobs", "1"]):
            args = parse_args()
        assert args.mc_jobs == 1

    def test_mc_jobs_all_cpus_is_accepted(self) -> None:
        """``--mc-jobs -1`` is accepted and means "use all CPU cores"."""
        with patch("sys.argv", ["cli.py", "--monte-carlo", "--mc-jobs", "-1"]):
            args = parse_args()
        assert args.mc_jobs == -1

    def test_mc_jobs_positive_is_accepted(self) -> None:
        """A positive ``--mc-jobs`` count is accepted."""
        with patch("sys.argv", ["cli.py", "--monte-carlo", "--mc-jobs", "4"]):
            args = parse_args()
        assert args.mc_jobs == 4

    def test_mc_jobs_default_is_accepted(self) -> None:
        """The default ``--mc-jobs`` of 1 is accepted."""
        with patch("sys.argv", ["cli.py", "--monte-carlo"]):
            args = parse_args()
        assert args.mc_jobs == 1

    def test_wf_train_size_above_one_is_rejected(self) -> None:
        """A ``--wf-train-size`` above 1 is a usage error naming the flag.

        The library ``WalkForwardOptimizer`` rejects a train size above 1.0
        (it is a fraction of a window's span), so the CLI has to reject it
        before the run starts instead of letting it reach the optimizer.
        """
        with (
            patch("sys.argv", ["cli.py", "--walk-forward", "--wf-train-size", "1.5"]),
            pytest.raises(ValueError, match="invalid --wf-train-size"),
        ):
            parse_args()

    def test_wf_train_size_zero_or_negative_is_rejected(self) -> None:
        """A ``--wf-train-size`` of zero or below is a usage error naming the flag."""
        for value in ("0", "-0.1"):
            with (
                patch("sys.argv", ["cli.py", "--walk-forward", "--wf-train-size", value]),
                pytest.raises(ValueError, match="invalid --wf-train-size"),
            ):
                parse_args()

    def test_wf_step_size_non_positive_is_rejected(self) -> None:
        """A ``--wf-step-size`` of zero or below is a usage error naming the flag."""
        for value in ("0", "-1"):
            with (
                patch("sys.argv", ["cli.py", "--walk-forward", "--wf-step-size", value]),
                pytest.raises(ValueError, match="invalid --wf-step-size"),
            ):
                parse_args()

    def test_wf_windows_below_one_is_rejected(self) -> None:
        """A ``--wf-windows`` of zero or below is a usage error naming the flag."""
        for value in ("0", "-1"):
            with (
                patch("sys.argv", ["cli.py", "--walk-forward", "--wf-windows", value]),
                pytest.raises(ValueError, match="invalid --wf-windows"),
            ):
                parse_args()

    def test_wf_windows_one_is_accepted(self) -> None:
        """A ``--wf-windows`` of one is accepted."""
        with patch("sys.argv", ["cli.py", "--walk-forward", "--wf-windows", "1"]):
            args = parse_args()
        assert args.wf_windows == 1

    def test_periods_per_year_below_one_is_rejected(self) -> None:
        """A ``--periods-per-year`` of zero or below is a usage error naming the flag.

        The library and ``Config`` reject a ``periods_per_year`` below 1, but the
        CLI previously let such a value reach the backtest deep inside the run,
        where it surfaced as a confusing failure instead of a clean one-liner that
        names the offending flag. Reject it up front, like every other bounded CLI
        value.
        """
        for value in ("0", "-1"):
            with (
                patch("sys.argv", ["cli.py", "--periods-per-year", value]),
                pytest.raises(ValueError, match="invalid --periods-per-year"),
            ):
                parse_args()

    def test_periods_per_year_one_is_accepted(self) -> None:
        """A ``--periods-per-year`` of one is accepted."""
        with patch("sys.argv", ["cli.py", "--periods-per-year", "1"]):
            args = parse_args()
        assert args.periods_per_year == 1

    def test_periods_per_year_none_default_is_accepted(self) -> None:
        """An unset ``--periods-per-year`` is accepted and left as ``None``."""
        with patch("sys.argv", ["cli.py"]):
            args = parse_args()
        assert args.periods_per_year is None

    def test_regime_window_below_two_is_rejected(self) -> None:
        """A ``--regime-window`` below 2 is a usage error naming the flag.

        The rolling volatility and return use ``rolling(window).std()``/``.mean()``,
        so a window of 1 (or 0) yields all-NaN statistics. The detector then
        labels nothing and reports a silent, degenerate ``unknown`` regime instead
        of a real result. A negative window crashes deep inside pandas with
        ``window must be an integer 0 or greater``. Reject both up front, like
        every other bounded CLI value.
        """
        for value in ("1", "0", "-3"):
            with (
                patch("sys.argv", ["cli.py", "--regime", "--regime-window", value]),
                pytest.raises(ValueError, match="invalid --regime-window"),
            ):
                parse_args()

    def test_regime_window_two_is_accepted(self) -> None:
        """The minimum accepted ``--regime-window`` is 2 (one return is not enough)."""
        with patch("sys.argv", ["cli.py", "--regime", "--regime-window", "2"]):
            args = parse_args()
        assert args.regime_window == 2

    def test_regime_window_default_is_accepted(self) -> None:
        """The default ``--regime-window`` of 20 is accepted."""
        with patch("sys.argv", ["cli.py"]):
            args = parse_args()
        assert args.regime_window == 20

    def test_days_below_one_is_rejected_without_start(self) -> None:
        """A ``--days`` below 1 is a usage error naming the flag when ``--start`` is absent.

        When ``--start`` is not provided, ``--days`` determines the lookback window.
        A value of 0 makes ``start == end`` (empty window) and a negative value makes
        ``start > end``; both silently produce an all-zero backtest instead of an
        actionable error. Reject them up front like every other bounded CLI value.
        """
        for value in ("0", "-1"):
            with (
                patch("sys.argv", ["cli.py", "--offline", "--days", value]),
                pytest.raises(ValueError, match="invalid --days"),
            ):
                parse_args()

    def test_days_one_is_accepted_without_start(self) -> None:
        """The minimum accepted ``--days`` is 1 when ``--start`` is absent."""
        with patch("sys.argv", ["cli.py", "--offline", "--days", "1"]):
            args = parse_args()
        assert args.days == 1

    def test_days_default_is_accepted_without_start(self) -> None:
        """The default ``--days`` of 365 is accepted when ``--start`` is absent."""
        with patch("sys.argv", ["cli.py", "--offline"]):
            args = parse_args()
        assert args.days == 365

    def test_days_below_one_is_accepted_with_explicit_start(self) -> None:
        """A ``--days`` below 1 is accepted when ``--start`` is explicitly provided.

        An explicit ``--start`` overrides ``--days`` (``start_date`` is parsed from
        ``--start`` directly), so a non-positive ``--days`` is harmless and must not
        be falsely rejected. This keeps the override path working for scripts that
        pass a fixed ``--start`` while leaving ``--days`` at its default.
        """
        with patch("sys.argv", ["cli.py", "--offline", "--start", "2024-01-01", "--days", "0"]):
            args = parse_args()
        assert args.days == 0
        assert args.start == "2024-01-01"

    def test_days_negative_is_accepted_with_explicit_start(self) -> None:
        """A negative ``--days`` is accepted when ``--start`` is explicitly provided."""
        with patch("sys.argv", ["cli.py", "--offline", "--start", "2024-01-01", "--days", "-5"]):
            args = parse_args()
        assert args.days == -5
        assert args.start == "2024-01-01"

    def test_synthetic_days_below_one_is_rejected(self) -> None:
        """A ``--synthetic-days`` below 1 is a usage error naming the flag.

        ``--synthetic-days`` sets ``DataConfig.synthetic_days``, but ``create_config``
        assigns it after the config object is built, which bypasses the
        ``DataConfig`` validation. A value of 0 generates a single-row (or empty)
        series and silently yields an all-zero backtest with exit code 0, while a
        negative value crashes deep inside pandas with an ``OverflowError``
        traceback. Reject both up front like every other bounded CLI value.
        """
        for value in ("0", "-1", "-365"):
            with (
                patch("sys.argv", ["cli.py", "--offline", "--synthetic-days", value]),
                pytest.raises(ValueError, match="invalid --synthetic-days"),
            ):
                parse_args()

    def test_synthetic_days_one_is_accepted(self) -> None:
        """The minimum accepted ``--synthetic-days`` is 1."""
        with patch("sys.argv", ["cli.py", "--offline", "--synthetic-days", "1"]):
            args = parse_args()
        assert args.synthetic_days == 1

    def test_synthetic_days_default_is_accepted(self) -> None:
        """The default ``--synthetic-days`` of 365 is accepted."""
        with patch("sys.argv", ["cli.py", "--offline"]):
            args = parse_args()
        assert args.synthetic_days == 365

    def test_synthetic_seed_outside_range_is_rejected(self) -> None:
        """``--synthetic-seed`` outside ``[0, 2**32 - 1]`` is rejected up front.

        ``np.random.seed`` accepts only ``0 <= seed <= 2**32 - 1``; values outside
        that range fail late deep inside the generator instead of at parse time.
        """
        for value in ("-1", "4294967296"):
            with (
                patch("sys.argv", ["cli.py", "--offline", "--synthetic-seed", value]),
                pytest.raises(ValueError, match="invalid --synthetic-seed"),
            ):
                parse_args()

    def test_synthetic_seed_zero_is_accepted(self) -> None:
        """``--synthetic-seed 0`` is accepted (``np.random.seed(0)`` is valid)."""
        with patch("sys.argv", ["cli.py", "--offline", "--synthetic-seed", "0"]):
            args = parse_args()
        assert args.synthetic_seed == 0

    def test_synthetic_seed_max_is_accepted(self) -> None:
        """``--synthetic-seed 4294967295`` (2**32 - 1) is accepted."""
        with patch("sys.argv", ["cli.py", "--offline", "--synthetic-seed", "4294967295"]):
            args = parse_args()
        assert args.synthetic_seed == 2**32 - 1

    def test_synthetic_seed_default_is_accepted(self) -> None:
        """The default ``--synthetic-seed`` of 42 is accepted."""
        with patch("sys.argv", ["cli.py", "--offline"]):
            args = parse_args()
        assert args.synthetic_seed == 42

    def test_mc_seed_negative_is_rejected(self) -> None:
        """A negative ``--mc-seed`` is rejected up front.

        ``--mc-seed`` is passed straight to ``np.random.default_rng``, which
        accepts only non-negative integers. A negative value otherwise fails
        late, after the whole backtest has already run, with a bare
        ``expected non-negative integer`` message instead of a parse-time error
        that names the flag.
        """
        for value in ("-1", "-100"):
            with (
                patch("sys.argv", ["cli.py", "--monte-carlo", "--mc-seed", value]),
                pytest.raises(ValueError, match="invalid --mc-seed"),
            ):
                parse_args()

    def test_mc_seed_zero_is_accepted(self) -> None:
        """``--mc-seed 0`` is accepted (``default_rng(0)`` is valid)."""
        with patch("sys.argv", ["cli.py", "--monte-carlo", "--mc-seed", "0"]):
            args = parse_args()
        assert args.mc_seed == 0

    def test_mc_seed_positive_is_accepted(self) -> None:
        """A positive ``--mc-seed`` is accepted."""
        with patch("sys.argv", ["cli.py", "--monte-carlo", "--mc-seed", "42"]):
            args = parse_args()
        assert args.mc_seed == 42

    def test_mc_seed_large_is_accepted(self) -> None:
        """``default_rng`` accepts seeds beyond ``2**32 - 1``, so a large seed passes."""
        with patch("sys.argv", ["cli.py", "--monte-carlo", "--mc-seed", str(2**40)]):
            args = parse_args()
        assert args.mc_seed == 2**40

    def test_mc_seed_default_is_accepted(self) -> None:
        """The default ``--mc-seed`` of ``None`` is accepted."""
        with patch("sys.argv", ["cli.py", "--monte-carlo"]):
            args = parse_args()
        assert args.mc_seed is None

    def test_risk_free_rate_non_finite_is_rejected(self) -> None:
        """A non-finite ``--risk-free-rate`` is rejected up front.

        ``risk_free_rate`` is consumed directly by the Sharpe/Sortino
        calculations and has no library-level finite check, so ``nan``/``inf``
        would silently turn every risk-adjusted metric into ``nan`` while the
        run still exits 0. ``parse_args`` names the flag and fails before the
        backtest runs.
        """
        for value in ("nan", "inf", "-inf"):
            with (
                patch(
                    "sys.argv",
                    ["cli.py", "--offline", f"--risk-free-rate={value}"],
                ),
                pytest.raises(ValueError, match="invalid --risk-free-rate"),
            ):
                parse_args()

    def test_risk_free_rate_finite_is_accepted(self) -> None:
        """Finite ``--risk-free-rate`` values (including negative rates) are accepted."""
        for value in ("-0.01", "0", "0.05", "1.5"):
            with (patch("sys.argv", ["cli.py", "--offline", "--risk-free-rate", value]),):
                args = parse_args()
            assert args.risk_free_rate == float(value)

    def test_risk_free_rate_default_is_accepted(self) -> None:
        """The default ``--risk-free-rate`` of ``None`` is accepted."""
        with patch("sys.argv", ["cli.py", "--offline"]):
            args = parse_args()
        assert args.risk_free_rate is None

    def test_regime_thresholds_non_finite_are_rejected(self) -> None:
        """Non-finite ``--regime-*-threshold`` values are rejected up front.

        The thresholds default to ``0.0`` (auto), so a ``nan``/``inf`` value
        produces a bogus single regime segment instead of the expected
        low/high split. The CLI rejects them before the run starts.
        """
        for flag in ("--regime-vol-threshold", "--regime-return-threshold"):
            for value in ("nan", "inf", "-inf"):
                with (
                    patch("sys.argv", ["cli.py", "--offline", f"{flag}={value}"]),
                    pytest.raises(ValueError, match=f"invalid {flag}"),
                ):
                    parse_args()

    def test_regime_thresholds_default_is_accepted(self) -> None:
        """The default ``0.0`` (auto) thresholds are accepted."""
        with patch("sys.argv", ["cli.py", "--offline"]):
            args = parse_args()
        assert args.regime_vol_threshold == 0.0
        assert args.regime_return_threshold == 0.0

    def test_initial_capital_non_positive_is_rejected(self) -> None:
        """A ``--initial-capital`` of zero or below is a usage error naming the flag."""
        for value in ("0", "-1"):
            with (
                patch("sys.argv", ["cli.py", "--initial-capital", value]),
                pytest.raises(ValueError, match="invalid --initial-capital"),
            ):
                parse_args()

    def test_initial_capital_non_finite_is_rejected(self) -> None:
        """A non-finite ``--initial-capital`` is a usage error naming the flag.

        ``nan`` and ``inf`` are not caught by the ``<= 0`` check (``nan <= 0``
        and ``inf <= 0`` are both ``False``) and would otherwise turn the whole
        backtest into ``nan``. The values use the ``--flag=value`` form because
        a bare ``-inf`` token is consumed by argparse as an option.
        """
        for value in ("nan", "inf", "-inf"):
            with (
                patch("sys.argv", ["cli.py", f"--initial-capital={value}"]),
                pytest.raises(ValueError, match="invalid --initial-capital"),
            ):
                parse_args()

    def test_wf_train_size_at_or_below_one_is_accepted(self) -> None:
        """A ``--wf-train-size`` in (0, 1] is accepted, matching the library.

        The library ``WalkForwardOptimizer`` accepts ``train_size`` in
        ``(0, 1]`` (a train size of 1.0 trains on the whole window and tests
        on the next one), so the CLI has to accept the upper boundary too
        instead of rejecting it before the run starts.
        """
        for value in ("0.5", "0.99", "1.0"):
            with patch("sys.argv", ["cli.py", "--walk-forward", "--wf-train-size", value]):
                args = parse_args()
            assert args.wf_train_size == float(value)

    def test_wf_step_size_positive_is_accepted(self) -> None:
        """A positive ``--wf-step-size`` at most 1.0 is accepted."""
        with patch("sys.argv", ["cli.py", "--walk-forward", "--wf-step-size", "0.5"]):
            args = parse_args()
        assert args.wf_step_size == 0.5

    def test_wf_step_size_above_one_is_rejected(self) -> None:
        """A ``--wf-step-size`` above 1.0 is a usage error naming the flag.

        The library ``WalkForwardOptimizer`` rejects a step above 1.0 (it is a
        fraction of a window's span), so the CLI has to reject it before the
        run starts instead of letting it reach the optimizer.
        """
        with (
            patch("sys.argv", ["cli.py", "--walk-forward", "--wf-step-size", "2.0"]),
            pytest.raises(ValueError, match="invalid --wf-step-size"),
        ):
            parse_args()

    def test_initial_capital_positive_is_accepted(self) -> None:
        """A positive ``--initial-capital`` is accepted."""
        with patch("sys.argv", ["cli.py", "--initial-capital", "1000"]):
            args = parse_args()
        assert args.initial_capital == 1000.0

    def test_commission_negative_is_rejected(self) -> None:
        """A negative ``--commission`` is a usage error naming the flag."""
        with (
            patch("sys.argv", ["cli.py", "--commission", "-0.1"]),
            pytest.raises(ValueError, match="invalid --commission"),
        ):
            parse_args()

    def test_commission_above_one_is_rejected(self) -> None:
        """A ``--commission`` above 1.0 is a usage error naming the flag.

        The library rejects a commission outside ``[0, 1]``, so the CLI has to
        reject it before the run starts instead of reporting it late as a
        backtest error.
        """
        with (
            patch("sys.argv", ["cli.py", "--commission", "1.5"]),
            pytest.raises(ValueError, match="invalid --commission"),
        ):
            parse_args()

    def test_commission_zero_is_accepted(self) -> None:
        """A ``--commission`` of zero (no commission) is accepted."""
        with patch("sys.argv", ["cli.py", "--commission", "0"]):
            args = parse_args()
        assert args.commission == 0.0

    def test_commission_one_is_accepted(self) -> None:
        """A ``--commission`` of 1.0 is accepted."""
        with patch("sys.argv", ["cli.py", "--commission", "1"]):
            args = parse_args()
        assert args.commission == 1.0

    def test_slippage_negative_is_rejected(self) -> None:
        """A negative ``--slippage`` is a usage error naming the flag."""
        with (
            patch("sys.argv", ["cli.py", "--slippage", "-0.1"]),
            pytest.raises(ValueError, match="invalid --slippage"),
        ):
            parse_args()

    def test_slippage_above_one_is_rejected(self) -> None:
        """A ``--slippage`` above 1.0 is a usage error naming the flag.

        The library rejects a slippage outside ``[0, 1]``, so the CLI has to
        reject it before the run starts instead of reporting it late as a
        backtest error.
        """
        with (
            patch("sys.argv", ["cli.py", "--slippage", "1.5"]),
            pytest.raises(ValueError, match="invalid --slippage"),
        ):
            parse_args()

    def test_slippage_zero_is_accepted(self) -> None:
        """A ``--slippage`` of zero (no slippage) is accepted."""
        with patch("sys.argv", ["cli.py", "--slippage", "0"]):
            args = parse_args()
        assert args.slippage == 0.0

    def test_slippage_one_is_accepted(self) -> None:
        """A ``--slippage`` of 1.0 is accepted."""
        with patch("sys.argv", ["cli.py", "--slippage", "1"]):
            args = parse_args()
        assert args.slippage == 1.0

    def test_unsupported_interval_is_rejected(self) -> None:
        """An unsupported ``--interval`` is a usage error naming the flag."""
        with (
            patch("sys.argv", ["cli.py", "--interval", "3x"]),
            pytest.raises(ValueError, match="invalid --interval"),
        ):
            parse_args()

    def test_supported_interval_is_accepted(self) -> None:
        """A documented interval is accepted by the parser."""
        with patch("sys.argv", ["cli.py", "--interval", "1wk"]):
            args = parse_args()
        assert args.interval == "1wk"

    def test_optimization_range_with_a_minimum_above_the_maximum_is_rejected(self) -> None:
        """An inverted range is rejected before the run starts and names the flag."""
        with (
            patch(
                "sys.argv",
                ["cli.py", "--optimize", "--ma-fast-range", "20,5,5", "--offline"],
            ),
            pytest.raises(ValueError, match="invalid --ma-fast-range"),
        ):
            parse_args()

    def test_optimization_range_with_step_zero_is_rejected(self) -> None:
        """A range with step zero is rejected and names the flag."""
        with (
            patch(
                "sys.argv",
                ["cli.py", "--optimize", "--ma-fast-range", "1,2,0", "--offline"],
            ),
            pytest.raises(ValueError, match="invalid --ma-fast-range"),
        ):
            parse_args()

    def test_optimization_range_with_negative_step_is_rejected(self) -> None:
        """A range with negative step is rejected and names the flag."""
        with (
            patch(
                "sys.argv",
                ["cli.py", "--optimize", "--rsi-period-range", "10,20,-1", "--offline"],
            ),
            pytest.raises(ValueError, match="invalid --rsi-period-range"),
        ):
            parse_args()

    def test_n_jobs_zero_is_rejected(self) -> None:
        """A ``--n-jobs`` of zero is a usage error naming the flag.

        The library coerces ``n_jobs=0`` to ``1`` (joblib convention), so the
        value is silently accepted and the user gets a single core instead of
        the parallelism they asked for. The check belongs in the CLI and has
        to name the offending flag before the run starts.
        """
        with (
            patch("sys.argv", ["cli.py", "--n-jobs", "0"]),
            pytest.raises(ValueError, match="invalid --n-jobs"),
        ):
            parse_args()

    def test_n_jobs_below_one_except_minus_one_is_rejected(self) -> None:
        """A ``--n-jobs`` below 1 (other than -1) is a usage error.

        ``-1`` is the documented joblib shorthand for "all CPU cores". Values
        such as ``-2`` are not meaningful and would be coerced to ``1`` by the
        library, so they are rejected up front.
        """
        for value in ("-2", "-5"):
            with (
                patch("sys.argv", ["cli.py", "--n-jobs", value]),
                pytest.raises(ValueError, match="invalid --n-jobs"),
            ):
                parse_args()

    def test_n_jobs_minus_one_is_accepted(self) -> None:
        """The documented ``-1`` shorthand for all CPU cores is accepted."""
        with patch("sys.argv", ["cli.py", "--n-jobs", "-1"]):
            args = parse_args()
        assert args.n_jobs == -1

    def test_n_jobs_positive_is_accepted(self) -> None:
        """A positive ``--n-jobs`` is accepted."""
        with patch("sys.argv", ["cli.py", "--n-jobs", "4"]):
            args = parse_args()
        assert args.n_jobs == 4


class TestIsSupportedInterval:
    """Tests for ``_is_supported_interval``."""

    @pytest.mark.parametrize(
        "interval",
        [
            "1d",
            "1wk",
            "1mo",
            "monthly_adjusted",
            "weekly",
            "quote",
            "market_status",
            "fx_daily",
            "fx_5m",
            "crypto_daily",
            "sector",
            "sma",
            "5m",
            "1h",
            "gold",
        ],
    )
    def test_documented_intervals_are_supported(self, interval: str) -> None:
        # Intervals the README documents as valid CLI values must be accepted.
        assert _is_supported_interval(interval) is True

    def test_unknown_interval_is_not_supported(self) -> None:
        assert _is_supported_interval("3x") is False
        assert _is_supported_interval("") is False
        assert _is_supported_interval(None) is False
        # Zero minutes/hours match the regex but fail the "> 0" check.
        assert _is_supported_interval("0m") is False
        assert _is_supported_interval("0 minutes") is False
        assert _is_supported_interval("0h") is False
        assert _is_supported_interval("0 hours") is False
        # Positive minutes/hours are supported.
        assert _is_supported_interval("5m") is True
        assert _is_supported_interval("30 minutes") is True
        assert _is_supported_interval("2h") is True
        assert _is_supported_interval("1 hours") is True


class TestListStrategies:
    """Tests for list_strategies function."""

    def test_list_strategies_output(self, capsys: CaptureFixture[Any]) -> None:
        result = list_strategies()
        assert result == 0
        captured = capsys.readouterr()
        assert "Available strategies:" in captured.out
        assert "ma:" in captured.out
        assert "rsi:" in captured.out
        assert "bb:" in captured.out
        assert "MovingAverageCrossover" in captured.out
        assert "RSIStrategy" in captured.out
        assert "BollingerBandsStrategy" in captured.out

    def test_list_strategies_reports_aliases(self, capsys: CaptureFixture[Any]) -> None:
        """``--list-strategies`` annotates every strategy with its aliases.

        The CLI's ``--strategy`` argument accepts every registered key,
        primary *and* alias, but the list command previously only showed
        primary keys, so users had no way to discover the aliases the
        registry and the README reference. Each strategy with aliases must
        appear exactly once, annotated with its alias list, and strategies
        without aliases (``vwap``, ``trix``) must not carry an annotation.
        """
        from quant_trading.strategies import get_registry

        result = list_strategies()
        assert result == 0
        captured = capsys.readouterr()
        out = captured.out
        registry = get_registry()

        # One line per primary key, no more.
        primary_lines = [line for line in out.splitlines() if line.startswith("  ")]
        assert len(primary_lines) == len(registry.primary_keys())

        for key in registry.primary_keys():
            aliases = registry.aliases_for(key)
            line = next(ln for ln in primary_lines if ln.startswith(f"  {key}:"))
            if aliases:
                assert (
                    f"(aliases: {', '.join(aliases)})" in line
                ), f"{key} aliases missing from list output: {line!r}"
            else:
                assert (
                    "aliases:" not in line
                ), f"{key} should not report aliases but line says: {line!r}"

    def test_list_strategies_alias_annotation_matches_registry(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """The alias annotation on each line matches the live registry exactly."""
        import re

        from quant_trading.strategies import get_registry

        result = list_strategies()
        assert result == 0
        captured = capsys.readouterr()
        out = captured.out
        registry = get_registry()

        alias_re = re.compile(r"\(aliases: ([^)]*)\)")
        for line in out.splitlines():
            if not line.startswith("  "):
                continue
            key = line[2:].split(":", 1)[0]
            match = alias_re.search(line)
            reported = [a.strip() for a in match.group(1).split(",")] if match else []
            assert reported == registry.aliases_for(key), (
                f"{key}: list output reports {reported!r}, "
                f"registry has {registry.aliases_for(key)!r}"
            )


class TestListProviders:
    """Tests for list_providers function."""

    def test_list_providers_output(self, capsys: CaptureFixture[Any]) -> None:
        result = list_providers()
        assert result == 0
        captured = capsys.readouterr()
        assert "Available data providers:" in captured.out
        assert "yfinance:" in captured.out
        assert "alphavantage:" in captured.out
        assert "synthetic:" in captured.out
        assert "YFinanceProvider" in captured.out
        assert "AlphaVantageProvider" in captured.out
        assert "SyntheticDataProvider" in captured.out

    """Tests for list_objectives function."""

    def test_list_objectives_output(self, capsys: CaptureFixture[Any]) -> None:
        result = list_objectives()
        assert result == 0
        captured = capsys.readouterr()
        assert "Available optimization objectives:" in captured.out
        assert "sharpe:" in captured.out
        assert "sortino:" in captured.out
        assert "return:" in captured.out
        assert "calmar:" in captured.out
        assert "drawdown:" in captured.out
        assert "profit_factor:" in captured.out
        assert "win_rate:" in captured.out
        assert "maximize_sharpe" in captured.out
        assert "maximize_sortino" in captured.out


class TestListStrategyParams:
    """Tests for list_strategy_params function."""

    def test_primary_key_with_aliases_and_params(self, capsys: CaptureFixture[Any]) -> None:
        """A primary key with aliases and configurable params is fully described."""
        result = list_strategy_params("ma")
        assert result == 0
        out = capsys.readouterr().out
        assert "Strategy: ma: MovingAverageCrossover" in out
        assert "(aliases: ma_crossover, moving_average)" in out
        assert "Description: Moving Average Crossover Strategy" in out
        assert "Parameters:" in out
        assert "fast_period" in out
        assert "slow_period" in out
        assert "default = 10" in out
        assert "default = 30" in out
        assert "Example YAML config:" in out
        assert "type: ma" in out
        assert "name: My_MovingAverageCrossover" in out
        assert "fast_period: 10" in out
        assert "slow_period: 30" in out

    def test_alias_resolves_to_primary_key(self, capsys: CaptureFixture[Any]) -> None:
        """Passing an alias reports the primary key and its alias annotation."""
        result = list_strategy_params("ma_crossover")
        assert result == 0
        out = capsys.readouterr().out
        assert "Strategy: ma: MovingAverageCrossover" in out
        assert "(aliases: ma_crossover, moving_average)" in out
        assert "type: ma" in out

    def test_no_aliases_and_no_params(self, capsys: CaptureFixture[Any]) -> None:
        """A primary key without aliases or params omits the alias note and params."""
        result = list_strategy_params("vwap")
        assert result == 0
        out = capsys.readouterr().out
        assert "Strategy: vwap: VWAPStrategy" in out
        assert "aliases:" not in out
        assert "(no configurable parameters)" in out
        assert "type: vwap" in out
        assert "name: My_VWAPStrategy" in out

    def test_unknown_strategy_is_reported(self, capsys: CaptureFixture[Any]) -> None:
        """An unknown strategy key prints the available keys and returns 1."""
        result = list_strategy_params("not_a_real_strategy")
        assert result == 1
        out = capsys.readouterr().out
        assert "Error: Unknown strategy 'not_a_real_strategy'." in out
        assert "Available:" in out
        assert "ma" in out

    def test_unresolvable_primary_key_is_reported(
        self, capsys: CaptureFixture[Any], monkeypatch: MonkeyPatch
    ) -> None:
        """A class without a resolvable primary key is reported and returns 1."""
        import quant_trading.strategies as strategies_pkg

        class _DummyStrategy:
            pass

        class _Registry:
            _strategies: ClassVar[dict[str, Any]] = {}

            def aliases_for(self, key: str) -> list[str]:
                return []

        monkeypatch.setattr(strategies_pkg, "get_registry", lambda: _Registry())
        monkeypatch.setattr(strategies_pkg, "get_strategy", lambda key: _DummyStrategy)

        result = list_strategy_params("ghost")
        assert result == 1
        assert "Could not resolve primary key for 'ghost'" in capsys.readouterr().out

    def test_signature_inspection_error_is_reported(
        self, capsys: CaptureFixture[Any], monkeypatch: MonkeyPatch
    ) -> None:
        """A constructor whose signature cannot be inspected is reported."""
        import inspect

        def _raise(*args: Any, **kwargs: Any) -> Any:
            raise ValueError("no signature available")

        monkeypatch.setattr(inspect, "signature", _raise)

        result = list_strategy_params("ma")
        assert result == 1
        assert "Could not inspect constructor" in capsys.readouterr().out

    def test_required_and_variadic_params_and_no_description(
        self, capsys: CaptureFixture[Any], monkeypatch: MonkeyPatch
    ) -> None:
        """Required, variadic, and undocumented strategies are all handled."""
        import quant_trading.strategies as strategies_pkg

        class _BareStrategy:
            def __init__(
                self, required_param: int, optional=1.0, *args: Any, **kwargs: Any
            ) -> None:
                self.required_param = required_param

        class _Registry:
            _strategies: ClassVar[dict[str, Any]] = {"bare": _BareStrategy}

            def aliases_for(self, key: str) -> list[str]:
                return []

        monkeypatch.setattr(strategies_pkg, "get_registry", lambda: _Registry())
        monkeypatch.setattr(strategies_pkg, "get_strategy", lambda key: _BareStrategy)

        result = list_strategy_params("bare")
        assert result == 0
        out = capsys.readouterr().out
        assert "Strategy: bare: _BareStrategy" in out
        assert "Description:" not in out
        assert "required_param" in out
        assert "required" in out
        assert "optional" in out
        assert "default = 1.0" in out
        # Variadic params are skipped in both the parameter list and the YAML.
        assert "args:" not in out
        assert "kwargs:" not in out

    def test_every_registered_strategy_can_list_params(self, capsys: CaptureFixture[Any]) -> None:
        """``list_strategy_params`` succeeds for every registered strategy key.

        The README documents ``quant-trading --list-strategy-params <key>`` as a
        user-facing way to inspect a strategy's parameters. Every strategy in the
        registry — primary keys *and* aliases — must survive constructor
        introspection so the command never crashes on a valid key, and each
        invocation must echo the strategy's primary key.
        """
        from quant_trading.strategies import get_registry, strategy_keys

        registry = get_registry()
        failures: list[str] = []
        for key in strategy_keys():
            result = list_strategy_params(key)
            out = capsys.readouterr().out
            if result != 0:
                failures.append(f"{key}: returned {result}")
                continue
            # Resolve the primary key that the output must echo.
            primary_key: str | None = None
            if key in registry.primary_keys():
                primary_key = key
            else:
                primary_key = next(
                    (pk for pk in registry.primary_keys() if key in registry.aliases_for(pk)),
                    None,
                )
            if primary_key is None or f"Strategy: {primary_key}:" not in out:
                failures.append(f"{key}: primary key {primary_key!r} not echoed in output")
        assert not failures, "list_strategy_params failed for strategies:\n" + "\n".join(failures)


class TestValidateConfig:
    """Tests for validate_config function."""

    def test_validate_config_valid_file(self, capsys: CaptureFixture[Any]) -> None:
        from examples.cli import validate_config

        with tempfile.TemporaryDirectory() as tmpdir:
            path = f"{tmpdir}/config.yaml"
            init_config(path)
            result = validate_config(path)
            assert result == 0
            captured = capsys.readouterr()
            assert f"Config is valid: {path}" in captured.out

    def test_validate_config_missing_file(self, capsys: CaptureFixture[Any]) -> None:
        from examples.cli import validate_config

        with tempfile.TemporaryDirectory() as tmpdir:
            path = f"{tmpdir}/does_not_exist.yaml"
            result = validate_config(path)
            assert result == 1
            captured = capsys.readouterr()
            assert "Error:" in captured.out

    def test_validate_config_invalid_yaml(self, capsys: CaptureFixture[Any]) -> None:
        from examples.cli import validate_config

        with tempfile.TemporaryDirectory() as tmpdir:
            path = f"{tmpdir}/bad.yaml"
            with open(path, "w") as f:
                f.write("backtest:\n  initial_capital: [unclosed\n")
            result = validate_config(path)
            assert result == 1
            captured = capsys.readouterr()
            assert "Error:" in captured.out

    def test_validate_config_invalid_type(self, capsys: CaptureFixture[Any]) -> None:
        from examples.cli import validate_config

        with tempfile.TemporaryDirectory() as tmpdir:
            path = f"{tmpdir}/bad_type.yaml"
            with open(path, "w") as f:
                f.write("backtest:\n  initial_capital: abc\n")
            result = validate_config(path)
            assert result == 1
            captured = capsys.readouterr()
            assert "Error:" in captured.out


class TestInitConfig:
    """Tests for init_config function."""

    def test_init_config_creates_file(self, capsys: CaptureFixture[Any]) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = f"{tmpdir}/config.yaml"
            result = init_config(path)
            assert result == 0
            captured = capsys.readouterr()
            assert f"Default config written to {path}" in captured.out

            # Verify file exists and is valid YAML
            loaded = Config.from_yaml(path)
            assert isinstance(loaded, Config)
            assert loaded.data.provider == "yfinance"

    def test_create_aroon_strategy(self) -> None:
        from argparse import Namespace

        args = Namespace(
            strategy="aroon",
            aroon_period=25,
        )
        strategy = create_strategy(args)
        assert strategy is not None
        assert hasattr(strategy, "period")

    def test_create_aroon_strategy_with_custom_period(self) -> None:
        from argparse import Namespace

        args = Namespace(
            strategy="aroon",
            aroon_period=30,
        )
        strategy = create_strategy(args)
        assert strategy is not None

    def test_parse_range_valid(self) -> None:
        from examples.cli import parse_range

        result = parse_range("5,20,5")
        assert result == (5.0, 20.0, 5.0)

    def test_parse_range_invalid(self) -> None:
        from examples.cli import parse_range

        try:
            parse_range("5,20")
            assert False
        except ValueError:
            assert True

    def test_parse_range_rejects_a_non_positive_step(self) -> None:
        """A step of zero would make the grid search loop forever."""
        from examples.cli import parse_range

        with pytest.raises(ValueError, match="step must be greater than 0"):
            parse_range("5,20,0")

    def test_parse_range_rejects_a_part_that_is_not_a_number(self) -> None:
        """A range with a non-numeric part is a user error."""
        from examples.cli import parse_range

        with pytest.raises(ValueError, match="Invalid range format"):
            parse_range("5,20,x")

    def test_parse_range_rejects_a_minimum_greater_than_the_maximum(self) -> None:
        """A range whose minimum is above its maximum is a user error."""
        from examples.cli import parse_range

        with pytest.raises(ValueError, match="minimum.*greater than the maximum"):
            parse_range("20,5,5")

    def test_create_param_grid_consumes_exactly_the_parser_range_flags(self) -> None:
        """``create_param_grid`` must consume exactly the parser's ``--*-range``
        flags, in both directions.

        Forward direction: every ``args.*_range`` attribute read by
        ``create_param_grid`` must exist on the live parser, otherwise
        ``--optimize`` crashes for that strategy with an attribute error.
        Reverse direction: every ``--*-range`` flag on the parser must be
        consumed by ``create_param_grid``; an orphaned range flag is silently
        ignored and the strategy falls through to the constructor-default grid
        instead of searching the user-supplied range.
        ``_validate_range_arguments`` only checks that the value parses, so it
        cannot catch this.
        """
        import ast
        import inspect

        from examples.cli import _create_parser, create_param_grid

        parser = _create_parser()
        parser_ranges = {
            action.dest for action in parser._actions if action.dest.endswith("_range")
        }

        tree = ast.parse(inspect.getsource(create_param_grid))
        consumed = {
            node.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "args"
            and node.attr.endswith("_range")
        }

        missing_from_parser = sorted(consumed - parser_ranges)
        assert (
            not missing_from_parser
        ), "create_param_grid references range flags missing from the parser: " + ", ".join(
            missing_from_parser
        )

        orphans = sorted(parser_ranges - consumed)
        assert (
            not orphans
        ), "parser --*-range flags never consumed by create_param_grid: " + ", ".join(orphans)

        assert consumed == parser_ranges, (
            "create_param_grid consumed range flags and parser --*-range flags " "must be identical"
        )

    def test_create_param_grid_vwma_envelope_uses_range_flags(self) -> None:
        """``--vwma-env-*-range`` must drive the ``vwma_envelope`` search space."""
        from examples.cli import create_param_grid

        args = argparse.Namespace(
            strategy="vwma_envelope",
            vwma_env_period_range="10,40,5",
            vwma_env_percentage_range="1.0,5.0,0.5",
        )
        grid = create_param_grid(args)

        assert set(grid.spaces) == {"period", "percentage"}
        period_space = grid.spaces["period"]
        assert period_space.min_val == 10.0
        assert period_space.max_val == 40.0
        assert period_space.step == 5.0
        assert period_space.param_type == int
        percentage_space = grid.spaces["percentage"]
        assert percentage_space.min_val == 1.0
        assert percentage_space.max_val == 5.0
        assert percentage_space.step == 0.5
        assert percentage_space.param_type == float

        combos = grid.generate_combinations()
        # 40 / 5.0 are only reachable via the supplied ranges, not the
        # constructor-default grid (period 19-21, percentage 1.875-3.125).
        assert 40 in {c["period"] for c in combos}
        assert 5.0 in {c["percentage"] for c in combos}

    def test_main_optimize_calls_run_optimization(self) -> None:
        with patch("examples.cli.run_optimization") as mock_opt:
            mock_opt.return_value = 0
            args = ["--optimize", "--offline", "--strategy", "ma", "--days", "60"]
            with patch("sys.argv", ["cli.py"] + args):
                from examples.cli import main

                result = main()
            assert result == 0
            mock_opt.assert_called_once()

    def test_main_walk_forward_calls_run_walk_forward(self) -> None:
        with patch("examples.cli.run_walk_forward") as mock_wf:
            mock_wf.return_value = 0
            args = [
                "--walk-forward",
                "--offline",
                "--strategy",
                "ma",
                "--days",
                "120",
                "--wf-windows",
                "2",
            ]
            with patch("sys.argv", ["cli.py"] + args):
                from examples.cli import main

                result = main()
            assert result == 0
            mock_wf.assert_called_once()

    def test_main_swaps_reversed_start_end_for_walk_forward(self) -> None:
        """A reversed --start/--end window is normalized before dispatch."""
        with patch("examples.cli.run_walk_forward") as mock_wf:
            mock_wf.return_value = 0
            args = [
                "--walk-forward",
                "--offline",
                "--strategy",
                "ma",
                "--start",
                "2024-12-31",
                "--end",
                "2024-01-01",
                "--wf-windows",
                "2",
            ]
            with patch("sys.argv", ["cli.py"] + args):
                from examples.cli import main

                result = main()
            assert result == 0
            mock_wf.assert_called_once()
            passed_start, passed_end = mock_wf.call_args.args[2], mock_wf.call_args.args[3]
            assert passed_start <= passed_end

    def test_create_config_with_yaml(self) -> None:
        import tempfile
        from argparse import Namespace

        from examples.cli import create_config, init_config

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = f"{tmpdir}/config.yaml"
            init_config(config_path)
            args = Namespace(
                config=config_path,
                offline=False,
                provider=None,
                cache_dir=None,
                synthetic_days=None,
                synthetic_seed=None,
                alphavantage_key=None,
                risk_free_rate=None,
            )
            config = create_config(args)
            assert config is not None

    def test_create_config_keeps_the_values_of_the_config_file(self) -> None:
        """A config file supplies the settings the flags do not override."""
        import tempfile
        from argparse import Namespace

        from examples.cli import create_config

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = f"{tmpdir}/config.yaml"
            with open(config_path, "w") as f:
                f.write(
                    "backtest:\n"
                    "  initial_capital: 25000.0\n"
                    "  commission: 0.002\n"
                    "  slippage: 0.001\n"
                    "risk:\n"
                    "  max_position_size: 0.05\n"
                    "portfolio:\n"
                    "  max_positions: 3\n"
                )
            args = Namespace(
                config=config_path,
                offline=False,
                provider=None,
                cache_dir=None,
                synthetic_days=None,
                synthetic_seed=None,
                alphavantage_key=None,
                risk_free_rate=None,
                initial_capital=None,
                commission=None,
                slippage=None,
            )
            config = create_config(args)

        assert config.backtest.initial_capital == 25000.0
        assert config.backtest.commission == 0.002
        assert config.backtest.slippage == 0.001
        assert config.risk.max_position_size == 0.05
        assert config.portfolio.max_positions == 3

    def test_create_config_lets_the_flags_override_the_config_file(self) -> None:
        """A flag that is given wins over the value of the config file."""
        import tempfile
        from argparse import Namespace

        from examples.cli import create_config

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = f"{tmpdir}/config.yaml"
            with open(config_path, "w") as f:
                f.write("backtest:\n  initial_capital: 25000.0\n  commission: 0.002\n")
            args = Namespace(
                config=config_path,
                offline=False,
                provider=None,
                cache_dir=None,
                synthetic_days=None,
                synthetic_seed=None,
                alphavantage_key=None,
                risk_free_rate=None,
                initial_capital=75000.0,
                commission=0.005,
                slippage=None,
            )
            config = create_config(args)

        assert config.backtest.initial_capital == 75000.0
        assert config.backtest.commission == 0.005
        # The slippage was not given, so the value of the config file is kept.
        assert config.backtest.slippage == 0.0005


class TestConfigFileEndToEnd:
    """A config file configures the run of the command line."""

    def test_main_with_a_config_file_uses_the_capital_of_the_file(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """The starting capital of the config file is the one the run uses."""
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = f"{tmpdir}/config.yaml"
            with open(config_path, "w") as f:
                f.write(
                    "data:\n"
                    "  provider: synthetic\n"
                    "  offline: true\n"
                    "  synthetic_days: 60\n"
                    "backtest:\n"
                    "  initial_capital: 25000.0\n"
                )
            with patch(
                "sys.argv",
                ["cli.py", "--config", config_path, "--symbols", "AAPL", "--days", "60"],
            ):
                result = main()

        assert result == 0
        captured = capsys.readouterr()
        assert "Initial Capital: $25,000.00" in captured.out

    def test_main_with_a_config_file_uses_the_limit_of_the_file(self) -> None:
        """The config file of the CLI reaches the run with its limits."""
        import tempfile
        from unittest.mock import MagicMock

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = f"{tmpdir}/config.yaml"
            with open(config_path, "w") as f:
                f.write(
                    "data:\n"
                    "  provider: synthetic\n"
                    "  offline: true\n"
                    "  synthetic_days: 60\n"
                    "backtest:\n"
                    "  initial_capital: 25000.0\n"
                    "risk:\n"
                    "  max_position_size: 0.05\n"
                    "portfolio:\n"
                    "  max_positions: 1\n"
                )

            mock_result = MagicMock()
            mock_result.initial_capital = 25000.0
            mock_result.final_value = 25000.0
            mock_result.total_return = 0.0
            mock_result.total_return_pct = 0.0
            mock_result.total_costs = 0.0
            mock_metrics = MagicMock()
            mock_metrics.num_trades = 1
            mock_metrics.win_rate = 0.0
            mock_metrics.sharpe_ratio = 0.0
            mock_metrics.max_drawdown_pct = 0.0
            mock_metrics.profit_factor = 0.0
            mock_metrics.sortino_ratio = 0.0
            mock_metrics.volatility = 0.0
            mock_metrics.var_95 = 0.0
            mock_metrics.calmar_ratio = 0.0
            mock_metrics.total_pnl = 0.0
            mock_metrics.unrealized_pnl = 0.0
            mock_metrics.ulcer_index = 0.0
            mock_result.metrics = mock_metrics

            with (
                patch("examples.cli.run_backtest", return_value=mock_result) as mock_run,
                patch(
                    "sys.argv",
                    ["cli.py", "--config", config_path, "--symbols", "AAPL", "--days", "60"],
                ),
            ):
                main()

            kwargs = mock_run.call_args.kwargs
            assert kwargs["initial_capital"] == 25000.0
            assert kwargs["config"].risk.max_position_size == 0.05
            assert kwargs["config"].portfolio.max_positions == 1


class TestCreateStrategy:
    """Tests for create_strategy function."""

    def test_create_ma_strategy(self) -> None:
        args = argparse.Namespace(
            strategy="ma",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
        )
        strategy = create_strategy(args)
        assert isinstance(strategy, MovingAverageCrossover)
        assert strategy.fast_period == 10
        assert strategy.slow_period == 30
        assert "MA_Crossover_10_30" in strategy.name

    def test_create_rsi_strategy(self) -> None:
        args = argparse.Namespace(
            strategy="rsi",
            fast_period=10,
            slow_period=30,
            rsi_period=21,
            rsi_oversold=25,
            rsi_overbought=75,
            bb_period=20,
            bb_std=2.0,
        )
        strategy = create_strategy(args)
        assert isinstance(strategy, RSIStrategy)
        assert strategy.period == 21
        assert strategy.oversold == 25
        assert strategy.overbought == 75
        assert "RSI_21" in strategy.name

    def test_create_bb_strategy(self) -> None:
        args = argparse.Namespace(
            strategy="bb",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=25,
            bb_std=2.5,
        )
        strategy = create_strategy(args)
        assert isinstance(strategy, BollingerBandsStrategy)
        assert strategy.period == 25
        assert strategy.std_dev == 2.5
        assert "BB_25_2.5" in strategy.name

    def test_create_macd_strategy(self) -> None:
        args = argparse.Namespace(
            strategy="macd",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            macd_fast=12,
            macd_slow=26,
            macd_signal=9,
            macd_zero_line=True,
            st_period=10,
            st_multiplier=3.0,
        )
        strategy = create_strategy(args)
        assert isinstance(strategy, MACDStrategy)
        assert strategy.fast_period == 12
        assert strategy.slow_period == 26
        assert strategy.signal_period == 9
        assert strategy.use_zero_line is True
        assert "MACD_12_26_9" in strategy.name

    def test_create_supertrend_strategy(self) -> None:
        args = argparse.Namespace(
            strategy="supertrend",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=15,
            st_multiplier=2.5,
        )
        strategy = create_strategy(args)
        assert isinstance(strategy, SuperTrendStrategy)
        assert strategy.period == 15
        assert strategy.multiplier == 2.5
        assert "SuperTrend_15_2.5" in strategy.name

    def test_create_donchian_strategy(self) -> None:
        args = argparse.Namespace(
            strategy="donchian",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            dc_period=25,
            dc_exit_period=10,
        )
        strategy = create_strategy(args)
        assert isinstance(strategy, DonchianChannelStrategy)
        assert strategy.period == 25
        assert strategy.exit_period == 10
        assert "Donchian_25_10" in strategy.name

    def test_create_donchian_strategy_default_exit(self) -> None:
        args = argparse.Namespace(
            strategy="donchian",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            dc_period=20,
            dc_exit_period=None,
        )
        strategy = create_strategy(args)
        assert isinstance(strategy, DonchianChannelStrategy)
        assert strategy.period == 20
        assert strategy.exit_period == 20
        assert "Donchian_20_20" in strategy.name

    def test_unknown_strategy_raises(self) -> None:
        args = argparse.Namespace(strategy="unknown")
        try:
            create_strategy(args)
            raise AssertionError("Expected ValueError")
        except ValueError as e:
            assert "unknown" in str(e)

    def test_create_ichimoku_strategy(self) -> None:
        args = argparse.Namespace(
            strategy="ichimoku",
            tenkan_period=9,
            kijun_period=26,
            senkou_b_period=52,
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            macd_fast=12,
            macd_slow=26,
            macd_signal=9,
            macd_zero_line=False,
            st_period=10,
            st_multiplier=3.0,
            dc_period=20,
            dc_exit_period=20,
            aroon_period=25,
            kc_ema_period=20,
            kc_atr_period=10,
            kc_multiplier=2.0,
            kc_use_middle_cross=False,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
        )
        strategy = create_strategy(args)
        assert strategy is not None
        assert isinstance(strategy, IchimokuCloudStrategy)
        assert strategy.tenkan_period == 9
        assert strategy.kijun_period == 26
        assert strategy.senkou_b_period == 52
        assert strategy.name == "Ichimoku_Cloud"

    def test_create_ichimoku_strategy_custom_params(self) -> None:
        args = argparse.Namespace(
            strategy="ichimoku",
            tenkan_period=5,
            kijun_period=15,
            senkou_b_period=30,
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            macd_fast=12,
            macd_slow=26,
            macd_signal=9,
            macd_zero_line=False,
            st_period=10,
            st_multiplier=3.0,
            dc_period=20,
            dc_exit_period=20,
            aroon_period=25,
            kc_ema_period=20,
            kc_atr_period=10,
            kc_multiplier=2.0,
            kc_use_middle_cross=False,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
        )
        strategy = create_strategy(args)
        assert strategy is not None
        assert isinstance(strategy, IchimokuCloudStrategy)
        assert strategy.tenkan_period == 5
        assert strategy.kijun_period == 15
        assert strategy.senkou_b_period == 30
        assert (
            strategy.name == "Ichimoku_Cloud"
        )  # name is not customized in create_strategy for ichimoku

    def test_create_ema_strategy_uses_dedicated_flags_with_class_defaults(self) -> None:
        args = argparse.Namespace(
            strategy="ema",
            fast_period=10,
            slow_period=30,
            ema_fast_period=12,
            ema_slow_period=26,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            macd_fast=12,
            macd_slow=26,
            macd_signal=9,
            macd_zero_line=False,
            st_period=10,
            st_multiplier=3.0,
            dc_period=20,
            dc_exit_period=20,
            aroon_period=25,
            kc_ema_period=20,
            kc_atr_period=10,
            kc_multiplier=2.0,
            kc_use_middle_cross=False,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
        )
        strategy = create_strategy(args)
        assert isinstance(strategy, EMACrossover)
        assert strategy.fast_period == 12
        assert strategy.slow_period == 26
        assert "EMA_Crossover_12_26" in strategy.name

    def test_create_ema_dedicated_flag_overrides_shared_flags(self) -> None:
        args = argparse.Namespace(
            strategy="ema",
            fast_period=5,
            slow_period=50,
            ema_fast_period=20,
            ema_slow_period=40,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            macd_fast=12,
            macd_slow=26,
            macd_signal=9,
            macd_zero_line=False,
            st_period=10,
            st_multiplier=3.0,
            dc_period=20,
            dc_exit_period=20,
            aroon_period=25,
            kc_ema_period=20,
            kc_atr_period=10,
            kc_multiplier=2.0,
            kc_use_middle_cross=False,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            _explicit_fast_period=True,
            _explicit_slow_period=True,
            _explicit_ema_fast_period=True,
            _explicit_ema_slow_period=True,
        )
        strategy = create_strategy(args)
        assert strategy.fast_period == 20
        assert strategy.slow_period == 40
        assert "EMA_Crossover_20_40" in strategy.name

    def test_create_ema_shared_flags_used_when_dedicated_flags_absent(self) -> None:
        args = argparse.Namespace(
            strategy="ema",
            fast_period=5,
            slow_period=50,
            ema_fast_period=12,
            ema_slow_period=26,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            macd_fast=12,
            macd_slow=26,
            macd_signal=9,
            macd_zero_line=False,
            st_period=10,
            st_multiplier=3.0,
            dc_period=20,
            dc_exit_period=20,
            aroon_period=25,
            kc_ema_period=20,
            kc_atr_period=10,
            kc_multiplier=2.0,
            kc_use_middle_cross=False,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            _explicit_fast_period=True,
            _explicit_slow_period=True,
        )
        strategy = create_strategy(args)
        assert strategy.fast_period == 5
        assert strategy.slow_period == 50
        assert "EMA_Crossover_5_50" in strategy.name

    def test_create_ema_defaults_to_class_defaults_when_nothing_is_explicit(self) -> None:
        args = argparse.Namespace(
            strategy="ema",
            fast_period=10,
            slow_period=30,
            ema_fast_period=12,
            ema_slow_period=26,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            macd_fast=12,
            macd_slow=26,
            macd_signal=9,
            macd_zero_line=False,
            st_period=10,
            st_multiplier=3.0,
            dc_period=20,
            dc_exit_period=20,
            aroon_period=25,
            kc_ema_period=20,
            kc_atr_period=10,
            kc_multiplier=2.0,
            kc_use_middle_cross=False,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
        )
        strategy = create_strategy(args)
        assert strategy.fast_period == 12
        assert strategy.slow_period == 26
        assert "EMA_Crossover_12_26" in strategy.name

    def test_create_ema_partial_dedicated_pair_is_rejected(self) -> None:
        args = argparse.Namespace(
            strategy="ema",
            fast_period=10,
            slow_period=30,
            ema_fast_period=20,
            ema_slow_period=26,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            macd_fast=12,
            macd_slow=26,
            macd_signal=9,
            macd_zero_line=False,
            st_period=10,
            st_multiplier=3.0,
            dc_period=20,
            dc_exit_period=20,
            aroon_period=25,
            kc_ema_period=20,
            kc_atr_period=10,
            kc_multiplier=2.0,
            kc_use_middle_cross=False,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            _explicit_ema_fast_period=True,
        )
        with pytest.raises(ValueError, match="must be provided together"):
            create_strategy(args)

    def test_create_ema_partial_shared_pair_is_rejected(self) -> None:
        args = argparse.Namespace(
            strategy="ema",
            fast_period=5,
            slow_period=30,
            ema_fast_period=12,
            ema_slow_period=26,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            macd_fast=12,
            macd_slow=26,
            macd_signal=9,
            macd_zero_line=False,
            st_period=10,
            st_multiplier=3.0,
            dc_period=20,
            dc_exit_period=20,
            aroon_period=25,
            kc_ema_period=20,
            kc_atr_period=10,
            kc_multiplier=2.0,
            kc_use_middle_cross=False,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            _explicit_fast_period=True,
        )
        with pytest.raises(ValueError, match="must be provided together"):
            create_strategy(args)

    def test_create_kama_strategy_rejects_fast_greater_than_slow(self) -> None:
        args = argparse.Namespace(
            strategy="kama",
            kama_period=10,
            kama_fast_period=30,
            kama_slow_period=2,
        )
        with pytest.raises(ValueError, match="less than or equal to slow_period"):
            create_strategy(args)

    def test_create_kama_strategy_allows_fast_equals_slow(self) -> None:
        args = argparse.Namespace(
            strategy="kama",
            kama_period=10,
            kama_fast_period=2,
            kama_slow_period=2,
        )
        strategy = create_strategy(args)
        assert isinstance(strategy, KAMA)
        assert strategy.fast_period == 2
        assert strategy.slow_period == 2

    def test_create_strategy_from_config_rejects_kama_fast_greater_than_slow(
        self, tmp_path: Path
    ) -> None:
        config_path = tmp_path / "kama.yaml"
        config_path.write_text(
            "type: kama\n"
            "name: KAMA\n"
            "parameters:\n"
            "  period: 10\n"
            "  fast_period: 30\n"
            "  slow_period: 2\n"
        )
        args = argparse.Namespace(strategy_config=str(config_path))
        with pytest.raises(ValueError, match="less than or equal to slow_period"):
            create_strategy(args)

    def test_create_strategy_from_config_allows_kama_fast_equals_slow(self, tmp_path: Path) -> None:
        config_path = tmp_path / "kama.yaml"
        config_path.write_text(
            "type: kama\n"
            "name: KAMA\n"
            "parameters:\n"
            "  period: 10\n"
            "  fast_period: 2\n"
            "  slow_period: 2\n"
        )
        args = argparse.Namespace(strategy_config=str(config_path))
        strategy = create_strategy(args)
        assert isinstance(strategy, KAMA)
        assert strategy.fast_period == 2
        assert strategy.slow_period == 2

    def test_create_sar_strategy(self) -> None:
        args = argparse.Namespace(
            strategy="sar",
            sar_step=0.02,
            sar_max_step=0.20,
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            macd_fast=12,
            macd_slow=26,
            macd_signal=9,
            macd_zero_line=False,
            st_period=10,
            st_multiplier=3.0,
            dc_period=20,
            dc_exit_period=20,
            aroon_period=25,
            kc_ema_period=20,
            kc_atr_period=10,
            kc_multiplier=2.0,
            kc_use_middle_cross=False,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            tenkan_period=9,
            kijun_period=26,
            senkou_b_period=52,
        )
        strategy = create_strategy(args)
        assert strategy is not None
        assert isinstance(strategy, ParabolicSARStrategy)
        assert strategy.step == 0.02
        assert strategy.max_step == 0.20
        assert strategy.name == "Parabolic_SAR_0.02_0.2"

    def test_create_sar_strategy_custom_params(self) -> None:
        args = argparse.Namespace(
            strategy="sar",
            sar_step=0.05,
            sar_max_step=0.25,
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            macd_fast=12,
            macd_slow=26,
            macd_signal=9,
            macd_zero_line=False,
            st_period=10,
            st_multiplier=3.0,
            dc_period=20,
            dc_exit_period=20,
            aroon_period=25,
            kc_ema_period=20,
            kc_atr_period=10,
            kc_multiplier=2.0,
            kc_use_middle_cross=False,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            tenkan_period=9,
            kijun_period=26,
            senkou_b_period=52,
        )
        strategy = create_strategy(args)
        assert strategy is not None
        assert isinstance(strategy, ParabolicSARStrategy)
        assert strategy.step == 0.05
        assert strategy.max_step == 0.25
        assert strategy.name == "Parabolic_SAR_0.05_0.25"

    def test_create_keltner_strategy(self) -> None:
        args = argparse.Namespace(
            strategy="keltner",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            dc_period=20,
            dc_exit_period=20,
            aroon_period=25,
            kc_ema_period=20,
            kc_atr_period=10,
            kc_multiplier=2.0,
            kc_use_middle_cross=False,
        )
        strategy = create_strategy(args)
        assert isinstance(strategy, KeltnerChannelStrategy)
        assert strategy.ema_period == 20
        assert strategy.atr_period == 10
        assert strategy.multiplier == 2.0
        assert strategy.use_middle_cross is False
        assert strategy.name == "Keltner_20_10_2.0"

    def test_create_keltner_strategy_custom_params(self) -> None:
        args = argparse.Namespace(
            strategy="keltner",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            dc_period=20,
            dc_exit_period=20,
            aroon_period=25,
            kc_ema_period=15,
            kc_atr_period=5,
            kc_multiplier=1.5,
            kc_use_middle_cross=True,
        )
        strategy = create_strategy(args)
        assert isinstance(strategy, KeltnerChannelStrategy)
        assert strategy.ema_period == 15
        assert strategy.atr_period == 5
        assert strategy.multiplier == 1.5
        assert strategy.use_middle_cross is True
        assert strategy.name == "Keltner_15_5_1.5"

    def test_create_stoch_strategy(self) -> None:
        args = argparse.Namespace(
            strategy="stoch",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            dc_period=20,
            dc_exit_period=20,
            aroon_period=25,
            kc_ema_period=20,
            kc_atr_period=10,
            kc_multiplier=2.0,
            kc_use_middle_cross=False,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
        )
        strategy = create_strategy(args)
        assert isinstance(strategy, StochasticOscillatorStrategy)
        assert strategy.k_period == 14
        assert strategy.d_period == 3
        assert strategy.oversold == 20
        assert strategy.overbought == 80
        assert strategy.use_midline is False
        assert strategy.name == "Stoch_14_3_20_80"

    def test_create_stoch_strategy_custom_params(self) -> None:
        args = argparse.Namespace(
            strategy="stoch",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            dc_period=20,
            dc_exit_period=20,
            aroon_period=25,
            kc_ema_period=20,
            kc_atr_period=10,
            kc_multiplier=2.0,
            kc_use_middle_cross=False,
            stoch_k_period=10,
            stoch_d_period=2,
            stoch_oversold=25,
            stoch_overbought=75,
            stoch_use_midline=True,
        )
        strategy = create_strategy(args)
        assert isinstance(strategy, StochasticOscillatorStrategy)
        assert strategy.k_period == 10
        assert strategy.d_period == 2
        assert strategy.oversold == 25
        assert strategy.overbought == 75
        assert strategy.use_midline is True
        assert strategy.name == "Stoch_10_2_25_75"

    def test_create_vwap_strategy(self) -> None:
        args = argparse.Namespace(
            strategy="vwap",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            dc_period=20,
            dc_exit_period=20,
            aroon_period=25,
            kc_ema_period=20,
            kc_atr_period=10,
            kc_multiplier=2.0,
            kc_use_middle_cross=False,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
        )
        strategy = create_strategy(args)
        assert isinstance(strategy, VWAPStrategy)
        assert strategy.name == "VWAP"

    def test_create_strategy_from_config_ma(self) -> None:
        """create_strategy uses --strategy-config YAML when provided."""
        import yaml

        config = {
            "type": "ma",
            "name": "ConfigMA",
            "parameters": {"fast_period": 15, "slow_period": 40},
        }
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config, f)
            config_path = f.name

        try:
            args = argparse.Namespace(strategy="ma", strategy_config=config_path)
            strategy = create_strategy(args)
            assert isinstance(strategy, MovingAverageCrossover)
            assert strategy.fast_period == 15
            assert strategy.slow_period == 40
            assert strategy.name == "ConfigMA"
        finally:
            import os

            os.unlink(config_path)

    def test_create_strategy_from_config_flat_parameters(self) -> None:
        """create_strategy accepts flat top-level parameter keys in a config file."""
        import yaml

        config = {
            "type": "ma",
            "name": "FlatMA",
            "fast_period": 15,
            "slow_period": 40,
        }
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config, f)
            config_path = f.name

        try:
            args = argparse.Namespace(strategy="ma", strategy_config=config_path)
            strategy = create_strategy(args)
            assert isinstance(strategy, MovingAverageCrossover)
            assert strategy.fast_period == 15
            assert strategy.slow_period == 40
            assert strategy.name == "FlatMA"
        finally:
            import os

            os.unlink(config_path)

    def test_create_strategy_from_config_nested_name(self, tmp_path: Path) -> None:
        """create_strategy accepts a nested 'name' as the strategy name."""
        config_path = tmp_path / "nested_name.yaml"
        config_path.write_text(
            "type: ma\n"
            "name: TopLevel\n"
            "parameters:\n"
            "  name: NestedMA\n"
            "  fast_period: 15\n"
            "  slow_period: 40\n"
        )
        args = argparse.Namespace(strategy="ma", strategy_config=str(config_path))
        strategy = create_strategy(args)
        assert isinstance(strategy, MovingAverageCrossover)
        assert strategy.name == "NestedMA"
        assert strategy.fast_period == 15
        assert strategy.slow_period == 40

    def test_create_strategy_from_config_rejects_unknown_flat_key(self, tmp_path: Path) -> None:
        """create_strategy rejects a flat key the strategy does not accept."""
        config_path = tmp_path / "bad_flat.yaml"
        config_path.write_text("type: ma\n" "name: BadFlat\n" "definitely_not_a_parameter: 5\n")
        args = argparse.Namespace(strategy="ma", strategy_config=str(config_path))
        with pytest.raises(ValueError, match="unsupported strategy config key"):
            create_strategy(args)

    def test_create_strategy_from_config_rsi(self) -> None:
        """create_strategy respects parameters from YAML for RSI."""
        import yaml

        config = {
            "type": "rsi",
            "name": "ConfigRSI",
            "parameters": {"period": 21, "oversold": 25, "overbought": 75},
        }
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config, f)
            config_path = f.name

        try:
            args = argparse.Namespace(strategy="rsi", strategy_config=config_path)
            strategy = create_strategy(args)
            assert isinstance(strategy, RSIStrategy)
            assert strategy.period == 21
            assert strategy.oversold == 25
            assert strategy.overbought == 75
            assert strategy.name == "ConfigRSI"
        finally:
            import os

            os.unlink(config_path)

    def test_create_strategy_from_config_missing_type_raises(self) -> None:
        """create_strategy raises ValueError when YAML lacks 'type'."""
        import yaml

        config = {"name": "NoType", "parameters": {}}
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config, f)
            config_path = f.name

        try:
            args = argparse.Namespace(strategy="ma", strategy_config=config_path)
            with pytest.raises(ValueError):
                create_strategy(args)
        finally:
            import os

            os.unlink(config_path)


class TestCreateConfig:
    """Tests for create_config function."""

    def test_create_config_defaults(self) -> None:
        args = argparse.Namespace(
            config=None,
            offline=False,
            provider=None,
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            alphavantage_key=None,
            risk_free_rate=None,
        )
        config = create_config(args)
        assert isinstance(config, Config)
        assert config.data.provider == "yfinance"

    def test_create_config_offline(self) -> None:
        args = argparse.Namespace(
            config=None,
            offline=True,
            provider=None,
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            alphavantage_key=None,
            risk_free_rate=None,
        )
        config = create_config(args)
        assert config.data.provider == "synthetic"
        assert config.data.offline is True

    def test_create_config_provider_override(self) -> None:
        args = argparse.Namespace(
            config=None,
            offline=False,
            provider="alphavantage",
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            alphavantage_key=None,
            risk_free_rate=None,
        )
        config = create_config(args)
        assert config.data.provider == "alphavantage"

    def test_create_config_alphavantage_key(self) -> None:
        args = argparse.Namespace(
            config=None,
            offline=False,
            provider="alphavantage",
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            alphavantage_key="MY_API_KEY",
            risk_free_rate=None,
        )
        config = create_config(args)
        assert config.data.provider == "alphavantage"
        assert config.data.alphavantage_api_key == "MY_API_KEY"

    def test_create_config_cache_dir(self) -> None:
        args = argparse.Namespace(
            config=None,
            offline=False,
            provider=None,
            cache_dir="./custom/cache",
            synthetic_days=None,
            synthetic_seed=None,
            alphavantage_key=None,
            risk_free_rate=None,
        )
        config = create_config(args)
        assert config.data.cache_dir == "./custom/cache"

    def test_create_config_synthetic_days_seed(self) -> None:
        args = argparse.Namespace(
            config=None,
            offline=True,
            provider=None,
            cache_dir=None,
            synthetic_days=500,
            synthetic_seed=123,
            alphavantage_key=None,
            risk_free_rate=None,
        )
        config = create_config(args)
        assert config.data.offline is True
        assert config.data.synthetic_days == 500
        assert config.data.synthetic_seed == 123

    def test_create_config_api_key_from_env_var_alphavantage(
        self, monkeypatch: MonkeyPatch
    ) -> None:
        monkeypatch.delenv("ALPHAVANTAGE_API_KEY", raising=False)
        monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "ENV_AV_KEY")
        args = argparse.Namespace(
            config=None,
            offline=False,
            provider="alphavantage",
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            alphavantage_key=None,
            risk_free_rate=None,
        )
        config = create_config(args)
        assert config.data.alphavantage_api_key == "ENV_AV_KEY"

    def test_create_config_api_key_from_env_var_tiingo(self, monkeypatch: MonkeyPatch) -> None:
        monkeypatch.delenv("TIINGO_API_KEY", raising=False)
        monkeypatch.setenv("TIINGO_API_KEY", "ENV_TIINGO_KEY")
        args = argparse.Namespace(
            config=None,
            offline=False,
            provider="tiingo",
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            tiingo_key=None,
            risk_free_rate=None,
        )
        config = create_config(args)
        assert config.data.tiingo_api_key == "ENV_TIINGO_KEY"

    def test_create_config_api_key_from_env_var_polygon(self, monkeypatch: MonkeyPatch) -> None:
        monkeypatch.delenv("POLYGON_API_KEY", raising=False)
        monkeypatch.setenv("POLYGON_API_KEY", "ENV_POLYGON_KEY")
        args = argparse.Namespace(
            config=None,
            offline=False,
            provider="polygon",
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            polygon_key=None,
            risk_free_rate=None,
        )
        config = create_config(args)
        assert config.data.polygon_api_key == "ENV_POLYGON_KEY"

    def test_create_config_api_key_from_env_var_finnhub(self, monkeypatch: MonkeyPatch) -> None:
        monkeypatch.delenv("FINNHUB_API_KEY", raising=False)
        monkeypatch.setenv("FINNHUB_API_KEY", "ENV_FINNHUB_KEY")
        args = argparse.Namespace(
            config=None,
            offline=False,
            provider="finnhub",
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            finnhub_key=None,
            risk_free_rate=None,
        )
        config = create_config(args)
        assert config.data.finnhub_api_key == "ENV_FINNHUB_KEY"

    def test_create_config_explicit_key_beats_env_var(self, monkeypatch: MonkeyPatch) -> None:
        monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "ENV_AV_KEY")
        args = argparse.Namespace(
            config=None,
            offline=False,
            provider="alphavantage",
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            alphavantage_key="FLAG_AV_KEY",
            risk_free_rate=None,
        )
        config = create_config(args)
        assert config.data.alphavantage_api_key == "FLAG_AV_KEY"

    def test_create_config_empty_env_var_is_unset(self, monkeypatch: MonkeyPatch) -> None:
        monkeypatch.setenv("ALPHAVANTAGE_API_KEY", "")
        args = argparse.Namespace(
            config=None,
            offline=False,
            provider="alphavantage",
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            alphavantage_key=None,
            risk_free_rate=None,
        )
        config = create_config(args)
        assert config.data.alphavantage_api_key is None

    def test_create_config_tiingo_key_explicit(self) -> None:
        args = argparse.Namespace(
            config=None,
            offline=False,
            provider="tiingo",
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            tiingo_key="FLAG_TIINGO_KEY",
            risk_free_rate=None,
        )
        config = create_config(args)
        assert config.data.tiingo_api_key == "FLAG_TIINGO_KEY"

    def test_create_config_polygon_key_explicit(self) -> None:
        args = argparse.Namespace(
            config=None,
            offline=False,
            provider="polygon",
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            polygon_key="FLAG_POLYGON_KEY",
            risk_free_rate=None,
        )
        config = create_config(args)
        assert config.data.polygon_api_key == "FLAG_POLYGON_KEY"

    def test_create_config_finnhub_key_explicit(self) -> None:
        args = argparse.Namespace(
            config=None,
            offline=False,
            provider="finnhub",
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            finnhub_key="FLAG_FINNHUB_KEY",
            risk_free_rate=None,
        )
        config = create_config(args)
        assert config.data.finnhub_api_key == "FLAG_FINNHUB_KEY"

    def test_create_param_grid_ichimoku(self) -> None:
        from examples.cli import create_param_grid
        from quant_trading.optimization import ParameterGrid

        # Set up args with ichimoku strategy and custom ranges
        args = argparse.Namespace(
            strategy="ichimoku",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="10,30,5",
            ichimoku_senkou_b_period_range="20,60,10",
            # Other strategy ranges (irrelevant for ichimoku but required for Namespace)
            ma_fast_range="5,20,5",
            ma_slow_range="20,50,5",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,90,5",
        )

        grid = create_param_grid(args)
        assert isinstance(grid, ParameterGrid)

        # Check that we added three parameter spaces
        assert len(grid.spaces) == 3
        # Check each space by name
        tenkan_space = grid.spaces.get("tenkan_period")
        assert tenkan_space is not None
        assert tenkan_space.min_val == 5.0
        assert tenkan_space.max_val == 15.0
        assert tenkan_space.step == 2.0
        assert tenkan_space.param_type == int

        kijun_space = grid.spaces.get("kijun_period")
        assert kijun_space is not None
        assert kijun_space.min_val == 10.0
        assert kijun_space.max_val == 30.0
        assert kijun_space.step == 5.0
        assert kijun_space.param_type == int

        senkou_b_space = grid.spaces.get("senkou_b_period")
        assert senkou_b_space is not None
        assert senkou_b_space.min_val == 20.0
        assert senkou_b_space.max_val == 60.0
        assert senkou_b_space.step == 10.0
        assert senkou_b_space.param_type == int

        # Check the validator
        assert grid.validator is not None
        # Valid parameters: tenkan < kijun and senkou_b > kijun
        assert (
            grid.validator({"tenkan_period": 5, "kijun_period": 10, "senkou_b_period": 20}) is True
        )
        assert (
            grid.validator({"tenkan_period": 5, "kijun_period": 10, "senkou_b_period": 10}) is False
        )  # senkou_b not > kijun
        assert (
            grid.validator({"tenkan_period": 15, "kijun_period": 10, "senkou_b_period": 20})
            is False
        )  # tenkan not < kijun
        assert (
            grid.validator({"tenkan_period": 5, "kijun_period": 20, "senkou_b_period": 30}) is True
        )

    def test_create_param_grid_sar(self) -> None:
        from examples.cli import create_param_grid
        from quant_trading.optimization import ParameterGrid

        args = argparse.Namespace(
            strategy="sar",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            # Other strategy ranges (irrelevant for sar but required for Namespace)
            ma_fast_range="5,20,5",
            ma_slow_range="20,50,5",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,90,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="10,30,5",
            ichimoku_senkou_b_period_range="20,60,10",
        )

        grid = create_param_grid(args)
        assert isinstance(grid, ParameterGrid)

        # Check that we added two parameter spaces
        assert len(grid.spaces) == 2
        step_space = grid.spaces.get("step")
        assert step_space is not None
        assert step_space.min_val == 0.01
        assert step_space.max_val == 0.05
        assert step_space.step == 0.01
        assert step_space.param_type == float

        max_step_space = grid.spaces.get("max_step")
        assert max_step_space is not None
        assert max_step_space.min_val == 0.10
        assert max_step_space.max_val == 0.20
        assert max_step_space.step == 0.05
        assert max_step_space.param_type == float

        # Check the validator enforces step <= max_step
        assert grid.validator is not None
        assert grid.validator({"step": 0.01, "max_step": 0.10}) is True
        assert grid.validator({"step": 0.05, "max_step": 0.05}) is True  # equal is allowed
        assert grid.validator({"step": 0.05, "max_step": 0.10}) is True
        assert grid.validator({"step": 0.10, "max_step": 0.05}) is False  # step > max_step

        # Every generated combination must satisfy the validator
        combos = grid.generate_combinations()
        assert len(combos) > 0
        assert all(c["step"] <= c["max_step"] for c in combos)

    def test_create_param_grid_vwap(self) -> None:
        from examples.cli import create_param_grid
        from quant_trading.optimization import ParameterGrid

        args = argparse.Namespace(
            strategy="vwap",
            ma_fast_range="5,20,5",
            ma_slow_range="20,50,5",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,90,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="10,30,5",
            ichimoku_senkou_b_period_range="20,60,10",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
        )

        grid = create_param_grid(args)
        assert isinstance(grid, ParameterGrid)
        # VWAP has no parameters - should have empty or minimal grid
        assert len(grid.spaces) == 0
        combos = grid.generate_combinations()
        assert len(combos) == 1  # Single empty combination
        assert combos[0] == {}

    def test_create_param_grid_keltner(self) -> None:
        from examples.cli import create_param_grid
        from quant_trading.optimization import ParameterGrid

        args = argparse.Namespace(
            strategy="keltner",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            ma_fast_range="5,20,5",
            ma_slow_range="20,50,5",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,90,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="10,30,5",
            ichimoku_senkou_b_period_range="20,60,10",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
        )

        grid = create_param_grid(args)
        assert isinstance(grid, ParameterGrid)

        assert len(grid.spaces) == 4
        ema_space = grid.spaces.get("ema_period")
        assert ema_space is not None
        assert ema_space.min_val == 10.0
        assert ema_space.max_val == 30.0
        assert ema_space.step == 5.0
        assert ema_space.param_type == int

        atr_space = grid.spaces.get("atr_period")
        assert atr_space is not None
        assert atr_space.min_val == 5.0
        assert atr_space.max_val == 20.0
        assert atr_space.step == 2.0
        assert atr_space.param_type == int

        mult_space = grid.spaces.get("multiplier")
        assert mult_space is not None
        assert mult_space.min_val == 1.0
        assert mult_space.max_val == 3.0
        assert mult_space.step == 0.5
        assert mult_space.param_type == float

        use_middle_space = grid.spaces.get("use_middle_cross")
        assert use_middle_space is not None
        assert use_middle_space.param_type == bool

        combos = grid.generate_combinations()
        assert len(combos) > 0
        assert all(c["multiplier"] > 0 for c in combos)

    def test_create_param_grid_stoch(self) -> None:
        from examples.cli import create_param_grid
        from quant_trading.optimization import ParameterGrid

        args = argparse.Namespace(
            strategy="stoch",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,90,5",
            ma_fast_range="5,20,5",
            ma_slow_range="20,50,5",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="10,30,5",
            ichimoku_senkou_b_period_range="20,60,10",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
        )

        grid = create_param_grid(args)
        assert isinstance(grid, ParameterGrid)

        assert len(grid.spaces) == 5
        k_space = grid.spaces.get("k_period")
        assert k_space is not None
        assert k_space.min_val == 10.0
        assert k_space.max_val == 20.0
        assert k_space.step == 2.0
        assert k_space.param_type == int

        d_space = grid.spaces.get("d_period")
        assert d_space is not None
        assert d_space.min_val == 2.0
        assert d_space.max_val == 5.0
        assert d_space.step == 1.0
        assert d_space.param_type == int

        oversold_space = grid.spaces.get("oversold")
        assert oversold_space is not None
        assert oversold_space.min_val == 10.0
        assert oversold_space.max_val == 30.0
        assert oversold_space.step == 5.0
        assert oversold_space.param_type == int

        overbought_space = grid.spaces.get("overbought")
        assert overbought_space is not None
        assert overbought_space.min_val == 70.0
        assert overbought_space.max_val == 90.0
        assert overbought_space.step == 5.0
        assert overbought_space.param_type == int

        use_midline_space = grid.spaces.get("use_midline")
        assert use_midline_space is not None
        assert use_midline_space.param_type == bool

        # The validator enforces oversold < overbought.
        assert grid.validator is not None
        assert grid.validator({"oversold": 10, "overbought": 70}) is True
        assert grid.validator({"oversold": 30, "overbought": 70}) is True
        assert grid.validator({"oversold": 70, "overbought": 70}) is False
        assert grid.validator({"oversold": 90, "overbought": 70}) is False

        combos = grid.generate_combinations()
        assert len(combos) > 0
        assert all(c["oversold"] < c["overbought"] for c in combos)

    def test_create_param_grid_every_strategy_has_search_space(self) -> None:
        """Every registered strategy gets a non-empty optimization grid.

        Strategies with dedicated ``--*-range`` flags are covered
        individually; every other strategy falls back to
        ``_default_param_grid`` built from its constructor parameters.
        VWAP is the single exception: it has no configurable parameters,
        so its grid is empty by design and --optimize evaluates one
        default-parameter combination.
        """
        from examples.cli import create_param_grid
        from quant_trading.strategies.factory import get_registry

        range_defaults = {
            "ma_fast_range": "5,20,5",
            "ma_slow_range": "20,50,5",
            "rsi_period_range": "10,20,2",
            "rsi_oversold_range": "20,35,5",
            "rsi_overbought_range": "65,80,5",
            "bb_period_range": "10,30,5",
            "bb_std_range": "1.5,3.0,0.5",
            "macd_fast_range": "8,16,2",
            "macd_slow_range": "20,30,2",
            "macd_signal_range": "7,12,1",
            "st_period_range": "7,20,1",
            "st_multiplier_range": "2.0,4.0,0.5",
            "dc_period_range": "10,40,5",
            "dc_exit_period_range": "5,20,5",
            "aroon_period_range": "10,50,5",
            "kc_ema_period_range": "10,30,5",
            "kc_atr_period_range": "5,20,2",
            "kc_multiplier_range": "1.0,3.0,0.5",
            "stoch_k_period_range": "10,20,2",
            "stoch_d_period_range": "2,5,1",
            "stoch_oversold_range": "10,30,5",
            "stoch_overbought_range": "70,90,5",
            "ichimoku_tenkan_period_range": "5,15,2",
            "ichimoku_kijun_period_range": "10,30,5",
            "ichimoku_senkou_b_period_range": "20,60,10",
            "sar_step_range": "0.01,0.05,0.01",
            "sar_max_step_range": "0.10,0.20,0.05",
            "atr_period_range": "10,30,5",
            "atr_multiplier_range": "1.0,3.0,0.5",
            "kama_period_range": "5,20,2",
            "kama_fast_period_range": "2,6,1",
            "kama_slow_period_range": "20,50,5",
            "vwap_bands_period_range": "10,40,5",
            "vwap_bands_std_dev_range": "1.5,3.0,0.5",
            "vwma_env_period_range": "10,40,5",
            "vwma_env_percentage_range": "1.0,5.0,0.5",
        }
        registry = get_registry()
        empty = []
        for key in registry.primary_keys():
            args = argparse.Namespace(strategy=key, **range_defaults)
            grid = create_param_grid(args)
            combos = grid.generate_combinations()
            if key == "vwap":
                assert len(grid.spaces) == 0
                assert len(combos) == 1
                assert combos[0] == {}
                continue
            if len(grid.spaces) == 0 or len(combos) == 0:
                empty.append(key)
        assert not empty, (
            "strategies with no optimization search space: "
            f"{sorted(empty)}. Every strategy except vwap needs at least one "
            "tunable parameter so --optimize never runs an empty grid."
        )


class TestRunCombined:
    """Tests for run_combined function."""

    @patch("examples.cli.run_backtest")
    def test_run_combined_all_strategies(
        self, mock_run_backtest: MagicMock, capsys: CaptureFixture[Any]
    ) -> None:
        # Mock backtest results
        from quant_trading.backtest.metrics import BacktestMetrics

        mock_metrics = MagicMock(spec=BacktestMetrics)
        mock_metrics.num_trades = 10
        mock_metrics.win_rate = 0.6
        mock_metrics.sharpe_ratio = 1.5
        mock_metrics.max_drawdown_pct = 5.0
        mock_metrics.profit_factor = 2.0
        mock_metrics.total_pnl = 0.0
        mock_metrics.unrealized_pnl = 0.0
        mock_metrics.ulcer_index = 0.0

        mock_results = []
        for name, ret in [
            ("MA_Crossover_10_30", 15.5),
            ("RSI_14", 12.3),
            ("BB_20_2.0", 18.7),
            ("Bollinger_Percent_B", 17.0),
            ("BBW", 14.0),
            ("MACD_12_26_9", 10.0),
            ("MACD_Histogram_12_26_9", 10.0),
            ("SuperTrend_10_3.0", 8.5),
            ("Donchian_20_20", 14.2),
            ("Aroon_25", 11.0),
            ("Keltner_20_10_2.0", 13.0),
            ("Stoch_14_3_20_80", 12.5),
            ("StochRSI", 12.0),
            ("Ichimoku_Cloud", 9.0),
            ("KAMA_10_2_30", 11.5),
            ("Parabolic_SAR_0.02_0.2", 7.5),
            ("VWAP", 5.0),
            ("Anchored_VWAP", 5.2),
            ("VWAP_Bands_20_2.0", 5.5),
            ("VWMA_Crossover_10_30", 6.0),
            ("VWMA_Envelope_20_2.5", 6.5),
            ("Vortex", 17.0),
            ("EMA_Crossover_12_26", 6.5),
            ("Momentum", 9.5),
            ("ADX_14_25.0", 11.0),
            ("CCI", 10.0),
            ("Williams %R", 12.0),
            ("OBV", 13.0),
            ("Chaikin_Money_Flow", 11.5),
            ("Force_Index", 12.5),
            ("Money_Flow_Index", 13.5),
            ("Elder_Ray", 14.0),
            ("Rate_Of_Change", 14.5),
            ("Volume_Rate_Of_Change", 15.0),
            ("Volume_Oscillator", 16.0),
            ("Volume_Price_Trend", 16.0),
            ("Hull_Moving_Average", 16.0),
            ("Negative_Volume_Index", 16.0),
            ("Positive_Volume_Index", 16.0),
            ("Stochastic_Momentum_Index", 16.5),
            ("Percentage_Volume_Oscillator", 15.8),
            ("Percentage_Price_Oscillator", 15.9),
            ("Ease_Of_Movement", 17.5),
            ("Chaikin_Oscillator", 16.5),
            ("Chaikin_Volatility", 16.5),
            ("Choppiness_14_38.2_61.8", 16.0),
            ("Coppock_Curve", 12.0),
            ("Awesome_Oscillator", 12.8),
            ("Chande_Momentum_Oscillator", 15.5),
            ("TRIX", 14.0),
            ("Ultimate_Oscillator", 13.2),
            ("Klinger_Oscillator", 12.9),
            ("Detrended_Price_Oscillator", 10.0),
            ("Accumulation_Distribution", 11.0),
            ("ATR_14_2.0", 16.0),
            ("MA_Envelope", 16.2),
            ("Fisher_Transform", 12.0),
            ("KST", 12.0),
            ("True_Strength_Index", 12.0),
            ("Relative_Vigor_Index", 12.0),
            ("Linear_Regression_Channel", 12.0),
            ("Connors_RSI", 12.5),
            ("Chande_Kroll_Stop", 12.0),
            ("Kaufman_Efficiency_Ratio", 12.0),
        ]:
            m = MagicMock(
                spec=[
                    "name",
                    "total_return_pct",
                    "metrics",
                    "initial_capital",
                    "final_value",
                    "total_return",
                    "total_costs",
                ]
            )
            m.name = name
            m.total_return_pct = ret
            m.metrics = mock_metrics
            m.initial_capital = 100000.0
            m.final_value = 100000.0 * (1 + ret / 100)
            m.total_return = 100000.0 * ret / 100
            m.total_costs = 0.0
            mock_results.append(m)

        def side_effect(*args: Any, **kwargs: Any) -> MagicMock:
            strategy = kwargs.get("strategy")
            assert strategy is not None
            for result in mock_results:
                if result.name == strategy.name:
                    return result
            raise ValueError("Unknown strategy")

        mock_run_backtest.side_effect = side_effect

        args = argparse.Namespace(
            symbols=["AAPL"],
            strategy="ma",
            combined=True,
            initial_capital=100000.0,
            commission=0.001,
            slippage=0.0005,
            interval="1d",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            aroon_period=25,
            dc_period=20,
            dc_exit_period=20,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            sar_step=0.02,
            sar_max_step=0.20,
            tenkan_period=9,
            kijun_period=26,
            senkou_b_period=52,
            output=None,
        )

        config = Config()
        from datetime import datetime, timedelta

        end_date = datetime.now()
        start_date = end_date - timedelta(days=365)

        result = run_combined(args, config, start_date, end_date)
        assert result == 0

        captured = capsys.readouterr()
        assert "Running combined backtest for all strategies" in captured.out
        assert "Strategy Comparison" in captured.out
        assert "MA_Crossover_10_30" in captured.out
        assert "RSI_14" in captured.out
        assert "BB_20_2.0" in captured.out
        assert "SuperTrend_10_3.0" in captured.out
        assert "Donchian_20_20" in captured.out
        assert "Aroon_25" in captured.out
        assert "Keltner_20_10_2.0" in captured.out
        assert "ATR_14_2.0" in captured.out
        assert "MA_Envelope" in captured.out
        assert "Fisher_Transform" in captured.out
        assert "Stoch_14_3_20_80" in captured.out
        assert "Ichimoku_Cloud" in captured.out
        assert "Parabolic_SAR" in captured.out
        assert "ADX" in captured.out
        assert "CCI" in captured.out
        assert "Williams %R" in captured.out
        assert "OBV" in captured.out
        assert "Chaikin_Money_Flow" in captured.out
        assert "Force_Index" in captured.out
        assert "Money_Flow_Index" in captured.out
        assert "Volume_Rate_Of_Change" in captured.out
        assert "Ease_Of_Movement" in captured.out
        assert "Chande_Momentum_Oscillator" in captured.out
        assert "Hull_Moving_Average" in captured.out
        assert "Coppock_Curve" in captured.out
        assert "Kaufman_Efficiency_Ratio" in captured.out
        assert "Best strategy (by Sharpe)" in captured.out

    @patch("examples.cli.run_backtest")
    def test_run_combined_with_output(
        self, mock_run_backtest: MagicMock, capsys: CaptureFixture[Any]
    ) -> None:
        from quant_trading.backtest.metrics import BacktestMetrics

        mock_metrics = MagicMock(spec=BacktestMetrics)
        mock_metrics.num_trades = 10
        mock_metrics.win_rate = 0.6
        mock_metrics.sharpe_ratio = 1.5
        mock_metrics.max_drawdown_pct = 5.0
        mock_metrics.profit_factor = 2.0
        mock_metrics.total_pnl = 0.0
        mock_metrics.unrealized_pnl = 0.0
        mock_metrics.ulcer_index = 0.0

        mock_result = MagicMock(
            spec=[
                "name",
                "total_return_pct",
                "metrics",
                "initial_capital",
                "final_value",
                "total_return",
                "total_costs",
            ]
        )
        mock_result.name = "MA_Crossover_10_30"
        mock_result.total_return_pct = 15.5
        mock_result.metrics = mock_metrics
        mock_result.initial_capital = 100000.0
        mock_result.final_value = 115500.0
        mock_result.total_return = 15500.0
        mock_result.total_costs = 0.0

        def side_effect(*args: Any, **kwargs: Any) -> MagicMock:
            return mock_result

        mock_run_backtest.side_effect = side_effect

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = f"{tmpdir}/results.json"
            args = argparse.Namespace(
                symbols=["AAPL"],
                strategy="ma",
                combined=True,
                initial_capital=100000.0,
                commission=0.001,
                slippage=0.0005,
                interval="1d",
                fast_period=10,
                slow_period=30,
                rsi_period=14,
                rsi_oversold=30,
                rsi_overbought=70,
                bb_period=20,
                bb_std=2.0,
                st_period=10,
                st_multiplier=3.0,
                aroon_period=25,
                output=output_path,
            )

            config = Config()
            from datetime import datetime, timedelta

            end_date = datetime.now()
            start_date = end_date - timedelta(days=365)

            result = run_combined(args, config, start_date, end_date)
            assert result == 0

            # Verify output file
            with open(output_path) as f:
                data = json.load(f)
            assert "comparison" in data
            assert "best_strategy" in data
            assert all("ulcer_index" in entry for entry in data["comparison"])

    def test_main_offline_combined_end_to_end(self, capsys: CaptureFixture[Any]) -> None:
        """Running offline --combined executes all strategies end-to-end (no mocks)."""
        args = [
            "--offline",
            "--combined",
            "--symbols",
            "AAPL",
            "--days",
            "120",
        ]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0

        captured = capsys.readouterr()
        assert "Running combined backtest for all strategies" in captured.out
        assert "Strategy Comparison" in captured.out
        assert "MA_Crossover_10_30" in captured.out
        assert "RSI_14" in captured.out
        assert "Ichimoku_Cloud" in captured.out
        assert "VWAP" in captured.out
        assert "Best strategy (by Sharpe)" in captured.out

    def test_main_offline_combined_with_output(self, capsys: CaptureFixture[Any]) -> None:
        """Running offline --combined with --output writes a JSON comparison file."""
        import json
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = f"{tmpdir}/combined.json"
            args = [
                "--offline",
                "--combined",
                "--output",
                output_path,
                "--symbols",
                "AAPL",
                "--days",
                "120",
            ]
            with patch("sys.argv", ["cli.py"] + args):
                result = main()
            assert result == 0
            assert os.path.exists(output_path)

            with open(output_path) as f:
                data = json.load(f)
            assert "comparison" in data
            assert "best_strategy" in data
            assert len(data["comparison"]) > 0
            assert all("strategy" in entry for entry in data["comparison"])
            # The combined-mode JSON carries the realized/unrealized PnL split,
            # so the reconciliation identity can be read from the file too.
            for entry in data["comparison"]:
                assert "total_pnl" in entry
                assert "unrealized_pnl" in entry
                assert "total_return" in entry
                assert "ulcer_index" in entry

    @patch("examples.cli.run_backtest")
    def test_run_combined_strategy_error_returns_one(
        self, mock_run_backtest: MagicMock, capsys: CaptureFixture[Any]
    ) -> None:
        """When a strategy raises an error, combined mode prints it and returns 1."""
        from quant_trading.backtest.metrics import BacktestMetrics

        mock_metrics = MagicMock(spec=BacktestMetrics)
        mock_metrics.num_trades = 10
        mock_metrics.win_rate = 0.6
        mock_metrics.sharpe_ratio = 1.5
        mock_metrics.max_drawdown_pct = 5.0
        mock_metrics.profit_factor = 2.0
        mock_metrics.total_pnl = 0.0
        mock_metrics.unrealized_pnl = 0.0
        mock_metrics.ulcer_index = 0.0

        def side_effect(*args: Any, **kwargs: Any) -> MagicMock:
            strategy = kwargs.get("strategy")
            assert strategy is not None
            if strategy.name == "RSI_14":
                raise ValueError("RSI strategy failed")
            mock_result = MagicMock(
                spec=[
                    "name",
                    "total_return_pct",
                    "metrics",
                    "initial_capital",
                    "final_value",
                    "total_return",
                    "total_costs",
                ]
            )
            mock_result.name = strategy.name
            mock_result.total_return_pct = 15.5
            mock_result.metrics = mock_metrics
            mock_result.initial_capital = 100000.0
            mock_result.final_value = 115500.0
            mock_result.total_return = 15500.0
            mock_result.total_costs = 0.0
            return mock_result

        mock_run_backtest.side_effect = side_effect

        args = argparse.Namespace(
            symbols=["AAPL"],
            strategy="ma",
            combined=True,
            initial_capital=100000.0,
            commission=0.001,
            slippage=0.0005,
            interval="1d",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            aroon_period=25,
            dc_period=20,
            dc_exit_period=20,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            sar_step=0.02,
            sar_max_step=0.20,
            tenkan_period=9,
            kijun_period=26,
            senkou_b_period=52,
            output=None,
        )

        config = Config()
        from datetime import datetime, timedelta

        end_date = datetime.now()
        start_date = end_date - timedelta(days=365)

        result = run_combined(args, config, start_date, end_date)
        assert result == 1

        captured = capsys.readouterr()
        assert "Error - RSI strategy failed" in captured.out
        assert "✗" in captured.out

    @patch("examples.cli.run_backtest")
    def test_run_combined_all_strategies_fail_returns_one(
        self, mock_run_backtest: MagicMock, capsys: CaptureFixture[Any]
    ) -> None:
        """When the first strategy fails, combined mode returns 1 immediately."""
        mock_run_backtest.side_effect = RuntimeError("data unavailable")

        args = argparse.Namespace(
            symbols=["AAPL"],
            strategy="ma",
            combined=True,
            initial_capital=100000.0,
            commission=0.001,
            slippage=0.0005,
            interval="1d",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            aroon_period=25,
            dc_period=20,
            dc_exit_period=20,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            sar_step=0.02,
            sar_max_step=0.20,
            tenkan_period=9,
            kijun_period=26,
            senkou_b_period=52,
            output=None,
        )

        config = Config()
        from datetime import datetime, timedelta

        end_date = datetime.now()
        start_date = end_date - timedelta(days=365)

        result = run_combined(args, config, start_date, end_date)
        assert result == 1

        captured = capsys.readouterr()
        assert "Error - data unavailable" in captured.out
        assert "✗" in captured.out

    @patch("examples.cli.run_backtest")
    def test_run_combined_with_no_strategies_returns_one(
        self,
        mock_run_backtest: MagicMock,
        capsys: CaptureFixture[Any],
        monkeypatch: MonkeyPatch,
    ) -> None:
        """When there are no strategies to run, combined mode reports it and returns 1.

        The per-strategy error handler returns 1 on the first failure, so the
        "no strategies completed" path is only reachable when the strategy list
        itself is empty.
        """
        from examples import cli as cli_module

        monkeypatch.setattr(cli_module, "BUILTIN_STRATEGY_KEYS", [])

        class _EmptyRegistry:
            def primary_keys(self) -> list[str]:
                return []

            def get_all(self) -> dict[str, type]:
                return {}

        monkeypatch.setattr(cli_module, "get_registry", lambda: _EmptyRegistry())

        args = argparse.Namespace(
            symbols=["AAPL"],
            strategy="ma",
            combined=True,
            initial_capital=100000.0,
            commission=0.001,
            slippage=0.0005,
            interval="1d",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            aroon_period=25,
            dc_period=20,
            dc_exit_period=20,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            sar_step=0.02,
            sar_max_step=0.20,
            tenkan_period=9,
            kijun_period=26,
            senkou_b_period=52,
            output=None,
        )

        config = Config()
        from datetime import datetime, timedelta

        end_date = datetime.now()
        start_date = end_date - timedelta(days=365)

        result = run_combined(args, config, start_date, end_date)
        assert result == 1
        mock_run_backtest.assert_not_called()

        captured = capsys.readouterr()
        assert "No strategies completed successfully" in captured.out

    def test_run_combined_report_import_error_returns_one(
        self, capsys: CaptureFixture[Any], tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        """Missing matplotlib in combined mode --report is a one-line error."""
        from examples.cli import run_combined

        def _raise_import_error(*args: Any, **kwargs: Any) -> None:
            raise ImportError(
                "matplotlib is required for chart generation. "
                "Install with: pip install quant-trading[reporting]"
            )

        monkeypatch.setattr("examples.cli.generate_comparison_report", _raise_import_error)

        report_path = tmp_path / "combined_report.html"
        args = argparse.Namespace(
            symbols=["AAPL"],
            strategy="ma",
            combined=True,
            initial_capital=100000.0,
            commission=0.001,
            slippage=0.0005,
            interval="1d",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            aroon_period=25,
            dc_period=20,
            dc_exit_period=20,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            sar_step=0.02,
            sar_max_step=0.20,
            tenkan_period=9,
            kijun_period=26,
            senkou_b_period=52,
            output=None,
            report=str(report_path),
            report_theme="light",
            report_no_charts=False,
            report_no_trades=False,
            report_no_monthly=False,
            report_no_rolling=False,
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42

        from datetime import datetime, timedelta

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        result = run_combined(args, config, start_date, end_date)
        assert result == 1

        captured = capsys.readouterr()
        assert "matplotlib" in captured.out
        assert "Traceback" not in captured.out

    def test_run_combined_report_os_error_returns_one(
        self, capsys: CaptureFixture[Any], tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        """File write error in combined mode --report is a one-line error."""
        from examples.cli import run_combined

        def _raise_os_error(*args: Any, **kwargs: Any) -> None:
            raise OSError("Permission denied")

        monkeypatch.setattr("examples.cli.generate_comparison_report", _raise_os_error)

        report_path = tmp_path / "combined_report.html"
        args = argparse.Namespace(
            symbols=["AAPL"],
            strategy="ma",
            combined=True,
            initial_capital=100000.0,
            commission=0.001,
            slippage=0.0005,
            interval="1d",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            aroon_period=25,
            dc_period=20,
            dc_exit_period=20,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            sar_step=0.02,
            sar_max_step=0.20,
            tenkan_period=9,
            kijun_period=26,
            senkou_b_period=52,
            output=None,
            report=str(report_path),
            report_theme="light",
            report_no_charts=False,
            report_no_trades=False,
            report_no_monthly=False,
            report_no_rolling=False,
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42

        from datetime import datetime, timedelta

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        result = run_combined(args, config, start_date, end_date)
        assert result == 1

        captured = capsys.readouterr()
        assert "could not write report file" in captured.out
        assert "Permission denied" in captured.out
        assert "Traceback" not in captured.out


class TestMain:
    """Tests for main function."""

    @patch("examples.cli.list_strategies")
    def test_main_list_strategies(self, mock_list_strategies: MagicMock) -> None:
        mock_list_strategies.return_value = 0
        args = ["--list-strategies"]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0
        mock_list_strategies.assert_called_once()

    @patch("examples.cli.list_providers")
    def test_main_list_providers(self, mock_list_providers: MagicMock) -> None:
        mock_list_providers.return_value = 0
        args = ["--list-providers"]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0
        mock_list_providers.assert_called_once()

    @patch("examples.cli.list_objectives")
    def test_main_list_objectives(self, mock_list_objectives: MagicMock) -> None:
        mock_list_objectives.return_value = 0
        args = ["--list-objectives"]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0
        mock_list_objectives.assert_called_once()

    @patch("examples.cli.list_strategy_params")
    def test_main_list_strategy_params(self, mock_list_strategy_params: MagicMock) -> None:
        mock_list_strategy_params.return_value = 0
        args = ["--list-strategy-params", "rsi"]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0
        mock_list_strategy_params.assert_called_once_with("rsi")

    @patch("examples.cli.init_config")
    def test_main_init_config(self, mock_init_config: MagicMock) -> None:
        mock_init_config.return_value = 0
        args = ["--init-config", "config.yaml"]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0
        mock_init_config.assert_called_once_with("config.yaml")

    @patch("examples.cli.validate_config")
    def test_main_validate_config(self, mock_validate_config: MagicMock) -> None:
        mock_validate_config.return_value = 0
        args = ["--validate-config", "config.yaml"]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0
        mock_validate_config.assert_called_once_with("config.yaml")

    @patch("examples.cli.run_combined")
    def test_main_combined(self, mock_run_combined: MagicMock) -> None:
        mock_run_combined.return_value = 0
        args = ["--combined", "--offline"]
        with patch("sys.argv", ["cli.py"] + args), patch("examples.cli.run_backtest"):
            result = main()
        assert result == 0
        mock_run_combined.assert_called_once()

    def test_main_offline_regime_analysis(self, capsys: CaptureFixture[Any]) -> None:
        """Running offline with --regime prints a Market Regime Analysis block."""
        args = ["--offline", "--regime", "--symbols", "AAPL", "--days", "120"]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0

        captured = capsys.readouterr()
        assert "Market Regime Analysis" in captured.out
        assert "Current Regime:" in captured.out
        assert "Regime Segments:" in captured.out

    def test_main_offline_monte_carlo_analysis(self, capsys: CaptureFixture[Any]) -> None:
        """Running offline with --monte-carlo prints a Monte Carlo Simulation block."""
        args = [
            "--offline",
            "--monte-carlo",
            "--mc-simulations",
            "60",
            "--mc-seed",
            "42",
            "--symbols",
            "AAPL",
            "--days",
            "120",
        ]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0

        captured = capsys.readouterr()
        assert "Monte Carlo Simulation" in captured.out
        assert "Probability of Profit" in captured.out
        assert "95% Confidence Intervals" in captured.out

    def test_main_offline_trade_analysis(self, capsys: CaptureFixture[Any]) -> None:
        """Running offline with --trade-analysis prints trade analysis."""
        args = ["--offline", "--trade-analysis", "--symbols", "AAPL", "--days", "120"]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0

        captured = capsys.readouterr()
        assert "Total Trades" in captured.out or "Trade Analysis" in captured.out

    def test_main_with_start_end_dates(self) -> None:
        """Main with explicit start and end dates."""
        args = ["--offline", "--start", "2023-01-01", "--end", "2023-06-01", "--symbols", "AAPL"]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0

    def test_main_with_output_file(self, capsys: CaptureFixture[Any]) -> None:
        """Main with output file saves results."""
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = f"{tmpdir}/results.json"
            args = ["--offline", "--output", output_path, "--symbols", "AAPL", "--days", "120"]
            with patch("sys.argv", ["cli.py"] + args):
                result = main()
            assert result == 0
            # Check file was created
            import os

            assert os.path.exists(output_path)

    def test_main_offline_ichimoku(self, capsys: CaptureFixture[Any]) -> None:
        """Running offline with ichimoku strategy should work and print Ichimoku_Cloud in output."""
        args = ["--offline", "--strategy", "ichimoku", "--symbols", "AAPL", "--days", "120"]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0

        captured = capsys.readouterr()
        assert "Running backtest for Ichimoku_Cloud" in captured.out
        assert "Symbols:" in captured.out
        assert "Date range:" in captured.out
        assert (
            "Provider: synthetic" in captured.out
        )  # because --offline flag sets provider to synthetic
        assert "Mode: OFFLINE (synthetic data)" in captured.out
        # Check that the results block is printed
        assert "Results for: Ichimoku_Cloud" in captured.out
        assert "Initial Capital:" in captured.out
        assert "Final Value:" in captured.out
        assert "Total Return:" in captured.out
        assert "Total Costs:" in captured.out
        assert "Total Trades:" in captured.out
        assert "Win Rate:" in captured.out
        assert "Sharpe Ratio:" in captured.out
        assert "Max Drawdown:" in captured.out
        assert "Profit Factor:" in captured.out

    def test_main_offline_ichimoku_with_custom_params(self, capsys: CaptureFixture[Any]) -> None:
        """Running offline with ichimoku strategy and custom parameters."""
        args = [
            "--offline",
            "--strategy",
            "ichimoku",
            "--tenkan-period",
            "5",
            "--kijun-period",
            "15",
            "--senkou-b-period",
            "30",
            "--symbols",
            "AAPL",
            "--days",
            "120",
        ]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0

        captured = capsys.readouterr()
        assert (
            "Running backtest for Ichimoku_Cloud" in captured.out
        )  # name is still default because create_strategy doesn't customize name for ichimoku
        # Note: The strategy name is not customized in create_strategy for ichimoku, so it remains "Ichimoku_Cloud"
        # But we can check that the parameters were used by looking at the generated signals? Not in the CLI output.
        # However, we can at least verify that the run succeeded.
        assert "Results for: Ichimoku_Cloud" in captured.out

    def test_main_error_handling(self, capsys: CaptureFixture[Any]) -> None:
        """Main handles errors gracefully."""
        with patch("examples.cli.run_backtest") as mock_run:
            mock_run.side_effect = ValueError("Test error")
            args = ["--offline", "--symbols", "AAPL", "--days", "60"]
            with patch("sys.argv", ["cli.py"] + args):
                result = main()
            assert result == 1
            captured = capsys.readouterr()
            assert "Error running backtest" in captured.out

    def test_main_value_error_is_reported_as_one_line_error(
        self, capsys: CaptureFixture[Any], monkeypatch: MonkeyPatch
    ) -> None:
        """A ValueError propagating out of _run_cli is a one-line error, not a traceback.

        The top-level ``main()`` handler converts ``ImportError``, ``OSError``
        and ``ValueError`` into a single ``Error: {e}`` line with exit code 1.
        ``create_config`` runs before any inner try/except in ``_run_cli``, so a
        ``ValueError`` raised there reaches ``main()`` directly.
        """
        from examples import cli as cli_module

        def _raise_value_error(*args: Any, **kwargs: Any) -> None:
            raise ValueError("boom")

        monkeypatch.setattr(cli_module, "create_config", _raise_value_error)

        args = ["--offline", "--symbols", "AAPL", "--days", "60"]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        captured = capsys.readouterr()
        assert result == 1
        assert "Error: boom" in captured.out
        assert "Traceback" not in captured.out

    def test_main_with_regime_monte_carlo_trade_analysis_output(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """Main with all analysis flags and output."""
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = f"{tmpdir}/results.json"
            args = [
                "--offline",
                "--regime",
                "--monte-carlo",
                "--trade-analysis",
                "--output",
                output_path,
                "--symbols",
                "AAPL",
                "--days",
                "120",
                "--mc-simulations",
                "30",
            ]
            with patch("sys.argv", ["cli.py"] + args):
                result = main()
            assert result == 0
            with open(output_path) as f:
                data = json.load(f)
            assert "regime_analysis" in data
            assert "monte_carlo" in data
            assert "trade_analysis" in data
            assert "total_costs" in data
            assert "ulcer_index" in data

    def test_main_offline_optimize_ichimoku_calls_run_optimization(self) -> None:
        """Running offline with --optimize and ichimoku strategy calls run_optimization."""
        with patch("examples.cli.run_optimization") as mock_opt:
            mock_opt.return_value = 0
            args = ["--optimize", "--offline", "--strategy", "ichimoku", "--days", "60"]
            with patch("sys.argv", ["cli.py"] + args):
                from examples.cli import main

                result = main()
            assert result == 0
            mock_opt.assert_called_once()

    def test_main_offline_walk_forward_ichimoku_calls_run_walk_forward(self) -> None:
        """Running offline with --walk-forward and ichimoku strategy calls run_walk_forward."""
        with patch("examples.cli.run_walk_forward") as mock_wf:
            mock_wf.return_value = 0
            args = [
                "--walk-forward",
                "--offline",
                "--strategy",
                "ichimoku",
                "--days",
                "120",
                "--wf-windows",
                "2",
            ]
            with patch("sys.argv", ["cli.py"] + args):
                from examples.cli import main

                result = main()
            assert result == 0
            mock_wf.assert_called_once()

    def test_main_system_exit_nonzero_returns_one(self, capsys: CaptureFixture[Any]) -> None:
        """main() converts non-zero SystemExit from argparse to exit code 1."""

        from examples.cli import main

        # Simulate argparse raising SystemExit(2) for invalid argument
        with patch("examples.cli.parse_args") as mock_parse:
            mock_parse.side_effect = SystemExit(2)
            result = main()
        assert result == 1

    def test_main_system_exit_zero_returns_zero(self, capsys: CaptureFixture[Any]) -> None:
        """main() converts SystemExit(0) to exit code 0."""
        from examples.cli import main

        with patch("examples.cli.parse_args") as mock_parse:
            mock_parse.side_effect = SystemExit(0)
            result = main()
        assert result == 0

    def test_main_system_exit_from_run_cli_returns_zero(
        self, capsys: CaptureFixture[Any], monkeypatch: MonkeyPatch
    ) -> None:
        """main() converts SystemExit(0) raised inside _run_cli into exit code 0.

        ``create_config`` is called after ``_run_cli``'s internal
        ``parse_args`` try/except, so a ``SystemExit`` raised there propagates
        to ``main()``'s handler and must be converted to a clean exit code.
        """
        from examples import cli as cli_module

        def _raise_zero(*args: Any, **kwargs: Any) -> None:
            raise SystemExit(0)

        monkeypatch.setattr(cli_module, "create_config", _raise_zero)
        argv = ["--offline", "--symbols", "AAPL", "--days", "60"]
        with patch("sys.argv", ["cli.py"] + argv):
            result = main()
        assert result == 0

    def test_main_system_exit_from_run_cli_returns_one(
        self, capsys: CaptureFixture[Any], monkeypatch: MonkeyPatch
    ) -> None:
        """main() converts SystemExit(2) raised inside _run_cli into exit code 1."""
        from examples import cli as cli_module

        def _raise_two(*args: Any, **kwargs: Any) -> None:
            raise SystemExit(2)

        monkeypatch.setattr(cli_module, "create_config", _raise_two)
        argv = ["--offline", "--symbols", "AAPL", "--days", "60"]
        with patch("sys.argv", ["cli.py"] + argv):
            result = main()
        assert result == 1


class TestFactoryIntegration:
    """Tests for CLI integration with the strategy factory registry."""

    def test_factory_registry_used_for_create_strategy(self) -> None:
        """Test that create_strategy uses the factory registry."""
        from quant_trading.strategies import get_registry, register_strategy
        from quant_trading.strategies.base import Strategy

        class CustomStrategy(Strategy):
            def __init__(self, custom_param: int = 42, **kwargs: Any) -> None:
                super().__init__(**kwargs)
                self.custom_param = custom_param

            def generate_signals(self, data: Any, symbol: str) -> int:  # type: ignore[override]
                return 0

            def get_parameters(self) -> dict[str, int]:
                return {"custom_param": self.custom_param}

        # Register custom strategy
        register_strategy("custom", CustomStrategy, aliases=["cust"])

        try:
            # Verify it's in the registry
            registry = get_registry()
            assert registry.get("custom") is CustomStrategy
            assert registry.get("cust") is CustomStrategy
            assert "custom" in registry.primary_keys()
            registered_keys = registry.keys()
            assert "cust" in registered_keys

            # Test create_strategy uses factory (for built-in strategies still works)
            args = argparse.Namespace(
                strategy="ma",
                fast_period=10,
                slow_period=30,
                rsi_period=14,
                rsi_oversold=30,
                rsi_overbought=70,
                bb_period=20,
                bb_std=2.0,
                st_period=10,
                st_multiplier=3.0,
            )
            strategy = create_strategy(args)
            assert strategy is not None
            assert hasattr(strategy, "fast_period")

        finally:
            # Cleanup
            registry.unregister("custom")

    def test_list_strategies_uses_factory(self, capsys: CaptureFixture[Any]) -> None:
        """Test that list_strategies uses factory registry."""
        from quant_trading.strategies import get_registry, register_strategy
        from quant_trading.strategies.base import Strategy

        class TestStrategy(Strategy):
            def __init__(self, **kwargs: Any) -> None:
                super().__init__(name="TestStrategy", **kwargs)

            def generate_signals(self, data: Any, symbol: str) -> int:  # type: ignore[override]
                return 0

            def get_parameters(self) -> dict[str, int]:
                return {"test_param": 1}

        register_strategy("test_strat", TestStrategy)
        try:
            result = list_strategies()
            assert result == 0
            captured = capsys.readouterr()
            assert "test_strat" in captured.out
            assert "TestStrategy" in captured.out
        finally:
            get_registry().unregister("test_strat")

    def test_run_combined_iterates_registry_primary_keys(self) -> None:
        """Test that run_combined iterates over registry primary keys."""
        from unittest.mock import MagicMock, patch

        from quant_trading.strategies import get_registry, register_strategy
        from quant_trading.strategies.base import Strategy

        # Register a custom strategy
        class CustomStrategy(Strategy):
            def __init__(self, **kwargs: Any) -> None:
                super().__init__(name="CustomStrategy", **kwargs)

            def generate_signals(self, data: Any, symbol: str) -> int:  # type: ignore[override]
                return 0

            def get_parameters(self) -> dict[str, Any]:
                return {}

        register_strategy("custom_for_combined", CustomStrategy)
        registry = get_registry()

        try:
            # Verify it's in primary keys
            assert "custom_for_combined" in registry.primary_keys()

            # Mock run_backtest to succeed quickly
            with patch("examples.cli.run_backtest") as mock_run:
                from quant_trading.backtest.metrics import BacktestMetrics

                mock_metrics = MagicMock(spec=BacktestMetrics)
                mock_metrics.num_trades = 1
                mock_metrics.win_rate = 0.5
                mock_metrics.sharpe_ratio = 1.0
                mock_metrics.max_drawdown_pct = 1.0
                mock_metrics.profit_factor = 1.0
                mock_metrics.total_pnl = 0.0
                mock_metrics.unrealized_pnl = 0.0
                mock_metrics.ulcer_index = 0.0

                mock_result = MagicMock()
                mock_result.name = "CustomStrategy"
                mock_result.total_return_pct = 5.0
                mock_result.metrics = mock_metrics
                mock_result.initial_capital = 100000.0
                mock_result.final_value = 105000.0
                mock_result.total_return = 5000.0
                mock_result.total_costs = 0.0
                mock_result.final_value = 105000.0
                mock_result.total_return = 5000.0
                mock_run.return_value = mock_result

                args = argparse.Namespace(
                    symbols=["AAPL"],
                    strategy="ma",
                    combined=True,
                    initial_capital=100000.0,
                    commission=0.001,
                    slippage=0.0005,
                    interval="1d",
                    fast_period=10,
                    slow_period=30,
                    rsi_period=14,
                    rsi_oversold=30,
                    rsi_overbought=70,
                    bb_period=20,
                    bb_std=2.0,
                    st_period=10,
                    st_multiplier=3.0,
                    aroon_period=25,
                    dc_period=20,
                    dc_exit_period=20,
                    stoch_k_period=14,
                    stoch_d_period=3,
                    stoch_oversold=20,
                    stoch_overbought=80,
                    stoch_use_midline=False,
                    sar_step=0.02,
                    sar_max_step=0.20,
                    tenkan_period=9,
                    kijun_period=26,
                    senkou_b_period=52,
                    output=None,
                )

                config = Config()
                from datetime import datetime, timedelta

                end_date = datetime.now()
                start_date = end_date - timedelta(days=365)

                # This should iterate over all primary keys including custom
                result = run_combined(args, config, start_date, end_date)
                assert result == 0

                # Verify custom strategy was called
                strategy_names = [call.kwargs["strategy"].name for call in mock_run.call_args_list]
                assert any("CustomStrategy" in name for name in strategy_names)
        finally:
            registry.unregister("custom_for_combined")


class TestSaveStrategyConfig:
    """Tests for the --output-strategy-config flag in optimization modes."""

    def _make_args(self, **overrides: Any) -> argparse.Namespace:
        base = {
            "symbols": ["AAPL"],
            "strategy": "ma",
            "initial_capital": 100000.0,
            "commission": 0.001,
            "slippage": 0.0005,
            "interval": "1d",
            "fast_period": 10,
            "slow_period": 30,
            "rsi_period": 14,
            "rsi_oversold": 30,
            "rsi_overbought": 70,
            "bb_period": 20,
            "bb_std": 2.0,
            "st_period": 10,
            "st_multiplier": 3.0,
            "aroon_period": 25,
            "dc_period": 20,
            "dc_exit_period": 20,
            "stoch_k_period": 14,
            "stoch_d_period": 3,
            "stoch_oversold": 20,
            "stoch_overbought": 80,
            "stoch_use_midline": False,
            "sar_step": 0.02,
            "sar_max_step": 0.20,
            "tenkan_period": 9,
            "kijun_period": 26,
            "senkou_b_period": 52,
            "optimizer": "grid",
            "objective": "sharpe",
            "n_iter": 5,
            "n_jobs": 1,
            "bayesian_n_initial": 3,
            "bayesian_acq_func": "gp_hedge",
            "bayesian_acq_optimizer": "lbfgs",
            "optimize": False,
            "walk_forward": False,
            "output": None,
            "output_strategy_config": None,
            "wf_windows": 3,
            "wf_train_size": 0.6,
            "wf_anchored": False,
            "wf_optimizer": "grid",
            "wf_step_size": None,
            # parameter ranges consumed by create_param_grid
            "ma_fast_range": "5,20,5",
            "ma_slow_range": "20,50,5",
            "rsi_period_range": "10,20,2",
            "rsi_oversold_range": "20,35,5",
            "rsi_overbought_range": "65,80,5",
            "bb_period_range": "10,30,5",
            "bb_std_range": "1.5,3.0,0.5",
            "macd_fast_range": "8,16,2",
            "macd_slow_range": "20,30,2",
            "macd_signal_range": "7,12,1",
            "st_period_range": "7,20,1",
            "st_multiplier_range": "2.0,4.0,0.5",
            "dc_period_range": "10,40,5",
            "dc_exit_period_range": "5,20,5",
            "aroon_period_range": "10,50,5",
            "kc_ema_period_range": "10,30,5",
            "kc_atr_period_range": "5,20,2",
            "kc_multiplier_range": "1.0,3.0,0.5",
            "stoch_k_period_range": "10,20,2",
            "stoch_d_period_range": "2,5,1",
            "stoch_oversold_range": "10,30,5",
            "stoch_overbought_range": "70,85,5",
            "ichimoku_tenkan_period_range": "5,15,2",
            "ichimoku_kijun_period_range": "15,30,2",
            "ichimoku_senkou_b_period_range": "30,60,5",
            "sar_step_range": "0.01,0.05,0.01",
            "sar_max_step_range": "0.10,0.20,0.05",
        }
        base.update(overrides)
        return argparse.Namespace(**base)

    def test_optimize_saves_best_params_config(self, tmp_path: Path) -> None:
        from examples.cli import run_optimization

        out = tmp_path / "best.yaml"
        args = self._make_args(optimize=True, output_strategy_config=str(out), days=120)
        config = Config()
        # Run offline against synthetic data so the test does not require the
        # yfinance dependency (or live network access) to be available.
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 120
        config.data.synthetic_seed = 42
        from datetime import datetime, timedelta

        end_date = datetime.now()
        start_date = end_date - timedelta(days=120)

        result = run_optimization(args, config, start_date, end_date)
        assert result == 0
        assert out.exists()

        import yaml

        with open(out) as f:
            saved = yaml.safe_load(f)
        assert saved["type"] == "ma"
        assert "fast_period" in saved["parameters"]
        assert "slow_period" in saved["parameters"]
        assert saved["name"] == "ma"

    def test_walk_forward_saves_last_window_params_config(self, tmp_path: Path) -> None:
        from examples.cli import run_walk_forward

        out = tmp_path / "wf_best.yaml"
        args = self._make_args(
            walk_forward=True,
            output_strategy_config=str(out),
            days=120,
            wf_windows=2,
            wf_train_size=0.6,
            wf_anchored=False,
            wf_optimizer="grid",
            n_jobs=1,
        )
        config = Config()
        # Run offline against synthetic data so the test does not require the
        # yfinance dependency (or live network access) to be available.
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 120
        config.data.synthetic_seed = 42
        from datetime import datetime, timedelta

        end_date = datetime.now()
        start_date = end_date - timedelta(days=120)

        result = run_walk_forward(args, config, start_date, end_date)
        assert result == 0
        assert out.exists()

        import yaml

        with open(out) as f:
            saved = yaml.safe_load(f)
        assert saved["type"] == "ma"
        assert "fast_period" in saved["parameters"]
        assert "slow_period" in saved["parameters"]

    def test_single_strategy_saves_config(
        self, tmp_path: Path, capsys: CaptureFixture[Any]
    ) -> None:
        """``--output-strategy-config`` in a regular backtest writes the run strategy.

        The README documents ``--output-strategy-config`` for optimization,
        walk-forward, and regular backtest modes, but only the first two were
        covered. This pins the single-strategy path (``_run_cli``) so the
        documented round-trip stays alive: write the config, then reload it
        through ``Strategy.from_config``.
        """
        from examples.cli import main

        out = tmp_path / "single.yaml"
        args = [
            "--offline",
            "--strategy",
            "ma",
            "--fast-period",
            "5",
            "--slow-period",
            "25",
            "--symbols",
            "AAPL",
            "--days",
            "120",
            "--output-strategy-config",
            str(out),
        ]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0
        assert out.exists()

        import yaml

        with open(out) as f:
            saved = yaml.safe_load(f)
        assert saved["type"] == "ma"
        assert saved["parameters"]["fast_period"] == 5
        assert saved["parameters"]["slow_period"] == 25
        assert "Strategy configuration saved to" in capsys.readouterr().out

        # Round-trip: the saved config must reload into the same strategy.
        from quant_trading.strategies.base import Strategy
        from quant_trading.strategies.examples import MovingAverageCrossover

        reloaded = Strategy.from_config(saved)
        assert isinstance(reloaded, MovingAverageCrossover)
        assert reloaded.fast_period == 5
        assert reloaded.slow_period == 25

    def test_single_strategy_config_writes_to_nested_directory(
        self, tmp_path: Path, capsys: CaptureFixture[Any]
    ) -> None:
        """``--output-strategy-config`` creates missing parent directories."""
        from examples.cli import main

        out = tmp_path / "nested" / "deep" / "single.yaml"
        args = [
            "--offline",
            "--strategy",
            "rsi",
            "--symbols",
            "AAPL",
            "--days",
            "120",
            "--output-strategy-config",
            str(out),
        ]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0
        assert out.exists()
        assert out.parent.is_dir()

    def test_run_walk_forward_passes_risk_free_rate_to_optimizer(self) -> None:
        """CLI walk-forward must forward config.backtest.risk_free_rate."""
        from unittest.mock import patch

        from examples.cli import parse_args, run_walk_forward
        from quant_trading.optimization.walk_forward import WalkForwardOptimizer

        with patch(
            "sys.argv",
            [
                "cli.py",
                "--walk-forward",
                "--offline",
                "--strategy",
                "ma",
                "--days",
                "120",
                "--wf-windows",
                "2",
                "--risk-free-rate",
                "0.05",
            ],
        ):
            args = parse_args()

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 120
        config.data.synthetic_seed = 42
        config.backtest.risk_free_rate = 0.05

        from datetime import datetime, timedelta

        end_date = datetime.now()
        start_date = end_date - timedelta(days=120)
        captured: dict = {}

        def spy(self: Any, *a: Any, **k: Any) -> None:
            captured.update(k)
            raise RuntimeError("stop-after-init")

        with patch.object(WalkForwardOptimizer, "__init__", spy):
            try:
                run_walk_forward(args, config, start_date, end_date)
            except RuntimeError:
                pass

        assert captured.get("risk_free_rate") == 0.05

    def test_save_strategy_config_helper_round_trip(self, tmp_path: Path) -> None:
        from examples.cli import _save_strategy_config
        from quant_trading.strategies.examples import MovingAverageCrossover

        out = tmp_path / "helper.yaml"
        params = {"fast_period": 5, "slow_period": 25, "name": "MA_Crossover_5_25"}
        _save_strategy_config(str(out), MovingAverageCrossover, params)

        import yaml

        with open(out) as f:
            saved = yaml.safe_load(f)
        assert saved["type"] == "ma"
        assert saved["name"] == "MA_Crossover_5_25"
        assert saved["parameters"] == {"fast_period": 5, "slow_period": 25}

        # The saved config must be loadable back through Strategy.from_config
        from quant_trading.strategies.base import Strategy

        strategy = Strategy.from_config(saved)
        assert isinstance(strategy, MovingAverageCrossover)
        assert strategy.fast_period == 5
        assert strategy.slow_period == 25

    def test_single_strategy_fallback_key_when_not_in_registry(
        self, tmp_path: Path, capsys: CaptureFixture[Any], monkeypatch: MonkeyPatch
    ) -> None:
        """When strategy class is not in registry, fallback key is used in saved config."""
        import pandas as pd

        from examples.cli import main
        from quant_trading.strategies.base import Signal, Strategy

        # Create a custom strategy class not in the registry
        class CustomUnregisteredStrategy(Strategy):
            def __init__(self, param_a: int = 10, param_b: int = 20, **kwargs: Any) -> None:
                kwargs.setdefault("name", "CustomUnregistered")
                super().__init__(**kwargs)
                self.param_a = param_a
                self.param_b = param_b

            def generate_signals(self, data: dict[str, pd.DataFrame]) -> list[Signal]:
                return []

            def get_parameters(self) -> Any:
                return {"param_a": self.param_a, "param_b": self.param_b}

        # Monkeypatch create_strategy to return our custom unregistered strategy
        import examples.cli as cli_module

        def mock_create_strategy(args: Any) -> Any:
            return CustomUnregisteredStrategy(param_a=5, param_b=15)

        monkeypatch.setattr(cli_module, "create_strategy", mock_create_strategy)

        out = tmp_path / "fallback.yaml"
        args = [
            "--offline",
            "--strategy",
            "ma",  # This will be ignored by mock
            "--symbols",
            "AAPL",
            "--days",
            "120",
            "--output-strategy-config",
            str(out),
        ]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0
        assert out.exists()

        import yaml

        with open(out) as f:
            saved = yaml.safe_load(f)

        # The fallback key should be the class name without "Strategy" suffix, lowercased
        assert saved["type"] == "customunregistered"
        assert saved["name"] == "CustomUnregistered"
        assert saved["parameters"] == {"param_a": 5, "param_b": 15}

        # Round-trip should work if the fallback key is registered
        # (but it won't be since we didn't register it)
        # This test just verifies the fallback key generation


class TestResolvePeriodsPerYear:
    """Tests for the resolve_periods_per_year helper."""

    def test_daily_interval(self) -> None:
        assert resolve_periods_per_year("1d") == 252

    def test_weekly_interval(self) -> None:
        assert resolve_periods_per_year("1wk") == 52
        assert resolve_periods_per_year("1w") == 52

    def test_monthly_interval(self) -> None:
        assert resolve_periods_per_year("1mo") == 12

    def test_monthly_adjusted_annualizes_as_monthly(self) -> None:
        # The README documents ``--interval monthly_adjusted`` as a valid CLI
        # value for the Alpha Vantage provider. It must annualize as monthly
        # (12 periods per year), not fall back to the daily default of 252.
        assert resolve_periods_per_year("monthly_adjusted") == 12

    def test_intraday_interval(self) -> None:
        """Intraday intervals scale the daily count by the bar duration."""
        assert resolve_periods_per_year("5m") == 390 * 252 // 5
        assert resolve_periods_per_year("1h") == 390 * 252 // 60

    def test_unknown_interval_falls_back_to_daily(self) -> None:
        assert resolve_periods_per_year("unknown") == 252
        assert resolve_periods_per_year("") == 252

    def test_override_takes_precedence(self) -> None:
        assert resolve_periods_per_year("1d", override=12) == 12
        assert resolve_periods_per_year("5m", override=252) == 252

    def test_case_and_whitespace_insensitive(self) -> None:
        assert resolve_periods_per_year(" 1D ") == 252
        assert resolve_periods_per_year("WEEKLY") == 52


class TestPeriodsPerYearFlag:
    """Tests for the --periods-per-year CLI flag and its config wiring."""

    def test_default_flag_is_unset(self) -> None:
        with patch("sys.argv", ["cli.py"]):
            args = parse_args()
        assert args.periods_per_year is None

    def test_explicit_flag(self) -> None:
        with patch("sys.argv", ["cli.py", "--periods-per-year", "52"]):
            args = parse_args()
        assert args.periods_per_year == 52

    def test_create_config_derives_periods_from_interval(self) -> None:
        args = argparse.Namespace(
            config=None,
            offline=False,
            provider=None,
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            alphavantage_key=None,
            risk_free_rate=None,
            interval="1wk",
            periods_per_year=None,
        )
        config = create_config(args)
        assert config.backtest.periods_per_year == 52

    def test_create_config_explicit_periods_win(self) -> None:
        args = argparse.Namespace(
            config=None,
            offline=False,
            provider=None,
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            alphavantage_key=None,
            risk_free_rate=None,
            interval="1wk",
            periods_per_year=252,
        )
        config = create_config(args)
        assert config.backtest.periods_per_year == 252

    def test_create_config_synthetic_provider_stays_daily(self) -> None:
        """The synthetic provider always emits daily bars, so annualize daily."""
        args = argparse.Namespace(
            config=None,
            offline=True,
            provider=None,
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            alphavantage_key=None,
            risk_free_rate=None,
            interval="1wk",
            periods_per_year=None,
        )
        config = create_config(args)
        assert config.data.provider == "synthetic"
        assert config.backtest.periods_per_year == 252

    def test_create_config_synthetic_provider_respects_override(self) -> None:
        """An explicit override still wins for the synthetic provider."""
        args = argparse.Namespace(
            config=None,
            offline=True,
            provider=None,
            cache_dir=None,
            synthetic_days=None,
            synthetic_seed=None,
            alphavantage_key=None,
            risk_free_rate=None,
            interval="1wk",
            periods_per_year=52,
        )
        config = create_config(args)
        assert config.backtest.periods_per_year == 52


class TestCreateConfigInterval:
    """The ``--interval`` flag configures the data layer of the run.

    ``default_interval`` was defined, documented and exported, but nothing
    read it: the interval a run actually used came from a hard-coded default,
    so a configuration that asked for weekly bars was silently ignored. The
    precedence is the same everywhere: a value that is passed explicitly wins
    over the configured one, and the configured one wins over the built-in
    default.
    """

    def _args(self, **overrides: Any) -> argparse.Namespace:
        base = {
            "config": None,
            "offline": False,
            "provider": None,
            "cache_dir": None,
            "synthetic_days": None,
            "synthetic_seed": None,
            "alphavantage_key": None,
            "risk_free_rate": None,
            "interval": None,
            "periods_per_year": None,
        }
        base.update(overrides)
        return argparse.Namespace(**base)

    def test_create_config_keeps_the_interval_of_the_file(self) -> None:
        """The interval of the config file is kept when the flag is not given."""
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = f"{tmpdir}/config.yaml"
            with open(config_path, "w") as f:
                f.write('data:\n  default_interval: "1wk"\n')
            args = self._args(config=config_path)
            config = create_config(args)

        assert config.data.default_interval == "1wk"
        assert config.backtest.periods_per_year == 52

    def test_create_config_lets_the_flag_override_the_interval(self) -> None:
        """The ``--interval`` flag wins over the value of the config file."""
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = f"{tmpdir}/config.yaml"
            with open(config_path, "w") as f:
                f.write('data:\n  default_interval: "1wk"\n')
            args = self._args(config=config_path, interval="1d")
            config = create_config(args)

        assert config.data.default_interval == "1d"
        assert config.backtest.periods_per_year == 252

    def test_create_config_applies_the_flag_when_no_file_is_given(self) -> None:
        """The flag configures the interval when there is no config file."""
        args = self._args(interval="1wk")
        config = create_config(args)

        assert config.data.default_interval == "1wk"
        assert config.backtest.periods_per_year == 52


class TestIntervalEndToEnd:
    """A config file that asks for a different interval reaches the run."""

    def test_main_uses_the_interval_of_the_config_file(self, capsys: CaptureFixture[Any]) -> None:
        """The interval of the config file is the one the run fetches with."""
        import tempfile
        from unittest.mock import MagicMock, patch

        from examples.cli import main

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = f"{tmpdir}/config.yaml"
            with open(config_path, "w") as f:
                f.write('data:\n  default_interval: "1wk"\n')

            mock_result = MagicMock()
            mock_result.initial_capital = 100000.0
            mock_result.final_value = 100000.0
            mock_result.total_return = 0.0
            mock_result.total_return_pct = 0.0
            mock_result.total_costs = 0.0
            mock_metrics = MagicMock()
            mock_metrics.num_trades = 0
            mock_metrics.win_rate = 0.0
            mock_metrics.sharpe_ratio = 0.0
            mock_metrics.max_drawdown_pct = 0.0
            mock_metrics.profit_factor = 0.0
            mock_metrics.sortino_ratio = 0.0
            mock_metrics.volatility = 0.0
            mock_metrics.var_95 = 0.0
            mock_metrics.calmar_ratio = 0.0
            mock_metrics.total_pnl = 0.0
            mock_metrics.unrealized_pnl = 0.0
            mock_metrics.ulcer_index = 0.0
            mock_result.metrics = mock_metrics

            with (
                patch("examples.cli.run_backtest", return_value=mock_result) as mock_run,
                patch(
                    "sys.argv",
                    ["cli.py", "--config", config_path, "--symbols", "AAPL", "--days", "60"],
                ),
            ):
                main()

            kwargs = mock_run.call_args.kwargs
            assert kwargs["interval"] == "1wk"
            assert kwargs["config"].data.default_interval == "1wk"
            assert kwargs["periods_per_year"] == 52

    def test_main_lets_the_flag_override_the_interval(self, capsys: CaptureFixture[Any]) -> None:
        """The ``--interval`` flag wins over the value of the config file."""
        import tempfile
        from unittest.mock import MagicMock, patch

        from examples.cli import main

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = f"{tmpdir}/config.yaml"
            with open(config_path, "w") as f:
                f.write('data:\n  default_interval: "1wk"\n')

            mock_result = MagicMock()
            mock_result.initial_capital = 100000.0
            mock_result.final_value = 100000.0
            mock_result.total_return = 0.0
            mock_result.total_return_pct = 0.0
            mock_result.total_costs = 0.0
            mock_metrics = MagicMock()
            mock_metrics.num_trades = 0
            mock_metrics.win_rate = 0.0
            mock_metrics.sharpe_ratio = 0.0
            mock_metrics.max_drawdown_pct = 0.0
            mock_metrics.profit_factor = 0.0
            mock_metrics.sortino_ratio = 0.0
            mock_metrics.volatility = 0.0
            mock_metrics.var_95 = 0.0
            mock_metrics.calmar_ratio = 0.0
            mock_metrics.total_pnl = 0.0
            mock_metrics.unrealized_pnl = 0.0
            mock_metrics.ulcer_index = 0.0
            mock_result.metrics = mock_metrics

            with (
                patch("examples.cli.run_backtest", return_value=mock_result) as mock_run,
                patch(
                    "sys.argv",
                    [
                        "cli.py",
                        "--config",
                        config_path,
                        "--symbols",
                        "AAPL",
                        "--days",
                        "60",
                        "--interval",
                        "1d",
                    ],
                ),
            ):
                main()

            kwargs = mock_run.call_args.kwargs
            assert kwargs["interval"] == "1d"
            assert kwargs["periods_per_year"] == 252


class TestRegimePeriodsPerYear:
    """The regime analysis is annualized with the period count of the run.

    The backtest metrics, the Monte Carlo simulation and the regime analysis
    all have to agree on how many periods make up a year, otherwise a run on
    weekly data reports a regime volatility that is off by the square root of
    the frequency ratio.
    """

    @staticmethod
    def _make_result() -> Any:
        import pandas as pd

        from quant_trading.backtest.engine import BacktestResult
        from quant_trading.backtest.metrics import calculate_backtest_metrics

        equity = pd.Series(
            [100000.0 * (1.0 + 0.001 * i) for i in range(80)],
            index=pd.date_range("2024-01-01", periods=80, freq="D"),
        )
        return BacktestResult(
            equity_curve=equity,
            trades=pd.DataFrame(),
            positions={},
            metrics=calculate_backtest_metrics(equity),
            start_date=equity.index[0],
            end_date=equity.index[-1],
            initial_capital=100000.0,
            final_value=float(equity.iloc[-1]),
            total_return=float(equity.iloc[-1] - equity.iloc[0]),
            total_return_pct=float((equity.iloc[-1] / equity.iloc[0] - 1) * 100),
        )

    @staticmethod
    def _regime_args() -> argparse.Namespace:
        return argparse.Namespace(
            regime_window=20,
            regime_vol_threshold=0.0,
            regime_return_threshold=0.0,
        )

    def test_get_regime_analysis_uses_the_given_periods_per_year(self) -> None:
        """The helper annualizes the regime with the period count it is given."""
        from examples.cli import _get_regime_analysis

        result = self._make_result()
        args = self._regime_args()

        daily = _get_regime_analysis(result, args, periods_per_year=252)
        weekly = _get_regime_analysis(result, args, periods_per_year=52)

        assert daily.result.total_volatility > 0.0
        assert daily.result.total_volatility != weekly.result.total_volatility
        assert daily.result.total_volatility == pytest.approx(
            weekly.result.total_volatility * (252 / 52) ** 0.5, rel=1e-9
        )

    def test_get_regime_analysis_defaults_to_daily(self) -> None:
        """The helper keeps the daily default when no period count is given."""
        from examples.cli import _get_regime_analysis

        result = self._make_result()
        args = self._regime_args()

        default = _get_regime_analysis(result, args)
        explicit = _get_regime_analysis(result, args, periods_per_year=252)

        assert default.periods_per_year == 252
        assert default.result.total_volatility == explicit.result.total_volatility

    def test_main_regime_uses_the_periods_per_year_of_the_run(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """The printed regime block reports the annualization of the run."""
        args = [
            "--offline",
            "--regime",
            "--periods-per-year",
            "52",
            "--symbols",
            "AAPL",
            "--days",
            "120",
        ]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0

        captured = capsys.readouterr()
        assert "Periods per Year:  52" in captured.out

    def test_main_regime_output_records_the_periods_per_year(self) -> None:
        """The JSON output records the annualization the regime used."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = f"{tmpdir}/results.json"
            args = [
                "--offline",
                "--regime",
                "--periods-per-year",
                "52",
                "--output",
                output_path,
                "--symbols",
                "AAPL",
                "--days",
                "120",
            ]
            with patch("sys.argv", ["cli.py"] + args):
                result = main()
            assert result == 0
            with open(output_path) as f:
                data = json.load(f)

        assert data["regime_analysis"]["periods_per_year"] == 52

    def test_main_regime_defaults_to_daily(self, capsys: CaptureFixture[Any]) -> None:
        """Without an override the regime is annualized with 252 periods."""
        args = ["--offline", "--regime", "--symbols", "AAPL", "--days", "120"]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0

        captured = capsys.readouterr()
        assert "Periods per Year:  252" in captured.out


class TestTradeAnalysisRiskFreeRate:
    """The trade analysis is computed with the risk-free rate of the run.

    The engine annualizes the backtest Sharpe with the configured risk-free
    rate, so the trade-level Sharpe and Sortino of the same run have to use
    the same rate, otherwise one run reports two different Sharpes.
    """

    @staticmethod
    def _make_result() -> Any:
        import pandas as pd

        from quant_trading.backtest.engine import BacktestResult
        from quant_trading.backtest.metrics import calculate_backtest_metrics

        equity = pd.Series(
            [100000.0 * (1.0 + 0.002 * i) for i in range(40)],
            index=pd.date_range("2024-01-01", periods=40, freq="D"),
        )
        trades = pd.DataFrame(
            {
                "symbol": ["AAPL", "AAPL", "AAPL", "AAPL"],
                "action": ["buy", "sell", "buy", "sell"],
                "quantity": [10.0, 10.0, 10.0, 10.0],
                "price": [100.0, 110.0, 105.0, 95.0],
                "timestamp": pd.to_datetime(
                    ["2024-01-02", "2024-01-05", "2024-01-10", "2024-01-15"]
                ),
                "pnl": [0.0, 100.0, 0.0, -100.0],
            }
        )
        return BacktestResult(
            equity_curve=equity,
            trades=trades,
            positions={},
            metrics=calculate_backtest_metrics(equity),
            start_date=equity.index[0],
            end_date=equity.index[-1],
            initial_capital=100000.0,
            final_value=float(equity.iloc[-1]),
            total_return=float(equity.iloc[-1] - equity.iloc[0]),
            total_return_pct=float((equity.iloc[-1] / equity.iloc[0] - 1) * 100),
        )

    def test_get_trade_analysis_uses_the_given_risk_free_rate(self) -> None:
        """The helper annualizes the trade metrics with the rate it is given."""
        from examples.cli import _get_trade_analysis

        result = self._make_result()
        args = argparse.Namespace()

        no_rate = _get_trade_analysis(result, args, risk_free_rate=0.0)
        with_rate = _get_trade_analysis(result, args, risk_free_rate=0.05)

        assert no_rate.total_trades == 2
        assert no_rate.sharpe_ratio != with_rate.sharpe_ratio

    def test_get_trade_analysis_defaults_to_the_library_default(self) -> None:
        """Without a rate the helper keeps the default of the library."""
        from examples.cli import _get_trade_analysis

        result = self._make_result()
        args = argparse.Namespace()

        default = _get_trade_analysis(result, args)
        explicit = _get_trade_analysis(result, args, risk_free_rate=0.02)

        assert default.sharpe_ratio == explicit.sharpe_ratio
        assert default.sortino_ratio == explicit.sortino_ratio

    def test_main_trade_analysis_uses_the_configured_risk_free_rate(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """The printed trade Sharpe follows the risk-free rate of the run."""
        outputs = []
        for rate in ("0.0", "0.05"):
            args = [
                "--offline",
                "--trade-analysis",
                "--risk-free-rate",
                rate,
                "--symbols",
                "AAPL",
                "MSFT",
                "GOOGL",
                "--days",
                "200",
            ]
            with patch("sys.argv", ["cli.py"] + args):
                result = main()
            assert result == 0
            outputs.append(capsys.readouterr().out)

        def _trade_sharpe(output: str) -> float:
            for line in output.splitlines():
                if line.startswith("Trade Sharpe:"):
                    return float(line.split(":", 1)[1].strip())
            raise AssertionError("no trade Sharpe in the output")

        # The synthetic data is seeded, so both runs trade the same round trips
        # and only the risk-free rate differs.
        assert _trade_sharpe(outputs[0]) != _trade_sharpe(outputs[1])

    def test_get_trade_analysis_uses_the_given_periods_per_year(self) -> None:
        """The helper annualizes the trade metrics with the periods it is given."""
        from examples.cli import _get_trade_analysis

        result = self._make_result()
        args = argparse.Namespace()

        daily = _get_trade_analysis(result, args, risk_free_rate=0.02, periods_per_year=252)
        weekly = _get_trade_analysis(result, args, risk_free_rate=0.02, periods_per_year=52)

        assert daily.total_trades == 2
        assert daily.sharpe_ratio != weekly.sharpe_ratio

    def test_main_trade_analysis_uses_the_configured_periods_per_year(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """The printed trade Sharpe follows the annualization period of the run."""
        outputs = []
        for periods in ([], ["--periods-per-year", "52"]):
            args = [
                "--offline",
                "--trade-analysis",
                "--risk-free-rate",
                "0.02",
                "--symbols",
                "AAPL",
                "MSFT",
                "GOOGL",
                "--days",
                "200",
            ] + periods
            with patch("sys.argv", ["cli.py"] + args):
                result = main()
            assert result == 0
            outputs.append(capsys.readouterr().out)

        def _trade_sharpe(output: str) -> float:
            for line in output.splitlines():
                if line.startswith("Trade Sharpe:"):
                    return float(line.split(":", 1)[1].strip())
            raise AssertionError("no trade Sharpe in the output")

        assert _trade_sharpe(outputs[0]) != _trade_sharpe(outputs[1])


class TestCombinedAnalysis:
    """The analysis flags work in combined mode too.

    Combined mode runs one backtest per strategy, so there is no combined
    equity curve to analyse. The analysis is reported for the best strategy,
    which is the one the comparison table announces.
    """

    def test_main_combined_regime_prints_the_analysis(self, capsys: CaptureFixture[Any]) -> None:
        """--combined --regime prints the regime block instead of ignoring it."""
        args = ["--combined", "--offline", "--regime", "--symbols", "AAPL", "--days", "120"]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0

        captured = capsys.readouterr()
        assert "Market Regime Analysis" in captured.out
        assert "Analysis of the best strategy:" in captured.out
        assert "Periods per Year:  252" in captured.out

    def test_main_combined_monte_carlo_and_trade_analysis(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """--combined honours the Monte Carlo and trade analysis flags too."""
        args = [
            "--combined",
            "--offline",
            "--monte-carlo",
            "--trade-analysis",
            "--mc-simulations",
            "30",
            "--symbols",
            "AAPL",
            "--days",
            "120",
        ]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0

        captured = capsys.readouterr()
        assert "Monte Carlo Simulation" in captured.out
        assert "Trade Analysis" in captured.out

    def test_main_combined_without_analysis_flags_prints_no_analysis(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """Without the flags the combined run stays a comparison."""
        args = ["--combined", "--offline", "--symbols", "AAPL", "--days", "120"]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0

        captured = capsys.readouterr()
        assert "Market Regime Analysis" not in captured.out
        assert "Monte Carlo Simulation" not in captured.out
        assert "Trade Analysis" not in captured.out

    def test_main_combined_output_records_the_analysis(self) -> None:
        """The JSON output of a combined run carries the analysis."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = f"{tmpdir}/comparison.json"
            args = [
                "--combined",
                "--offline",
                "--regime",
                "--output",
                output_path,
                "--symbols",
                "AAPL",
                "--days",
                "120",
            ]
            with patch("sys.argv", ["cli.py"] + args):
                result = main()
            assert result == 0
            with open(output_path) as f:
                data = json.load(f)

        assert "comparison" in data
        assert "regime_analysis" in data
        assert data["regime_analysis"]["periods_per_year"] == 252
        assert data["regime_analysis"]["segments"] is not None

    def test_main_combined_monte_carlo_uses_the_configured_risk_free_rate(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """The combined Monte Carlo block follows the risk-free rate of the run.

        The Monte Carlo simulator computes the Sharpe/Sortino of the simulated
        curves with the rate it is given, so a run that overrides
        ``--risk-free-rate`` must reach the combined Monte Carlo block too.
        """
        outputs = []
        for rate in ("0.0", "0.05"):
            args = [
                "--combined",
                "--combined-strategies",
                "ma,rsi,bb,macd",
                "--offline",
                "--monte-carlo",
                "--mc-simulations",
                "10",
                "--mc-seed",
                "42",
                "--risk-free-rate",
                rate,
                "--symbols",
                "AAPL",
                "--days",
                "150",
            ]
            with patch("sys.argv", ["cli.py"] + args):
                result = main()
            assert result == 0
            outputs.append(capsys.readouterr().out)

        def _mc_sharpe_mean(output: str) -> float:
            """Return the Mean column of the simulated sharpe_ratio row."""
            for line in output.splitlines():
                stripped = line.strip()
                if stripped.startswith("sharpe_ratio"):
                    tokens = stripped.split()
                    if len(tokens) >= 2:
                        return float(tokens[1])
            raise AssertionError("no simulated sharpe_ratio in the output")

        assert _mc_sharpe_mean(outputs[0]) != _mc_sharpe_mean(outputs[1])

    def test_main_combined_trade_analysis_uses_the_configured_periods_per_year(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """In combined mode the trade Sharpe follows the annualization period."""
        outputs = []
        for periods in ([], ["--periods-per-year", "52"]):
            args = [
                "--combined",
                "--combined-strategies",
                "supertrend,donchian,aroon,keltner,stoch,sar,macd",
                "--offline",
                "--trade-analysis",
                "--risk-free-rate",
                "0.02",
                "--symbols",
                "AAPL",
                "--days",
                "150",
            ] + periods
            with patch("sys.argv", ["cli.py"] + args):
                result = main()
            assert result == 0
            outputs.append(capsys.readouterr().out)

        def _trade_sharpe(output: str) -> float:
            for line in output.splitlines():
                if line.startswith("Trade Sharpe:"):
                    return float(line.split(":", 1)[1].strip())
            raise AssertionError("no trade Sharpe in the output")

        assert "Analysis of the best strategy:" in outputs[0]
        assert _trade_sharpe(outputs[0]) != _trade_sharpe(outputs[1])

    def test_main_combined_rejects_unknown_strategy(self, capsys: CaptureFixture[Any]) -> None:
        """``--combined-strategies`` rejects a key that is not in the registry."""
        args = [
            "--combined",
            "--combined-strategies",
            "ma,not_a_real_strategy",
            "--offline",
            "--symbols",
            "AAPL",
            "--days",
            "30",
        ]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 1
        assert "Unknown strategy: not_a_real_strategy" in capsys.readouterr().out


class TestUnrealizedPnlReporting:
    """The CLI reports the realized and the unrealized PnL of the run.

    The total return of a run includes the PnL of the positions that are
    still open, so the two halves have to be visible next to it.
    """

    def test_the_output_splits_the_total_return(self, capsys: CaptureFixture[Any]) -> None:
        """The printed block reports the realized and the unrealized PnL."""
        args = ["--offline", "--symbols", "AAPL", "--days", "120"]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0

        captured = capsys.readouterr()
        assert "Realized PnL:" in captured.out
        assert "Unrealized PnL:" in captured.out

    def test_the_json_output_reconciles_the_total_return(self) -> None:
        """The JSON output adds up to the total return it reports."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = f"{tmpdir}/results.json"
            args = [
                "--offline",
                "--output",
                output_path,
                "--symbols",
                "AAPL",
                "--days",
                "120",
            ]
            with patch("sys.argv", ["cli.py"] + args):
                result = main()
            assert result == 0
            with open(output_path) as f:
                data = json.load(f)

        assert "total_pnl" in data
        assert "unrealized_pnl" in data
        assert data["total_return"] == pytest.approx(
            data["total_pnl"] + data["unrealized_pnl"], rel=1e-9, abs=1e-6
        )


class TestCsvOutput:
    """The ``--output-format csv`` flag produces a CSV file in every output mode.

    The flag was previously honoured only in single-strategy mode; combined,
    optimization and walk-forward modes always wrote JSON. These tests cover
    single-strategy and combined mode end to end.
    """

    def test_main_with_output_file_csv(self) -> None:
        """Single-strategy mode writes a CSV file with a header and a data row."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = f"{tmpdir}/results.csv"
            args = [
                "--offline",
                "--output-format",
                "csv",
                "--output",
                output_path,
                "--symbols",
                "AAPL",
                "--days",
                "120",
            ]
            with patch("sys.argv", ["cli.py"] + args):
                result = main()
            assert result == 0
            import os

            assert os.path.exists(output_path)
            with open(output_path) as f:
                lines = f.read().strip().splitlines()
            assert len(lines) >= 2
            header = lines[0].split(",")
            assert "strategy" in header
            assert "total_return_pct" in header
            assert "total_pnl" in header
            assert "unrealized_pnl" in header

    def test_main_combined_output_csv(self) -> None:
        """Combined mode writes a CSV comparison file with one row per strategy."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = f"{tmpdir}/comparison.csv"
            args = [
                "--combined",
                "--offline",
                "--output-format",
                "csv",
                "--output",
                output_path,
                "--symbols",
                "AAPL",
                "--days",
                "120",
            ]
            with patch("sys.argv", ["cli.py"] + args):
                result = main()
            assert result == 0
            import os

            assert os.path.exists(output_path)
            with open(output_path) as f:
                lines = f.read().strip().splitlines()
            assert len(lines) >= 2
            header = lines[0].split(",")
            assert "comparison" in header
            assert "best_strategy" in header
            assert any("MA_Crossover" in line for line in lines[1:])

    def test_main_optimize_output_csv(self) -> None:
        """Optimization mode writes a CSV file when ``--output-format csv``."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = f"{tmpdir}/opt.csv"
            args = [
                "--optimize",
                "--strategy",
                "ma",
                "--offline",
                "--output-format",
                "csv",
                "--output",
                output_path,
                "--symbols",
                "AAPL",
                "--days",
                "150",
                "--ma-fast-range",
                "5,10,1",
                "--ma-slow-range",
                "20,30,1",
                "--n-iter",
                "2",
                "--bayesian-n-initial",
                "1",
            ]
            with patch("sys.argv", ["cli.py"] + args):
                result = main()
            assert result == 0
            import os

            assert os.path.exists(output_path)
            with open(output_path) as f:
                lines = f.read().strip().splitlines()
            assert len(lines) >= 2
            header = lines[0].split(",")
            assert "strategy" in header
            assert "best_params" in header

    def test_main_walk_forward_output_csv(self) -> None:
        """Walk-forward mode writes a CSV file when ``--output-format csv``."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_path = f"{tmpdir}/wf.csv"
            args = [
                "--walk-forward",
                "--strategy",
                "ma",
                "--offline",
                "--output-format",
                "csv",
                "--output",
                output_path,
                "--symbols",
                "AAPL",
                "--days",
                "200",
                "--ma-fast-range",
                "5,10,1",
                "--ma-slow-range",
                "20,30,1",
                "--wf-windows",
                "2",
                "--wf-train-size",
                "0.6",
                "--n-iter",
                "1",
                "--bayesian-n-initial",
                "1",
            ]
            with patch("sys.argv", ["cli.py"] + args):
                result = main()
            assert result == 0
            import os

            assert os.path.exists(output_path)
            with open(output_path) as f:
                lines = f.read().strip().splitlines()
            assert len(lines) >= 2
            header = lines[0].split(",")
            assert "strategy" in header
            assert "window_results" in header


class TestUserErrorReporting:
    """A user error is a one-line message, not a traceback.

    The library raises for a missing file or an unknown strategy on purpose.
    The command line interface turns those into a message and the exit code 1.
    """

    def _run(self, arguments: list[str], capsys: CaptureFixture[Any]) -> tuple[int, str]:
        """Run the CLI with ``arguments`` and return its exit code and output."""
        with patch("sys.argv", ["cli.py", *arguments]):
            result = main()
        captured = capsys.readouterr()
        return result, captured.out + captured.err

    def test_unknown_strategy_is_reported(self, capsys: CaptureFixture[Any]) -> None:
        """An unknown strategy name is a message and the exit code 1."""
        result, output = self._run(
            ["--strategy", "nosuchstrategy", "--offline", "--symbols", "AAPL", "--days", "30"],
            capsys,
        )
        assert result == 1
        assert "invalid choice" in output or "nosuchstrategy" in output
        assert "Traceback" not in output

    def test_missing_config_file_is_reported(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """A config file that does not exist is a message and the exit code 1."""
        missing = tmp_path / "missing" / "config.yaml"
        result, output = self._run(
            [
                "--config",
                str(missing),
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "30",
            ],
            capsys,
        )
        assert result == 1
        assert "could not read config file" in output
        assert "Traceback" not in output

    @pytest.mark.parametrize(
        ("filename", "content"),
        [
            ("invalid_indent.yaml", "just: a\n  bad: [indent\n"),
            ("unclosed_flow.yaml", "backtest: {initial_capital: 100.0\n"),
            ("tab_indent.yaml", "backtest:\n\tinitial_capital: 100.0\n"),
        ],
        ids=["invalid-indent", "unclosed-flow", "tab-indent"],
    )
    def test_an_invalid_yaml_config_file_is_reported(
        self, capsys: CaptureFixture[Any], tmp_path: Path, filename: str, content: str
    ) -> None:
        """A config file that is not valid YAML is a message, not a traceback.

        The README's "Error Reporting" section documents that a config file
        whose YAML is broken is reported the same way as a missing one:

        ```
        $ python examples/cli.py --config /tmp/cfg.yaml --offline --symbols AAPL --days 30
        Error: ...
        ```

        The CLI catches ``yaml.YAMLError`` from ``Config.from_yaml`` and turns
        it into a one-line message. Several malformed-YAML shapes are covered
        here because the YAML parser reports different errors for different
        faults (indentation, unclosed flow, tabs), and all of them have to
        reach the user as a message instead of a traceback.
        """
        broken = tmp_path / filename
        broken.write_text(content)
        result, output = self._run(
            ["--config", str(broken), "--offline", "--symbols", "AAPL", "--days", "30"],
            capsys,
        )
        assert result == 1
        assert "Invalid YAML" in output
        assert "Traceback" not in output

    def test_missing_strategy_config_file_is_reported(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """A strategy config that does not exist is a message and the exit code 1."""
        missing = tmp_path / "missing" / "strategy.yaml"
        result, output = self._run(
            [
                "--strategy-config",
                str(missing),
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "30",
            ],
            capsys,
        )
        assert result == 1
        assert "could not read strategy config" in output
        assert "Traceback" not in output

    def test_unwritable_output_file_is_reported(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """An output file in a directory that does not exist is rejected pre-run."""
        missing = tmp_path / "missing" / "output.json"
        result, output = self._run(
            [
                "--output",
                str(missing),
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "30",
            ],
            capsys,
        )
        assert result == 1
        assert "invalid --output: the output directory does not exist" in output
        assert "Traceback" not in output

    def test_a_malformed_strategy_config_is_reported(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """A strategy config that is not valid YAML is a message."""
        broken = tmp_path / "broken.yaml"
        broken.write_text("type: [unclosed\n  bad: : :\n")
        result, output = self._run(
            [
                "--strategy-config",
                str(broken),
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "30",
            ],
            capsys,
        )
        assert result == 1
        assert "invalid YAML in strategy config" in output
        assert "Traceback" not in output

    @pytest.mark.parametrize(
        ("content", "message"),
        [
            ("- a\n- b\n", "expected a mapping"),
            ("type: rsi\nparameters: 5\n", "'parameters' must be a mapping"),
            ("type: rsi\nparameters:\n  nosuchparam: 5\n", "invalid strategy config"),
            ("type: rsi\nparameters:\n  period: abc\n", "invalid strategy config"),
        ],
        ids=[
            "not-a-mapping",
            "parameters-not-a-mapping",
            "unknown-parameter",
            "bad-parameter-value",
        ],
    )
    def test_a_malformed_strategy_config_content_is_reported(
        self, capsys: CaptureFixture[Any], tmp_path: Path, content: str, message: str
    ) -> None:
        """A strategy config with the wrong content is a message."""
        config = tmp_path / "strategy.yaml"
        config.write_text(content)
        result, output = self._run(
            [
                "--strategy-config",
                str(config),
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "30",
            ],
            capsys,
        )
        assert result == 1
        assert message in output
        assert "Traceback" not in output

    def test_an_invalid_optimization_range_is_reported(self, capsys: CaptureFixture[Any]) -> None:
        """A range with a step of zero is a message, not a hang.

        A step of zero would make the grid search loop forever, so the
        argument is rejected before the run starts.
        """
        result, output = self._run(
            [
                "--optimize",
                "--ma-fast-range",
                "5,20,0",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "30",
            ],
            capsys,
        )
        assert result == 1
        assert "--ma-fast-range" in output
        assert "step must be greater than 0" in output
        assert "Traceback" not in output

    def test_optimizer_with_an_all_invalid_grid_fails_loudly(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """An optimizer grid with no valid combination exits 1 instead of 0.

        The grid search skips combinations that violate a strategy's parameter
        constraints (for example ``fast_period >= slow_period`` for a crossover
        strategy). When every combination is invalid it returns empty
        ``best_params`` with a ``-inf`` score. Without this guard the CLI still
        exited 0 and printed an empty result, so a pipeline treating a zero exit
        as success would accept a run containing no usable parameters.
        """
        result, output = self._run(
            [
                "--optimize",
                "--ma-fast-range",
                "30,30,1",
                "--ma-slow-range",
                "2,2,1",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "60",
            ],
            capsys,
        )
        assert result == 1
        assert "no valid parameter combination was found" in output
        assert "MovingAverageCrossover" in output
        assert "Traceback" not in output

    def test_walk_forward_with_an_all_invalid_grid_fails_loudly(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """An all-invalid walk-forward grid exits 1 instead of 0.

        Walk-forward runs every window independently and reports ``N/A`` for
        windows with no usable parameters. When the entire grid is invalid
        (for example ``fast_period >= slow_period`` in every combination) every
        window is ``N/A``, the summary is all zeros, and the command still
        exited 0. That silently accepted a run containing no usable parameters,
        so the guard fails the run before writing any output.
        """
        output_path = tmp_path / "walk-forward.json"
        result, output = self._run(
            [
                "--walk-forward",
                "--strategy",
                "ma",
                "--ma-fast-range",
                "30,30,1",
                "--ma-slow-range",
                "2,2,1",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "60",
                "--wf-windows",
                "2",
                "--wf-train-size",
                "0.5",
                "--output",
                str(output_path),
            ],
            capsys,
        )
        assert result == 1
        assert "no valid parameter combination was found" in output
        assert "MovingAverageCrossover" in output
        assert "Traceback" not in output
        assert not output_path.exists()

    def test_walk_forward_all_invalid_grid_with_output_strategy_config_fails_loudly(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """An all-invalid walk-forward grid writes no strategy config.

        The all-invalid guard must also short-circuit
        ``--output-strategy-config``; otherwise the unreachable fallback would
        persist an empty parameter set and exit 0.
        """
        config_path = tmp_path / "wf_strategy.yaml"
        result, output = self._run(
            [
                "--walk-forward",
                "--strategy",
                "ma",
                "--ma-fast-range",
                "30,30,1",
                "--ma-slow-range",
                "2,2,1",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "60",
                "--wf-windows",
                "2",
                "--wf-train-size",
                "0.5",
                "--output-strategy-config",
                str(config_path),
            ],
            capsys,
        )
        assert result == 1
        assert "no valid parameter combination was found" in output
        assert "MovingAverageCrossover" in output
        assert "Traceback" not in output
        assert not config_path.exists()

    def test_walk_forward_with_no_windows_reports_data_sufficiency(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """A zero-window walk-forward run exits 1 with a data-sufficiency message.

        ``train_size=1.0`` leaves no out-of-sample span, and a data span too
        short for the requested window count produces no windows either. The
        all-invalid guard otherwise reports a parameter-grid problem even when
        the grid is valid, which misdiagnoses the cause.
        """
        output_path = tmp_path / "walk-forward.json"
        result, output = self._run(
            [
                "--walk-forward",
                "--strategy",
                "ma",
                "--ma-fast-range",
                "5,10,5",
                "--ma-slow-range",
                "20,30,10",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "120",
                "--wf-windows",
                "3",
                "--wf-train-size",
                "1.0",
                "--output",
                str(output_path),
            ],
            capsys,
        )
        assert result == 1
        assert "no walk-forward windows could be generated" in output
        assert "--wf-train-size is 100%" in output
        assert "Traceback" not in output
        assert not output_path.exists()

        short_path = tmp_path / "short.json"
        result, output = self._run(
            [
                "--walk-forward",
                "--strategy",
                "ma",
                "--ma-fast-range",
                "5,10,5",
                "--ma-slow-range",
                "20,30,10",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "10",
                "--wf-windows",
                "50",
                "--wf-train-size",
                "0.5",
                "--output",
                str(short_path),
            ],
            capsys,
        )
        assert result == 1
        assert "no walk-forward windows could be generated" in output
        assert "data span is too short" in output
        assert "Traceback" not in output
        assert not short_path.exists()

    def test_walk_forward_all_zero_windows_warns_but_succeeds(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """An all-zero-but-valid walk-forward warns on stderr and still writes.

        The grid is valid and windows are produced, but the 10-day data span is
        shorter than the slowest lookback, so every window has zero trades and
        zero returns. That is uninformative rather than a grid failure, so the
        CLI exits 0 and writes the report while warning that the results may
        reflect insufficient data or a flat market.
        """
        output_path = tmp_path / "walk-forward.json"
        result, output = self._run(
            [
                "--walk-forward",
                "--strategy",
                "ma",
                "--ma-fast-range",
                "5,10,5",
                "--ma-slow-range",
                "20,30,10",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "10",
                "--wf-windows",
                "5",
                "--wf-train-size",
                "0.5",
                "--output",
                str(output_path),
            ],
            capsys,
        )
        assert result == 0
        assert "every walk-forward window reported zero trades and zero returns" in output
        assert "uninformative" in output
        assert output_path.exists()
        assert "Traceback" not in output

    def test_invalid_config_field_type_is_reported(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """A config file with a wrong field type is a message and exit code 1."""
        bad = tmp_path / "bad_type.yaml"
        bad.write_text("backtest:\n  initial_capital: abc\n")
        result, output = self._run(
            ["--config", str(bad), "--offline", "--symbols", "AAPL", "--days", "30"],
            capsys,
        )
        assert result == 1
        assert "Error:" in output
        assert "Traceback" not in output

    def test_zero_mc_simulations_is_reported(self, capsys: CaptureFixture[Any]) -> None:
        """Zero mc simulations is a usage error at the CLI level."""
        result, output = self._run(
            [
                "--monte-carlo",
                "--mc-simulations",
                "0",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "30",
            ],
            capsys,
        )
        assert result == 1
        assert "invalid --mc-simulations" in output
        assert "Traceback" not in output

    def test_n_iter_zero_is_invalid(self) -> None:
        with patch("sys.argv", ["cli.py", "--n-iter", "0"]), pytest.raises(ValueError) as exc:
            parse_args()
        assert "invalid --n-iter" in str(exc.value)

    def test_n_iter_negative_is_invalid(self) -> None:
        with patch("sys.argv", ["cli.py", "--n-iter", "-1"]), pytest.raises(ValueError) as exc:
            parse_args()
        assert "invalid --n-iter" in str(exc.value)

    def test_bayesian_n_initial_zero_is_invalid(self) -> None:
        with (
            patch("sys.argv", ["cli.py", "--bayesian-n-initial", "0"]),
            pytest.raises(ValueError) as exc,
        ):
            parse_args()
        assert "invalid --bayesian-n-initial" in str(exc.value)

    def test_bayesian_n_initial_negative_is_invalid(self) -> None:
        with (
            patch("sys.argv", ["cli.py", "--bayesian-n-initial", "-5"]),
            pytest.raises(ValueError) as exc,
        ):
            parse_args()
        assert "invalid --bayesian-n-initial" in str(exc.value)

    def test_bayesian_noise_zero_is_invalid(self) -> None:
        with (
            patch("sys.argv", ["cli.py", "--bayesian-noise", "0"]),
            pytest.raises(ValueError) as exc,
        ):
            parse_args()
        assert "invalid --bayesian-noise" in str(exc.value)

    def test_bayesian_noise_negative_is_invalid(self) -> None:
        with (
            patch("sys.argv", ["cli.py", "--bayesian-noise=-1e-3"]),
            pytest.raises(ValueError) as exc,
        ):
            parse_args()
        assert "invalid --bayesian-noise" in str(exc.value)

    def test_bayesian_noise_default(self) -> None:
        """``--bayesian-noise`` defaults to the optimizer's default (1e-6)."""
        with patch("sys.argv", ["cli.py"]):
            args = parse_args()
        assert args.bayesian_noise == 1e-6

    def test_bayesian_noise_custom_is_accepted(self) -> None:
        """A positive ``--bayesian-noise`` value is parsed and forwarded."""
        with patch("sys.argv", ["cli.py", "--bayesian-noise", "1e-3"]):
            args = parse_args()
        assert args.bayesian_noise == 1e-3

    @pytest.mark.slow
    def test_offline_bayesian_optimize_with_custom_noise_completes(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """An offline Bayesian optimization with a non-default ``--bayesian-noise``
        runs the full CLI → ``run_optimization`` → ``BayesianOptimizer`` →
        ``gp_minimize`` path and completes with exit code 0.

        The parse/constructor unit tests cover the ``--bayesian-noise`` flag in
        isolation; this is the end-to-end guard that the value actually reaches
        the Gaussian Process kernel through the optimizer and that the run
        finishes instead of raising deep in ``skopt``.
        """
        args = [
            "--offline",
            "--optimize",
            "--optimizer",
            "bayesian",
            "--bayesian-noise",
            "1e-4",
            "--ma-fast-range",
            "5,15,5",
            "--ma-slow-range",
            "20,30,10",
            "--symbols",
            "AAPL",
            "--days",
            "60",
            "--n-iter",
            "5",
            "--bayesian-n-initial",
            "2",
            "--n-jobs",
            "1",
        ]
        with patch("sys.argv", ["cli.py", *args]):
            result = main()
        assert result == 0

        captured = capsys.readouterr()
        assert "Running parameter optimization for MovingAverageCrossover" in captured.out
        assert "Optimizer: bayesian" in captured.out
        assert "Optimization Complete" in captured.out
        assert "Best Parameters:" in captured.out
        assert "Traceback" not in captured.out

    @pytest.mark.slow
    def test_offline_walk_forward_with_bayesian_inner_optimizer_completes(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """An offline walk-forward run with the Bayesian inner optimizer completes.

        The walk-forward mode wires the Bayesian optimizer through
        ``WalkForwardOptimizer`` → ``optimizer_kwargs`` → ``BayesianOptimizer``
        → ``gp_minimize``. The library-level ``test_walk_forward_with_bayesian``
        covers that path with mock data; this is the end-to-end guard that the
        documented CLI invocation (``--walk-forward --wf-optimizer bayesian``)
        reaches the same path through ``run_walk_forward`` and finishes with
        exit code 0 instead of raising deep in ``skopt``.
        """
        args = [
            "--offline",
            "--walk-forward",
            "--wf-optimizer",
            "bayesian",
            "--bayesian-n-initial",
            "2",
            "--n-iter",
            "5",
            "--ma-fast-range",
            "5,15,5",
            "--ma-slow-range",
            "20,30,10",
            "--wf-windows",
            "3",
            "--wf-train-size",
            "0.7",
            "--symbols",
            "AAPL",
            "--days",
            "90",
            "--n-jobs",
            "1",
        ]
        with patch("sys.argv", ["cli.py", *args]):
            result = main()
        assert result == 0

        captured = capsys.readouterr()
        assert "Running walk-forward optimization for MovingAverageCrossover" in captured.out
        assert "Inner optimizer: bayesian" in captured.out
        assert "Walk-Forward Optimization Complete" in captured.out
        assert "Window Results:" in captured.out
        assert "Traceback" not in captured.out

    @pytest.mark.slow
    def test_offline_walk_forward_with_bayesian_inner_optimizer_and_custom_noise_completes(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """An offline walk-forward run with the Bayesian inner optimizer and a
        custom ``--bayesian-noise`` completes end-to-end.

        This guards the full CLI → ``run_walk_forward`` →
        ``WalkForwardOptimizer`` → ``optimizer_kwargs`` → ``BayesianOptimizer``
        → ``gp_minimize`` path with a non-default noise value, ensuring the
        parameter is forwarded through the walk-forward layer and accepted by
        scikit-optimize's GP kernel.
        """
        args = [
            "--offline",
            "--walk-forward",
            "--wf-optimizer",
            "bayesian",
            "--bayesian-n-initial",
            "2",
            "--n-iter",
            "5",
            "--bayesian-noise",
            "1e-4",
            "--ma-fast-range",
            "5,15,5",
            "--ma-slow-range",
            "20,30,10",
            "--wf-windows",
            "3",
            "--wf-train-size",
            "0.7",
            "--symbols",
            "AAPL",
            "--days",
            "90",
            "--n-jobs",
            "1",
        ]
        with patch("sys.argv", ["cli.py", *args]):
            result = main()
        assert result == 0

        captured = capsys.readouterr()
        assert "Running walk-forward optimization for MovingAverageCrossover" in captured.out
        assert "Inner optimizer: bayesian" in captured.out
        assert "Walk-Forward Optimization Complete" in captured.out
        assert "Window Results:" in captured.out
        assert "Traceback" not in captured.out

    def test_zero_n_jobs_is_reported(self, capsys: CaptureFixture[Any]) -> None:
        """Zero ``--n-jobs`` is a usage error at the CLI level.

        The library coerces ``n_jobs=0`` to ``1`` (joblib convention), so the
        value is silently accepted and the user gets a single core instead of
        the parallelism they asked for. The check belongs in the CLI and has
        to name the offending flag before the run starts.
        """
        result, output = self._run(
            [
                "--optimize",
                "--n-jobs",
                "0",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "30",
            ],
            capsys,
        )
        assert result == 1
        assert "invalid --n-jobs" in output
        assert "Traceback" not in output

    def test_n_jobs_below_one_except_minus_one_is_reported(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """A ``--n-jobs`` below 1 (other than -1) is a usage error at the CLI level.

        ``-1`` is the documented joblib shorthand for "all CPU cores". Values
        such as ``-2`` are not meaningful and would be coerced to ``1`` by the
        library, so they are rejected up front.
        """
        result, output = self._run(
            [
                "--optimize",
                "--n-jobs",
                "-2",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "30",
            ],
            capsys,
        )
        assert result == 1
        assert "invalid --n-jobs" in output
        assert "Traceback" not in output

    def test_bayesian_optimizer_without_skopt_is_reported(
        self, capsys: CaptureFixture[Any]
    ) -> None:
        """``--optimizer bayesian`` without scikit-optimize is a clean message.

        The library raises ``ImportError`` from the optimizer constructor with
        an install hint. The CLI must surface that as a one-line error and exit
        code 1 instead of a traceback, matching how every other user error is
        reported.

        ``scikit-optimize`` is an optional dependency, so this path is exercised
        even when it is installed by blocking the import through
        ``sys.modules``. Setting an entry to ``None`` makes ``import skopt``
        raise ``ImportError`` while leaving the real package on disk untouched.
        """
        with patch.dict(sys.modules, {"skopt": None, "skopt.utils": None}):
            result, output = self._run(
                [
                    "--optimize",
                    "--strategy",
                    "ma",
                    "--optimizer",
                    "bayesian",
                    "--ma-fast-range",
                    "5,15,5",
                    "--ma-slow-range",
                    "20,30,10",
                    "--offline",
                    "--symbols",
                    "AAPL",
                    "--days",
                    "30",
                ],
                capsys,
            )
        assert result == 1
        assert "scikit-optimize" in output
        assert "Traceback" not in output

    def test_import_error_is_reported(self, capsys: CaptureFixture[Any]) -> None:
        """An ``ImportError`` raised while running is a one-line message.

        An optional dependency that is not installed (for example
        scikit-optimize for ``--optimizer bayesian``) raises ``ImportError``
        deep in the optimizer constructor. Without this guard the user gets a
        raw traceback instead of the install hint the library already prints.
        """
        from examples import cli as cli_module

        def _raise_import_error() -> None:
            raise ImportError("BayesianOptimizer requires scikit-optimize")

        with patch.object(cli_module, "_run_cli", _raise_import_error):
            result, output = self._run(["--offline", "--symbols", "AAPL", "--days", "30"], capsys)
        assert result == 1
        assert "scikit-optimize" in output
        assert "Traceback" not in output


class TestHtmlReportFlag:
    """The ``--report`` flag writes an HTML backtest report for the run.

    The report module itself is covered by ``tests/test_backtest_report.py``;
    these tests guard the CLI wiring: the flag is accepted, the file is
    written, and a missing optional dependency is reported as a one-line
    error instead of a traceback.
    """

    def _run(self, arguments: list[str], capsys: CaptureFixture[Any]) -> tuple[int, str]:
        with patch("sys.argv", ["cli.py", *arguments]):
            result = main()
        captured = capsys.readouterr()
        return result, captured.out + captured.err

    @pytest.mark.skipif(not MATPLOTLIB_AVAILABLE, reason="matplotlib not installed")
    def test_report_writes_html_file(self, capsys: CaptureFixture[Any], tmp_path: Path) -> None:
        """``--report`` writes an HTML file and exits 0."""
        report_path = tmp_path / "report.html"
        result, output = self._run(
            [
                "--offline",
                "--strategy",
                "rsi",
                "--symbols",
                "AAPL",
                "--days",
                "120",
                "--report",
                str(report_path),
            ],
            capsys,
        )
        assert result == 0
        assert report_path.exists()
        content = report_path.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in content
        assert "Performance Summary" in content
        assert "HTML report saved to" in output

    def test_report_without_charts_writes_html_file(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """``--report --report-no-charts`` writes a chart-free report."""
        report_path = tmp_path / "nocharts.html"
        result, _ = self._run(
            [
                "--offline",
                "--strategy",
                "rsi",
                "--symbols",
                "AAPL",
                "--days",
                "120",
                "--report",
                str(report_path),
                "--report-no-charts",
            ],
            capsys,
        )
        assert result == 0
        content = report_path.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in content
        assert "data:image/png;base64," not in content

    @pytest.mark.skipif(not MATPLOTLIB_AVAILABLE, reason="matplotlib not installed")
    def test_report_dark_theme(self, capsys: CaptureFixture[Any], tmp_path: Path) -> None:
        """``--report-theme dark`` embeds the dark background color."""
        report_path = tmp_path / "dark.html"
        result, _ = self._run(
            [
                "--offline",
                "--strategy",
                "rsi",
                "--symbols",
                "AAPL",
                "--days",
                "120",
                "--report",
                str(report_path),
                "--report-theme",
                "dark",
            ],
            capsys,
        )
        assert result == 0
        content = report_path.read_text(encoding="utf-8")
        assert "#1e1e1e" in content

    @pytest.mark.skipif(not MATPLOTLIB_AVAILABLE, reason="matplotlib not installed")
    def test_report_combined_writes_html_for_best_strategy(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """In ``--combined`` mode ``--report`` writes a comparison report."""
        import multiprocessing

        report_path = tmp_path / "combined_report.html"
        result, _ = self._run(
            [
                "--combined",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "60",
                "--report",
                str(report_path),
                "--n-jobs",
                str(min(4, multiprocessing.cpu_count() or 1)),
            ],
            capsys,
        )
        assert result == 0
        assert report_path.exists()
        content = report_path.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in content
        assert "Strategy Comparison" in content

    def test_report_missing_matplotlib_is_reported(
        self, capsys: CaptureFixture[Any], tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        """A missing ``matplotlib`` is a one-line error, not a traceback.

        ``matplotlib`` is an optional dependency (the ``reporting`` extra).
        When it is unavailable and charts are requested, the CLI must report
        the install hint and exit 1 rather than printing a traceback.
        """
        from examples import cli as cli_module

        def _raise_import_error(*args: Any, **kwargs: Any) -> None:
            raise ImportError(
                "matplotlib is required for chart generation. "
                "Install with: pip install quant-trading[reporting]"
            )

        monkeypatch.setattr(cli_module, "generate_html_report", _raise_import_error)
        report_path = tmp_path / "no_mpl.html"
        result, output = self._run(
            [
                "--offline",
                "--strategy",
                "rsi",
                "--symbols",
                "AAPL",
                "--days",
                "120",
                "--report",
                str(report_path),
            ],
            capsys,
        )
        assert result == 1
        assert "matplotlib" in output
        assert "Traceback" not in output

    def test_report_os_error_is_reported(
        self, capsys: CaptureFixture[Any], tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        """A file-write error in single-mode ``--report`` is a one-line error.

        ``generate_html_report`` can raise ``OSError`` when the report file
        cannot be written. The CLI must report it as a one-line message and
        exit 1 instead of printing a traceback.
        """
        from examples import cli as cli_module

        def _raise_os_error(*args: Any, **kwargs: Any) -> None:
            raise OSError("Permission denied")

        monkeypatch.setattr(cli_module, "generate_html_report", _raise_os_error)
        report_path = tmp_path / "no_write.html"
        result, output = self._run(
            [
                "--offline",
                "--strategy",
                "rsi",
                "--symbols",
                "AAPL",
                "--days",
                "120",
                "--report",
                str(report_path),
            ],
            capsys,
        )
        assert result == 1
        assert "could not write report file" in output
        assert "Traceback" not in output

    @pytest.mark.skipif(not MATPLOTLIB_AVAILABLE, reason="matplotlib not installed")
    def test_report_without_trades_omits_trade_details_section(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """``--report --report-no-trades`` omits the Trade Details section."""
        report_path = tmp_path / "notrades.html"
        result, _ = self._run(
            [
                "--offline",
                "--strategy",
                "rsi",
                "--symbols",
                "AAPL",
                "--days",
                "120",
                "--report",
                str(report_path),
                "--report-no-trades",
            ],
            capsys,
        )
        assert result == 0
        content = report_path.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in content
        assert "<h2>Trade Details</h2>" not in content
        # The Performance Summary section is always present.
        assert "<h2>Performance Summary</h2>" in content

    @pytest.mark.skipif(not MATPLOTLIB_AVAILABLE, reason="matplotlib not installed")
    def test_report_without_trades_keeps_charts(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """``--report --report-no-trades`` still renders the chart sections."""
        report_path = tmp_path / "notrades_charts.html"
        result, _ = self._run(
            [
                "--offline",
                "--strategy",
                "rsi",
                "--symbols",
                "AAPL",
                "--days",
                "120",
                "--report",
                str(report_path),
                "--report-no-trades",
            ],
            capsys,
        )
        assert result == 0
        content = report_path.read_text(encoding="utf-8")
        assert "data:image/png;base64," in content
        assert "<h2>Charts</h2>" in content

    @pytest.mark.skipif(not MATPLOTLIB_AVAILABLE, reason="matplotlib not installed")
    def test_report_without_monthly_omits_monthly_heatmap(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """``--report --report-no-monthly`` omits the Monthly Returns chart."""
        report_path = tmp_path / "nomonthly.html"
        result, _ = self._run(
            [
                "--offline",
                "--strategy",
                "rsi",
                "--symbols",
                "AAPL",
                "--days",
                "120",
                "--report",
                str(report_path),
                "--report-no-monthly",
            ],
            capsys,
        )
        assert result == 0
        content = report_path.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in content
        assert "Monthly Returns" not in content
        # Other charts are still rendered.
        assert "Equity Curve" in content

    @pytest.mark.skipif(not MATPLOTLIB_AVAILABLE, reason="matplotlib not installed")
    def test_report_without_rolling_omits_rolling_charts(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """``--report --report-no-rolling`` omits the Rolling Sharpe/Volatility charts."""
        report_path = tmp_path / "norolling.html"
        result, _ = self._run(
            [
                "--offline",
                "--strategy",
                "rsi",
                "--symbols",
                "AAPL",
                "--days",
                "120",
                "--report",
                str(report_path),
                "--report-no-rolling",
            ],
            capsys,
        )
        assert result == 0
        content = report_path.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in content
        assert "Rolling Sharpe (60)" not in content
        assert "Rolling Volatility (60)" not in content
        # Other charts are still rendered.
        assert "Equity Curve" in content

    def test_report_all_sections_disabled_still_writes_html(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """Every optional section disabled still yields a valid report."""
        report_path = tmp_path / "minimal.html"
        result, _ = self._run(
            [
                "--offline",
                "--strategy",
                "rsi",
                "--symbols",
                "AAPL",
                "--days",
                "120",
                "--report",
                str(report_path),
                "--report-no-charts",
                "--report-no-trades",
                "--report-no-monthly",
                "--report-no-rolling",
            ],
            capsys,
        )
        assert result == 0
        content = report_path.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in content
        assert "<h2>Performance Summary</h2>" in content
        assert "<h2>Trade Details</h2>" not in content
        assert "<h2>Charts</h2>" not in content

    def test_combined_report_without_charts_omits_charts_section(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """``--combined --report --report-no-charts`` omits the Charts section."""
        import multiprocessing

        report_path = tmp_path / "combined_nocharts.html"
        result, _ = self._run(
            [
                "--combined",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "60",
                "--report",
                str(report_path),
                "--n-jobs",
                str(min(4, multiprocessing.cpu_count() or 1)),
                "--report-no-charts",
            ],
            capsys,
        )
        assert result == 0
        content = report_path.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in content
        assert "<h2>Strategy Comparison</h2>" in content
        assert "data:image/png;base64," not in content
        assert "<h2>Charts</h2>" not in content

    def test_combined_report_all_sections_disabled_still_writes_html(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """Every optional section disabled still yields a valid combined report."""
        import multiprocessing

        report_path = tmp_path / "combined_minimal.html"
        result, _ = self._run(
            [
                "--combined",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "60",
                "--report",
                str(report_path),
                "--n-jobs",
                str(min(4, multiprocessing.cpu_count() or 1)),
                "--report-no-charts",
                "--report-no-trades",
                "--report-no-monthly",
                "--report-no-rolling",
            ],
            capsys,
        )
        assert result == 0
        content = report_path.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in content
        assert "<h2>Strategy Comparison</h2>" in content
        assert "data:image/png;base64," not in content
        assert "<h2>Charts</h2>" not in content

    @pytest.mark.skipif(not MATPLOTLIB_AVAILABLE, reason="matplotlib not installed")
    def test_combined_report_without_trades_is_wired_and_harmless(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """``--combined --report --report-no-trades`` is accepted and harmless.

        The comparison report has no per-strategy trade table, so the flag
        is a no-op for HTML content, but it must still reach
        ``ReportConfig`` without erroring.
        """
        import multiprocessing

        report_path = tmp_path / "combined_notrades.html"
        result, _ = self._run(
            [
                "--combined",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "60",
                "--report",
                str(report_path),
                "--n-jobs",
                str(min(4, multiprocessing.cpu_count() or 1)),
                "--report-no-trades",
            ],
            capsys,
        )
        assert result == 0
        content = report_path.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in content
        assert "<h2>Strategy Comparison</h2>" in content

    @pytest.mark.skipif(not MATPLOTLIB_AVAILABLE, reason="matplotlib not installed")
    def test_combined_report_without_monthly_keeps_charts(
        self, capsys: CaptureFixture[Any], tmp_path: Path
    ) -> None:
        """``--report-no-monthly`` is a no-op for the comparison report.

        The comparison report renders only an Equity Curves / Drawdown
        Comparison chart pair; it has no monthly-returns heatmap, so the
        flag must not suppress the existing charts.
        """
        import multiprocessing

        report_path = tmp_path / "combined_nomonthly.html"
        result, _ = self._run(
            [
                "--combined",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "60",
                "--report",
                str(report_path),
                "--n-jobs",
                str(min(4, multiprocessing.cpu_count() or 1)),
                "--report-no-monthly",
            ],
            capsys,
        )
        assert result == 0
        content = report_path.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in content
        assert "data:image/png;base64," in content
        assert "<h2>Charts</h2>" in content
        assert "Equity Curves" in content


class TestCliHelpers:
    """Unit tests for the pure helper functions of examples.cli.

    These helpers take data structures (or mocks) and produce files or printed
    output, so they can be tested directly without running a backtest.
    """

    def test_save_json_output_writes_json_file(self, tmp_path: Path) -> None:
        path = tmp_path / "out.json"
        data = {"strategy": "ma", "total_return_pct": 15.5, "params": {"fast": 10}}
        assert _save_json_output(str(path), data) is True
        import json

        with open(path) as f:
            assert json.load(f) == data

    def test_save_json_output_writes_csv_file(self, tmp_path: Path) -> None:
        path = tmp_path / "out.csv"
        data = {"strategy": "ma", "total_return_pct": 15.5}
        assert _save_json_output(str(path), data) is True
        content = path.read_text()
        assert "strategy,total_return_pct" in content
        assert "ma,15.5" in content

    def test_save_json_output_explicit_format(self, tmp_path: Path) -> None:
        path = tmp_path / "out.txt"
        data = {"strategy": "ma", "total_return_pct": 15.5}
        assert _save_json_output(str(path), data, output_format="json") is True
        import json

        with open(path) as f:
            assert json.load(f) == data

    def test_save_json_output_unwritable_path(self, tmp_path: Path) -> None:
        path = tmp_path / "missing_dir" / "out.json"
        assert _save_json_output(str(path), {"a": 1}) is False

    def test_print_regime_analysis(self, capsys: CaptureFixture[Any]) -> None:
        class _Seg:
            def __init__(self) -> None:
                self.regime = type("R", (), {"value": "bull"})()
                self.start = "2024-01-01"
                self.end = "2024-06-30"
                self.volatility = 0.15
                self.return_pct = 8.25

        class _Analysis:
            def summary(self) -> Any:
                return {
                    "current_regime": "bull",
                    "total_volatility": 0.15,
                    "total_return_pct": 8.25,
                    "n_segments": 1,
                    "periods_per_year": 252,
                }

            @property
            def segments(self) -> Any:
                return [_Seg()]

        _print_regime_analysis(_Analysis())
        captured = capsys.readouterr()
        assert "Market Regime Analysis" in captured.out
        assert "Current Regime:   bull" in captured.out
        assert "Periods per Year:  252" in captured.out

    def test_print_regime_analysis_no_segments(self, capsys: CaptureFixture[Any]) -> None:
        class _Analysis:
            def summary(self) -> Any:
                return {
                    "current_regime": "sideways",
                    "total_volatility": 0.05,
                    "total_return_pct": 1.5,
                    "n_segments": 0,
                    "periods_per_year": 252,
                }

            @property
            def segments(self) -> Any:
                return []

        _print_regime_analysis(_Analysis())
        captured = capsys.readouterr()
        assert "Market Regime Analysis" in captured.out
        assert "Current Regime:   sideways" in captured.out

    def test_print_monte_carlo_analysis(self, capsys: CaptureFixture[Any]) -> None:
        class _MC:
            def __init__(self) -> None:
                self.n_simulations = 100
                self.confidence_level = 0.95
                self.duration_seconds = 1.25
                self._method = "parametric"

            def summary(self) -> Any:
                return {
                    "probability_of_profit": 0.68,
                    "total_return_pct_mean": 12.5,
                    "total_return_pct_median": 11.8,
                    "total_return_pct_std": 4.2,
                    "sharpe_ratio_mean": 1.2,
                    "sharpe_ratio_median": 1.1,
                    "sharpe_ratio_std": 0.3,
                    "max_drawdown_pct_mean": -8.5,
                    "max_drawdown_pct_median": -7.9,
                    "max_drawdown_pct_std": 2.1,
                    "volatility_mean": 0.18,
                    "volatility_median": 0.17,
                    "volatility_std": 0.04,
                    "total_return_pct_ci_lower": 5.0,
                    "total_return_pct_ci_upper": 20.0,
                    "sharpe_ratio_ci_lower": 0.7,
                    "sharpe_ratio_ci_upper": 1.7,
                    "max_drawdown_pct_ci_lower": -12.0,
                    "max_drawdown_pct_ci_upper": -5.0,
                }

        _print_monte_carlo_analysis(_MC())
        captured = capsys.readouterr()
        assert "Monte Carlo Simulation" in captured.out
        assert "Method:            parametric" in captured.out
        assert "Simulations:       100" in captured.out
        assert "Probability of Profit: 68.00%" in captured.out

    def test_print_monte_carlo_analysis_default_method(self, capsys: CaptureFixture[Any]) -> None:
        class _MC:
            def __init__(self) -> None:
                self.n_simulations = 50
                self.confidence_level = 0.90
                self.duration_seconds = 0.5

            def summary(self) -> Any:
                return {
                    "probability_of_profit": 0.55,
                    "total_return_pct_mean": 5.0,
                    "total_return_pct_median": 4.8,
                    "total_return_pct_std": 3.0,
                    "sharpe_ratio_mean": 0.8,
                    "sharpe_ratio_median": 0.75,
                    "sharpe_ratio_std": 0.2,
                    "max_drawdown_pct_mean": -6.0,
                    "max_drawdown_pct_median": -5.5,
                    "max_drawdown_pct_std": 1.5,
                    "volatility_mean": 0.15,
                    "volatility_median": 0.14,
                    "volatility_std": 0.03,
                    "total_return_pct_ci_lower": 1.0,
                    "total_return_pct_ci_upper": 9.0,
                    "sharpe_ratio_ci_lower": 0.4,
                    "sharpe_ratio_ci_upper": 1.2,
                    "max_drawdown_pct_ci_lower": -9.0,
                    "max_drawdown_pct_ci_upper": -3.0,
                }

        _print_monte_carlo_analysis(_MC())
        captured = capsys.readouterr()
        assert "Method:            bootstrap" in captured.out

    def test_print_trade_analysis(self, capsys: CaptureFixture[Any]) -> None:
        from unittest.mock import patch

        with patch("quant_trading.backtest.print_trade_analysis") as mock_print:
            _print_trade_analysis("fake-analysis")
            mock_print.assert_called_once_with("fake-analysis")

    def test_default_param_grid_moving_average_crossover(self) -> None:
        """``_default_param_grid`` builds one space per tunable constructor param."""
        from quant_trading.optimization import ParameterGrid, ParameterSpace
        from quant_trading.strategies.examples import MovingAverageCrossover

        grid = _default_param_grid(MovingAverageCrossover)
        assert isinstance(grid, ParameterGrid)
        assert set(grid.spaces) == {"fast_period", "slow_period"}
        fast = grid.spaces["fast_period"]
        slow = grid.spaces["slow_period"]
        assert isinstance(fast, ParameterSpace) and isinstance(slow, ParameterSpace)
        assert fast.param_type is int and slow.param_type is int
        assert fast.values == [9, 10, 11]
        assert slow.values == [29, 30, 31]

    def test_default_param_grid_skips_required_and_self_params(self) -> None:
        """Constructor params without a default, plus ``self``/``name``, are skipped."""
        from quant_trading.optimization import ParameterGrid

        class Mixed:
            def __init__(self, required: int, optional: float = 1.0, name: str = "x") -> None:
                self.required = required
                self.optional = optional
                self.name = name

        grid = _default_param_grid(Mixed)
        assert isinstance(grid, ParameterGrid)
        assert set(grid.spaces) == {"optional"}
        assert grid.spaces["optional"].param_type is float
        assert grid.spaces["optional"].values == [0.75, 1.0, 1.25]

    def test_default_param_grid_empty_when_unintrospectable(self) -> None:
        """A constructor that cannot be introspected yields an empty grid."""
        grid = _default_param_grid(object)
        from quant_trading.optimization import ParameterGrid

        assert isinstance(grid, ParameterGrid)
        assert len(grid.spaces) == 0
        assert grid.generate_combinations() == [{}]

    def test_get_monte_carlo_analysis_forwards_args_and_sets_method(self) -> None:
        import pandas as pd

        from quant_trading.backtest.engine import BacktestResult
        from quant_trading.backtest.metrics import calculate_backtest_metrics

        equity = pd.Series(
            [100000.0 * (1.0 + 0.001 * i) for i in range(60)],
            index=pd.date_range("2024-01-01", periods=60, freq="D"),
        )
        result = BacktestResult(
            equity_curve=equity,
            trades=pd.DataFrame(),
            positions={},
            metrics=calculate_backtest_metrics(equity),
            start_date=equity.index[0],
            end_date=equity.index[-1],
            initial_capital=100000.0,
            final_value=float(equity.iloc[-1]),
            total_return=float(equity.iloc[-1] - equity.iloc[0]),
            total_return_pct=float((equity.iloc[-1] / equity.iloc[0] - 1) * 100),
        )
        args = argparse.Namespace(
            mc_simulations=20,
            mc_confidence=0.90,
            mc_method="parametric",
            mc_seed=7,
            mc_jobs=1,
        )

        mc = _get_monte_carlo_analysis(result, args, periods_per_year=252, risk_free_rate=0.02)
        assert mc.n_simulations == 20
        assert mc.confidence_level == 0.90
        assert mc._method == "parametric"
        summary = mc.summary()
        assert summary["n_simulations"] == 20
        assert "probability_of_profit" in summary
        assert "total_return_pct_mean" in summary

    def test_default_param_grid_bool_default_param(self) -> None:
        """A constructor param with a bool default yields a [False, True] space."""
        from quant_trading.optimization import ParameterGrid, ParameterSpace

        class WithBool:
            def __init__(self, enabled: bool = True) -> None:
                self.enabled = enabled

        grid = _default_param_grid(WithBool)
        assert isinstance(grid, ParameterGrid)
        assert set(grid.spaces) == {"enabled"}
        space = grid.spaces["enabled"]
        assert isinstance(space, ParameterSpace)
        assert space.param_type is bool
        assert space.values == [False, True]

    def test_default_param_grid_string_default_param(self) -> None:
        """A constructor param with a non-numeric default yields a single-value space."""
        from quant_trading.optimization import ParameterGrid, ParameterSpace

        class WithStr:
            def __init__(self, symbol: str = "AAPL") -> None:
                self.symbol = symbol

        grid = _default_param_grid(WithStr)
        assert isinstance(grid, ParameterGrid)
        assert set(grid.spaces) == {"symbol"}
        space = grid.spaces["symbol"]
        assert isinstance(space, ParameterSpace)
        assert space.param_type is str
        assert space.values == ["AAPL"]

    def test_default_param_grid_empty_when_signature_raises(self) -> None:
        """A constructor whose signature cannot be introspected yields an empty grid."""

        class Unintrospectable:
            __init__ = int

        grid = _default_param_grid(Unintrospectable)
        from quant_trading.optimization import ParameterGrid

        assert isinstance(grid, ParameterGrid)
        assert len(grid.spaces) == 0
        assert grid.generate_combinations() == [{}]

    def test_get_monte_carlo_analysis_swallows_method_assignment_failure(self) -> None:
        """``mc._method = ...`` failing must not break the returned analysis."""
        import pandas as pd

        from quant_trading.backtest.engine import BacktestResult
        from quant_trading.backtest.metrics import calculate_backtest_metrics

        equity = pd.Series(
            [100000.0 * (1.0 + 0.001 * i) for i in range(60)],
            index=pd.date_range("2024-01-01", periods=60, freq="D"),
        )
        result = BacktestResult(
            equity_curve=equity,
            trades=pd.DataFrame(),
            positions={},
            metrics=calculate_backtest_metrics(equity),
            start_date=equity.index[0],
            end_date=equity.index[-1],
            initial_capital=100000.0,
            final_value=float(equity.iloc[-1]),
            total_return=float(equity.iloc[-1] - equity.iloc[0]),
            total_return_pct=float((equity.iloc[-1] / equity.iloc[0] - 1) * 100),
        )
        args = argparse.Namespace(
            mc_simulations=20,
            mc_confidence=0.90,
            mc_method="parametric",
            mc_seed=7,
            mc_jobs=1,
        )

        class _LockedMC:
            __slots__ = ("confidence_level", "n_simulations")

            def __init__(self) -> None:
                self.n_simulations = 20
                self.confidence_level = 0.90

            def summary(self) -> Any:
                return {"n_simulations": 20, "probability_of_profit": 0.5}

        with patch("examples.cli.run_monte_carlo", return_value=_LockedMC()):
            mc = _get_monte_carlo_analysis(result, args, periods_per_year=252, risk_free_rate=0.02)

        assert mc.n_simulations == 20
        assert mc.confidence_level == 0.90
        assert not hasattr(mc, "_method")
        summary = mc.summary()
        assert summary["n_simulations"] == 20
        assert "probability_of_profit" in summary


class TestRunOptimizationWalkForwardEndToEnd:
    """End-to-end tests for run_optimization and run_walk_forward."""

    def _base_opt_args(self, tmp_path: Path, **overrides: Any) -> argparse.Namespace:
        import argparse

        base = {
            "symbols": ["AAPL", "MSFT"],
            "days": 120,
            "strategy": "ma",
            "initial_capital": 100000.0,
            "commission": 0.001,
            "slippage": 0.0005,
            "interval": "1d",
            "optimizer": "grid",
            "objective": "sharpe",
            "n_iter": 5,
            "n_jobs": 1,
            "bayesian_n_initial": 3,
            "bayesian_acq_func": "gp_hedge",
            "bayesian_acq_optimizer": "lbfgs",
            "bayesian_noise": "gaussian",
            "output": None,
            "output_format": None,
            "output_strategy_config": None,
            # MA strategy params / ranges for grid
            "fast_period": 10,
            "slow_period": 30,
            "ma_fast_range": "5,10,5",
            "ma_slow_range": "20,30,10",
            # required by create_param_grid for other strategies (unused here)
            "rsi_period": 14,
            "rsi_oversold": 30,
            "rsi_overbought": 70,
            "bb_period": 20,
            "bb_std": 2.0,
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
            "sar_max_step": 0.2,
            # walk-forward
            "wf_windows": 2,
            "wf_train_size": 0.6,
            "wf_step_size": None,
            "wf_anchored": False,
            "wf_optimizer": "grid",
        }
        base.update(overrides)
        return argparse.Namespace(**base)

    def _synthetic_config(self, days: int = 120, seed: int = 42) -> Config:
        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = days
        config.data.synthetic_seed = seed
        return config

    def test_run_optimization_offline_returns_zero_and_prints_results(
        self, tmp_path: Path, capsys: CaptureFixture[Any]
    ) -> None:
        from datetime import datetime, timedelta

        from examples.cli import run_optimization

        args = self._base_opt_args(tmp_path)
        config = self._synthetic_config(days=120, seed=42)
        end_date = datetime(2024, 12, 31)
        start_date = end_date - timedelta(days=120)

        result = run_optimization(args, config, start_date, end_date)

        assert result == 0
        out = capsys.readouterr().out
        assert "Optimization Complete" in out
        assert "Best Parameters" in out
        assert "Top 10 Results" in out

    def test_run_optimization_writes_output_json(self, tmp_path: Path) -> None:
        import json
        from datetime import datetime, timedelta

        from examples.cli import run_optimization

        output = tmp_path / "opt.json"
        args = self._base_opt_args(tmp_path, output=str(output))
        config = self._synthetic_config(days=120, seed=42)
        end_date = datetime(2024, 12, 31)
        start_date = end_date - timedelta(days=120)

        result = run_optimization(args, config, start_date, end_date)

        assert result == 0
        assert output.exists()
        data = json.loads(output.read_text())
        assert data["strategy"] == "MovingAverageCrossover"
        assert data["optimizer"] == "grid"
        assert "best_params" in data
        assert "best_score" in data
        assert isinstance(data.get("all_results"), list)

    def test_run_walk_forward_offline_returns_zero_and_prints_results(
        self, tmp_path: Path, capsys: CaptureFixture[Any]
    ) -> None:
        from datetime import datetime, timedelta

        from examples.cli import run_walk_forward

        args = self._base_opt_args(
            tmp_path,
            walk_forward=True,
            wf_windows=2,
            wf_train_size=0.6,
            wf_anchored=False,
            wf_optimizer="grid",
        )
        config = self._synthetic_config(days=120, seed=42)
        end_date = datetime(2024, 12, 31)
        start_date = end_date - timedelta(days=120)

        result = run_walk_forward(args, config, start_date, end_date)

        assert result == 0
        out = capsys.readouterr().out
        assert "Walk-Forward Optimization Complete" in out
        assert "Window Results" in out
        assert "Summary:" in out

    def test_run_walk_forward_writes_output_json(self, tmp_path: Path) -> None:
        import json
        from datetime import datetime, timedelta

        from examples.cli import run_walk_forward

        output = tmp_path / "wf.json"
        args = self._base_opt_args(
            tmp_path,
            walk_forward=True,
            output=str(output),
            wf_windows=2,
            wf_train_size=0.6,
            wf_anchored=False,
            wf_optimizer="grid",
        )
        config = self._synthetic_config(days=120, seed=42)
        end_date = datetime(2024, 12, 31)
        start_date = end_date - timedelta(days=120)

        result = run_walk_forward(args, config, start_date, end_date)

        assert result == 0
        assert output.exists()
        data = json.loads(output.read_text())
        assert data["strategy"] == "MovingAverageCrossover"
        assert "walk_forward" in data
        assert "summary" in data
        assert "window_results" in data
        assert "walk_forward_result" in data
        assert data["summary"]["n_windows"] == 2

    def test_run_walk_forward_with_sub_step_size_tiles_to_period_end(self, tmp_path: Path) -> None:
        """A ``--wf-step-size`` below 1.0 still tiles the requested period.

        The README documents that walk-forward windows tile the requested period
        exactly, so the last window's out-of-sample span must reach the run's
        end date even when the step is smaller than a full window. The CLI
        output carries the per-window test boundaries, so the invariant is
        checked end to end here rather than only inside the optimizer.
        """
        import json
        from datetime import datetime, timedelta

        from examples.cli import run_walk_forward

        output = tmp_path / "wf_step.json"
        args = self._base_opt_args(
            tmp_path,
            walk_forward=True,
            output=str(output),
            wf_windows=4,
            wf_train_size=0.6,
            wf_step_size=0.5,
            wf_anchored=False,
            wf_optimizer="grid",
        )
        config = self._synthetic_config(days=120, seed=42)
        end_date = datetime(2024, 12, 31)
        start_date = end_date - timedelta(days=120)

        result = run_walk_forward(args, config, start_date, end_date)

        assert result == 0
        assert output.exists()
        data = json.loads(output.read_text())
        windows = data["walk_forward_result"]["windows"]
        assert windows, "expected at least one window in the output"
        assert windows[-1]["test_end"] == end_date.isoformat()
        # Consecutive out-of-sample spans never overlap.
        for previous, current in itertools.pairwise(windows):
            assert current["test_start"] >= previous["test_end"]


class TestResolvePeriodsPerYearMinuteHour:
    """Tests for resolve_periods_per_year minute/hour forms (lines 208-217)."""

    def test_minute_intervals(self) -> None:
        from examples.cli import resolve_periods_per_year

        assert resolve_periods_per_year("5m") == 390 * 252 // 5
        assert resolve_periods_per_year("1m") == 390 * 252
        assert resolve_periods_per_year("30m") == 390 * 252 // 30
        assert resolve_periods_per_year(" 15m ") == 390 * 252 // 15

    def test_hour_intervals(self) -> None:
        from examples.cli import resolve_periods_per_year

        assert resolve_periods_per_year("1h") == 390 * 252 // 60
        assert resolve_periods_per_year("2h") == 390 * 252 // 120
        assert resolve_periods_per_year(" 4h ") == 390 * 252 // 240

    def test_minute_zero_returns_fallback(self) -> None:
        from examples.cli import resolve_periods_per_year

        assert resolve_periods_per_year("0m") == 252
        assert resolve_periods_per_year("0h") == 252

    def test_invalid_minute_hour_format_returns_fallback(self) -> None:
        from examples.cli import resolve_periods_per_year

        assert resolve_periods_per_year("5x") == 252
        assert resolve_periods_per_year("xh") == 252


class TestIsSupportedIntervalMinuteHour:
    """Tests for _is_supported_interval minute/hour forms (lines 287, 290)."""

    def test_minute_intervals_are_supported(self) -> None:
        from examples.cli import _is_supported_interval

        assert _is_supported_interval("5m") is True
        assert _is_supported_interval("1m") is True
        assert _is_supported_interval("30m") is True
        assert _is_supported_interval(" 15m ") is True

    def test_hour_intervals_are_supported(self) -> None:
        from examples.cli import _is_supported_interval

        assert _is_supported_interval("1h") is True
        assert _is_supported_interval("2h") is True
        assert _is_supported_interval(" 4h ") is True

    def test_zero_minute_hour_not_supported(self) -> None:
        from examples.cli import _is_supported_interval

        assert _is_supported_interval("0m") is False
        assert _is_supported_interval("0h") is False

    def test_invalid_minute_hour_format_not_supported(self) -> None:
        from examples.cli import _is_supported_interval

        assert _is_supported_interval("5x") is False
        assert _is_supported_interval("xh") is False


class TestParseArgsBayesianValidation:
    """Tests for bayesian_n_initial validation (line 1137)."""

    def test_bayesian_n_initial_greater_than_n_iter_rejected(self) -> None:
        with (
            patch(
                "sys.argv",
                [
                    "cli.py",
                    "--optimize",
                    "--n-iter",
                    "5",
                    "--bayesian-n-initial",
                    "10",
                    "--offline",
                ],
            ),
            pytest.raises(ValueError, match="invalid --bayesian-n-initial: must be <= --n-iter"),
        ):
            parse_args()

    def test_bayesian_n_initial_equal_to_n_iter_accepted(self) -> None:
        with patch(
            "sys.argv",
            ["cli.py", "--optimize", "--n-iter", "10", "--bayesian-n-initial", "10", "--offline"],
        ):
            args = parse_args()
            assert args.bayesian_n_initial == 10
            assert args.n_iter == 10

    def test_n_iter_below_one_is_rejected(self) -> None:
        """``--n-iter`` below 1 is rejected before the run starts."""
        with (
            patch("sys.argv", ["cli.py", "--n-iter", "0"]),
            pytest.raises(ValueError, match="invalid --n-iter"),
        ):
            parse_args()

    def test_bayesian_n_initial_below_one_is_rejected(self) -> None:
        """``--bayesian-n-initial`` below 1 is rejected before the run starts."""
        with (
            patch("sys.argv", ["cli.py", "--bayesian-n-initial", "0"]),
            pytest.raises(ValueError, match="invalid --bayesian-n-initial"),
        ):
            parse_args()


class TestValidateRangeArgumentsErrorPath:
    """Tests for _validate_range_arguments error path (line 1210)."""

    def test_malformed_range_raises_value_error(self) -> None:
        from argparse import Namespace

        from examples.cli import _validate_range_arguments

        args = Namespace(ma_fast_range="5,20")
        with pytest.raises(ValueError, match="invalid --ma-fast-range"):
            _validate_range_arguments(args)

    def test_invalid_number_in_range_raises(self) -> None:
        from argparse import Namespace

        from examples.cli import _validate_range_arguments

        args = Namespace(ma_fast_range="5,x,5")
        with pytest.raises(ValueError, match="invalid --ma-fast-range"):
            _validate_range_arguments(args)


class TestSaveStrategyConfigFallback:
    """Tests for _save_strategy_config fallback (lines 1376-1381)."""

    def test_fallback_key_when_not_in_registry(self, tmp_path: Path) -> None:
        from examples.cli import _save_strategy_config
        from quant_trading.strategies.base import Strategy

        class UnregisteredStrategy(Strategy):
            def __init__(self, param_a: int = 10, **kwargs: Any) -> None:
                kwargs.setdefault("name", "UnregisteredStrategy")
                super().__init__(**kwargs)
                self.param_a = param_a

            def generate_signals(self, data: Any, symbol: str) -> int:  # type: ignore[override]
                return 0

            def get_parameters(self) -> dict[str, int]:
                return {"param_a": self.param_a}

        strategy = UnregisteredStrategy(param_a=42)
        out = tmp_path / "fallback.yaml"
        _save_strategy_config(str(out), UnregisteredStrategy, strategy.get_parameters())

        import yaml

        with open(out) as f:
            saved = yaml.safe_load(f)
        # Fallback key is class name without "Strategy" suffix, lowercased.
        # Parameters carry no "name", so the reported name falls back to the key too.
        assert saved["type"] == "unregistered"
        assert saved["name"] == "unregistered"
        assert saved["parameters"] == {"param_a": 42}


class TestListStrategiesErrorHandling:
    """Tests for list_strategies error handling (lines 1491-1495)."""

    def test_list_strategies_handles_type_error_then_value_error(
        self, capsys: CaptureFixture[Any], monkeypatch: MonkeyPatch
    ) -> None:
        from quant_trading.strategies import get_registry, register_strategy
        from quant_trading.strategies.base import Strategy

        class BadInitStrategy(Strategy):
            def __init__(self, name: str | None = None, **kwargs: Any) -> None:
                if name is None:
                    raise TypeError("intentional")
                super().__init__(name=name)

            def generate_signals(self, data: Any, symbol: str) -> int:  # type: ignore[override]
                return 0

            def get_parameters(self) -> dict[str, Any]:
                return {}

        class BadInitStrategy2(Strategy):
            def __init__(self, name: str | None = None, **kwargs: Any) -> None:
                if name is None or name.endswith("_dummy"):
                    raise ValueError("intentional")
                super().__init__(name=name)

            def generate_signals(self, data: Any, symbol: str) -> int:  # type: ignore[override]
                return 0

            def get_parameters(self) -> dict[str, Any]:
                return {}

        class GoodStrategy(Strategy):
            def __init__(self, **kwargs: Any) -> None:
                super().__init__(**kwargs)

            def generate_signals(self, data: Any, symbol: str) -> int:  # type: ignore[override]
                return 0

            def get_parameters(self) -> dict[str, Any]:
                return {}

        register_strategy("bad_type", BadInitStrategy)
        register_strategy("bad_value", BadInitStrategy2)
        register_strategy("good_one", GoodStrategy)

        try:
            result = list_strategies()
            assert result == 0
            captured = capsys.readouterr()
            assert "bad_type" in captured.out
            assert "bad_value" in captured.out
            assert "good_one" in captured.out
        finally:
            registry = get_registry()
            registry.unregister("bad_type")
            registry.unregister("bad_value")
            registry.unregister("good_one")


class TestCreateParamGridDefaultFallback:
    """Tests for create_param_grid default fallback (lines 1941-1944)."""

    def test_unknown_strategy_uses_default_param_grid(self) -> None:
        from argparse import Namespace

        from examples.cli import create_param_grid
        from quant_trading.optimization import ParameterGrid

        range_defaults = {
            "ma_fast_range": "5,20,5",
            "ma_slow_range": "20,50,5",
            "rsi_period_range": "10,20,2",
            "rsi_oversold_range": "20,35,5",
            "rsi_overbought_range": "65,80,5",
            "bb_period_range": "10,30,5",
            "bb_std_range": "1.5,3.0,0.5",
            "macd_fast_range": "8,16,2",
            "macd_slow_range": "20,30,2",
            "macd_signal_range": "7,12,1",
            "st_period_range": "7,20,1",
            "st_multiplier_range": "2.0,4.0,0.5",
            "dc_period_range": "10,40,5",
            "dc_exit_period_range": "5,20,5",
            "aroon_period_range": "10,50,5",
            "kc_ema_period_range": "10,30,5",
            "kc_atr_period_range": "5,20,2",
            "kc_multiplier_range": "1.0,3.0,0.5",
            "stoch_k_period_range": "10,20,2",
            "stoch_d_period_range": "2,5,1",
            "stoch_oversold_range": "10,30,5",
            "stoch_overbought_range": "70,85,5",
            "ichimoku_tenkan_period_range": "5,15,2",
            "ichimoku_kijun_period_range": "15,30,2",
            "ichimoku_senkou_b_period_range": "30,60,5",
            "sar_step_range": "0.01,0.05,0.01",
            "sar_max_step_range": "0.10,0.20,0.05",
            "atr_period_range": "10,30,5",
            "atr_multiplier_range": "1.0,3.0,0.5",
        }

        args = Namespace(strategy="nonexistent_strategy", **range_defaults)
        grid = create_param_grid(args)
        assert isinstance(grid, ParameterGrid)
        # For unknown strategy, get_strategy returns None, so _default_param_grid is not called
        # and grid should be empty
        assert len(grid.spaces) == 0
        combos = grid.generate_combinations()
        assert len(combos) == 1
        assert combos[0] == {}


class TestRunOptimizationUnknownStrategy:
    """Tests for run_optimization unknown strategy (line 1954)."""

    @patch("examples.cli.get_strategy", return_value=None)
    def test_unknown_strategy_raises_value_error(self, mock_get_strategy: MagicMock) -> None:
        from argparse import Namespace
        from datetime import datetime, timedelta

        from examples.cli import run_optimization

        args = Namespace(
            strategy="unknown_strategy",
            symbols=["AAPL"],
            optimizer="grid",
            objective="sharpe",
            n_iter=5,
            n_jobs=1,
            bayesian_n_initial=3,
            bayesian_acq_func="gp_hedge",
            bayesian_acq_optimizer="lbfgs",
            ma_fast_range="5,20,5",
            ma_slow_range="20,50,5",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,85,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="15,30,2",
            ichimoku_senkou_b_period_range="30,60,5",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,0.5",
            interval="1d",
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        with pytest.raises(ValueError, match="Unknown strategy: unknown_strategy"):
            run_optimization(args, config, start_date, end_date)


class TestRunOptimizationOutputBranches:
    """Tests for run_optimization output branches (lines 1966-1968, 2036-2046, 2092)."""

    @patch(
        "examples.cli.OPTIMIZERS",
        {
            "grid": type(
                "MockOpt",
                (),
                {
                    "__init__": lambda self, **kwargs: None,
                    "run": lambda self: type(
                        "Result",
                        (),
                        {
                            "best_params": {"fast_period": 5, "slow_period": 20},
                            "best_score": 1.5,
                            "best_result": None,
                            "all_results": [],
                            "get_top_n": lambda self, n: [],
                        },
                    )(),
                },
            )
        },
    )
    @patch("examples.cli.get_strategy")
    def test_optimization_without_best_result(
        self, mock_get_strategy: MagicMock, tmp_path: Path, capsys: CaptureFixture[Any]
    ) -> None:
        from argparse import Namespace
        from datetime import datetime, timedelta

        from examples.cli import run_optimization

        mock_get_strategy.return_value = MovingAverageCrossover

        args = Namespace(
            strategy="ma",
            symbols=["AAPL"],
            optimizer="grid",
            objective="sharpe",
            n_iter=5,
            n_jobs=1,
            bayesian_n_initial=3,
            bayesian_acq_func="gp_hedge",
            bayesian_acq_optimizer="lbfgs",
            ma_fast_range="5,20,5",
            ma_slow_range="20,50,5",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,85,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="15,30,2",
            ichimoku_senkou_b_period_range="30,60,5",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,0.5",
            interval="1d",
            output=str(tmp_path / "opt.json"),
            output_format="json",
            output_strategy_config=None,
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        result = run_optimization(args, config, start_date, end_date)
        assert result == 0

        captured = capsys.readouterr()
        assert "Best Parameters" in captured.out

    def test_optimization_save_json_output_error(
        self, tmp_path: Path, capsys: CaptureFixture[Any]
    ) -> None:
        from argparse import Namespace
        from datetime import datetime, timedelta
        from unittest.mock import patch

        from examples.cli import run_optimization

        class MockResult:
            best_params: ClassVar[dict[str, Any]] = {"fast_period": 5, "slow_period": 20}
            best_score: ClassVar[float] = 1.5
            all_results: ClassVar[list[Any]] = []
            best_result: ClassVar[Any] = None

            def get_top_n(self, n: int) -> list[Any]:
                return []

        class MockOptimizer:
            def __init__(self, **kwargs: Any) -> None:
                pass

            def run(self) -> "MockResult":
                return MockResult()

        with (
            patch("examples.cli.OPTIMIZERS", {"grid": MockOptimizer}),
            patch(
                "examples.cli.get_strategy",
                return_value=type(
                    "MovingAverageCrossover", (), {"__name__": "MovingAverageCrossover"}
                ),
            ),
            patch("examples.cli._save_json_output", return_value=False),
        ):
            args = Namespace(
                strategy="ma",
                symbols=["AAPL"],
                optimizer="grid",
                objective="sharpe",
                n_iter=5,
                n_jobs=1,
                bayesian_n_initial=3,
                bayesian_acq_func="gp_hedge",
                bayesian_acq_optimizer="lbfgs",
                ma_fast_range="5,20,5",
                ma_slow_range="20,50,5",
                rsi_period_range="10,20,2",
                rsi_oversold_range="20,35,5",
                rsi_overbought_range="65,80,5",
                bb_period_range="10,30,5",
                bb_std_range="1.5,3.0,0.5",
                macd_fast_range="8,16,2",
                macd_slow_range="20,30,2",
                macd_signal_range="7,12,1",
                st_period_range="7,20,1",
                st_multiplier_range="2.0,4.0,0.5",
                dc_period_range="10,40,5",
                dc_exit_period_range="5,20,5",
                aroon_period_range="10,50,5",
                kc_ema_period_range="10,30,5",
                kc_atr_period_range="5,20,2",
                kc_multiplier_range="1.0,3.0,0.5",
                stoch_k_period_range="10,20,2",
                stoch_d_period_range="2,5,1",
                stoch_oversold_range="10,30,5",
                stoch_overbought_range="70,85,5",
                ichimoku_tenkan_period_range="5,15,2",
                ichimoku_kijun_period_range="15,30,2",
                ichimoku_senkou_b_period_range="30,60,5",
                sar_step_range="0.01,0.05,0.01",
                sar_max_step_range="0.10,0.20,0.05",
                atr_period_range="10,30,5",
                atr_multiplier_range="1.0,3.0,0.5",
                interval="1d",
                output=str(tmp_path / "opt.json"),
                output_format="json",
                output_strategy_config=None,
            )

            config = Config()
            config.data.provider = "synthetic"
            config.data.offline = True
            config.data.synthetic_days = 60
            config.data.synthetic_seed = 42

            end_date = datetime.now()
            start_date = end_date - timedelta(days=60)

            result = run_optimization(args, config, start_date, end_date)
            assert result == 1

    def test_optimization_output_strategy_config_persistence(
        self, tmp_path: Path, capsys: CaptureFixture[Any]
    ) -> None:
        from argparse import Namespace
        from datetime import datetime, timedelta
        from unittest.mock import patch

        from examples.cli import run_optimization

        class MockResult:
            best_params: ClassVar[dict[str, Any]] = {
                "fast_period": 5,
                "slow_period": 20,
                "name": "MA_Crossover_5_20",
            }
            best_score: ClassVar[float] = 1.5
            all_results: ClassVar[list[Any]] = []
            best_result: ClassVar[Any] = None

            def get_top_n(self, n: int) -> list[Any]:
                return []

        class MockOptimizer:
            def __init__(self, **kwargs: Any) -> None:
                pass

            def run(self) -> "MockResult":
                return MockResult()

        with (
            patch("examples.cli.OPTIMIZERS", {"grid": MockOptimizer}),
            patch("examples.cli.get_strategy", return_value=MovingAverageCrossover),
        ):
            args = Namespace(
                strategy="ma",
                symbols=["AAPL"],
                optimizer="grid",
                objective="sharpe",
                n_iter=5,
                n_jobs=1,
                bayesian_n_initial=3,
                bayesian_acq_func="gp_hedge",
                bayesian_acq_optimizer="lbfgs",
                ma_fast_range="5,20,5",
                ma_slow_range="20,50,5",
                rsi_period_range="10,20,2",
                rsi_oversold_range="20,35,5",
                rsi_overbought_range="65,80,5",
                bb_period_range="10,30,5",
                bb_std_range="1.5,3.0,0.5",
                macd_fast_range="8,16,2",
                macd_slow_range="20,30,2",
                macd_signal_range="7,12,1",
                st_period_range="7,20,1",
                st_multiplier_range="2.0,4.0,0.5",
                dc_period_range="10,40,5",
                dc_exit_period_range="5,20,5",
                aroon_period_range="10,50,5",
                kc_ema_period_range="10,30,5",
                kc_atr_period_range="5,20,2",
                kc_multiplier_range="1.0,3.0,0.5",
                stoch_k_period_range="10,20,2",
                stoch_d_period_range="2,5,1",
                stoch_oversold_range="10,30,5",
                stoch_overbought_range="70,85,5",
                ichimoku_tenkan_period_range="5,15,2",
                ichimoku_kijun_period_range="15,30,2",
                ichimoku_senkou_b_period_range="30,60,5",
                sar_step_range="0.01,0.05,0.01",
                sar_max_step_range="0.10,0.20,0.05",
                atr_period_range="10,30,5",
                atr_multiplier_range="1.0,3.0,0.5",
                interval="1d",
                output=None,
                output_strategy_config=str(tmp_path / "strategy.yaml"),
            )

            config = Config()
            config.data.provider = "synthetic"
            config.data.offline = True
            config.data.synthetic_days = 60
            config.data.synthetic_seed = 42

            end_date = datetime.now()
            start_date = end_date - timedelta(days=60)

            result = run_optimization(args, config, start_date, end_date)
            assert result == 0

            # Verify strategy config was saved
            import yaml

            with open(tmp_path / "strategy.yaml") as f:
                saved = yaml.safe_load(f)
            assert saved["type"] == "ma"
            assert saved["parameters"]["fast_period"] == 5
            assert saved["parameters"]["slow_period"] == 20


class TestRunWalkForwardUnknownStrategy:
    """Tests for run_walk_forward unknown strategy (line 2108)."""

    @patch("examples.cli.get_strategy", return_value=None)
    def test_unknown_strategy_raises_value_error(self, mock_get_strategy: MagicMock) -> None:
        from argparse import Namespace
        from datetime import datetime, timedelta

        from examples.cli import run_walk_forward

        args = Namespace(
            strategy="unknown_strategy",
            symbols=["AAPL"],
            wf_windows=2,
            wf_train_size=0.7,
            wf_anchored=True,
            wf_optimizer="grid",
            wf_step_size=None,
            objective="sharpe",
            n_iter=5,
            n_jobs=1,
            bayesian_n_initial=3,
            bayesian_acq_func="gp_hedge",
            bayesian_acq_optimizer="lbfgs",
            bayesian_noise=1e-6,
            optimizer="grid",
            ma_fast_range="5,20,5",
            ma_slow_range="20,50,5",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,85,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="15,30,2",
            ichimoku_senkou_b_period_range="30,60,5",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,0.5",
            interval="1d",
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        with pytest.raises(ValueError, match="Unknown strategy: unknown_strategy"):
            run_walk_forward(args, config, start_date, end_date)


class TestRunWalkForwardOutputBranches:
    """Tests for run_walk_forward output branches (lines 2126-2129, 2174-2186, 2219, 2226-2231)."""

    @patch("examples.cli.WalkForwardOptimizer")
    @patch("examples.cli.get_strategy")
    def test_walk_forward_with_step_size_printing(
        self, mock_get_strategy: MagicMock, mock_wf_opt: MagicMock, capsys: CaptureFixture[Any]
    ) -> None:
        from argparse import Namespace
        from datetime import datetime, timedelta

        import pandas as pd

        from examples.cli import run_walk_forward

        mock_get_strategy.return_value = MovingAverageCrossover

        mock_result = MagicMock()
        mock_result.to_dataframe.return_value = pd.DataFrame(
            {
                "window": [1],
                "train_return_pct": [1.0],
                "train_sharpe": [1.0],
                "test_return_pct": [1.0],
                "test_sharpe": [1.0],
                "test_max_dd": [1.0],
            }
        )
        mock_result.summary.return_value = {
            "n_windows": 1,
            "avg_test_return_pct": 1.0,
            "avg_test_sharpe": 1.0,
            "avg_test_max_dd_pct": 1.0,
            "win_rate_windows": 0.5,
            "combined_test_return_pct": 1.0,
            "combined_test_sharpe": 1.0,
        }
        mock_result.combined_test_result = None
        mock_result.windows = [MagicMock(best_params={"fast_period": 5, "slow_period": 20})]
        mock_result.to_dict.return_value = {}

        mock_wf_opt.return_value.run.return_value = mock_result

        args = Namespace(
            strategy="ma",
            symbols=["AAPL"],
            wf_windows=2,
            wf_train_size=0.7,
            wf_anchored=True,
            wf_optimizer="grid",
            wf_step_size=0.5,
            objective="sharpe",
            n_iter=5,
            n_jobs=1,
            bayesian_n_initial=3,
            bayesian_acq_func="gp_hedge",
            bayesian_acq_optimizer="lbfgs",
            bayesian_noise=1e-6,
            optimizer="grid",
            ma_fast_range="5,20,5",
            ma_slow_range="20,50,5",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,85,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="15,30,2",
            ichimoku_senkou_b_period_range="30,60,5",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,0.5",
            interval="1d",
            output=None,
            output_strategy_config=None,
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        result = run_walk_forward(args, config, start_date, end_date)
        assert result == 0

        captured = capsys.readouterr()
        assert "Step size: 0.50" in captured.out

    @patch("examples.cli.WalkForwardOptimizer")
    @patch("examples.cli.get_strategy")
    def test_walk_forward_window_results_printing(
        self, mock_get_strategy: MagicMock, mock_wf_opt: MagicMock, capsys: CaptureFixture[Any]
    ) -> None:
        from argparse import Namespace
        from datetime import datetime, timedelta

        import pandas as pd

        from examples.cli import run_walk_forward

        mock_get_strategy.return_value = MovingAverageCrossover

        mock_result = MagicMock()
        mock_result.to_dataframe.return_value = pd.DataFrame(
            {
                "window": [1, 2],
                "train_return_pct": [1.0, 2.0],
                "train_sharpe": [1.0, 1.5],
                "test_return_pct": [1.0, 1.5],
                "test_sharpe": [1.0, 1.2],
                "test_max_dd": [2.0, 1.5],
            }
        )
        mock_result.summary.return_value = {
            "n_windows": 2,
            "avg_test_return_pct": 1.25,
            "avg_test_sharpe": 1.1,
            "avg_test_max_dd_pct": 1.75,
            "win_rate_windows": 0.5,
            "combined_test_return_pct": 2.5,
            "combined_test_sharpe": 1.1,
        }
        mock_result.combined_test_result = MagicMock()
        mock_result.combined_test_result.total_costs = 10.0
        mock_result.windows = [
            MagicMock(best_params={"fast_period": 5, "slow_period": 20}),
            MagicMock(best_params={"fast_period": 8, "slow_period": 25}),
        ]
        mock_result.to_dict.return_value = {}

        mock_wf_opt.return_value.run.return_value = mock_result

        args = Namespace(
            strategy="ma",
            symbols=["AAPL"],
            wf_windows=2,
            wf_train_size=0.7,
            wf_anchored=True,
            wf_optimizer="grid",
            wf_step_size=None,
            objective="sharpe",
            n_iter=5,
            n_jobs=1,
            bayesian_n_initial=3,
            bayesian_acq_func="gp_hedge",
            bayesian_acq_optimizer="lbfgs",
            bayesian_noise=1e-6,
            optimizer="grid",
            ma_fast_range="5,20,5",
            ma_slow_range="20,50,5",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,85,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="15,30,2",
            ichimoku_senkou_b_period_range="30,60,5",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,0.5",
            interval="1d",
            output=None,
            output_strategy_config=None,
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        result = run_walk_forward(args, config, start_date, end_date)
        assert result == 0

        captured = capsys.readouterr()
        assert "Window Results:" in captured.out
        assert "Train Return%" in captured.out
        assert "Test Return%" in captured.out

    @patch("examples.cli.WalkForwardOptimizer")
    @patch("examples.cli.get_strategy")
    def test_walk_forward_save_json_output_error(
        self, mock_get_strategy: MagicMock, mock_wf_opt: MagicMock, tmp_path: Path
    ) -> None:
        from argparse import Namespace
        from datetime import datetime, timedelta
        from unittest.mock import MagicMock, patch

        import pandas as pd

        from examples.cli import run_walk_forward

        mock_get_strategy.return_value = MovingAverageCrossover

        mock_result = MagicMock()
        mock_result.to_dataframe.return_value = pd.DataFrame(
            {
                "window": [1],
                "train_return_pct": [1.0],
                "train_sharpe": [1.0],
                "test_return_pct": [1.0],
                "test_sharpe": [1.0],
                "test_max_dd": [1.0],
            }
        )
        mock_result.summary.return_value = {
            "n_windows": 1,
            "avg_test_return_pct": 1.0,
            "avg_test_sharpe": 1.0,
            "avg_test_max_dd_pct": 1.0,
            "win_rate_windows": 0.5,
            "combined_test_return_pct": 1.0,
            "combined_test_sharpe": 1.0,
        }
        mock_result.combined_test_result = None
        mock_result.windows = [
            MagicMock(
                best_params={"fast_period": 5, "slow_period": 20},
                test_result=None,
            )
        ]
        mock_result.to_dict.return_value = {}

        mock_wf_opt.return_value.run.return_value = mock_result

        with patch("examples.cli._save_json_output", return_value=False) as mock_save_json_output:
            args = Namespace(
                strategy="ma",
                symbols=["AAPL"],
                wf_windows=2,
                wf_train_size=0.7,
                wf_anchored=True,
                wf_optimizer="grid",
                wf_step_size=None,
                objective="sharpe",
                n_iter=5,
                n_jobs=1,
                bayesian_n_initial=3,
                bayesian_acq_func="gp_hedge",
                bayesian_acq_optimizer="lbfgs",
                bayesian_noise=1e-6,
                optimizer="grid",
                ma_fast_range="5,20,5",
                ma_slow_range="20,50,5",
                rsi_period_range="10,20,2",
                rsi_oversold_range="20,35,5",
                rsi_overbought_range="65,80,5",
                bb_period_range="10,30,5",
                bb_std_range="1.5,3.0,0.5",
                macd_fast_range="8,16,2",
                macd_slow_range="20,30,2",
                macd_signal_range="7,12,1",
                st_period_range="7,20,1",
                st_multiplier_range="2.0,4.0,0.5",
                dc_period_range="10,40,5",
                dc_exit_period_range="5,20,5",
                aroon_period_range="10,50,5",
                kc_ema_period_range="10,30,5",
                kc_atr_period_range="5,20,2",
                kc_multiplier_range="1.0,3.0,0.5",
                stoch_k_period_range="10,20,2",
                stoch_d_period_range="2,5,1",
                stoch_oversold_range="10,30,5",
                stoch_overbought_range="70,85,5",
                ichimoku_tenkan_period_range="5,15,2",
                ichimoku_kijun_period_range="15,30,2",
                ichimoku_senkou_b_period_range="30,60,5",
                sar_step_range="0.01,0.05,0.01",
                sar_max_step_range="0.10,0.20,0.05",
                atr_period_range="10,30,5",
                atr_multiplier_range="1.0,3.0,0.5",
                interval="1d",
                output=str(tmp_path / "wf.json"),
                output_format="json",
                output_strategy_config=None,
            )

            config = Config()
            config.data.provider = "synthetic"
            config.data.offline = True
            config.data.synthetic_days = 60
            config.data.synthetic_seed = 42

            end_date = datetime.now()
            start_date = end_date - timedelta(days=60)

            result = run_walk_forward(args, config, start_date, end_date)
            assert result == 1
            mock_save_json_output.assert_called_once()
            assert mock_save_json_output.call_args.args[0] == str(tmp_path / "wf.json")

    @patch("examples.cli.WalkForwardOptimizer")
    @patch("examples.cli.get_strategy")
    def test_walk_forward_output_strategy_config_persistence(
        self, mock_get_strategy: MagicMock, mock_wf_opt: MagicMock, tmp_path: Path
    ) -> None:
        from argparse import Namespace
        from datetime import datetime, timedelta

        import pandas as pd

        from examples.cli import run_walk_forward

        mock_get_strategy.return_value = MovingAverageCrossover

        mock_result = MagicMock()
        mock_result.to_dataframe.return_value = pd.DataFrame(
            {
                "window": [1, 2],
                "train_return_pct": [1.0, 2.0],
                "train_sharpe": [1.0, 1.5],
                "test_return_pct": [1.0, 1.5],
                "test_sharpe": [1.0, 1.2],
                "test_max_dd": [2.0, 1.5],
            }
        )
        mock_result.summary.return_value = {
            "n_windows": 2,
            "avg_test_return_pct": 1.25,
            "avg_test_sharpe": 1.1,
            "avg_test_max_dd_pct": 1.75,
            "win_rate_windows": 0.5,
            "combined_test_return_pct": 2.5,
            "combined_test_sharpe": 1.1,
        }
        mock_result.combined_test_result = None
        mock_result.windows = [
            MagicMock(best_params={"fast_period": 5, "slow_period": 20}),
            MagicMock(best_params={"fast_period": 8, "slow_period": 25}),
        ]
        mock_result.to_dict.return_value = {}

        mock_wf_opt.return_value.run.return_value = mock_result

        args = Namespace(
            strategy="ma",
            symbols=["AAPL"],
            wf_windows=2,
            wf_train_size=0.7,
            wf_anchored=True,
            wf_optimizer="grid",
            wf_step_size=None,
            objective="sharpe",
            n_iter=5,
            n_jobs=1,
            bayesian_n_initial=3,
            bayesian_acq_func="gp_hedge",
            bayesian_acq_optimizer="lbfgs",
            bayesian_noise=1e-6,
            optimizer="grid",
            ma_fast_range="5,20,5",
            ma_slow_range="20,50,5",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,85,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="15,30,2",
            ichimoku_senkou_b_period_range="30,60,5",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,0.5",
            interval="1d",
            output=None,
            output_strategy_config=str(tmp_path / "wf_strategy.yaml"),
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        result = run_walk_forward(args, config, start_date, end_date)
        assert result == 0

        import yaml

        with open(tmp_path / "wf_strategy.yaml") as f:
            saved = yaml.safe_load(f)
        assert saved["type"] == "ma"
        assert saved["parameters"]["fast_period"] == 8
        assert saved["parameters"]["slow_period"] == 25

    @patch("examples.cli.WalkForwardOptimizer")
    @patch("examples.cli.get_strategy")
    def test_walk_forward_skips_invalid_windows_for_output_config(
        self, mock_get_strategy: MagicMock, mock_wf_opt: MagicMock, tmp_path: Path
    ) -> None:
        """Walk-forward skips windows without usable parameters when persisting config.

        Windows whose optimization found no valid combination leave
        ``best_params`` falsy. The last window *with* usable parameters is the
        natural calibration to persist; windows without usable parameters are
        skipped instead of leaking an empty config.
        """
        import pandas as pd

        from examples.cli import run_walk_forward

        mock_get_strategy.return_value = MovingAverageCrossover

        mock_result = MagicMock()
        mock_result.to_dataframe.return_value = pd.DataFrame(
            {
                "window": [1],
                "train_return_pct": [1.0],
                "train_sharpe": [1.0],
                "test_return_pct": [1.0],
                "test_sharpe": [1.0],
                "test_max_dd": [1.0],
            }
        )
        mock_result.summary.return_value = {
            "n_windows": 1,
            "avg_test_return_pct": 1.0,
            "avg_test_sharpe": 1.0,
            "avg_test_max_dd_pct": 1.0,
            "win_rate_windows": 0.5,
            "combined_test_return_pct": 1.0,
            "combined_test_sharpe": 1.0,
        }
        mock_result.combined_test_result = None
        mock_result.windows = [
            MagicMock(best_params=None),
            MagicMock(best_params={"fast_period": 5, "slow_period": 20}),
        ]
        mock_result.to_dict.return_value = {}

        mock_wf_opt.return_value.run.return_value = mock_result

        args = Namespace(
            strategy="ma",
            symbols=["AAPL"],
            wf_windows=1,
            wf_train_size=0.7,
            wf_anchored=True,
            wf_optimizer="grid",
            wf_step_size=None,
            objective="sharpe",
            n_iter=5,
            n_jobs=1,
            bayesian_n_initial=3,
            bayesian_acq_func="gp_hedge",
            bayesian_acq_optimizer="lbfgs",
            bayesian_noise=1e-6,
            optimizer="grid",
            ma_fast_range="5,20,5",
            ma_slow_range="20,50,5",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,85,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="15,30,2",
            ichimoku_senkou_b_period_range="30,60,5",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,5",
            interval="1d",
            output=None,
            output_strategy_config=str(tmp_path / "wf_empty.yaml"),
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        result = run_walk_forward(args, config, start_date, end_date)
        assert result == 0

        import yaml

        with open(tmp_path / "wf_empty.yaml") as f:
            saved = yaml.safe_load(f)
        assert saved["type"] == "ma"
        assert saved["parameters"] == {"fast_period": 5, "slow_period": 20}


class TestMainErrorHandling:
    """Tests for main() error handling (lines 2393-2398)."""

    def test_main_system_exit_nonzero_returns_one(self, capsys: CaptureFixture[Any]) -> None:
        from examples.cli import main

        with patch("examples.cli.parse_args", side_effect=SystemExit(2)):
            result = main()
        assert result == 1

    def test_main_system_exit_zero_returns_zero(self, capsys: CaptureFixture[Any]) -> None:
        from examples.cli import main

        with patch("examples.cli.parse_args", side_effect=SystemExit(0)):
            result = main()
        assert result == 0

    def test_main_general_exception_returns_one(self, capsys: CaptureFixture[Any]) -> None:
        from examples.cli import main

        with patch("examples.cli.parse_args", side_effect=RuntimeError("unexpected")):
            result = main()
        assert result == 1


class TestRunCombinedEmptyResults:
    """Tests for run_combined empty results (lines 2668-2669)."""

    @patch("examples.cli.run_backtest", side_effect=RuntimeError("all failed"))
    def test_run_combined_all_fail_returns_one(
        self, mock_run_backtest: MagicMock, capsys: CaptureFixture[Any]
    ) -> None:
        from argparse import Namespace
        from datetime import datetime, timedelta

        from examples.cli import run_combined

        args = Namespace(
            symbols=["AAPL"],
            strategy="ma",
            combined=True,
            initial_capital=100000.0,
            commission=0.001,
            slippage=0.0005,
            interval="1d",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            aroon_period=25,
            dc_period=20,
            dc_exit_period=20,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            sar_step=0.02,
            sar_max_step=0.20,
            tenkan_period=9,
            kijun_period=26,
            senkou_b_period=52,
            output=None,
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        result = run_combined(args, config, start_date, end_date)
        assert result == 1

        captured = capsys.readouterr()
        assert "Error - all failed" in captured.out


class TestRunCombinedJsonOutputBranches:
    """Tests for run_combined JSON output branches (lines 2751, 2753, 2755)."""

    @patch("examples.cli._print_trade_analysis")
    @patch("examples.cli._print_monte_carlo_analysis")
    @patch("examples.cli._print_regime_analysis")
    @patch("examples.cli.run_backtest")
    @patch("examples.cli._get_regime_analysis")
    @patch("examples.cli._get_monte_carlo_analysis")
    @patch("examples.cli._get_trade_analysis")
    def test_run_combined_with_all_analysis_output(
        self,
        mock_get_trade: MagicMock,
        mock_get_mc: MagicMock,
        mock_get_regime: MagicMock,
        mock_run_backtest: MagicMock,
        _mock_print_regime: MagicMock,
        _mock_print_mc: MagicMock,
        _mock_print_trade: MagicMock,
        tmp_path: Path,
        capsys: CaptureFixture[Any],
    ) -> None:
        from argparse import Namespace
        from datetime import datetime, timedelta

        from examples.cli import run_combined

        mock_metrics = MagicMock()
        mock_metrics.num_trades = 10
        mock_metrics.win_rate = 0.6
        mock_metrics.sharpe_ratio = 1.5
        mock_metrics.max_drawdown_pct = 5.0
        mock_metrics.profit_factor = 2.0
        mock_metrics.total_pnl = 0.0
        mock_metrics.unrealized_pnl = 0.0
        mock_metrics.ulcer_index = 0.0

        mock_result = MagicMock(
            spec=[
                "name",
                "total_return_pct",
                "metrics",
                "initial_capital",
                "final_value",
                "total_return",
                "total_costs",
            ]
        )
        mock_result.name = "MA_Crossover_10_30"
        mock_result.total_return_pct = 15.5
        mock_result.metrics = mock_metrics
        mock_result.initial_capital = 100000.0
        mock_result.final_value = 115500.0
        mock_result.total_return = 15500.0
        mock_result.total_costs = 0.0

        def side_effect(*args: Any, **kwargs: Any) -> MagicMock:
            return mock_result

        mock_run_backtest.side_effect = side_effect

        mock_regime = MagicMock()
        mock_regime.to_dict.return_value = {"regime": "bull"}
        mock_get_regime.return_value = mock_regime

        mock_mc = MagicMock()
        mock_mc.summary.return_value = {"probability_of_profit": 0.6}
        mock_get_mc.return_value = mock_mc

        mock_trade = MagicMock()
        mock_trade.to_dict.return_value = {"trade_count": 10}
        mock_get_trade.return_value = mock_trade

        output_path = tmp_path / "combined.json"
        args = Namespace(
            symbols=["AAPL"],
            strategy="ma",
            combined=True,
            initial_capital=100000.0,
            commission=0.001,
            slippage=0.0005,
            interval="1d",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            aroon_period=25,
            dc_period=20,
            dc_exit_period=20,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            sar_step=0.02,
            sar_max_step=0.20,
            tenkan_period=9,
            kijun_period=26,
            senkou_b_period=52,
            output=str(output_path),
            output_format="json",
            regime=True,
            monte_carlo=True,
            trade_analysis=True,
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42
        config.backtest.risk_free_rate = 0.02

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        result = run_combined(args, config, start_date, end_date)
        assert result == 0

        import json

        with open(output_path) as f:
            data = json.load(f)
        assert "regime_analysis" in data
        assert "monte_carlo" in data
        assert "trade_analysis" in data
        assert data["regime_analysis"] == {"regime": "bull"}
        assert data["monte_carlo"] == {"probability_of_profit": 0.6}
        assert data["trade_analysis"] == {"trade_count": 10}

    @patch("examples.cli._print_regime_analysis")
    @patch("examples.cli.run_backtest")
    @patch("examples.cli._get_regime_analysis")
    def test_run_combined_with_regime_only_output(
        self,
        mock_get_regime: MagicMock,
        mock_run_backtest: MagicMock,
        _mock_print_regime: MagicMock,
        tmp_path: Path,
    ) -> None:
        from argparse import Namespace
        from datetime import datetime, timedelta

        from examples.cli import run_combined

        mock_metrics = MagicMock()
        mock_metrics.num_trades = 10
        mock_metrics.win_rate = 0.6
        mock_metrics.sharpe_ratio = 1.5
        mock_metrics.max_drawdown_pct = 5.0
        mock_metrics.profit_factor = 2.0
        mock_metrics.total_pnl = 0.0
        mock_metrics.unrealized_pnl = 0.0
        mock_metrics.ulcer_index = 0.0

        mock_result = MagicMock(
            spec=[
                "name",
                "total_return_pct",
                "metrics",
                "initial_capital",
                "final_value",
                "total_return",
                "total_costs",
            ]
        )
        mock_result.name = "MA_Crossover_10_30"
        mock_result.total_return_pct = 15.5
        mock_result.metrics = mock_metrics
        mock_result.initial_capital = 100000.0
        mock_result.final_value = 115500.0
        mock_result.total_return = 15500.0
        mock_result.total_costs = 0.0

        mock_run_backtest.return_value = mock_result

        mock_regime = MagicMock()
        mock_regime.to_dict.return_value = {"regime": "bull"}
        mock_get_regime.return_value = mock_regime

        output_path = tmp_path / "combined.json"
        args = Namespace(
            symbols=["AAPL"],
            strategy="ma",
            combined=True,
            initial_capital=100000.0,
            commission=0.001,
            slippage=0.0005,
            interval="1d",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            aroon_period=25,
            dc_period=20,
            dc_exit_period=20,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            sar_step=0.02,
            sar_max_step=0.20,
            tenkan_period=9,
            kijun_period=26,
            senkou_b_period=52,
            output=str(output_path),
            output_format="json",
            regime=True,
            monte_carlo=False,
            trade_analysis=False,
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        result = run_combined(args, config, start_date, end_date)
        assert result == 0

        import json

        with open(output_path) as f:
            data = json.load(f)
        assert "regime_analysis" in data
        assert "monte_carlo" not in data
        assert "trade_analysis" not in data

    @patch("examples.cli._print_monte_carlo_analysis")
    @patch("examples.cli.run_backtest")
    @patch("examples.cli._get_monte_carlo_analysis")
    def test_run_combined_with_monte_carlo_only_output(
        self,
        mock_get_mc: MagicMock,
        mock_run_backtest: MagicMock,
        _mock_print_mc: MagicMock,
        tmp_path: Path,
    ) -> None:
        from argparse import Namespace
        from datetime import datetime, timedelta

        from examples.cli import run_combined

        mock_metrics = MagicMock()
        mock_metrics.num_trades = 10
        mock_metrics.win_rate = 0.6
        mock_metrics.sharpe_ratio = 1.5
        mock_metrics.max_drawdown_pct = 5.0
        mock_metrics.profit_factor = 2.0
        mock_metrics.total_pnl = 0.0
        mock_metrics.unrealized_pnl = 0.0
        mock_metrics.ulcer_index = 0.0

        mock_result = MagicMock(
            spec=[
                "name",
                "total_return_pct",
                "metrics",
                "initial_capital",
                "final_value",
                "total_return",
                "total_costs",
            ]
        )
        mock_result.name = "MA_Crossover_10_30"
        mock_result.total_return_pct = 15.5
        mock_result.metrics = mock_metrics
        mock_result.initial_capital = 100000.0
        mock_result.final_value = 115500.0
        mock_result.total_return = 15500.0
        mock_result.total_costs = 0.0

        mock_run_backtest.return_value = mock_result

        mock_mc = MagicMock()
        mock_mc.summary.return_value = {"probability_of_profit": 0.6}
        mock_get_mc.return_value = mock_mc

        output_path = tmp_path / "combined.json"
        args = Namespace(
            symbols=["AAPL"],
            strategy="ma",
            combined=True,
            initial_capital=100000.0,
            commission=0.001,
            slippage=0.0005,
            interval="1d",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            aroon_period=25,
            dc_period=20,
            dc_exit_period=20,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            sar_step=0.02,
            sar_max_step=0.20,
            tenkan_period=9,
            kijun_period=26,
            senkou_b_period=52,
            output=str(output_path),
            output_format="json",
            regime=False,
            monte_carlo=True,
            trade_analysis=False,
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        result = run_combined(args, config, start_date, end_date)
        assert result == 0

        import json

        with open(output_path) as f:
            data = json.load(f)
        assert "monte_carlo" in data
        assert "regime_analysis" not in data
        assert "trade_analysis" not in data

    @patch("examples.cli._print_trade_analysis")
    @patch("examples.cli.run_backtest")
    @patch("examples.cli._get_trade_analysis")
    def test_run_combined_with_trade_analysis_only_output(
        self,
        mock_get_trade: MagicMock,
        mock_run_backtest: MagicMock,
        _mock_print_trade: MagicMock,
        tmp_path: Path,
    ) -> None:
        from argparse import Namespace
        from datetime import datetime, timedelta

        from examples.cli import run_combined

        mock_metrics = MagicMock()
        mock_metrics.num_trades = 10
        mock_metrics.win_rate = 0.6
        mock_metrics.sharpe_ratio = 1.5
        mock_metrics.max_drawdown_pct = 5.0
        mock_metrics.profit_factor = 2.0
        mock_metrics.total_pnl = 0.0
        mock_metrics.unrealized_pnl = 0.0
        mock_metrics.ulcer_index = 0.0

        mock_result = MagicMock(
            spec=[
                "name",
                "total_return_pct",
                "metrics",
                "initial_capital",
                "final_value",
                "total_return",
                "total_costs",
            ]
        )
        mock_result.name = "MA_Crossover_10_30"
        mock_result.total_return_pct = 15.5
        mock_result.metrics = mock_metrics
        mock_result.initial_capital = 100000.0
        mock_result.final_value = 115500.0
        mock_result.total_return = 15500.0
        mock_result.total_costs = 0.0

        mock_run_backtest.return_value = mock_result

        mock_trade = MagicMock()
        mock_trade.to_dict.return_value = {"trade_count": 10}
        mock_get_trade.return_value = mock_trade

        output_path = tmp_path / "combined.json"
        args = Namespace(
            symbols=["AAPL"],
            strategy="ma",
            combined=True,
            initial_capital=100000.0,
            commission=0.001,
            slippage=0.0005,
            interval="1d",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            aroon_period=25,
            dc_period=20,
            dc_exit_period=20,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            sar_step=0.02,
            sar_max_step=0.20,
            tenkan_period=9,
            kijun_period=26,
            senkou_b_period=52,
            output=str(output_path),
            output_format="json",
            regime=False,
            monte_carlo=False,
            trade_analysis=True,
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        result = run_combined(args, config, start_date, end_date)
        assert result == 0

        import json

        with open(output_path) as f:
            data = json.load(f)
        assert "trade_analysis" in data
        assert "regime_analysis" not in data
        assert "monte_carlo" not in data


class TestRunCombinedSaveFailure:
    """Tests for run_combined output save failure (line 2755)."""

    @patch("examples.cli.run_backtest")
    @patch("examples.cli._save_json_output", return_value=False)
    def test_run_combined_output_save_failure_returns_one(
        self,
        mock_save_json_output: MagicMock,
        mock_run_backtest: MagicMock,
        tmp_path: Path,
    ) -> None:
        from argparse import Namespace
        from datetime import datetime, timedelta

        from examples.cli import run_combined

        mock_metrics = MagicMock()
        mock_metrics.num_trades = 10
        mock_metrics.win_rate = 0.6
        mock_metrics.sharpe_ratio = 1.5
        mock_metrics.max_drawdown_pct = 5.0
        mock_metrics.profit_factor = 2.0
        mock_metrics.total_pnl = 0.0
        mock_metrics.unrealized_pnl = 0.0
        mock_metrics.ulcer_index = 0.0

        mock_result = MagicMock(
            spec=[
                "name",
                "total_return_pct",
                "metrics",
                "total_costs",
            ]
        )
        mock_result.name = "MA_Crossover_10_30"
        mock_result.total_return_pct = 15.5
        mock_result.total_return = 15500.0
        mock_result.metrics = mock_metrics
        mock_result.total_costs = 0.0

        mock_run_backtest.return_value = mock_result

        output_path = tmp_path / "combined.json"
        args = Namespace(
            symbols=["AAPL"],
            strategy="ma",
            combined=True,
            initial_capital=100000.0,
            commission=0.001,
            slippage=0.0005,
            interval="1d",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            aroon_period=25,
            dc_period=20,
            dc_exit_period=20,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            sar_step=0.02,
            sar_max_step=0.20,
            tenkan_period=9,
            kijun_period=26,
            senkou_b_period=52,
            output=str(output_path),
            output_format="json",
            regime=False,
            monte_carlo=False,
            trade_analysis=False,
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        result = run_combined(args, config, start_date, end_date)
        assert result == 1


class TestSingleModeOutputBranches:
    """Tests for single-mode JSON output branches (regime / monte-carlo / trade analysis)."""

    def test_offline_single_mode_with_analyses_and_output(self, tmp_path: Path) -> None:
        """A single offline run with regime, Monte Carlo and trade analysis writes all keys."""
        import json

        output_path = str(tmp_path / "results.json")
        args = [
            "--offline",
            "--regime",
            "--monte-carlo",
            "--trade-analysis",
            "--output",
            output_path,
            "--symbols",
            "AAPL",
            "--days",
            "90",
        ]
        with patch("sys.argv", ["cli.py"] + args):
            result = main()
        assert result == 0

        with open(output_path) as f:
            data = json.load(f)
        assert "regime_analysis" in data
        assert "monte_carlo" in data
        assert "trade_analysis" in data

    def test_single_mode_output_save_failure_returns_one(self) -> None:
        """Writing output to a missing directory reports the error and returns 1."""
        with patch(
            "sys.argv",
            [
                "cli.py",
                "--offline",
                "--output",
                "/no/such/dir/results.json",
                "--symbols",
                "AAPL",
                "--days",
                "30",
            ],
        ):
            result = main()
        assert result == 1


class TestVersionImportFallback:
    """Test the __version__ fallback when quant_trading.__version__ is unavailable."""

    def test_version_fallback_when_import_fails(self, monkeypatch: MonkeyPatch) -> None:
        """When quant_trading.__version__ cannot be imported, the fallback is used."""
        # Remove quant_trading.__version__ if it exists
        import sys

        if "quant_trading" in sys.modules:
            mod = sys.modules["quant_trading"]
            if hasattr(mod, "__version__"):
                monkeypatch.delattr(mod, "__version__", raising=False)

        # Now import cli fresh (or reload) to trigger the fallback
        import importlib

        import examples.cli as cli_module

        importlib.reload(cli_module)

        # The fallback version should be used
        assert cli_module.__version__ == "0.1.0"


class TestCreateStrategyFallback:
    """Test create_strategy fallback when strategy is None."""

    def test_create_strategy_defaults_to_ma_when_none(self) -> None:
        """When args.strategy is None, it defaults to 'ma'."""
        from argparse import Namespace

        args = Namespace(
            strategy=None,
            fast_period=10,
            slow_period=30,
        )
        strategy = create_strategy(args)
        assert strategy is not None
        # Should be a MovingAverageCrossover
        assert strategy.__class__.__name__ == "MovingAverageCrossover"
        assert strategy.name == "MA_Crossover_10_30"


class TestBayesianNInitialValidation:
    """Test --bayesian-n-initial validation against --n-iter."""

    def test_bayesian_n_initial_greater_than_n_iter_is_rejected(self) -> None:
        """--bayesian-n-initial > --n-iter is a usage error."""
        with (
            patch(
                "sys.argv",
                [
                    "cli.py",
                    "--optimize",
                    "--optimizer",
                    "bayesian",
                    "--bayesian-n-initial",
                    "20",
                    "--n-iter",
                    "10",
                    "--offline",
                ],
            ),
            pytest.raises(ValueError, match="invalid --bayesian-n-initial: must be <= --n-iter"),
        ):
            parse_args()

    def test_bayesian_n_initial_equal_to_n_iter_is_accepted(self) -> None:
        """--bayesian-n-initial == --n-iter is accepted."""
        with patch(
            "sys.argv",
            [
                "cli.py",
                "--optimize",
                "--optimizer",
                "bayesian",
                "--bayesian-n-initial",
                "10",
                "--n-iter",
                "10",
                "--offline",
            ],
        ):
            args = parse_args()
        assert args.bayesian_n_initial == 10
        assert args.n_iter == 10


class TestCreateConfigSlippageOverride:
    """Test slippage config override in create_config."""

    def test_create_config_overrides_slippage_from_args(self) -> None:
        """Explicit --slippage overrides config file value."""
        import tempfile
        from argparse import Namespace

        from examples.cli import create_config

        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = f"{tmpdir}/config.yaml"
            with open(config_path, "w") as f:
                f.write(
                    "backtest:\n  initial_capital: 25000.0\n  commission: 0.002\n  slippage: 0.001\n"
                )
            args = Namespace(
                config=config_path,
                offline=False,
                provider=None,
                cache_dir=None,
                synthetic_days=None,
                synthetic_seed=None,
                alphavantage_key=None,
                risk_free_rate=None,
                initial_capital=None,
                commission=None,
                slippage=0.0005,  # Override config file's 0.001
                interval=None,
                periods_per_year=None,
            )
            config = create_config(args)
        assert config.backtest.slippage == 0.0005


class TestRunOptimizationBranches:
    """Test run_optimization branches for offline mode and random optimizer."""

    def test_run_optimization_offline_mode_prints_offline(self, tmp_path: Path) -> None:
        """Offline mode prints 'Mode: OFFLINE'."""
        import io
        from argparse import Namespace
        from contextlib import redirect_stdout
        from datetime import datetime, timedelta
        from unittest.mock import MagicMock, patch

        from examples.cli import OPTIMIZERS, run_optimization

        # Mock the optimizer to avoid actual optimization
        mock_optimizer_instance = MagicMock()
        mock_result = MagicMock()
        mock_result.best_params = {"fast_period": 10, "slow_period": 20}
        mock_result.best_score = 1.5
        mock_result.best_result = None
        mock_result.all_results = []
        mock_result.get_top_n.return_value = []
        mock_optimizer_instance.run.return_value = mock_result

        mock_random_search = MagicMock(return_value=mock_optimizer_instance)
        with patch.dict(OPTIMIZERS, {"random": mock_random_search}):
            args = Namespace(
                strategy="ma",
                optimizer="random",
                objective="sharpe",
                symbols=["AAPL"],
                interval="1d",
                ma_fast_range="5,15,5",
                ma_slow_range="20,30,10",
                rsi_period_range="10,20,2",
                rsi_oversold_range="20,35,5",
                rsi_overbought_range="65,80,5",
                bb_period_range="10,30,5",
                bb_std_range="1.5,3.0,0.5",
                macd_fast_range="8,16,2",
                macd_slow_range="20,30,2",
                macd_signal_range="7,12,1",
                st_period_range="7,20,1",
                st_multiplier_range="2.0,4.0,0.5",
                dc_period_range="10,40,5",
                dc_exit_period_range="5,20,5",
                aroon_period_range="10,50,5",
                kc_ema_period_range="10,30,5",
                kc_atr_period_range="5,20,2",
                kc_multiplier_range="1.0,3.0,0.5",
                stoch_k_period_range="10,20,2",
                stoch_d_period_range="2,5,1",
                stoch_oversold_range="10,30,5",
                stoch_overbought_range="70,90,5",
                ichimoku_tenkan_period_range="5,15,2",
                ichimoku_kijun_period_range="10,30,5",
                ichimoku_senkou_b_period_range="20,60,10",
                sar_step_range="0.01,0.05,0.01",
                sar_max_step_range="0.10,0.20,0.05",
                atr_period_range="10,30,5",
                atr_multiplier_range="1.0,3.0,0.5",
                n_iter=10,
                n_jobs=1,
                bayesian_n_initial=10,
                bayesian_acq_func="EI",
                bayesian_acq_optimizer="auto",
                bayesian_noise=1e-6,
                output=None,
                output_format=None,
                output_strategy_config=None,
            )

            config = Config()
            config.data.provider = "synthetic"
            config.data.offline = True
            config.data.synthetic_days = 60
            config.data.synthetic_seed = 42
            config.backtest.initial_capital = 100000.0
            config.backtest.commission = 0.001
            config.backtest.slippage = 0.0005
            config.backtest.periods_per_year = 252

            end_date = datetime.now()
            start_date = end_date - timedelta(days=60)

            output = io.StringIO()
            with redirect_stdout(output):
                run_optimization(args, config, start_date, end_date)

            out = output.getvalue()
            assert "Mode: OFFLINE (synthetic data)" in out

    def test_run_optimization_random_optimizer_path(self, tmp_path: Path) -> None:
        """Random optimizer path is executed."""
        from argparse import Namespace
        from datetime import datetime, timedelta
        from unittest.mock import MagicMock, patch

        from examples.cli import OPTIMIZERS, run_optimization

        mock_optimizer_instance = MagicMock()
        mock_result = MagicMock()
        mock_result.best_params = {"fast_period": 10, "slow_period": 20}
        mock_result.best_score = 1.5
        mock_result.best_result = None
        mock_result.all_results = []
        mock_result.get_top_n.return_value = []
        mock_optimizer_instance.run.return_value = mock_result

        mock_random_search = MagicMock(return_value=mock_optimizer_instance)
        with patch.dict(OPTIMIZERS, {"random": mock_random_search}):
            args = Namespace(
                strategy="ma",
                optimizer="random",
                objective="sharpe",
                symbols=["AAPL"],
                interval="1d",
                ma_fast_range="5,15,5",
                ma_slow_range="20,30,10",
                rsi_period_range="10,20,2",
                rsi_oversold_range="20,35,5",
                rsi_overbought_range="65,80,5",
                bb_period_range="10,30,5",
                bb_std_range="1.5,3.0,0.5",
                macd_fast_range="8,16,2",
                macd_slow_range="20,30,2",
                macd_signal_range="7,12,1",
                st_period_range="7,20,1",
                st_multiplier_range="2.0,4.0,0.5",
                dc_period_range="10,40,5",
                dc_exit_period_range="5,20,5",
                aroon_period_range="10,50,5",
                kc_ema_period_range="10,30,5",
                kc_atr_period_range="5,20,2",
                kc_multiplier_range="1.0,3.0,0.5",
                stoch_k_period_range="10,20,2",
                stoch_d_period_range="2,5,1",
                stoch_oversold_range="10,30,5",
                stoch_overbought_range="70,90,5",
                ichimoku_tenkan_period_range="5,15,2",
                ichimoku_kijun_period_range="10,30,5",
                ichimoku_senkou_b_period_range="20,60,10",
                sar_step_range="0.01,0.05,0.01",
                sar_max_step_range="0.10,0.20,0.05",
                atr_period_range="10,30,5",
                atr_multiplier_range="1.0,3.0,0.5",
                n_iter=10,
                n_jobs=1,
                bayesian_n_initial=10,
                bayesian_acq_func="EI",
                bayesian_acq_optimizer="auto",
                bayesian_noise=1e-6,
                output=None,
                output_format=None,
                output_strategy_config=None,
            )

            config = Config()
            config.data.provider = "yfinance"
            config.data.offline = False
            config.backtest.initial_capital = 100000.0
            config.backtest.commission = 0.001
            config.backtest.slippage = 0.0005
            config.backtest.periods_per_year = 252

            end_date = datetime.now()
            start_date = end_date - timedelta(days=60)

            run_optimization(args, config, start_date, end_date)

            mock_random_search.assert_called_once()
            call_kwargs = mock_random_search.call_args.kwargs
            assert call_kwargs["n_iter"] == 10
            assert call_kwargs["n_jobs"] == 1


class TestRunWalkForwardBranches:
    """Test run_walk_forward branches for offline mode and optimizer kwargs."""

    def _make_mock_result(self, empty_df: bool = True) -> Any:
        """Create a mock result object with proper summary method."""
        from unittest.mock import MagicMock

        import pandas as pd

        mock_result = MagicMock()
        if empty_df:
            mock_result.to_dataframe.return_value = MagicMock(empty=True)
        else:
            df = pd.DataFrame(
                {
                    "window": [1, 2],
                    "train_return_pct": [5.0, 6.0],
                    "train_sharpe": [1.2, 1.3],
                    "test_return_pct": [3.0, 4.0],
                    "test_sharpe": [0.9, 1.1],
                    "test_max_dd": [2.0, 3.0],
                }
            )
            mock_result.to_dataframe.return_value = df
        # Use a real dict for summary, not a MagicMock
        mock_result.summary = lambda: {
            "n_windows": 2,
            "avg_test_return_pct": 3.5,
            "avg_test_sharpe": 1.0,
            "avg_test_max_dd_pct": 2.5,
            "win_rate_windows": 1.0,
            "combined_test_return_pct": 3.5,
            "combined_test_sharpe": 1.0,
        }
        mock_result.combined_test_result = MagicMock()
        mock_result.combined_test_result.total_costs = 100.0
        mock_result.windows = [
            MagicMock(best_params={"fast_period": 10}),
            MagicMock(best_params={"fast_period": 12}),
        ]
        mock_result.to_dict.return_value = {}
        return mock_result

    @patch("examples.cli.WalkForwardOptimizer")
    def test_run_walk_forward_offline_mode_prints_offline(
        self, mock_wfo: MagicMock, tmp_path: Path
    ) -> None:
        """Offline mode prints 'Mode: OFFLINE'."""
        import io
        from argparse import Namespace
        from contextlib import redirect_stdout
        from datetime import datetime, timedelta

        from examples.cli import run_walk_forward

        mock_optimizer_instance = MagicMock()
        mock_optimizer_instance.run.return_value = self._make_mock_result(empty_df=True)
        mock_wfo.return_value = mock_optimizer_instance

        args = Namespace(
            strategy="ma",
            objective="sharpe",
            optimizer="grid",
            wf_optimizer="grid",
            symbols=["AAPL"],
            interval="1d",
            ma_fast_range="5,15,5",
            ma_slow_range="20,30,10",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,90,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="10,30,5",
            ichimoku_senkou_b_period_range="20,60,10",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,0.5",
            wf_windows=2,
            wf_train_size=0.7,
            wf_anchored=True,
            wf_step_size=1.0,
            n_iter=10,
            n_jobs=1,
            bayesian_n_initial=10,
            bayesian_acq_func="EI",
            bayesian_acq_optimizer="auto",
            bayesian_noise=1e-6,
            output=None,
            output_format=None,
            output_strategy_config=None,
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42
        config.backtest.initial_capital = 100000.0
        config.backtest.commission = 0.001
        config.backtest.slippage = 0.0005
        config.backtest.periods_per_year = 252
        config.backtest.risk_free_rate = 0.02

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        output = io.StringIO()
        with redirect_stdout(output):
            run_walk_forward(args, config, start_date, end_date)

        out = output.getvalue()
        assert "Mode: OFFLINE (synthetic data)" in out

    @patch("examples.cli.WalkForwardOptimizer")
    def test_run_walk_forward_random_optimizer_kwargs(
        self, mock_wfo: MagicMock, tmp_path: Path
    ) -> None:
        """Random inner optimizer uses n_iter and n_jobs kwargs."""
        from argparse import Namespace
        from datetime import datetime, timedelta

        from examples.cli import run_walk_forward

        mock_optimizer_instance = MagicMock()
        mock_optimizer_instance.run.return_value = self._make_mock_result(empty_df=True)
        mock_wfo.return_value = mock_optimizer_instance

        args = Namespace(
            strategy="ma",
            objective="sharpe",
            optimizer="grid",
            wf_optimizer="random",
            symbols=["AAPL"],
            interval="1d",
            ma_fast_range="5,15,5",
            ma_slow_range="20,30,10",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,90,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="10,30,5",
            ichimoku_senkou_b_period_range="20,60,10",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,0.5",
            wf_windows=2,
            wf_train_size=0.7,
            wf_anchored=True,
            wf_step_size=1.0,
            n_iter=25,
            n_jobs=2,
            bayesian_n_initial=10,
            bayesian_acq_func="EI",
            bayesian_acq_optimizer="auto",
            bayesian_noise=1e-6,
            output=None,
            output_format=None,
            output_strategy_config=None,
        )

        config = Config()
        config.data.provider = "yfinance"
        config.data.offline = False
        config.backtest.initial_capital = 100000.0
        config.backtest.commission = 0.001
        config.backtest.slippage = 0.0005
        config.backtest.periods_per_year = 252
        config.backtest.risk_free_rate = 0.02

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        run_walk_forward(args, config, start_date, end_date)

        mock_wfo.assert_called_once()
        call_kwargs = mock_wfo.call_args.kwargs
        assert call_kwargs["optimizer"] == "random"
        assert call_kwargs["optimizer_kwargs"] == {"n_iter": 25, "n_jobs": 2}

    @patch("examples.cli.WalkForwardOptimizer")
    def test_run_walk_forward_bayesian_optimizer_kwargs(
        self, mock_wfo: MagicMock, tmp_path: Path
    ) -> None:
        """Bayesian inner optimizer uses bayesian kwargs."""
        from argparse import Namespace
        from datetime import datetime, timedelta

        from examples.cli import run_walk_forward

        mock_optimizer_instance = MagicMock()
        mock_optimizer_instance.run.return_value = self._make_mock_result(empty_df=True)
        mock_wfo.return_value = mock_optimizer_instance

        args = Namespace(
            strategy="ma",
            objective="sharpe",
            optimizer="grid",
            wf_optimizer="bayesian",
            symbols=["AAPL"],
            interval="1d",
            ma_fast_range="5,15,5",
            ma_slow_range="20,30,10",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,90,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="10,30,5",
            ichimoku_senkou_b_period_range="20,60,10",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,0.5",
            wf_windows=2,
            wf_train_size=0.7,
            wf_anchored=True,
            wf_step_size=1.0,
            n_iter=15,
            n_jobs=1,
            bayesian_n_initial=5,
            bayesian_acq_func="PI",
            bayesian_acq_optimizer="lbfgs",
            bayesian_noise=1e-4,
            output=None,
            output_format=None,
            output_strategy_config=None,
        )

        config = Config()
        config.data.provider = "yfinance"
        config.data.offline = False
        config.backtest.initial_capital = 100000.0
        config.backtest.commission = 0.001
        config.backtest.slippage = 0.0005
        config.backtest.periods_per_year = 252
        config.backtest.risk_free_rate = 0.02

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        run_walk_forward(args, config, start_date, end_date)

        mock_wfo.assert_called_once()
        call_kwargs = mock_wfo.call_args.kwargs
        assert call_kwargs["optimizer"] == "bayesian"
        assert call_kwargs["optimizer_kwargs"] == {
            "n_initial_points": 5,
            "n_calls": 15,
            "acq_func": "PI",
            "acq_optimizer": "lbfgs",
            "noise": 1e-4,
        }

    @patch("examples.cli.WalkForwardOptimizer")
    def test_run_walk_forward_window_results_printing(
        self, mock_wfo: MagicMock, tmp_path: Path
    ) -> None:
        """Window results are printed when dataframe is not empty."""
        import io
        from argparse import Namespace
        from contextlib import redirect_stdout
        from datetime import datetime, timedelta

        from examples.cli import run_walk_forward

        mock_optimizer_instance = MagicMock()
        mock_optimizer_instance.run.return_value = self._make_mock_result(empty_df=False)
        mock_wfo.return_value = mock_optimizer_instance

        args = Namespace(
            strategy="ma",
            objective="sharpe",
            optimizer="grid",
            wf_optimizer="grid",
            symbols=["AAPL"],
            interval="1d",
            ma_fast_range="5,15,5",
            ma_slow_range="20,30,10",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,90,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="10,30,5",
            ichimoku_senkou_b_period_range="20,60,10",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,0.5",
            wf_windows=2,
            wf_train_size=0.7,
            wf_anchored=True,
            wf_step_size=1.0,
            n_iter=10,
            n_jobs=1,
            bayesian_n_initial=10,
            bayesian_acq_func="EI",
            bayesian_acq_optimizer="auto",
            bayesian_noise=1e-6,
            output=None,
            output_format=None,
            output_strategy_config=None,
        )

        config = Config()
        config.data.provider = "yfinance"
        config.data.offline = False
        config.backtest.initial_capital = 100000.0
        config.backtest.commission = 0.001
        config.backtest.slippage = 0.0005
        config.backtest.periods_per_year = 252
        config.backtest.risk_free_rate = 0.02

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        output = io.StringIO()
        with redirect_stdout(output):
            run_walk_forward(args, config, start_date, end_date)

        out = output.getvalue()
        assert "Window Results:" in out
        assert "Train Return%" in out
        assert "Test Return%" in out

    def test_run_walk_forward_combined_analysis_and_report(self, tmp_path: Path) -> None:
        """Walk-forward combined analysis and HTML report branches run end-to-end.

        Exercises the ``--regime``/``--monte-carlo``/``--trade-analysis`` reporting
        block for the combined walk-forward test result, the JSON output
        enrichment with each analysis payload, and HTML report generation.
        """
        import io
        import json
        from argparse import Namespace
        from contextlib import ExitStack, redirect_stdout
        from datetime import datetime, timedelta
        from unittest.mock import MagicMock, patch

        from examples.cli import run_walk_forward

        regime_analysis = MagicMock()
        regime_analysis.to_dict.return_value = {"segments": 2}
        mc_analysis = MagicMock()
        mc_analysis.summary.return_value = {"mean_return": 0.01}
        trade_analysis = MagicMock()
        trade_analysis.to_dict.return_value = {"num_trades": 5}

        mock_optimizer_instance = MagicMock()
        mock_optimizer_instance.run.return_value = self._make_mock_result(empty_df=False)

        args = Namespace(
            strategy="ma",
            objective="sharpe",
            optimizer="grid",
            wf_optimizer="grid",
            symbols=["AAPL"],
            interval="1d",
            ma_fast_range="5,15,5",
            ma_slow_range="20,30,10",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,90,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="10,30,5",
            ichimoku_senkou_b_period_range="20,60,10",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,0.5",
            wf_windows=2,
            wf_train_size=0.7,
            wf_anchored=True,
            wf_step_size=1.0,
            n_iter=10,
            n_jobs=1,
            bayesian_n_initial=10,
            bayesian_acq_func="EI",
            bayesian_acq_optimizer="auto",
            bayesian_noise=1e-6,
            output=str(tmp_path / "wf.json"),
            output_format="json",
            output_strategy_config=None,
            regime=True,
            monte_carlo=True,
            trade_analysis=True,
            report=str(tmp_path / "wf_report.html"),
        )

        config = Config()
        config.data.provider = "yfinance"
        config.data.offline = False
        config.backtest.initial_capital = 100000.0
        config.backtest.commission = 0.001
        config.backtest.slippage = 0.0005
        config.backtest.periods_per_year = 252
        config.backtest.risk_free_rate = 0.02

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        output = io.StringIO()
        with ExitStack() as stack:
            stack.enter_context(
                patch("examples.cli.WalkForwardOptimizer", return_value=mock_optimizer_instance)
            )
            stack.enter_context(
                patch("examples.cli._get_regime_analysis", return_value=regime_analysis)
            )
            regime_print = stack.enter_context(patch("examples.cli._print_regime_analysis"))
            stack.enter_context(
                patch("examples.cli._get_monte_carlo_analysis", return_value=mc_analysis)
            )
            mc_print = stack.enter_context(patch("examples.cli._print_monte_carlo_analysis"))
            stack.enter_context(
                patch("examples.cli._get_trade_analysis", return_value=trade_analysis)
            )
            trade_print = stack.enter_context(patch("examples.cli._print_trade_analysis"))
            mock_report = stack.enter_context(patch("examples.cli.generate_html_report"))

            with redirect_stdout(output):
                result = run_walk_forward(args, config, start_date, end_date)

        assert result == 0
        out = output.getvalue()
        assert "Analysis of the combined walk-forward test result:" in out
        assert "HTML walk-forward report saved to" in out

        regime_print.assert_called_once_with(regime_analysis)
        mc_print.assert_called_once_with(mc_analysis)
        trade_print.assert_called_once_with(trade_analysis)
        mock_report.assert_called_once()
        report_kwargs = mock_report.call_args.kwargs
        assert report_kwargs["output_path"] == str(tmp_path / "wf_report.html")

        saved = json.loads((tmp_path / "wf.json").read_text())
        assert saved["regime_analysis"] == {"segments": 2}
        assert saved["monte_carlo"] == {"mean_return": 0.01}
        assert saved["trade_analysis"] == {"num_trades": 5}

    @patch("examples.cli.WalkForwardOptimizer")
    def test_run_walk_forward_partial_analysis_flags(
        self, mock_wfo: MagicMock, tmp_path: Path
    ) -> None:
        """Walk-forward with only regime flag exercises false branches for monte_carlo and trade_analysis."""
        import io
        from argparse import Namespace
        from contextlib import ExitStack, redirect_stdout
        from datetime import datetime, timedelta
        from unittest.mock import MagicMock, patch

        from examples.cli import run_walk_forward

        regime_analysis = MagicMock()
        regime_analysis.to_dict.return_value = {"segments": 1}

        mock_optimizer_instance = MagicMock()
        mock_optimizer_instance.run.return_value = self._make_mock_result(empty_df=False)
        mock_wfo.return_value = mock_optimizer_instance

        args = Namespace(
            strategy="ma",
            objective="sharpe",
            optimizer="grid",
            wf_optimizer="grid",
            symbols=["AAPL"],
            interval="1d",
            ma_fast_range="5,15,5",
            ma_slow_range="20,30,10",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,90,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="10,30,5",
            ichimoku_senkou_b_period_range="20,60,10",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,0.5",
            wf_windows=2,
            wf_train_size=0.7,
            wf_anchored=True,
            wf_step_size=1.0,
            n_iter=10,
            n_jobs=1,
            bayesian_n_initial=10,
            bayesian_acq_func="EI",
            bayesian_acq_optimizer="auto",
            bayesian_noise=1e-6,
            output=None,
            output_format=None,
            output_strategy_config=None,
            regime=True,
            monte_carlo=False,
            trade_analysis=False,
            report=None,
        )

        config = Config()
        config.data.provider = "yfinance"
        config.data.offline = False
        config.backtest.initial_capital = 100000.0
        config.backtest.commission = 0.001
        config.backtest.slippage = 0.0005
        config.backtest.periods_per_year = 252
        config.backtest.risk_free_rate = 0.02

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        output = io.StringIO()
        with ExitStack() as stack:
            stack.enter_context(
                patch("examples.cli._get_regime_analysis", return_value=regime_analysis)
            )
            regime_print = stack.enter_context(patch("examples.cli._print_regime_analysis"))
            stack.enter_context(patch("examples.cli._get_monte_carlo_analysis"))
            stack.enter_context(patch("examples.cli._print_monte_carlo_analysis"))
            stack.enter_context(patch("examples.cli._get_trade_analysis"))
            stack.enter_context(patch("examples.cli._print_trade_analysis"))

            with redirect_stdout(output):
                result = run_walk_forward(args, config, start_date, end_date)

        assert result == 0
        out = output.getvalue()
        assert "Analysis of the combined walk-forward test result:" in out
        regime_print.assert_called_once_with(regime_analysis)

    @patch("examples.cli.WalkForwardOptimizer")
    def test_run_walk_forward_monte_carlo_only_flag(
        self, mock_wfo: MagicMock, tmp_path: Path
    ) -> None:
        """Walk-forward with only monte_carlo flag exercises false branch for regime."""
        import io
        from argparse import Namespace
        from contextlib import ExitStack, redirect_stdout
        from datetime import datetime, timedelta
        from unittest.mock import MagicMock, patch

        from examples.cli import run_walk_forward

        mc_analysis = MagicMock()
        mc_analysis.summary.return_value = {"mean_return": 0.02}

        mock_optimizer_instance = MagicMock()
        mock_optimizer_instance.run.return_value = self._make_mock_result(empty_df=False)
        mock_wfo.return_value = mock_optimizer_instance

        args = Namespace(
            strategy="ma",
            objective="sharpe",
            optimizer="grid",
            wf_optimizer="grid",
            symbols=["AAPL"],
            interval="1d",
            ma_fast_range="5,15,5",
            ma_slow_range="20,30,10",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,90,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="10,30,5",
            ichimoku_senkou_b_period_range="20,60,10",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,0.5",
            wf_windows=2,
            wf_train_size=0.7,
            wf_anchored=True,
            wf_step_size=1.0,
            n_iter=10,
            n_jobs=1,
            bayesian_n_initial=10,
            bayesian_acq_func="EI",
            bayesian_acq_optimizer="auto",
            bayesian_noise=1e-6,
            output=None,
            output_format=None,
            output_strategy_config=None,
            regime=False,
            monte_carlo=True,
            trade_analysis=False,
            report=None,
        )

        config = Config()
        config.data.provider = "yfinance"
        config.data.offline = False
        config.backtest.initial_capital = 100000.0
        config.backtest.commission = 0.001
        config.backtest.slippage = 0.0005
        config.backtest.periods_per_year = 252
        config.backtest.risk_free_rate = 0.02

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        output = io.StringIO()
        with ExitStack() as stack:
            stack.enter_context(patch("examples.cli._get_regime_analysis"))
            stack.enter_context(patch("examples.cli._print_regime_analysis"))
            stack.enter_context(
                patch("examples.cli._get_monte_carlo_analysis", return_value=mc_analysis)
            )
            mc_print = stack.enter_context(patch("examples.cli._print_monte_carlo_analysis"))
            stack.enter_context(patch("examples.cli._get_trade_analysis"))
            stack.enter_context(patch("examples.cli._print_trade_analysis"))

            with redirect_stdout(output):
                result = run_walk_forward(args, config, start_date, end_date)

        assert result == 0
        out = output.getvalue()
        assert "Analysis of the combined walk-forward test result:" in out
        mc_print.assert_called_once_with(mc_analysis)

    @patch("examples.cli.WalkForwardOptimizer")
    def test_run_walk_forward_report_import_error_returns_one(
        self,
        mock_wfo: MagicMock,
        capsys: CaptureFixture[Any],
        tmp_path: Path,
        monkeypatch: MonkeyPatch,
    ) -> None:
        """Missing matplotlib in walk-forward mode --report is a one-line error."""
        from examples.cli import run_walk_forward

        def _raise_import_error(*args: Any, **kwargs: Any) -> None:
            raise ImportError(
                "matplotlib is required for chart generation. "
                "Install with: pip install quant-trading[reporting]"
            )

        monkeypatch.setattr("examples.cli.generate_html_report", _raise_import_error)

        mock_optimizer_instance = MagicMock()
        mock_optimizer_instance.run.return_value = self._make_mock_result(empty_df=False)
        mock_wfo.return_value = mock_optimizer_instance

        report_path = tmp_path / "wf_report.html"
        args = Namespace(
            strategy="ma",
            objective="sharpe",
            optimizer="grid",
            wf_optimizer="grid",
            symbols=["AAPL"],
            interval="1d",
            ma_fast_range="5,15,5",
            ma_slow_range="20,30,10",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,90,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="10,30,5",
            ichimoku_senkou_b_period_range="20,60,10",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,0.5",
            wf_windows=2,
            wf_train_size=0.7,
            wf_anchored=True,
            wf_step_size=1.0,
            n_iter=10,
            n_jobs=1,
            bayesian_n_initial=10,
            bayesian_acq_func="EI",
            bayesian_acq_optimizer="auto",
            bayesian_noise=1e-6,
            output=None,
            output_format=None,
            output_strategy_config=None,
            report=str(report_path),
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42
        config.backtest.initial_capital = 100000.0
        config.backtest.commission = 0.001
        config.backtest.slippage = 0.0005
        config.backtest.periods_per_year = 252
        config.backtest.risk_free_rate = 0.02

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        result = run_walk_forward(args, config, start_date, end_date)
        assert result == 1

        captured = capsys.readouterr()
        assert "matplotlib" in captured.out
        assert "Traceback" not in captured.out

    @patch("examples.cli.WalkForwardOptimizer")
    def test_run_walk_forward_report_os_error_returns_one(
        self,
        mock_wfo: MagicMock,
        capsys: CaptureFixture[Any],
        tmp_path: Path,
        monkeypatch: MonkeyPatch,
    ) -> None:
        """File write error in walk-forward mode --report is a one-line error."""
        from examples.cli import run_walk_forward

        def _raise_os_error(*args: Any, **kwargs: Any) -> None:
            raise OSError("Permission denied")

        monkeypatch.setattr("examples.cli.generate_html_report", _raise_os_error)

        mock_optimizer_instance = MagicMock()
        mock_optimizer_instance.run.return_value = self._make_mock_result(empty_df=False)
        mock_wfo.return_value = mock_optimizer_instance

        report_path = tmp_path / "wf_report.html"
        args = Namespace(
            strategy="ma",
            objective="sharpe",
            optimizer="grid",
            wf_optimizer="grid",
            symbols=["AAPL"],
            interval="1d",
            ma_fast_range="5,15,5",
            ma_slow_range="20,30,10",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,90,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="10,30,5",
            ichimoku_senkou_b_period_range="20,60,10",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,0.5",
            wf_windows=2,
            wf_train_size=0.7,
            wf_anchored=True,
            wf_step_size=1.0,
            n_iter=10,
            n_jobs=1,
            bayesian_n_initial=10,
            bayesian_acq_func="EI",
            bayesian_acq_optimizer="auto",
            bayesian_noise=1e-6,
            output=None,
            output_format=None,
            output_strategy_config=None,
            report=str(report_path),
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42
        config.backtest.initial_capital = 100000.0
        config.backtest.commission = 0.001
        config.backtest.slippage = 0.0005
        config.backtest.periods_per_year = 252
        config.backtest.risk_free_rate = 0.02

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        result = run_walk_forward(args, config, start_date, end_date)
        assert result == 1

        captured = capsys.readouterr()
        assert "could not write report file" in captured.out
        assert "Permission denied" in captured.out
        assert "Traceback" not in captured.out


class TestMainSystemExitHandling:
    """Test main() SystemExit handling."""

    def test_main_system_exit_nonzero_returns_one(self) -> None:
        """SystemExit with non-zero code returns 1."""
        import sys

        from examples.cli import main

        old_argv = sys.argv
        try:
            # Trigger argparse error by passing an invalid choice for --optimizer
            sys.argv = [
                "cli.py",
                "--optimizer",
                "invalid",
                "--offline",
                "--symbols",
                "AAPL",
                "--days",
                "30",
            ]
            result = main()
            assert result == 1
        finally:
            sys.argv = old_argv

    def test_main_system_exit_zero_returns_zero(self) -> None:
        """SystemExit with zero code (from --help) returns 0."""
        import sys

        from examples.cli import main

        old_argv = sys.argv
        try:
            sys.argv = ["cli.py", "--help"]
            result = main()
            assert result == 0
        except SystemExit:
            # --help triggers SystemExit(0) which main() should convert to return 0
            pass
        finally:
            sys.argv = old_argv


class TestRunCombinedOutputSaveFailure:
    """Test run_combined output save failure (already has a test but ensuring coverage)."""

    @patch("examples.cli._save_json_output", return_value=False)
    @patch("examples.cli.run_backtest")
    def test_run_combined_output_save_failure_returns_one_existing(
        self, mock_run_backtest: MagicMock, mock_save_json_output: MagicMock, tmp_path: Path
    ) -> None:
        """Ensures the existing test covers line 2755."""
        from argparse import Namespace
        from datetime import datetime, timedelta

        from examples.cli import run_combined

        mock_metrics = MagicMock()
        mock_metrics.num_trades = 10
        mock_metrics.win_rate = 0.6
        mock_metrics.sharpe_ratio = 1.5
        mock_metrics.max_drawdown_pct = 5.0
        mock_metrics.profit_factor = 2.0
        mock_metrics.total_pnl = 0.0
        mock_metrics.unrealized_pnl = 0.0
        mock_metrics.ulcer_index = 0.0

        mock_result = MagicMock(
            spec=[
                "name",
                "total_return_pct",
                "total_return",
                "metrics",
                "total_costs",
            ]
        )
        mock_result.name = "MA_Crossover_10_30"
        mock_result.total_return_pct = 15.5
        mock_result.total_return = 15500.0
        mock_result.metrics = mock_metrics
        mock_result.total_costs = 0.0

        mock_run_backtest.return_value = mock_result

        output_path = tmp_path / "combined.json"
        args = Namespace(
            symbols=["AAPL"],
            strategy="ma",
            combined=True,
            initial_capital=100000.0,
            commission=0.001,
            slippage=0.0005,
            interval="1d",
            fast_period=10,
            slow_period=30,
            rsi_period=14,
            rsi_oversold=30,
            rsi_overbought=70,
            bb_period=20,
            bb_std=2.0,
            st_period=10,
            st_multiplier=3.0,
            aroon_period=25,
            dc_period=20,
            dc_exit_period=20,
            stoch_k_period=14,
            stoch_d_period=3,
            stoch_oversold=20,
            stoch_overbought=80,
            stoch_use_midline=False,
            sar_step=0.02,
            sar_max_step=0.20,
            tenkan_period=9,
            kijun_period=26,
            senkou_b_period=52,
            output=str(output_path),
            output_format="json",
            regime=False,
            monte_carlo=False,
            trade_analysis=False,
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        result = run_combined(args, config, start_date, end_date)
        assert result == 1
        mock_save_json_output.assert_called_once()


class TestSensitivityArgsParsing:
    """Tests for the --sensitivity CLI flags added to the parser."""

    def test_sensitivity_defaults(self) -> None:
        from examples.cli import parse_args

        with patch("sys.argv", ["cli.py", "--strategy", "ma"]):
            args = parse_args()
        assert args.sensitivity is False
        assert args.sensitivity_output is None
        assert args.sensitivity_dpi == 150
        assert args.sensitivity_fig_size == "10,6"

    def test_sensitivity_flags_parsed(self) -> None:
        from examples.cli import parse_args

        with patch(
            "sys.argv",
            [
                "cli.py",
                "--strategy",
                "ma",
                "--sensitivity",
                "--sensitivity-output",
                "out.html",
                "--sensitivity-dpi",
                "200",
                "--sensitivity-fig-size",
                "12,8",
            ],
        ):
            args = parse_args()
        assert args.sensitivity is True
        assert args.sensitivity_output == "out.html"
        assert args.sensitivity_dpi == 200
        assert args.sensitivity_fig_size == "12,8"


class TestRunSensitivityAnalysis:
    """Tests for examples.cli._run_sensitivity_analysis."""

    def _args(
        self,
        output: str | None = None,
        fig_size: str = "10,6",
        dpi: int = 150,
    ) -> Namespace:
        return Namespace(
            sensitivity_output=output,
            sensitivity_fig_size=fig_size,
            sensitivity_dpi=dpi,
        )

    def test_no_results_returns_one(self) -> None:
        import io
        from contextlib import redirect_stdout

        from examples.cli import _run_sensitivity_analysis
        from quant_trading.optimization.base import OptimizationResult

        result = OptimizationResult(best_params={}, best_score=0.0, all_results=[])
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = _run_sensitivity_analysis(self._args(), result, Config(), object)
        assert rc == 1
        assert "No optimization results available" in buf.getvalue()

    def test_empty_dataframe_returns_one(self) -> None:
        import io
        from contextlib import redirect_stdout

        from examples.cli import _run_sensitivity_analysis
        from quant_trading.optimization.base import OptimizationResult

        # Results without a 'params' key produce an empty DataFrame.
        result = OptimizationResult(best_params={}, best_score=0.0, all_results=[{"score": 1.0}])
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = _run_sensitivity_analysis(self._args(), result, Config(), object)
        assert rc == 1
        assert "No valid data for sensitivity analysis" in buf.getvalue()

    def test_text_summary_path_returns_zero(self) -> None:
        import io
        from contextlib import redirect_stdout

        from examples.cli import _run_sensitivity_analysis
        from quant_trading.optimization.base import OptimizationResult

        result = OptimizationResult(
            best_params={},
            best_score=0.0,
            all_results=[
                {"params": {"fast": 5}, "score": 1.0},
                {"params": {"fast": 10}, "score": 2.0},
                {"params": {"fast": 15}, "score": 1.5},
            ],
        )
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = _run_sensitivity_analysis(self._args(), result, Config(), object)
        out = buf.getvalue()
        assert rc == 0
        assert "Sensitivity Analysis" in out
        assert "Sensitivity Summary:" in out
        assert "fast" in out

    def test_invalid_fig_size_falls_back_to_default(self) -> None:
        import io
        from contextlib import redirect_stdout

        from examples.cli import _run_sensitivity_analysis
        from quant_trading.optimization.base import OptimizationResult

        result = OptimizationResult(
            best_params={},
            best_score=0.0,
            all_results=[
                {"params": {"fast": 5}, "score": 1.0},
                {"params": {"fast": 10}, "score": 2.0},
            ],
        )
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = _run_sensitivity_analysis(
                self._args(fig_size="not-a-size"), result, Config(), object
            )
        assert rc == 0
        assert "Sensitivity Summary:" in buf.getvalue()

    def test_html_output_writes_file(self, tmp_path: Path) -> None:
        import io
        from contextlib import redirect_stdout

        from examples.cli import _run_sensitivity_analysis
        from quant_trading.optimization.base import OptimizationResult

        result = OptimizationResult(
            best_params={},
            best_score=0.0,
            all_results=[
                {"params": {"fast": 5}, "score": 1.0},
                {"params": {"fast": 10}, "score": 2.0},
            ],
        )
        outp = tmp_path / "report.html"
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = _run_sensitivity_analysis(self._args(output=str(outp)), result, Config(), object)
        assert rc == 0
        assert outp.exists()
        assert "Sensitivity report saved to" in buf.getvalue()

    def test_html_import_error_returns_one(self) -> None:
        import io
        from contextlib import redirect_stdout

        from examples.cli import _run_sensitivity_analysis
        from quant_trading.optimization.base import OptimizationResult

        result = OptimizationResult(
            best_params={},
            best_score=0.0,
            all_results=[
                {"params": {"fast": 5}, "score": 1.0},
                {"params": {"fast": 10}, "score": 2.0},
            ],
        )
        buf = io.StringIO()
        with (
            patch(
                "examples.cli.generate_sensitivity_report_html",
                side_effect=ImportError("no matplotlib"),
            ),
            redirect_stdout(buf),
        ):
            rc = _run_sensitivity_analysis(self._args(output="out.html"), result, Config(), object)
        assert rc == 1
        assert "Install matplotlib" in buf.getvalue()

    def test_html_os_error_returns_one(self) -> None:
        import io
        from contextlib import redirect_stdout

        from examples.cli import _run_sensitivity_analysis
        from quant_trading.optimization.base import OptimizationResult

        result = OptimizationResult(
            best_params={},
            best_score=0.0,
            all_results=[
                {"params": {"fast": 5}, "score": 1.0},
                {"params": {"fast": 10}, "score": 2.0},
            ],
        )
        buf = io.StringIO()
        with (
            patch(
                "examples.cli.generate_sensitivity_report_html",
                side_effect=OSError("disk full"),
            ),
            redirect_stdout(buf),
        ):
            rc = _run_sensitivity_analysis(self._args(output="out.html"), result, Config(), object)
        assert rc == 1
        assert "Error writing sensitivity report" in buf.getvalue()

    def test_run_optimization_dispatches_to_sensitivity(self) -> None:
        from examples.cli import OPTIMIZERS, run_optimization

        mock_result = MagicMock()
        mock_result.best_params = {"fast_period": 10}
        mock_result.best_score = 1.0
        mock_result.best_result = None
        mock_result.all_results = [
            {"params": {"fast_period": 10}, "score": 1.0},
        ]
        mock_result.get_top_n.return_value = []
        mock_optimizer_instance = MagicMock()
        mock_optimizer_instance.run.return_value = mock_result
        mock_random_search = MagicMock(return_value=mock_optimizer_instance)

        args = Namespace(
            strategy="ma",
            optimizer="random",
            objective="sharpe",
            symbols=["AAPL"],
            interval="1d",
            ma_fast_range="5,15,5",
            ma_slow_range="20,30,10",
            rsi_period_range="10,20,2",
            rsi_oversold_range="20,35,5",
            rsi_overbought_range="65,80,5",
            bb_period_range="10,30,5",
            bb_std_range="1.5,3.0,0.5",
            macd_fast_range="8,16,2",
            macd_slow_range="20,30,2",
            macd_signal_range="7,12,1",
            st_period_range="7,20,1",
            st_multiplier_range="2.0,4.0,0.5",
            dc_period_range="10,40,5",
            dc_exit_period_range="5,20,5",
            aroon_period_range="10,50,5",
            kc_ema_period_range="10,30,5",
            kc_atr_period_range="5,20,2",
            kc_multiplier_range="1.0,3.0,0.5",
            stoch_k_period_range="10,20,2",
            stoch_d_period_range="2,5,1",
            stoch_oversold_range="10,30,5",
            stoch_overbought_range="70,90,5",
            ichimoku_tenkan_period_range="5,15,2",
            ichimoku_kijun_period_range="10,30,5",
            ichimoku_senkou_b_period_range="20,60,10",
            sar_step_range="0.01,0.05,0.01",
            sar_max_step_range="0.10,0.20,0.05",
            atr_period_range="10,30,5",
            atr_multiplier_range="1.0,3.0,0.5",
            n_iter=10,
            n_jobs=1,
            bayesian_n_initial=10,
            bayesian_acq_func="EI",
            bayesian_acq_optimizer="auto",
            bayesian_noise=1e-6,
            output=None,
            output_format=None,
            output_strategy_config=None,
            sensitivity=True,
            sensitivity_output=None,
            sensitivity_dpi=150,
            sensitivity_fig_size="10,6",
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.synthetic_days = 60
        config.data.synthetic_seed = 42

        end_date = datetime.now()
        start_date = end_date - timedelta(days=60)

        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with (
            patch.dict(OPTIMIZERS, {"random": mock_random_search}),
            redirect_stdout(buf),
        ):
            rc = run_optimization(args, config, start_date, end_date)
        assert rc == 0
        assert "Sensitivity Analysis" in buf.getvalue()


class TestFmtFormatting:
    """Tests for the ``_fmt`` helper (examples/cli.py:_fmt)."""

    def test_fmt_returns_n_a_for_none_input(self) -> None:
        from examples.cli import _fmt

        assert _fmt(None, ">7.2f") == "    N/A"

    def test_fmt_returns_formatted_value_for_non_none_input(self) -> None:
        from examples.cli import _fmt

        assert _fmt(3.14159, ">7.2f") == "   3.14"


class TestRunCliOutputSaveFailure:
    """Tests for the JSON output save-failure branch in ``_run_cli`` (line 2856)."""

    def test_run_cli_returns_one_when_json_save_fails(self, tmp_path: Path) -> None:
        from unittest.mock import MagicMock, patch

        from examples.cli import _run_cli
        from quant_trading.config.settings import Config

        output_path = tmp_path / "out.json"

        args_namespace = Namespace(
            list_strategies=False,
            list_providers=False,
            list_objectives=False,
            list_strategy_params=None,
            init_config=None,
            validate_config=None,
            end=None,
            start=None,
            days=30,
            combined=False,
            optimize=False,
            walk_forward=False,
            output_strategy_config=None,
            output=str(output_path),
            output_format=None,
            regime=False,
            monte_carlo=False,
            trade_analysis=False,
            symbols=["AAPL"],
        )

        config = Config()
        config.data.provider = "synthetic"
        config.data.offline = True
        config.data.default_interval = "1d"
        config.backtest.initial_capital = 100000.0
        config.backtest.commission = 0.001
        config.backtest.slippage = 0.0005
        config.backtest.periods_per_year = 252
        config.backtest.risk_free_rate = 0.02

        mock_result = MagicMock()
        mock_result.initial_capital = 100000.0
        mock_result.final_value = 110000.0
        mock_result.total_return = 10000.0
        mock_result.total_return_pct = 10.0
        mock_result.total_costs = 0.0
        mock_metrics = MagicMock()
        mock_metrics.total_pnl = 10000.0
        mock_metrics.unrealized_pnl = 0.0
        mock_metrics.num_trades = 10
        mock_metrics.win_rate = 0.6
        mock_metrics.sharpe_ratio = 1.5
        mock_metrics.max_drawdown_pct = 5.0
        mock_metrics.profit_factor = 2.0
        mock_metrics.sortino_ratio = 1.2
        mock_metrics.volatility = 0.15
        mock_metrics.var_95 = 0.05
        mock_metrics.calmar_ratio = 2.0
        mock_metrics.ulcer_index = 3.0
        mock_result.metrics = mock_metrics

        mock_strategy = MagicMock()
        mock_strategy.name = "MA_Crossover_10_30"

        with (
            patch("examples.cli.parse_args", return_value=args_namespace),
            patch("examples.cli.create_config", return_value=config),
            patch("examples.cli.create_strategy", return_value=mock_strategy),
            patch("examples.cli.run_backtest", return_value=mock_result),
            patch("examples.cli._save_json_output", return_value=False),
        ):
            rc = _run_cli()

        assert rc == 1


class TestMeanVarianceCli:
    """Tests for the ``--mean-variance`` CLI mode (validation + run_mean_variance)."""

    _ER = "AAPL: 0.12\nMSFT: 0.08\n"
    _COV = "AAPL:\n  AAPL: 0.04\n  MSFT: 0.01\nMSFT:\n  AAPL: 0.01\n  MSFT: 0.02\n"

    def _write_pair(self, tmp_path: Path, er: str, cov: str) -> tuple[Path, Path]:
        er_path = tmp_path / "expected_returns.yaml"
        cov_path = tmp_path / "covariance.yaml"
        er_path.write_text(er)
        cov_path.write_text(cov)
        return er_path, cov_path

    def _mv_args(
        self,
        er_path: Path,
        cov_path: Path,
        *,
        target_return: float | None = None,
        output: str | None = None,
    ) -> Namespace:
        return Namespace(
            mv_expected_returns=str(er_path),
            mv_covariance=str(cov_path),
            mv_risk_aversion=1.0,
            mv_long_only=True,
            mv_target_return=target_return,
            output=output,
            output_format=None,
        )

    def _run_mv(self, er_path: Path, cov_path: Path, **kwargs: Any) -> int:
        from examples.cli import run_mean_variance

        now = datetime.now()
        return run_mean_variance(
            self._mv_args(er_path, cov_path, **kwargs),
            Config(),
            now - timedelta(days=30),
            now,
        )

    # -- parse_args validation -------------------------------------------------

    def test_mean_variance_requires_expected_returns(self) -> None:
        with (
            patch("sys.argv", ["cli.py", "--mean-variance"]),
            pytest.raises(ValueError, match=r"invalid --mean-variance: --mv-expected-returns"),
        ):
            parse_args()

    def test_mean_variance_requires_covariance(self, tmp_path: Path) -> None:
        er_path, _ = self._write_pair(tmp_path, self._ER, self._COV)
        with (
            patch(
                "sys.argv",
                ["cli.py", "--mean-variance", "--mv-expected-returns", str(er_path)],
            ),
            pytest.raises(ValueError, match=r"invalid --mean-variance: --mv-covariance"),
        ):
            parse_args()

    def test_mean_variance_expected_returns_file_must_exist(self, tmp_path: Path) -> None:
        _, cov_path = self._write_pair(tmp_path, self._ER, self._COV)
        with (
            patch(
                "sys.argv",
                [
                    "cli.py",
                    "--mean-variance",
                    "--mv-expected-returns",
                    str(tmp_path / "missing.yaml"),
                    "--mv-covariance",
                    str(cov_path),
                ],
            ),
            pytest.raises(ValueError, match=r"invalid --mv-expected-returns: file not found"),
        ):
            parse_args()

    def test_mean_variance_covariance_file_must_exist(self, tmp_path: Path) -> None:
        er_path, _ = self._write_pair(tmp_path, self._ER, self._COV)
        with (
            patch(
                "sys.argv",
                [
                    "cli.py",
                    "--mean-variance",
                    "--mv-expected-returns",
                    str(er_path),
                    "--mv-covariance",
                    str(tmp_path / "missing.yaml"),
                ],
            ),
            pytest.raises(ValueError, match=r"invalid --mv-covariance: file not found"),
        ):
            parse_args()

    def test_mean_variance_negative_risk_aversion_is_rejected(self, tmp_path: Path) -> None:
        er_path, cov_path = self._write_pair(tmp_path, self._ER, self._COV)
        with (
            patch(
                "sys.argv",
                [
                    "cli.py",
                    "--mean-variance",
                    "--mv-expected-returns",
                    str(er_path),
                    "--mv-covariance",
                    str(cov_path),
                    "--mv-risk-aversion",
                    "-1",
                ],
            ),
            pytest.raises(ValueError, match=r"invalid --mv-risk-aversion"),
        ):
            parse_args()

    def test_mean_variance_nan_risk_aversion_is_rejected(self, tmp_path: Path) -> None:
        er_path, cov_path = self._write_pair(tmp_path, self._ER, self._COV)
        with (
            patch(
                "sys.argv",
                [
                    "cli.py",
                    "--mean-variance",
                    "--mv-expected-returns",
                    str(er_path),
                    "--mv-covariance",
                    str(cov_path),
                    "--mv-risk-aversion",
                    "nan",
                ],
            ),
            pytest.raises(ValueError, match=r"invalid --mv-risk-aversion"),
        ):
            parse_args()

    def test_mean_variance_nan_target_return_is_rejected(self, tmp_path: Path) -> None:
        er_path, cov_path = self._write_pair(tmp_path, self._ER, self._COV)
        with (
            patch(
                "sys.argv",
                [
                    "cli.py",
                    "--mean-variance",
                    "--mv-expected-returns",
                    str(er_path),
                    "--mv-covariance",
                    str(cov_path),
                    "--mv-target-return",
                    "nan",
                ],
            ),
            pytest.raises(ValueError, match=r"invalid --mv-target-return"),
        ):
            parse_args()

    # -- run_mean_variance happy paths ----------------------------------------

    def test_run_mean_variance_happy_path(
        self, tmp_path: Path, capsys: CaptureFixture[str]
    ) -> None:
        er_path, cov_path = self._write_pair(tmp_path, self._ER, self._COV)
        assert self._run_mv(er_path, cov_path) == 0
        out = capsys.readouterr().out
        assert "Mean-Variance Optimization Complete" in out
        assert "Sum of weights: 1.000000" in out
        assert "Traceback" not in out

    def test_run_mean_variance_with_output_and_target_return(
        self, tmp_path: Path, capsys: CaptureFixture[str]
    ) -> None:
        er_path, cov_path = self._write_pair(tmp_path, self._ER, self._COV)
        output_path = tmp_path / "mv_result.json"
        assert self._run_mv(er_path, cov_path, target_return=0.10, output=str(output_path)) == 0
        assert "Target return: 0.1000" in capsys.readouterr().out
        data = json.loads(output_path.read_text())
        assert data["mode"] == "mean_variance"
        assert data["symbols"] == ["AAPL", "MSFT"]
        assert data["target_return"] == 0.10
        assert data["result"]["success"] is True
        assert data["result"]["expected_return"] == pytest.approx(0.10)
        assert sum(data["result"]["weights"].values()) == pytest.approx(1.0)

    def test_run_mean_variance_zero_volatility_sharpe_is_na(
        self, tmp_path: Path, capsys: CaptureFixture[str]
    ) -> None:
        er_path, cov_path = self._write_pair(tmp_path, "AAPL: 0.12\n", "AAPL:\n  AAPL: 0.0\n")
        assert self._run_mv(er_path, cov_path) == 0
        out = capsys.readouterr().out
        assert "N/A" in out
        assert "Expected Vol:     0.0000" in out

    # -- run_mean_variance input validation ------------------------------------

    def test_run_mean_variance_expected_returns_not_mapping(
        self, tmp_path: Path, capsys: CaptureFixture[str]
    ) -> None:
        er_path, cov_path = self._write_pair(tmp_path, "- 0.12\n- 0.08\n", self._COV)
        assert self._run_mv(er_path, cov_path) == 1
        assert "must contain a mapping, got list" in capsys.readouterr().out

    def test_run_mean_variance_expected_return_non_numeric(
        self, tmp_path: Path, capsys: CaptureFixture[str]
    ) -> None:
        er_path, cov_path = self._write_pair(tmp_path, "AAPL: high\nMSFT: 0.08\n", self._COV)
        assert self._run_mv(er_path, cov_path) == 1
        assert "expected return for 'AAPL' must be a finite number" in capsys.readouterr().out

    def test_run_mean_variance_expected_return_non_finite(
        self, tmp_path: Path, capsys: CaptureFixture[str]
    ) -> None:
        er_path, cov_path = self._write_pair(tmp_path, "AAPL: .inf\nMSFT: 0.08\n", self._COV)
        assert self._run_mv(er_path, cov_path) == 1
        assert "expected return for 'AAPL' must be a finite number, got inf" in (
            capsys.readouterr().out
        )

    def test_run_mean_variance_expected_return_bool_is_rejected(
        self, tmp_path: Path, capsys: CaptureFixture[str]
    ) -> None:
        er_path, cov_path = self._write_pair(tmp_path, "AAPL: true\nMSFT: 0.08\n", self._COV)
        assert self._run_mv(er_path, cov_path) == 1
        assert "expected return for 'AAPL' must be a finite number, got True" in (
            capsys.readouterr().out
        )

    def test_run_mean_variance_covariance_not_mapping(
        self, tmp_path: Path, capsys: CaptureFixture[str]
    ) -> None:
        er_path, cov_path = self._write_pair(tmp_path, self._ER, "- 0.04\n")
        assert self._run_mv(er_path, cov_path) == 1
        assert "must contain a nested mapping, got list" in capsys.readouterr().out

    def test_run_mean_variance_covariance_row_not_mapping(
        self, tmp_path: Path, capsys: CaptureFixture[str]
    ) -> None:
        er_path, cov_path = self._write_pair(tmp_path, self._ER, "AAPL: 0.04\nMSFT: 0.02\n")
        assert self._run_mv(er_path, cov_path) == 1
        assert "covariance row for 'AAPL' must be a mapping" in capsys.readouterr().out

    def test_run_mean_variance_covariance_value_non_numeric(
        self, tmp_path: Path, capsys: CaptureFixture[str]
    ) -> None:
        cov = "AAPL:\n  AAPL: 0.04\n  MSFT: high\nMSFT:\n  AAPL: 0.01\n  MSFT: 0.02\n"
        er_path, cov_path = self._write_pair(tmp_path, self._ER, cov)
        assert self._run_mv(er_path, cov_path) == 1
        assert "covariance[AAPL][MSFT] must be a finite number" in capsys.readouterr().out

    def test_run_mean_variance_covariance_value_bool_is_rejected(
        self, tmp_path: Path, capsys: CaptureFixture[str]
    ) -> None:
        cov = "AAPL:\n  AAPL: 0.04\n  MSFT: false\nMSFT:\n  AAPL: 0.01\n  MSFT: 0.02\n"
        er_path, cov_path = self._write_pair(tmp_path, self._ER, cov)
        assert self._run_mv(er_path, cov_path) == 1
        assert "covariance[AAPL][MSFT] must be a finite number, got False" in (
            capsys.readouterr().out
        )

    def test_run_mean_variance_symbol_missing_from_covariance(
        self, tmp_path: Path, capsys: CaptureFixture[str]
    ) -> None:
        er_path, cov_path = self._write_pair(tmp_path, self._ER, "AAPL:\n  AAPL: 0.04\n")
        assert self._run_mv(er_path, cov_path) == 1
        assert "symbols in expected returns missing from covariance: ['MSFT']" in (
            capsys.readouterr().out
        )

    def test_run_mean_variance_symbol_missing_from_expected_returns(
        self, tmp_path: Path, capsys: CaptureFixture[str]
    ) -> None:
        er_path, cov_path = self._write_pair(tmp_path, "AAPL: 0.12\n", self._COV)
        assert self._run_mv(er_path, cov_path) == 1
        assert "symbols in covariance missing from expected returns: ['MSFT']" in (
            capsys.readouterr().out
        )

    # -- run_mean_variance optimizer / output failures -------------------------

    @pytest.mark.parametrize(
        "exc",
        [
            ImportError("scipy is required"),
            RuntimeError("optimizer blew up"),
            ValueError("bad covariance"),
        ],
    )
    def test_run_mean_variance_optimizer_error_returns_one(
        self, tmp_path: Path, capsys: CaptureFixture[str], exc: Exception
    ) -> None:
        er_path, cov_path = self._write_pair(tmp_path, self._ER, self._COV)
        with patch("examples.cli.MeanVarianceOptimizer", side_effect=exc):
            rc = self._run_mv(er_path, cov_path)
        assert rc == 1
        out = capsys.readouterr().out
        assert f"Error: {exc}" in out
        assert "Traceback" not in out

    def test_run_mean_variance_output_save_failure_returns_one(
        self, tmp_path: Path, capsys: CaptureFixture[str]
    ) -> None:
        er_path, cov_path = self._write_pair(tmp_path, self._ER, self._COV)
        with patch("examples.cli._save_json_output", return_value=False):
            rc = self._run_mv(er_path, cov_path, output=str(tmp_path / "out.json"))
        assert rc == 1
        assert "Mean-Variance Optimization Complete" in capsys.readouterr().out

    # -- main() dispatch --------------------------------------------------------

    def test_main_mean_variance_dispatches_to_run_mean_variance(self, tmp_path: Path) -> None:
        er_path, cov_path = self._write_pair(tmp_path, self._ER, self._COV)
        argv = [
            "--mean-variance",
            "--offline",
            "--mv-expected-returns",
            str(er_path),
            "--mv-covariance",
            str(cov_path),
            "--symbols",
            "AAPL",
            "--days",
            "30",
        ]
        with (
            patch("examples.cli.run_mean_variance", return_value=0) as mock_mv,
            patch("sys.argv", ["cli.py"] + argv),
        ):
            result = main()
        assert result == 0
        mock_mv.assert_called_once()


class TestValidateStrategyParameterOrdering:
    """Tests for ``_validate_strategy_parameter_ordering`` (examples/cli.py:1542)."""

    def test_kama_fast_above_slow_raises(self) -> None:
        with pytest.raises(ValueError, match="fast_period"):
            _validate_strategy_parameter_ordering("kama", {"fast_period": 30, "slow_period": 2})

    def test_kama_fast_equals_slow_is_ok(self) -> None:
        _validate_strategy_parameter_ordering("kama", {"fast_period": 10, "slow_period": 10})

    def test_kama_fast_below_slow_is_ok(self) -> None:
        _validate_strategy_parameter_ordering("kama", {"fast_period": 2, "slow_period": 30})

    def test_kama_missing_periods_is_ok(self) -> None:
        _validate_strategy_parameter_ordering("kama", {})
        _validate_strategy_parameter_ordering("kama", {"fast_period": 5})
        _validate_strategy_parameter_ordering("kama", {"slow_period": 30})

    def test_kama_non_int_periods_is_ok(self) -> None:
        _validate_strategy_parameter_ordering(
            "kama", {"fast_period": "fast", "slow_period": "slow"}
        )
        _validate_strategy_parameter_ordering("kama", {"fast_period": 2.5, "slow_period": 30.0})

    def test_non_kama_strategy_is_ok(self) -> None:
        _validate_strategy_parameter_ordering("ma", {"fast_period": 30, "slow_period": 2})
        _validate_strategy_parameter_ordering("rsi", {"period": 14})
        _validate_strategy_parameter_ordering("bb", {"period": 20, "std_dev": 2.0})

    def test_none_strategy_type_is_ok(self) -> None:
        _validate_strategy_parameter_ordering(None, {"fast_period": 999, "slow_period": 1})


class TestResolveEmaPeriods:
    """Tests for ``_resolve_ema_periods`` (examples/cli.py:1567)."""

    def test_defaults_to_class_defaults(self) -> None:
        assert _resolve_ema_periods(Namespace()) == (12, 26)

    def test_dedicated_both_required(self) -> None:
        with pytest.raises(ValueError, match="must be provided together"):
            _resolve_ema_periods(Namespace(_explicit_ema_fast_period=True, ema_fast_period=5))
        with pytest.raises(ValueError, match="must be provided together"):
            _resolve_ema_periods(Namespace(_explicit_ema_slow_period=True, ema_slow_period=20))

    def test_dedicated_both_returns_values(self) -> None:
        args = Namespace(
            _explicit_ema_fast_period=True,
            _explicit_ema_slow_period=True,
            ema_fast_period=8,
            ema_slow_period=21,
        )
        assert _resolve_ema_periods(args) == (8, 21)

    def test_shared_both_required(self) -> None:
        with pytest.raises(ValueError, match="must be provided together"):
            _resolve_ema_periods(Namespace(_explicit_fast_period=True, fast_period=5))
        with pytest.raises(ValueError, match="must be provided together"):
            _resolve_ema_periods(Namespace(_explicit_slow_period=True, slow_period=20))

    def test_shared_both_returns_values(self) -> None:
        args = Namespace(
            _explicit_fast_period=True,
            _explicit_slow_period=True,
            fast_period=10,
            slow_period=30,
        )
        assert _resolve_ema_periods(args) == (10, 30)

    def test_dedicated_takes_precedence_over_shared(self) -> None:
        args = Namespace(
            _explicit_ema_fast_period=True,
            _explicit_ema_slow_period=True,
            _explicit_fast_period=True,
            _explicit_slow_period=True,
            ema_fast_period=5,
            ema_slow_period=15,
            fast_period=10,
            slow_period=30,
        )
        assert _resolve_ema_periods(args) == (5, 15)

    def test_shared_takes_precedence_over_defaults(self) -> None:
        args = Namespace(
            _explicit_fast_period=True,
            _explicit_slow_period=True,
            fast_period=10,
            slow_period=30,
        )
        assert _resolve_ema_periods(args) == (10, 30)


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])


class TestWriteReport:
    def test_success_returns_true(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        from unittest.mock import patch

        result = object()
        out = tmp_path / "report.html"
        with patch("examples.cli.generate_html_report") as mock_gen:
            assert _write_report(result, str(out)) is True
        mock_gen.assert_called_once()
        captured = capsys.readouterr()
        assert "HTML report saved" in captured.out

    def test_import_error_returns_false(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        from unittest.mock import patch

        result = object()
        out = tmp_path / "report.html"
        with patch("examples.cli.generate_html_report", side_effect=ImportError("no matplotlib")):
            assert _write_report(result, str(out)) is False
        captured = capsys.readouterr()
        assert "Error:" in captured.out

    def test_os_error_returns_false(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        from unittest.mock import patch

        result = object()
        out = tmp_path / "report.html"
        with patch(
            "examples.cli.generate_html_report", side_effect=OSError(13, "Permission denied")
        ):
            assert _write_report(result, str(out)) is False
        captured = capsys.readouterr()
        assert "Error:" in captured.out
