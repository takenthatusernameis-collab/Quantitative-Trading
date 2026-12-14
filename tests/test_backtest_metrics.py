"""Tests for backtest metrics calculation."""

import json
import warnings
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
from types import SimpleNamespace
from typing import Any, ClassVar
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from quant_trading.backtest.engine import BacktestResult
from quant_trading.backtest.metrics import BacktestMetrics, calculate_backtest_metrics
from quant_trading.risk.metrics import (
    calculate_all_metrics,
    calculate_information_ratio,
    calculate_returns,
)


def _result(metrics: Any) -> BacktestResult:
    """Build a BacktestResult carrying the given metrics object."""
    dates = pd.date_range("2024-01-01", periods=10, freq="D")
    equity = pd.Series([100000.0 + step * 10.0 for step in range(10)], index=dates)
    return BacktestResult(
        equity_curve=equity,
        trades=pd.DataFrame(),
        positions={},
        metrics=metrics,
        start_date=datetime(2024, 1, 1),
        end_date=datetime(2024, 1, 10),
        initial_capital=100000.0,
        final_value=100090.0,
        total_return=90.0,
        total_return_pct=0.09,
    )


def _assert_finite_metrics(metrics: BacktestMetrics) -> None:
    """Assert every numeric field in a metrics object is finite."""
    for name, value in metrics.to_dict().items():
        if isinstance(value, (int, float, np.integer, np.floating)):
            assert np.isfinite(value), f"{name} is not finite: {value!r}"


def test_calculate_metrics_no_trades_empty() -> None:
    """Test metrics when there are no trades."""
    equity_curve = pd.Series([100000, 110000, 105000, 115000])
    trades = pd.DataFrame()

    metrics = calculate_backtest_metrics(equity_curve, trades=trades)
    assert metrics.total_return > 0
    assert metrics.num_trades == 0


def test_calculate_metrics_no_trades_none() -> None:
    """Test metrics when trades is None."""
    equity_curve = pd.Series([100000, 110000, 105000, 115000])
    metrics = calculate_backtest_metrics(equity_curve, trades=None)
    assert metrics.num_trades == 0
    assert metrics.profit_factor == 0


def test_calculate_metrics_all_winning_trades() -> None:
    """Test metrics when all trades are winners."""
    equity_curve = pd.Series([100000, 110000])
    trades = pd.DataFrame(
        {
            "pnl": [1000, 2000, 1500],  # All positive
            "entry_date": pd.date_range("2023-01-01", periods=3),
            "exit_date": pd.date_range("2023-01-02", periods=3),
        }
    )

    metrics = calculate_backtest_metrics(equity_curve, trades=trades)
    assert metrics.num_trades == 3
    assert metrics.num_winning_trades == 3
    assert metrics.num_losing_trades == 0
    assert metrics.win_rate == 1.0
    assert metrics.profit_factor == 0  # gross_loss is 0
    assert metrics.avg_win == 1500
    assert metrics.largest_win == 2000


def test_calculate_metrics_all_losing_trades() -> None:
    """Test metrics when all trades are losers."""
    equity_curve = pd.Series([100000, 90000])
    trades = pd.DataFrame(
        {
            "pnl": [-1000, -2000, -500],  # All negative
            "entry_date": pd.date_range("2023-01-01", periods=3),
            "exit_date": pd.date_range("2023-01-02", periods=3),
        }
    )

    metrics = calculate_backtest_metrics(equity_curve, trades=trades)
    assert metrics.num_trades == 3
    assert metrics.num_winning_trades == 0
    assert metrics.num_losing_trades == 3
    assert metrics.win_rate == 0.0
    assert metrics.avg_loss == -1166.6666666666667  # Mean of negative values
    assert metrics.largest_loss == -2000
    assert metrics.profit_factor == 0  # gross_profit is 0


def test_calculate_metrics_mixed_trades() -> None:
    """Test metrics when trades are mixed (winners and losers)."""
    equity_curve = pd.Series([100000, 105000])
    trades = pd.DataFrame(
        {
            "pnl": [3000, -1000, 2000, -500],  # Mixed
            "entry_date": pd.date_range("2023-01-01", periods=4),
            "exit_date": pd.date_range("2023-01-02", periods=4),
        }
    )

    metrics = calculate_backtest_metrics(equity_curve, trades=trades)
    assert metrics.num_trades == 4
    assert metrics.num_winning_trades == 2  # +3000, +2000
    assert metrics.num_losing_trades == 2  # -1000, -500
    assert metrics.win_rate == 0.5
    gross_profit = 5000
    gross_loss = 1500
    assert metrics.profit_factor == gross_profit / gross_loss
    assert metrics.avg_win == 2500
    assert metrics.avg_loss == -750
    assert metrics.largest_win == 3000
    assert metrics.largest_loss == -1000


def test_calculate_metrics_zero_pnl_trades() -> None:
    """Test metrics when there are zero PnL trades."""
    equity_curve = pd.Series([100000, 100000])
    trades = pd.DataFrame(
        {
            "pnl": [1000, 0, -500],  # Zero is neither winning nor losing (> 0 or < 0)
            "entry_date": pd.date_range("2023-01-01", periods=3),
            "exit_date": pd.date_range("2023-01-02", periods=3),
        }
    )

    metrics = calculate_backtest_metrics(equity_curve, trades=trades)
    assert metrics.num_trades == 2
    assert metrics.num_winning_trades == 1  # Only > 0
    assert metrics.num_losing_trades == 1  # Only < 0
    assert metrics.win_rate == 1 / 2  # 1 winning out of 2
    assert metrics.profit_factor == 1000 / 500  # gross_profit / gross_loss


def test_calculate_metrics_short_equity_curve() -> None:
    """Test metrics when equity curve has less than 2 points."""
    equity_curve = pd.Series([100000])
    trades = pd.DataFrame({"pnl": [1000, -500]})

    metrics = calculate_backtest_metrics(equity_curve, trades=trades)
    assert metrics.total_return == 0.0
    assert metrics.num_trades == 0


def test_backtest_metrics_to_dict() -> None:
    """Test BacktestMetrics to_dict method."""
    metrics = BacktestMetrics(
        total_return=1000,
        total_return_pct=1.0,
        sharpe_ratio=1.5,
        num_trades=10,
    )
    result = metrics.to_dict()
    assert result["total_return"] == 1000
    assert result["total_return_pct"] == 1.0
    assert result["sharpe_ratio"] == 1.5
    assert result["num_trades"] == 10


class TestBacktestMetricsNanHandling:
    """Test NaN handling in backtest metrics."""

    def test_calculate_backtest_metrics_with_nan_equity(self) -> None:
        """Test backtest metrics with NaN in equity curve."""
        equity_curve = pd.Series([100000, np.nan, 105000, np.nan, 110000])
        metrics = calculate_backtest_metrics(equity_curve)
        # After dropna in calculations, should still produce valid results
        assert isinstance(metrics.total_return, (int, float))
        assert isinstance(metrics.sharpe_ratio, (int, float))

    def test_calculate_backtest_metrics_with_nan_in_trades(self) -> None:
        """Test backtest metrics with NaN in trades."""
        equity_curve = pd.Series([100000, 105000, 110000])
        trades = pd.DataFrame({"pnl": [1000, np.nan, -500]})
        metrics = calculate_backtest_metrics(equity_curve, trades=trades)
        # NaN values in pnl don't affect the calculation logic as written
        assert metrics.num_trades == 3

    def test_calculate_backtest_metrics_with_all_zeros_trades(self) -> None:
        """Test backtest metrics when all trades have pnl == 0."""
        equity_curve = pd.Series([100000, 100000, 100000])
        trades = pd.DataFrame({"pnl": [0, 0, 0]})
        metrics = calculate_backtest_metrics(equity_curve, trades=trades)
        assert metrics.num_trades == 0
        assert metrics.num_winning_trades == 0
        assert metrics.num_losing_trades == 0
        assert metrics.win_rate == 0
        assert metrics.profit_factor == 0

    def test_calculate_backtest_metrics_with_all_positive_trades(self) -> None:
        """Test backtest metrics when all trades are profitable."""
        equity_curve = pd.Series([100000, 105000, 110000])
        trades = pd.DataFrame({"pnl": [1000, 500, 2000]})
        metrics = calculate_backtest_metrics(equity_curve, trades=trades)
        assert metrics.num_winning_trades == 3
        assert metrics.num_losing_trades == 0
        assert metrics.win_rate == 1.0
        assert metrics.profit_factor == 0  # gross_loss is 0, so division gives 0 as implemented

    def test_calculate_backtest_metrics_with_all_negative_trades(self) -> None:
        """Test backtest metrics when all trades are losing."""
        equity_curve = pd.Series([100000, 95000, 90000])
        trades = pd.DataFrame({"pnl": [-1000, -500, -2000]})
        metrics = calculate_backtest_metrics(equity_curve, trades=trades)
        assert metrics.num_winning_trades == 0
        assert metrics.num_losing_trades == 3
        assert metrics.win_rate == 0.0
        assert metrics.profit_factor == 0  # gross_profit is 0

    def test_calculate_backtest_metrics_short_equity_curve_all_zeros(self) -> None:
        """Test edge cases with short equity curve."""
        # Less than 2 points
        equity_curve = pd.Series([0])
        metrics = calculate_backtest_metrics(equity_curve)
        assert metrics.total_return == 0.0

    def test_calculate_backtest_metrics_zero_initial_value(self) -> None:
        """Test when initial equity is zero."""
        equity_curve = pd.Series([0, 1000, 2000])
        with warnings.catch_warnings(record=True) as recorded:
            warnings.simplefilter("always")
            metrics = calculate_backtest_metrics(equity_curve)
        # Division by zero is avoided; pct return is defined as 0.0
        assert metrics.total_return == 2000.0
        assert metrics.total_return_pct == 0.0
        # No "divide by zero" RuntimeWarning should be raised
        assert not any(
            issubclass(w.category, RuntimeWarning) and "divide by zero" in str(w.message)
            for w in recorded
        )

    def test_calculate_backtest_metrics_single_return_no_nan(self) -> None:
        """A two-point equity curve yields a single return with undefined std.

        The Sharpe ratio must be 0.0 rather than NaN.
        """
        equity_curve = pd.Series([100000, 101000])
        metrics = calculate_backtest_metrics(equity_curve)
        assert not np.isnan(metrics.sharpe_ratio)
        assert metrics.sharpe_ratio == pytest.approx(0.0)

    def test_negative_equity_with_zero_peak_is_finite(self) -> None:
        """A drawdown against a zero peak must stay finite, not become -inf."""
        equity_curve = pd.Series([0.0, -5.0, 10.0])
        metrics = calculate_backtest_metrics(equity_curve)
        assert np.isfinite(metrics.max_drawdown)
        assert np.isfinite(metrics.max_drawdown_pct)
        assert np.isfinite(metrics.calmar_ratio)
        assert metrics.max_drawdown == pytest.approx(0.0)

    def test_calculate_metrics_zero_equity_curve_returns_defaults(self) -> None:
        """An equity curve with zero values yields no returns (division by zero).

        The returns series is empty after dropna, so the metrics remain at
        their default zero values (total_return is still computed from the
        first/last equity values).
        """
        equity_curve = pd.Series([0.0, 0.0, 0.0])
        metrics = calculate_backtest_metrics(equity_curve)
        assert metrics.total_return == 0.0
        assert metrics.annual_return == 0.0
        assert metrics.volatility == 0.0
        assert metrics.max_drawdown == 0.0
        assert metrics.sharpe_ratio == 0.0
        assert metrics.sortino_ratio == 0.0
        assert metrics.calmar_ratio == 0.0


class TestBacktestMetricsPeriodsPerYear:
    """Test the ``periods_per_year`` annualization parameter."""

    EQUITY = pd.Series([100.0, 102.0, 101.0, 104.0, 103.0, 106.0, 108.0])

    def _returns(self) -> pd.Series:
        return self.EQUITY.pct_change().dropna()

    def test_periods_per_year_applies_to_every_annualized_metric(self) -> None:
        """All annualized metrics must use the same periods_per_year value."""
        returns = self._returns()
        metrics = calculate_backtest_metrics(self.EQUITY, risk_free_rate=0.02, periods_per_year=12)

        assert metrics.annual_return == pytest.approx(returns.mean() * 12)
        assert metrics.annual_return_pct == pytest.approx(returns.mean() * 12 * 100)
        assert metrics.volatility == pytest.approx(returns.std() * np.sqrt(12))
        assert metrics.sharpe_ratio == pytest.approx(
            (returns.mean() - 0.02 / 12) / returns.std() * np.sqrt(12)
        )
        shortfalls = np.minimum(returns.to_numpy(dtype=float) - 0.02 / 12, 0.0)
        downside_dev = np.sqrt(np.mean(shortfalls**2))
        assert metrics.sortino_ratio == pytest.approx(
            (returns.mean() - 0.02 / 12) / downside_dev * np.sqrt(12)
        )
        running_max = self.EQUITY.cummax()
        max_dd = ((self.EQUITY - running_max) / running_max).min()
        assert metrics.calmar_ratio == pytest.approx((returns.mean() * 12) / abs(max_dd))

    def test_default_is_daily_annualization(self) -> None:
        """The default periods_per_year (252) reproduces daily annualization."""
        returns = self._returns()
        metrics = calculate_backtest_metrics(self.EQUITY, risk_free_rate=0.02)

        assert metrics.annual_return == pytest.approx(returns.mean() * 252)
        assert metrics.volatility == pytest.approx(returns.std() * np.sqrt(252))
        assert metrics.sharpe_ratio == pytest.approx(
            (returns.mean() - 0.02 / 252) / returns.std() * np.sqrt(252)
        )

    def test_metrics_are_internally_consistent_across_periods(self) -> None:
        """Changing only periods_per_year must not desynchronize the metrics."""
        for periods in (12, 52, 252):
            metrics = calculate_backtest_metrics(self.EQUITY, periods_per_year=periods)
            returns = self._returns()
            assert metrics.volatility == pytest.approx(returns.std() * np.sqrt(periods))
            assert metrics.sharpe_ratio == pytest.approx(
                (returns.mean() - 0.02 / periods) / returns.std() * np.sqrt(periods)
            )


class TestBacktestMetricsUnrealizedPnl:
    """Test the ``unrealized_pnl`` field of the backtest metrics."""

    EQUITY = pd.Series([100.0, 102.0, 101.0, 104.0])

    def test_the_field_defaults_to_zero(self) -> None:
        """A metrics object that nobody filled in reports no unrealized PnL."""
        metrics = BacktestMetrics()

        assert metrics.unrealized_pnl == 0.0
        assert metrics.to_dict()["unrealized_pnl"] == 0.0

    def test_the_function_cannot_derive_the_unrealized_pnl(self) -> None:
        """The metrics function only sees an equity curve and a trade log.

        Neither of them carries the market value of a position that is still
        open, so the field stays at zero when the function is called
        directly. Only the engine, which knows the open positions, fills it
        in.
        """
        trades = pd.DataFrame({"pnl": [100.0, -50.0]})
        metrics = calculate_backtest_metrics(self.EQUITY, trades=trades)

        assert metrics.unrealized_pnl == 0.0

    def test_the_field_is_reported_in_the_dictionary(self) -> None:
        """The unrealized PnL is part of the reported metrics."""
        metrics = BacktestMetrics(total_pnl=100.0, unrealized_pnl=-25.0)

        assert metrics.to_dict()["unrealized_pnl"] == -25.0
        assert metrics.to_dict()["total_pnl"] == 100.0

    def test_function_accepts_unrealized_pnl_parameter(self) -> None:
        """Passing ``unrealized_pnl`` to the function populates the field.

        Covers the branch where ``unrealized_pnl is not None``.
        """
        trades = pd.DataFrame({"pnl": [100.0, -50.0]})
        metrics = calculate_backtest_metrics(self.EQUITY, trades=trades, unrealized_pnl=42.5)

        assert metrics.unrealized_pnl == pytest.approx(42.5)

    def test_function_falls_back_to_zero_when_positions_raise(self) -> None:
        """When summing position unrealized PnL raises, the field stays 0.0.

        Covers the defensive ``except Exception`` branch.
        """

        class BadPosition:
            @property
            def unrealized_pnl(self) -> float:
                raise RuntimeError("boom")

        positions = {"AAPL": BadPosition()}
        metrics = calculate_backtest_metrics(self.EQUITY, positions=positions)

        assert metrics.unrealized_pnl == 0.0


class TestBacktestResultMetricPassthrough:
    """``BacktestResult`` exposes metrics through ``getattr``-guarded properties.

    The properties fall back to ``0`` when the wrapped ``metrics`` object does
    not carry the attribute, so a result built from a partial metrics object
    never raises ``AttributeError``. The fallback also tolerates falsy values
    such as ``None``.
    """

    def test_defaults_when_metrics_is_empty(self) -> None:
        """A bare ``BacktestMetrics()`` reports zero for every passthrough."""
        result = _result(BacktestMetrics())

        assert result.num_trades == 0
        assert result.trade_count == 0
        assert result.win_rate == 0.0
        assert result.sharpe_ratio == 0.0
        assert result.max_drawdown_pct == 0.0

    def test_passes_through_real_values(self) -> None:
        """The properties forward the values stored on ``metrics``."""
        metrics = BacktestMetrics(
            num_trades=7,
            win_rate=0.5714285714285714,
            sharpe_ratio=1.25,
            max_drawdown_pct=-12.5,
        )
        result = _result(metrics)

        assert result.num_trades == 7
        assert result.trade_count == 7
        assert result.win_rate == pytest.approx(0.5714285714285714)
        assert result.sharpe_ratio == 1.25
        assert result.max_drawdown_pct == -12.5

    def test_falls_back_when_metrics_lacks_the_attribute(self) -> None:
        """A metrics object missing an attribute is treated as zero."""
        partial = SimpleNamespace(num_trades=4, win_rate=0.5)
        result = _result(partial)

        assert result.num_trades == 4
        assert result.win_rate == 0.5
        assert result.sharpe_ratio == 0.0
        assert result.max_drawdown_pct == 0.0

    def test_tolerates_falsy_attribute_values(self) -> None:
        """``None`` and ``0`` on the metrics object both map to zero."""
        partial = SimpleNamespace(
            num_trades=None,
            win_rate=None,
            sharpe_ratio=None,
            max_drawdown_pct=None,
        )
        result = _result(partial)

        assert result.num_trades == 0
        assert result.win_rate == 0.0
        assert result.sharpe_ratio == 0.0
        assert result.max_drawdown_pct == 0.0

    def test_trade_count_aliases_num_trades(self) -> None:
        """``trade_count`` mirrors ``num_trades`` even when the source is missing."""
        result = _result(SimpleNamespace())

        assert result.trade_count == result.num_trades == 0


def test_backtest_result_metric_passthrough_fallback() -> None:
    """BacktestResult metric passthrough returns 0 when metrics lacks attrs."""
    result = _result(SimpleNamespace())
    assert result.num_trades == 0
    assert result.trade_count == 0
    assert result.win_rate == 0.0
    assert result.sharpe_ratio == 0.0
    assert result.max_drawdown_pct == 0.0


def test_backtest_result_metric_passthrough_zero_values() -> None:
    """Fallback also covers falsy attribute values."""
    result = _result(
        SimpleNamespace(num_trades=0, win_rate=0.0, sharpe_ratio=0.0, max_drawdown_pct=0.0)
    )
    assert result.num_trades == 0
    assert result.win_rate == 0.0
    assert result.sharpe_ratio == 0.0
    assert result.max_drawdown_pct == 0.0


def test_backtest_result_metric_passthrough_remaining_attrs() -> None:
    """Remaining metric passthrough properties fall back when missing."""
    result = _result(SimpleNamespace())
    assert result.sortino_ratio == 0.0
    assert result.calmar_ratio == 0.0
    assert result.profit_factor == 0.0
    assert result.max_drawdown == 0.0
    assert result.total_pnl == 0.0
    assert result.unrealized_pnl == 0.0


class TestBacktestMetricsNewRiskMetrics:
    """Test new risk metrics added to BacktestMetrics."""

    EQUITY = pd.Series([100.0, 102.0, 101.0, 104.0, 103.0, 106.0, 108.0])

    def test_var_cvar_metrics_populated(self) -> None:
        """Test that VaR and CVaR metrics are calculated."""
        metrics = calculate_backtest_metrics(self.EQUITY)

        assert metrics.var_95 != 0.0
        assert metrics.var_99 != 0.0
        assert metrics.cvar_95 != 0.0
        assert metrics.cvar_99 != 0.0
        # VaR 99 should be more negative (worse) than VaR 95
        assert metrics.var_99 <= metrics.var_95
        # CVaR should be more negative than corresponding VaR
        assert metrics.cvar_95 <= metrics.var_95
        assert metrics.cvar_99 <= metrics.var_99

    def test_omega_ratio_populated(self) -> None:
        """Test that Omega ratio is calculated."""
        metrics = calculate_backtest_metrics(self.EQUITY)
        assert metrics.omega_ratio != 0.0
        assert isinstance(metrics.omega_ratio, float)

    def test_market_relative_metrics_populated_when_market_returns_provided(
        self,
    ) -> None:
        """Test that beta, alpha, treynor, information_ratio are calculated when market_returns provided."""
        market_returns = pd.Series([0.01, 0.015, -0.005, 0.012, -0.003, 0.008, 0.01])
        metrics = calculate_backtest_metrics(self.EQUITY, market_returns=market_returns)

        assert metrics.beta != 0.0
        assert metrics.alpha != 0.0
        assert metrics.treynor_ratio != 0.0
        assert metrics.information_ratio != 0.0

    def test_market_relative_metrics_zero_beta_keeps_information_ratio(self) -> None:
        """A zero beta is undefined for alpha/Treynor but not for the information ratio.

        Alpha and the Treynor ratio divide by beta, so they stay at their
        defaults when beta is zero. The information ratio is active return
        divided by tracking error and does not depend on beta, so it must still
        be reported. This also keeps the figure consistent with
        ``quant_trading.risk.metrics.calculate_all_metrics``.
        """
        market_returns = pd.Series([0.01, 0.015, -0.005, 0.012, -0.003, 0.008, 0.01])
        with patch("quant_trading.risk.metrics.calculate_beta", return_value=0.0):
            metrics = calculate_backtest_metrics(self.EQUITY, market_returns=market_returns)

        expected_info_ratio = calculate_information_ratio(
            calculate_returns(self.EQUITY), market_returns
        )
        assert metrics.beta == 0.0
        assert metrics.alpha == 0.0
        assert metrics.treynor_ratio == 0.0
        assert metrics.information_ratio == pytest.approx(expected_info_ratio)
        assert metrics.information_ratio != 0.0

    def test_information_ratio_matches_calculate_all_metrics_with_flat_benchmark(self) -> None:
        """A flat benchmark (zero variance, so beta is zero) still has an information ratio.

        ``calculate_beta`` reports 0.0 when the benchmark returns have no
        variance. Active return and tracking error are still defined, so the
        engine-level metrics must agree with ``calculate_all_metrics`` and not
        silently drop the information ratio.
        """
        equity = pd.Series(
            [100.0, 102.0, 101.0, 104.0, 103.0, 106.0, 108.0],
            index=pd.date_range("2024-01-01", periods=7, freq="D"),
        )
        market_returns = pd.Series(
            [0.005] * 7, index=pd.date_range("2024-01-01", periods=7, freq="D")
        )

        backtest = calculate_backtest_metrics(equity, market_returns=market_returns)
        risk = calculate_all_metrics(equity, market_returns=market_returns)

        assert backtest.beta == 0.0
        assert risk.information_ratio != 0.0
        assert backtest.information_ratio == pytest.approx(risk.information_ratio)

    def test_market_relative_metrics_zero_when_no_market_returns(self) -> None:
        """Test that market-relative metrics remain zero when market_returns not provided."""
        metrics = calculate_backtest_metrics(self.EQUITY)

        assert metrics.beta == 0.0
        assert metrics.alpha == 0.0
        assert metrics.treynor_ratio == 0.0
        assert metrics.information_ratio == 0.0

    def test_new_metrics_in_to_dict(self) -> None:
        """Test that new metrics are included in to_dict output."""
        metrics = calculate_backtest_metrics(self.EQUITY)
        d = metrics.to_dict()

        assert "var_99" in d
        assert "cvar_95" in d
        assert "cvar_99" in d
        assert "beta" in d
        assert "alpha" in d
        assert "treynor_ratio" in d
        assert "information_ratio" in d
        assert "omega_ratio" in d
        assert "ulcer_index" in d

    def test_new_metrics_default_to_zero_in_dataclass(self) -> None:
        """Test that new metrics default to zero in BacktestMetrics constructor."""
        metrics = BacktestMetrics()

        assert metrics.var_99 == 0.0
        assert metrics.cvar_95 == 0.0
        assert metrics.cvar_99 == 0.0
        assert metrics.beta == 0.0
        assert metrics.alpha == 0.0
        assert metrics.treynor_ratio == 0.0
        assert metrics.information_ratio == 0.0
        assert metrics.omega_ratio == 0.0
        assert metrics.ulcer_index == 0.0


class TestBacktestMetricsFromDict:
    """Test BacktestMetrics.from_dict deserialization."""

    def test_from_dict_round_trips_to_dict(self) -> None:
        """from_dict must reconstruct a metrics object equal to its to_dict output."""
        metrics = BacktestMetrics(
            total_return=15000.0,
            total_pnl=12000.0,
            total_return_pct=15.0,
            annual_return=0.12,
            annual_return_pct=12.0,
            volatility=0.2,
            max_drawdown=-0.08,
            max_drawdown_pct=-8.0,
            sharpe_ratio=1.5,
            sortino_ratio=2.0,
            calmar_ratio=1.5,
            win_rate=0.6,
            profit_factor=1.4,
            num_trades=10,
            num_winning_trades=6,
            num_losing_trades=4,
            avg_win=500.0,
            avg_loss=-250.0,
            largest_win=1200.0,
            largest_loss=-900.0,
            var_95=-0.03,
            var_99=-0.05,
            cvar_95=-0.04,
            cvar_99=-0.06,
            beta=1.1,
            alpha=0.02,
            treynor_ratio=0.09,
            information_ratio=0.4,
            omega_ratio=1.25,
            ulcer_index=0.07,
            unrealized_pnl=300.0,
        )
        reconstructed = BacktestMetrics.from_dict(metrics.to_dict())
        assert reconstructed == metrics

    def test_from_dict_defaults_missing_keys_to_zero(self) -> None:
        """Missing keys must fall back to the dataclass defaults."""
        metrics = BacktestMetrics.from_dict({"sharpe_ratio": 1.5, "num_trades": 3})

        assert metrics.total_return == 0.0
        assert metrics.total_pnl == 0.0
        assert metrics.total_return_pct == 0.0
        assert metrics.annual_return == 0.0
        assert metrics.annual_return_pct == 0.0
        assert metrics.volatility == 0.0
        assert metrics.max_drawdown == 0.0
        assert metrics.max_drawdown_pct == 0.0
        assert metrics.sharpe_ratio == 1.5
        assert metrics.sortino_ratio == 0.0
        assert metrics.calmar_ratio == 0.0
        assert metrics.win_rate == 0.0
        assert metrics.profit_factor == 0.0
        assert metrics.num_trades == 3
        assert metrics.num_winning_trades == 0
        assert metrics.num_losing_trades == 0
        assert metrics.avg_win == 0.0
        assert metrics.avg_loss == 0.0
        assert metrics.largest_win == 0.0
        assert metrics.largest_loss == 0.0
        assert metrics.var_95 == 0.0
        assert metrics.var_99 == 0.0
        assert metrics.cvar_95 == 0.0
        assert metrics.cvar_99 == 0.0
        assert metrics.beta == 0.0
        assert metrics.alpha == 0.0
        assert metrics.treynor_ratio == 0.0
        assert metrics.information_ratio == 0.0
        assert metrics.omega_ratio == 0.0
        assert metrics.ulcer_index == 0.0
        assert metrics.unrealized_pnl == 0.0

    def test_from_dict_ignores_extra_keys(self) -> None:
        """Extra keys in the dictionary must not raise."""
        data = BacktestMetrics(total_return=100.0).to_dict()
        data["unknown_metric"] = 42.0
        data["another_extra"] = "not-a-number"
        metrics = BacktestMetrics.from_dict(data)
        assert metrics.total_return == 100.0
        assert metrics.num_trades == 0

    def test_from_dict_preserves_integer_trade_counts(self) -> None:
        """Integer trade-count fields must survive a dictionary round-trip."""
        metrics = BacktestMetrics(num_trades=7, num_winning_trades=4, num_losing_trades=3)
        reconstructed = BacktestMetrics.from_dict(metrics.to_dict())
        assert reconstructed.num_trades == 7
        assert reconstructed.num_winning_trades == 4
        assert reconstructed.num_losing_trades == 3
        assert isinstance(reconstructed.num_trades, int)


class TestBacktestMetricsFromDictRejectsInvalid:
    """Invalid values passed to ``from_dict`` must raise ``ValueError``.

    This matches the behavior of direct construction via ``__post_init__``.
    """

    @pytest.mark.parametrize(
        "field,value",
        [
            ("total_return", float("nan")),
            ("total_return", float("inf")),
            ("total_return", float("-inf")),
            ("total_pnl", float("nan")),
            ("total_return_pct", float("inf")),
            ("annual_return", float("-inf")),
            ("annual_return_pct", float("nan")),
            ("volatility", float("inf")),
            ("max_drawdown", float("nan")),
            ("max_drawdown_pct", float("-inf")),
            ("sharpe_ratio", float("inf")),
            ("sortino_ratio", float("-inf")),
            ("calmar_ratio", float("nan")),
            ("win_rate", float("inf")),
            ("profit_factor", float("-inf")),
            ("avg_win", float("nan")),
            ("avg_loss", float("inf")),
            ("largest_win", float("-inf")),
            ("largest_loss", float("nan")),
            ("var_95", float("inf")),
            ("var_99", float("-inf")),
            ("cvar_95", float("nan")),
            ("cvar_99", float("inf")),
            ("beta", float("-inf")),
            ("alpha", float("nan")),
            ("treynor_ratio", float("inf")),
            ("information_ratio", float("-inf")),
            ("omega_ratio", float("nan")),
            ("ulcer_index", float("inf")),
            ("unrealized_pnl", float("-inf")),
            ("max_drawdown", "not a number"),
            ("win_rate", None),
            ("volatility", None),
            ("sharpe_ratio", None),
        ],
    )
    def test_non_finite_and_non_numeric_fields_rejected(self, field, value):
        data = {"sharpe_ratio": 1.5, "num_trades": 3}
        data[field] = value
        with pytest.raises(ValueError, match=f"invalid {field}"):
            BacktestMetrics.from_dict(data)

    @pytest.mark.parametrize(
        "field,value",
        [
            ("total_return", True),
            ("total_return", False),
            ("total_pnl", True),
            ("volatility", True),
            ("max_drawdown", False),
            ("sharpe_ratio", True),
            ("sortino_ratio", False),
            ("win_rate", True),
            ("profit_factor", False),
            ("num_trades", True),
            ("num_trades", False),
            ("num_winning_trades", True),
            ("num_losing_trades", False),
            ("avg_win", True),
            ("beta", False),
        ],
    )
    def test_bool_fields_rejected(self, field, value):
        data = {"sharpe_ratio": 1.5, "num_trades": 3}
        data[field] = value
        with pytest.raises(ValueError, match=f"invalid {field}"):
            BacktestMetrics.from_dict(data)

    @pytest.mark.parametrize(
        "field,value",
        [
            ("total_return", []),
            ("total_return", {}),
            ("sharpe_ratio", []),
            ("sharpe_ratio", {}),
            ("max_drawdown", object()),
            ("win_rate", set()),
            ("num_trades", []),
            ("num_trades", {}),
            ("volatility", lambda x: x),
            ("num_winning_trades", complex(1, 2)),
            ("avg_loss", "not a number"),
            ("largest_win", ["a", "b"]),
        ],
    )
    def test_unconvertible_fields_rejected(self, field, value):
        """Values that are not numeric or raise on numeric conversion are rejected."""
        data = {"sharpe_ratio": 1.5, "num_trades": 3}
        data[field] = value
        with pytest.raises(ValueError, match=f"invalid {field}"):
            BacktestMetrics.from_dict(data)

    @pytest.mark.parametrize(
        "field,value",
        [
            ("num_trades", -1),
            ("num_winning_trades", -5),
            ("num_losing_trades", -3),
            ("win_rate", -0.1),
            ("win_rate", 1.1),
            ("profit_factor", -0.5),
        ],
    )
    def test_out_of_range_fields_rejected(self, field, value):
        data = {"sharpe_ratio": 1.5, "num_trades": 3}
        data[field] = value
        with pytest.raises(ValueError, match=f"invalid {field}"):
            BacktestMetrics.from_dict(data)

    @pytest.mark.parametrize(
        "field,value",
        [
            ("total_return", 0.0),
            ("total_return", 100.5),
            ("total_return", -50.25),
            ("total_pnl", 1000.0),
            ("total_return_pct", 10.5),
            ("annual_return", 1200.0),
            ("annual_return_pct", 12.0),
            ("volatility", 0.15),
            ("max_drawdown", 500.0),
            ("max_drawdown_pct", 25.0),
            ("sharpe_ratio", 1.5),
            ("sortino_ratio", 2.0),
            ("calmar_ratio", 3.0),
            ("win_rate", 0.0),
            ("win_rate", 0.5),
            ("win_rate", 1.0),
            ("profit_factor", 0.0),
            ("profit_factor", 2.5),
            ("avg_win", 100.0),
            ("avg_loss", -50.0),
            ("largest_win", 500.0),
            ("largest_loss", -200.0),
            ("var_95", -100.0),
            ("var_99", -200.0),
            ("cvar_95", -150.0),
            ("cvar_99", -250.0),
            ("beta", 1.2),
            ("alpha", 0.05),
            ("treynor_ratio", 1.8),
            ("information_ratio", 0.9),
            ("omega_ratio", 2.1),
            ("ulcer_index", 0.1),
            ("unrealized_pnl", 50.0),
            ("num_trades", 0),
            ("num_trades", 10),
            ("num_winning_trades", 6),
            ("num_losing_trades", 4),
        ],
    )
    def test_from_dict_accepts_valid_values(self, field, value):
        """Valid finite numeric values must be accepted and preserved."""
        data = {"sharpe_ratio": 1.5, "num_trades": 3}
        data[field] = value
        metrics = BacktestMetrics.from_dict(data)
        assert getattr(metrics, field) == value
        # All numeric fields must be finite
        for name, val in metrics.to_dict().items():
            if isinstance(val, (int, float, np.integer, np.floating)):
                assert np.isfinite(val), f"{name} is not finite: {val!r}"


class TestBacktestMetricsTreynorAlignedSample:
    """Treynor ratio must use the aligned sample even when market returns have gaps.

    Regression test for the bug where the Treynor numerator (mean return) came
    from the raw returns while the denominator (beta) came from the aligned
    sample, so a NaN in ``market_returns`` made numerator and denominator
    describe different observations.
    """

    EQUITY = pd.Series([100.0, 102.0, 101.0, 104.0, 103.0, 106.0, 108.0])
    RISK_FREE_RATE = 0.02
    PERIODS_PER_YEAR = 252

    def test_treynor_uses_aligned_sample_when_market_has_nan(self) -> None:
        """A NaN in market_returns must not desynchronize Treynor's numerator
        and denominator; both must describe the aligned overlapping sample."""
        market_returns = pd.Series([0.01, np.nan, -0.005, 0.012, -0.003, 0.008, 0.01])
        metrics = calculate_backtest_metrics(
            self.EQUITY,
            market_returns=market_returns,
            risk_free_rate=self.RISK_FREE_RATE,
            periods_per_year=self.PERIODS_PER_YEAR,
        )

        returns = self.EQUITY.pct_change().dropna()
        aligned = pd.concat([returns, market_returns], axis=1).dropna()
        aligned_returns = aligned.iloc[:, 0]
        beta = metrics.beta
        assert beta != 0.0

        aligned_treynor = (
            aligned_returns.mean() * self.PERIODS_PER_YEAR - self.RISK_FREE_RATE
        ) / beta
        assert metrics.treynor_ratio == pytest.approx(aligned_treynor)

        unaligned_treynor = (returns.mean() * self.PERIODS_PER_YEAR - self.RISK_FREE_RATE) / beta
        assert metrics.treynor_ratio != pytest.approx(unaligned_treynor)


class TestBacktestMetricsNonFiniteInputs:
    """Non-finite observations must not leak into reported metrics."""

    @pytest.mark.parametrize(
        "equity_curve",
        [
            pd.Series([np.nan, 100.0, 200.0]),
            pd.Series([100.0, np.nan, 200.0]),
            pd.Series([100.0, 200.0, np.nan]),
            pd.Series([np.inf, 100.0, 200.0]),
            pd.Series([100.0, np.inf, 200.0]),
            pd.Series([100.0, 200.0, np.inf]),
            pd.Series([-np.inf, 100.0, 200.0]),
            pd.Series([100.0, 200.0, -np.inf]),
            pd.Series([np.nan, np.inf, -np.inf]),
        ],
        ids=[
            "nan_start",
            "nan_interior",
            "nan_end",
            "positive_inf_start",
            "positive_inf_interior",
            "positive_inf_end",
            "negative_inf_start",
            "negative_inf_end",
            "all_non_finite",
        ],
    )
    def test_non_finite_equity_keeps_all_metrics_finite(self, equity_curve: pd.Series) -> None:
        _assert_finite_metrics(calculate_backtest_metrics(equity_curve))

    def test_non_finite_market_returns_keep_all_metrics_finite(self) -> None:
        equity_curve = pd.Series([100.0, 102.0, 101.0, 104.0, 103.0, 106.0, 108.0])
        market_returns = pd.Series([0.01, np.inf, np.nan, 0.02, -0.01, 0.03])
        _assert_finite_metrics(
            calculate_backtest_metrics(equity_curve, market_returns=market_returns)
        )

    @pytest.mark.parametrize(
        "pnl",
        [
            [np.nan],
            [np.inf],
            [-np.inf],
            [1.0, np.inf, -np.inf, np.nan, 0.0],
        ],
        ids=["nan", "positive_inf", "negative_inf", "mixed"],
    )
    def test_non_finite_trade_pnl_keeps_all_metrics_finite(self, pnl: list[float]) -> None:
        trades = pd.DataFrame({"pnl": pnl})
        _assert_finite_metrics(calculate_backtest_metrics(pd.Series([100.0, 110.0]), trades=trades))

    def test_non_finite_pnl_is_excluded_from_trade_statistics(self) -> None:
        trades = pd.DataFrame({"pnl": [10.0, np.inf, -np.inf, np.nan, -5.0]})
        metrics = calculate_backtest_metrics(pd.Series([100.0, 110.0]), trades=trades)

        assert metrics.total_pnl == pytest.approx(5.0)
        assert metrics.num_trades == 5
        assert metrics.num_winning_trades == 1
        assert metrics.num_losing_trades == 1
        assert metrics.avg_win == pytest.approx(10.0)
        assert metrics.avg_loss == pytest.approx(-5.0)
        assert metrics.largest_win == pytest.approx(10.0)
        assert metrics.largest_loss == pytest.approx(-5.0)


class TestBacktestMetricsPlainTypeCoercion:
    """Fields must be stored as plain ``int``/``float``, not numpy/Fraction."""

    @pytest.mark.parametrize(
        "value,expected",
        [
            (np.int64(2), 2.0),
            (np.int32(2), 2.0),
            (np.float32(1.5), 1.5),
            (np.float16(1.5), 1.5),
            (np.uint64(3), 3.0),
            (Fraction(3, 2), 1.5),
            (2, 2.0),
        ],
    )
    def test_float_fields_coerced_to_plain_float(self, value, expected):
        metrics = BacktestMetrics(sharpe_ratio=value)
        assert metrics.sharpe_ratio == expected
        assert type(metrics.sharpe_ratio) is float

    @pytest.mark.parametrize("value", [np.int64(3), np.int32(3), np.uint64(3), np.uint32(3)])
    def test_int_fields_coerced_to_plain_int(self, value):
        metrics = BacktestMetrics(
            num_trades=value,
            num_winning_trades=value,
            num_losing_trades=value,
        )
        for field_value in (
            metrics.num_trades,
            metrics.num_winning_trades,
            metrics.num_losing_trades,
        ):
            assert field_value == 3
            assert type(field_value) is int

    def test_all_fields_plain_and_json_serializable(self):
        metrics = BacktestMetrics(
            total_return=np.int64(1000),
            sharpe_ratio=np.float32(1.5),
            win_rate=Fraction(1, 2),
            profit_factor=np.int64(2),
            num_trades=np.uint64(3),
        )
        for value in metrics.to_dict().values():
            assert type(value) in (int, float)
        restored = BacktestMetrics.from_dict(json.loads(json.dumps(metrics.to_dict())))
        assert restored == metrics

    def test_calculate_backtest_metrics_returns_plain_types(self):
        metrics = calculate_backtest_metrics(
            pd.Series([100000, 105000, 110000]),
            trades=pd.DataFrame({"pnl": [1000, -500]}),
        )
        for value in metrics.to_dict().values():
            assert type(value) in (int, float)
        json.dumps(metrics.to_dict())

    def test_from_dict_coerces_numpy_scalars(self):
        metrics = BacktestMetrics.from_dict(
            {"sharpe_ratio": np.float32(1.5), "num_trades": np.int64(3)}
        )
        assert type(metrics.sharpe_ratio) is float
        assert type(metrics.num_trades) is int

    @pytest.mark.parametrize(
        "field,value",
        [
            ("sharpe_ratio", 10**400),
            ("sharpe_ratio", -(10**400)),
            ("sharpe_ratio", Fraction(10**400, 1)),
            ("total_return", 10**400),
            ("win_rate", Fraction(10**400, 1)),
        ],
    )
    def test_oversized_real_raises_value_error_not_overflow(self, field, value):
        with pytest.raises(ValueError, match="must be finite"):
            BacktestMetrics(**{field: value})

    def test_oversized_real_via_from_dict_raises_value_error(self):
        with pytest.raises(ValueError, match="must be finite"):
            BacktestMetrics.from_dict({"sharpe_ratio": Fraction(10**400, 1)})

    @pytest.mark.parametrize("value", [Decimal("1.5"), Decimal("NaN"), Decimal("Infinity")])
    def test_decimal_float_fields_stay_rejected(self, value):
        with pytest.raises(ValueError, match="must be a number"):
            BacktestMetrics(sharpe_ratio=value)

    def test_decimal_int_fields_stay_rejected(self):
        with pytest.raises(ValueError, match="must be an integer"):
            BacktestMetrics(num_trades=Decimal(3))

    @pytest.mark.parametrize(
        "field,value",
        [
            ("sharpe_ratio", np.bool_(True)),
            ("num_trades", np.bool_(True)),
            ("num_trades", True),
            ("num_trades", 1.5),
            ("num_trades", np.float32(1.5)),
            ("sharpe_ratio", "1.5"),
            ("sharpe_ratio", None),
            ("sharpe_ratio", float("nan")),
            ("sharpe_ratio", float("inf")),
        ],
    )
    def test_invalid_types_still_rejected(self, field, value):
        with pytest.raises(ValueError, match=f"invalid {field}"):
            BacktestMetrics(**{field: value})

    def test_range_checks_run_on_coerced_values(self):
        with pytest.raises(ValueError, match=r"invalid win_rate: the value must be in \[0, 1\]"):
            BacktestMetrics(win_rate=np.float32(1.5))
        with pytest.raises(
            ValueError, match="invalid profit_factor: the value must be non-negative"
        ):
            BacktestMetrics(profit_factor=np.int64(-1))
        with pytest.raises(ValueError, match="invalid num_trades: the value must be non-negative"):
            BacktestMetrics(num_trades=np.int64(-1))


class TestBacktestMetricsToDictPostMutationCoercion:
    """Post-construction mutation of ``BacktestMetrics`` fields is sanitized.

    ``BacktestMetrics.to_dict`` gates every field it reads: each float field
    is gated through the strict local ``_plain`` (a finite non-bool ``Real``
    — including ``int``/``np.float64``/``np.int64``/``Fraction`` — becomes
    a plain ``float`` equal to the stored value, finite negatives and
    out-of-range values preserved exactly; bool/``np.bool_``/``Decimal``/
    ``str``/``None``/list/non-finite/oversized -> plain ``0.0``), and each
    count field is gated through a plain-``int`` preserving gate (a finite
    non-bool integral incl. integral floats/``Fraction``/``np.int64`` ->
    plain ``int`` equal value; unusable/non-integral -> plain ``0``).
    Numeric strings are never parsed. Range and type validation remain
    ``__post_init__``/``from_dict``'s job: a finite-but-out-of-range value
    (``win_rate=1.5``, a negative count) is preserved by ``to_dict`` but
    rejected by ``from_dict``. Stored fields are never mutated and
    ``json.dumps`` always works.
    """

    BAD_VALUES = (
        10**400,
        -(10**400),
        Fraction(10**400, 1),
        True,
        False,
        np.bool_(True),
        Decimal(5),
        "100",
        "3.14",
        None,
        [1],
        float("nan"),
        float("inf"),
        -float("inf"),
    )
    FLOAT_FIELDS = (
        "total_return",
        "total_pnl",
        "total_return_pct",
        "annual_return",
        "annual_return_pct",
        "volatility",
        "max_drawdown",
        "max_drawdown_pct",
        "sharpe_ratio",
        "sortino_ratio",
        "calmar_ratio",
        "win_rate",
        "profit_factor",
        "avg_win",
        "avg_loss",
        "largest_win",
        "largest_loss",
        "var_95",
        "var_99",
        "cvar_95",
        "cvar_99",
        "beta",
        "alpha",
        "treynor_ratio",
        "information_ratio",
        "omega_ratio",
        "ulcer_index",
        "unrealized_pnl",
    )
    COUNT_FIELDS = (
        "num_trades",
        "num_winning_trades",
        "num_losing_trades",
    )
    BAD_INT_VALUES = (
        10**400,
        -(10**400),
        Fraction(10**400, 1),
        True,
        False,
        np.bool_(True),
        Decimal(5),
        "5",
        None,
        [1],
        5.5,
        -2.5,
        Fraction(11, 2),
        np.float64(5.5),
        float("nan"),
        float("inf"),
    )
    GOOD_INT_VALUES = (
        (5, 5),
        (0, 0),
        (np.int64(7), 7),
        (np.int32(3), 3),
        (np.uint64(9), 9),
        (5.0, 5),
        (np.float64(5.0), 5),
        (Fraction(5, 1), 5),
        (-3, -3),
    )
    FINITE_VALUES = (
        (100, 100.0),
        (150.0, 150.0),
        (np.float64(2.5), 2.5),
        (np.int64(7), 7.0),
        (Fraction(3, 2), 1.5),
    )
    EXPECTED: ClassVar[dict[str, object]] = {
        "total_return": 0.0,
        "total_pnl": 0.0,
        "total_return_pct": 0.0,
        "annual_return": 0.0,
        "annual_return_pct": 0.0,
        "volatility": 0.0,
        "max_drawdown": 0.0,
        "max_drawdown_pct": 0.0,
        "sharpe_ratio": 0.0,
        "sortino_ratio": 0.0,
        "calmar_ratio": 0.0,
        "win_rate": 0.0,
        "profit_factor": 0.0,
        "num_trades": 0,
        "num_winning_trades": 0,
        "num_losing_trades": 0,
        "avg_win": 0.0,
        "avg_loss": 0.0,
        "largest_win": 0.0,
        "largest_loss": 0.0,
        "var_95": 0.0,
        "var_99": 0.0,
        "cvar_95": 0.0,
        "cvar_99": 0.0,
        "beta": 0.0,
        "alpha": 0.0,
        "treynor_ratio": 0.0,
        "information_ratio": 0.0,
        "omega_ratio": 0.0,
        "ulcer_index": 0.0,
        "unrealized_pnl": 0.0,
    }

    @staticmethod
    def _make() -> BacktestMetrics:
        return BacktestMetrics()

    @pytest.mark.parametrize("field", FLOAT_FIELDS)
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_float_field_unusable_serializes_zero(self, field: str, bad: object) -> None:
        """A mutated unusable float field serializes as plain ``0.0``."""
        metrics = self._make()
        setattr(metrics, field, bad)
        data = metrics.to_dict()
        assert getattr(metrics, field) is bad
        assert data[field] == 0.0
        assert type(data[field]) is float
        assert data == self.EXPECTED
        json.dumps(data)

    @pytest.mark.parametrize("field", COUNT_FIELDS)
    @pytest.mark.parametrize("bad", BAD_INT_VALUES)
    def test_count_field_unusable_serializes_zero_int(self, field: str, bad: object) -> None:
        """A mutated unusable count field serializes as plain ``0``."""
        metrics = self._make()
        setattr(metrics, field, bad)
        data = metrics.to_dict()
        assert getattr(metrics, field) is bad
        assert data[field] == 0
        assert type(data[field]) is int
        assert data == self.EXPECTED
        json.dumps(data)

    @pytest.mark.parametrize("field", FLOAT_FIELDS)
    @pytest.mark.parametrize("mutated,expected_value", FINITE_VALUES)
    def test_float_field_finite_serializes_plain_float(
        self, field: str, mutated: object, expected_value: float
    ) -> None:
        """A finite mutated float field serializes as a plain ``float``."""
        metrics = self._make()
        setattr(metrics, field, mutated)
        data = metrics.to_dict()
        assert getattr(metrics, field) is mutated
        assert data[field] == expected_value
        assert type(data[field]) is float
        expected_data = dict(self.EXPECTED)
        expected_data[field] = expected_value
        assert data == expected_data
        json.dumps(data)

    @pytest.mark.parametrize("field", COUNT_FIELDS)
    @pytest.mark.parametrize("mutated,expected_value", GOOD_INT_VALUES)
    def test_count_field_integral_serializes_plain_int(
        self, field: str, mutated: object, expected_value: int
    ) -> None:
        """A finite integral count field serializes as a plain ``int``."""
        metrics = self._make()
        setattr(metrics, field, mutated)
        data = metrics.to_dict()
        assert getattr(metrics, field) is mutated
        assert data[field] == expected_value
        assert type(data[field]) is int
        expected_data = dict(self.EXPECTED)
        expected_data[field] = expected_value
        assert data == expected_data
        json.dumps(data)

    def test_finite_out_of_range_and_negative_count_preserved_by_to_dict(self) -> None:
        """Finite-but-out-of-range floats and a negative count survive to_dict."""
        metrics = self._make()
        metrics.win_rate = 1.5
        metrics.profit_factor = -1.0
        metrics.num_trades = -3
        data = metrics.to_dict()
        assert data["win_rate"] == 1.5
        assert type(data["win_rate"]) is float
        assert data["profit_factor"] == -1.0
        assert data["num_trades"] == -3
        assert type(data["num_trades"]) is int
        assert data["total_return"] == 0.0
        with pytest.raises(ValueError, match="non-negative"):
            BacktestMetrics.from_dict(data)
        with pytest.raises(ValueError, match=r"must be in \[0, 1\]"):
            BacktestMetrics.from_dict({"win_rate": 1.5})
        with pytest.raises(ValueError, match="non-negative"):
            BacktestMetrics.from_dict({"num_trades": -3})

    def test_numeric_strings_not_parsed(self) -> None:
        """Numeric strings are not parsed by to_dict (unlike the lenient _finite)."""
        from quant_trading.backtest.metrics import _finite

        metrics = self._make()
        metrics.sharpe_ratio = "1.5"  # type: ignore[assignment]
        metrics.num_trades = "5"  # type: ignore[assignment]
        data = metrics.to_dict()
        assert data["sharpe_ratio"] == 0.0
        assert type(data["sharpe_ratio"]) is float
        assert data["num_trades"] == 0
        assert type(data["num_trades"]) is int
        # Pin: the lenient _finite still parses numeric strings.
        assert _finite("3.14") == 3.14

    def test_constructed_state_unchanged(self) -> None:
        """A cleanly built metrics serializes exactly as before, by equality."""
        metrics = self._make()
        data = metrics.to_dict()
        assert data == self.EXPECTED
        for field in self.FLOAT_FIELDS:
            assert type(data[field]) is float
        for field in self.COUNT_FIELDS:
            assert type(data[field]) is int
        json.dumps(data)
        restored = BacktestMetrics.from_dict(data)
        assert restored.to_dict() == data

    def test_round_trip_after_all_bad_mutation(self) -> None:
        """Bad-mutated fields round-trip to the defaults, stabilizing on cycle 2."""
        metrics = self._make()
        for field in self.FLOAT_FIELDS:
            setattr(metrics, field, Decimal(5))
        for field in self.COUNT_FIELDS:
            setattr(metrics, field, Decimal(5))
        data = metrics.to_dict()
        assert data == self.EXPECTED
        json.dumps(data)
        restored = BacktestMetrics.from_dict(data)
        assert restored.to_dict() == self.EXPECTED
        assert BacktestMetrics.from_dict(restored.to_dict()).to_dict() == self.EXPECTED
