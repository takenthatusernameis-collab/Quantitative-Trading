"""Tests for risk limits."""

import json
from datetime import date, datetime, time, timezone
from decimal import Decimal
from fractions import Fraction
from typing import Any, cast

import numpy as np
import pandas as pd
import pytest

from quant_trading.risk.limits import (
    CheckResult,
    PortfolioLimit,
    PositionLimit,
    _coerce_datetime,
    _coerce_finite_float,
    _finite,
    _iso,
    gross_exposure,
)
from quant_trading.strategies.base import Position


class TestPositionLimit:
    """Tests for PositionLimit class."""

    def test_initialization_defaults(self) -> None:
        """Test default initialization."""
        limit = PositionLimit()
        assert limit.max_size == 0.1
        assert limit.max_value == 50000.0
        assert limit.stop_loss_pct == 0.05
        assert limit.take_profit_pct == 0.15

    def test_initialization_custom(self) -> None:
        """Test custom initialization."""
        limit = PositionLimit(
            max_size=0.2,
            max_value=100000.0,
            stop_loss_pct=0.10,
            take_profit_pct=0.20,
        )
        assert limit.max_size == 0.2
        assert limit.max_value == 100000.0
        assert limit.stop_loss_pct == 0.10
        assert limit.take_profit_pct == 0.20

    def test_check_no_position(self) -> None:
        """Test check with zero quantity position."""
        limit = PositionLimit()
        position = Position(symbol="AAPL", quantity=0.0, avg_price=150.0, current_price=155.0)
        violations = limit.check(position, 100000.0)
        assert violations == []

    def test_check_position_size_violation(self) -> None:
        """Test check detects position size violation."""
        limit = PositionLimit(max_size=0.1, max_value=50000.0)
        # Position worth 20% of portfolio
        position = Position(symbol="AAPL", quantity=200, avg_price=150.0, current_price=100.0)
        violations = limit.check(position, 100000.0)
        assert len(violations) == 1
        assert "exceeds max" in violations[0]
        assert "20.00%" in violations[0] or "20%" in violations[0]

    def test_check_position_value_violation(self) -> None:
        """Test check detects position value violation."""
        limit = PositionLimit(max_size=0.5, max_value=10000.0)
        # Position worth $15,000, max is $10,000
        position = Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0)
        violations = limit.check(position, 100000.0)
        assert len(violations) == 1
        assert "exceeds max" in violations[0]
        assert "$15,000.00" in violations[0]

    def test_check_both_violations(self) -> None:
        """Test check detects both violations."""
        limit = PositionLimit(max_size=0.1, max_value=10000.0)
        # Position worth $20,000 (20% of portfolio), max size 10%, max value $10,000
        position = Position(symbol="AAPL", quantity=200, avg_price=100.0, current_price=100.0)
        violations = limit.check(position, 100000.0)
        assert len(violations) == 2

    def test_check_ok(self) -> None:
        """Test check passes for valid position."""
        limit = PositionLimit(max_size=0.2, max_value=50000.0)
        position = Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=155.0)
        violations = limit.check(position, 100000.0)
        assert violations == []


class TestPortfolioLimit:
    """Tests for PortfolioLimit class."""

    def test_initialization_defaults(self) -> None:
        """Test default initialization."""
        limit = PortfolioLimit()
        assert limit.max_positions == 20
        assert limit.max_position_size == 0.1
        assert limit.max_portfolio_risk == 0.02
        assert limit.max_drawdown == 0.20
        assert limit.max_leverage == 1.0

    def test_initialization_custom(self) -> None:
        """Test custom initialization."""
        limit = PortfolioLimit(
            max_positions=10,
            max_position_size=0.15,
            max_portfolio_risk=0.05,
            max_drawdown=0.15,
            max_leverage=2.0,
        )
        assert limit.max_positions == 10
        assert limit.max_position_size == 0.15
        assert limit.max_portfolio_risk == 0.05
        assert limit.max_drawdown == 0.15
        assert limit.max_leverage == 2.0

    def test_check_too_many_positions(self) -> None:
        """Test check detects too many positions."""
        limit = PortfolioLimit(max_positions=2, max_position_size=1.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=155.0),
            "MSFT": Position(symbol="MSFT", quantity=50, avg_price=300.0, current_price=310.0),
            "GOOGL": Position(symbol="GOOGL", quantity=20, avg_price=140.0, current_price=145.0),
        }
        violations = limit.check(positions, 100000.0, 100000.0)
        assert len(violations) == 1
        assert "exceeds max" in violations[0]
        assert "3" in violations[0]

    def test_check_position_size_violation(self) -> None:
        """Test check detects individual position size violation."""
        # The risk budget is raised so this test isolates the position size
        # check; the portfolio risk limit has its own tests below.
        limit = PortfolioLimit(max_positions=10, max_position_size=0.1, max_portfolio_risk=0.05)
        # AAPL is 31% of portfolio, MSFT is 15.5%
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=200, avg_price=150.0, current_price=155.0),
            "MSFT": Position(symbol="MSFT", quantity=50, avg_price=300.0, current_price=310.0),
        }
        violations = limit.check(positions, 100000.0, 100000.0)
        assert len(violations) == 2
        assert any("AAPL" in v for v in violations)
        assert any("MSFT" in v for v in violations)
        assert all("exceeds max" in v for v in violations)

    def test_check_drawdown_violation(self) -> None:
        """Test check detects drawdown violation."""
        limit = PortfolioLimit(max_drawdown=0.10)  # 10% max drawdown
        positions: dict[str, Position] = {}
        # Portfolio dropped from 100k to 85k = 15% drawdown
        violations = limit.check(positions, 85000.0, 100000.0)
        assert len(violations) == 1
        assert "Drawdown" in violations[0]
        assert "exceeds max" in violations[0]

    def test_check_no_drawdown_violation(self) -> None:
        """Test check passes when drawdown within limits."""
        limit = PortfolioLimit(max_drawdown=0.20)
        positions: dict[str, Position] = {}
        # Portfolio dropped from 100k to 90k = 10% drawdown
        violations = limit.check(positions, 90000.0, 100000.0)
        assert violations == []

    def test_check_drawdown_limit_of_zero_is_disabled(self) -> None:
        """A max_drawdown of 0.0 disables the drawdown limit (README)."""
        limit = PortfolioLimit(max_drawdown=0.0)
        # A 90% drawdown must not be reported when the limit is disabled.
        violations = limit.check({}, 10000.0, 100000.0)
        assert violations == []

    def test_check_skips_drawdown_when_peak_zero(self) -> None:
        """The drawdown check is skipped when peak_value <= 0 (72->77)."""
        limit = PortfolioLimit(max_drawdown=0.10)
        positions: dict[str, Position] = {}
        violations = limit.check(positions, 85000.0, 0.0)
        assert violations == []

    def test_check_no_positions_with_peak(self) -> None:
        """With no positions and a positive peak, the loop body is skipped and
        the drawdown check is still evaluated (covers the peak>0 branch)."""
        limit = PortfolioLimit(max_drawdown=0.20)
        violations = limit.check({}, 90000.0, 100000.0)
        assert violations == []

    def test_check_ok(self) -> None:
        """Test check passes for valid portfolio."""
        limit = PortfolioLimit()
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=50, avg_price=150.0, current_price=155.0),
            "MSFT": Position(symbol="MSFT", quantity=30, avg_price=300.0, current_price=310.0),
        }
        violations = limit.check(positions, 100000.0, 100000.0)
        assert violations == []

    def test_check_skips_zero_quantity_position(self) -> None:
        """Test check skips positions with zero quantity."""
        limit = PortfolioLimit(max_position_size=0.1)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=50, avg_price=150.0, current_price=155.0),
            "MSFT": Position(symbol="MSFT", quantity=0, avg_price=300.0, current_price=310.0),
        }
        violations = limit.check(positions, 100000.0, 100000.0)
        assert violations == []

    def test_check_zero_quantity_with_other_violations(self) -> None:
        """Test check handles zero quantity position alongside violations."""
        limit = PortfolioLimit(max_positions=2, max_position_size=0.1)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=200, avg_price=150.0, current_price=155.0),
            "MSFT": Position(symbol="MSFT", quantity=0, avg_price=300.0, current_price=310.0),
            "GOOGL": Position(symbol="GOOGL", quantity=50, avg_price=140.0, current_price=145.0),
        }
        violations = limit.check(positions, 100000.0, 100000.0)
        assert len(violations) == 2
        assert any("exceeds max" in v and "positions" in v for v in violations)
        assert any("AAPL" in v for v in violations)


class TestPortfolioLimitPortfolioRisk:
    """Tests for the portfolio risk limit (total open risk at once)."""

    def test_defaults_include_stop_loss_pct(self) -> None:
        """The stop loss distance used to size position risk has a default."""
        assert PortfolioLimit().stop_loss_pct == 0.05

    def test_risk_within_limit(self) -> None:
        """Open risk below the budget produces no violation."""
        limit = PortfolioLimit(max_portfolio_risk=0.02, max_position_size=1.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0),
        }
        # 100 shares * $150 entry * 5% stop = $750 at risk = 0.75% of portfolio
        assert limit.portfolio_risk(positions) == pytest.approx(750.0)
        assert limit.portfolio_risk_pct(positions, 100000.0) == pytest.approx(0.0075)
        assert limit.check(positions, 100000.0, 100000.0) == []

    def test_risk_violation(self) -> None:
        """Open risk above the budget is reported."""
        limit = PortfolioLimit(max_portfolio_risk=0.02, max_position_size=1.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=400, avg_price=150.0, current_price=150.0),
        }
        # 400 shares * $150 entry * 5% stop = $3000 at risk = 3% of portfolio
        violations = limit.check(positions, 100000.0, 100000.0)
        assert len(violations) == 1
        assert "Portfolio risk 3.00%" in violations[0]
        assert "exceeds max 2.00%" in violations[0]

    def test_risk_sums_across_positions(self) -> None:
        """The risk of several positions is summed."""
        limit = PortfolioLimit(max_portfolio_risk=1.0, max_position_size=1.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0),
            "MSFT": Position(symbol="MSFT", quantity=50, avg_price=300.0, current_price=300.0),
        }
        # 100 * 150 * 5% + 50 * 300 * 5% = $1500
        assert limit.portfolio_risk(positions) == pytest.approx(1500.0)

    def test_risk_measured_from_entry_price(self) -> None:
        """The risk committed to a trade does not drift with the market price."""
        limit = PortfolioLimit(max_portfolio_risk=1.0, max_position_size=1.0)
        position = Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=300.0)
        assert limit.position_risk(position) == pytest.approx(750.0)

    def test_risk_of_short_position(self) -> None:
        """A short risks the same amount as a long of equal size."""
        limit = PortfolioLimit(max_portfolio_risk=1.0, max_position_size=1.0)
        long_pos = Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0)
        short_pos = Position(symbol="AAPL", quantity=-100, avg_price=150.0, current_price=150.0)
        assert limit.position_risk(short_pos) == pytest.approx(limit.position_risk(long_pos))

    def test_risk_ignores_flat_positions(self) -> None:
        """Flat positions contribute no risk."""
        limit = PortfolioLimit(max_portfolio_risk=0.0, max_position_size=1.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=0, avg_price=150.0, current_price=150.0),
        }
        assert limit.portfolio_risk(positions) == 0.0
        assert limit.check(positions, 100000.0, 100000.0) == []

    def test_risk_falls_back_to_current_price(self) -> None:
        """A position without an entry price is sized from its current price."""
        limit = PortfolioLimit(max_portfolio_risk=1.0, max_position_size=1.0)
        position = Position(symbol="AAPL", quantity=100, avg_price=0.0, current_price=200.0)
        assert limit.position_risk(position) == pytest.approx(1000.0)

    def test_position_risk_zero_basis_returns_zero(self) -> None:
        """A position with no usable entry or current price commits no risk."""
        limit = PortfolioLimit(max_portfolio_risk=1.0, max_position_size=1.0)
        position = Position(symbol="AAPL", quantity=100, avg_price=0.0, current_price=0.0)
        assert limit.position_risk(position) == pytest.approx(0.0)

    def test_risk_with_zero_portfolio_value(self) -> None:
        """A non-positive portfolio value is handled without dividing by zero."""
        limit = PortfolioLimit(max_portfolio_risk=0.0, max_position_size=1.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0),
        }
        assert limit.portfolio_risk_pct(positions, 0.0) == 0.0
        assert limit.check(positions, 0.0, 0.0) == []


class TestPortfolioLimitLeverage:
    """Tests for the leverage limit (gross exposure)."""

    def test_leverage_within_limit(self) -> None:
        """Gross exposure below the limit produces no violation."""
        limit = PortfolioLimit(max_leverage=1.0, max_position_size=1.0, max_portfolio_risk=1.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=400, avg_price=150.0, current_price=150.0),
        }
        assert limit.leverage(positions, 100000.0) == pytest.approx(0.6)
        assert limit.check(positions, 100000.0, 100000.0) == []

    def test_leverage_violation(self) -> None:
        """Gross exposure above the limit is reported."""
        limit = PortfolioLimit(max_leverage=1.0, max_position_size=1.0, max_portfolio_risk=1.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=400, avg_price=150.0, current_price=150.0),
            "MSFT": Position(symbol="MSFT", quantity=200, avg_price=300.0, current_price=300.0),
        }
        assert limit.leverage(positions, 100000.0) == pytest.approx(1.2)
        violations = limit.check(positions, 100000.0, 100000.0)
        assert len(violations) == 1
        assert "Portfolio leverage 1.20x" in violations[0]
        assert "exceeds max 1.00x" in violations[0]

    def test_leverage_is_gross_not_net(self) -> None:
        """An offsetting short does not cancel the long for leverage purposes."""
        limit = PortfolioLimit(max_leverage=1.0, max_position_size=10.0, max_portfolio_risk=1.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=400, avg_price=150.0, current_price=150.0),
            "MSFT": Position(symbol="MSFT", quantity=-400, avg_price=150.0, current_price=150.0),
        }
        # Net exposure is zero, but gross exposure is 120% of the portfolio
        assert limit.leverage(positions, 100000.0) == pytest.approx(1.2)
        violations = limit.check(positions, 100000.0, 100000.0)
        assert any("Portfolio leverage 1.20x" in v for v in violations)

    def test_higher_leverage_limit_allows_exposure(self) -> None:
        """A leverage limit above the exposure allows the same portfolio."""
        limit = PortfolioLimit(max_leverage=2.0, max_position_size=1.0, max_portfolio_risk=1.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=400, avg_price=150.0, current_price=150.0),
            "MSFT": Position(symbol="MSFT", quantity=200, avg_price=300.0, current_price=300.0),
        }
        assert limit.check(positions, 100000.0, 100000.0) == []

    def test_leverage_with_zero_portfolio_value(self) -> None:
        """A non-positive portfolio value is handled without dividing by zero."""
        limit = PortfolioLimit(max_leverage=0.0, max_position_size=1.0, max_portfolio_risk=1.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0),
        }
        assert limit.leverage(positions, 0.0) == 0.0
        assert limit.check(positions, 0.0, 0.0) == []


class TestPositionLimitGrossExposure:
    """Tests that position limits are measured on gross exposure."""

    def test_short_position_size_violation(self) -> None:
        """A short position is limited like a long position of the same size."""
        limit = PositionLimit(max_size=0.1, max_value=50000.0)
        short = Position(symbol="AAPL", quantity=-200, avg_price=100.0, current_price=100.0)
        violations = limit.check(short, 100000.0)
        assert len(violations) == 1
        assert "20.00%" in violations[0]
        assert "exceeds max" in violations[0]

    def test_short_position_value_violation(self) -> None:
        """The dollar value limit applies to a short position as well."""
        limit = PositionLimit(max_size=0.5, max_value=10000.0)
        short = Position(symbol="AAPL", quantity=-100, avg_price=150.0, current_price=150.0)
        violations = limit.check(short, 100000.0)
        assert len(violations) == 1
        assert "$15,000.00" in violations[0]
        assert "exceeds max" in violations[0]

    def test_short_position_within_limits(self) -> None:
        """A small short position produces no violation."""
        limit = PositionLimit(max_size=0.1, max_value=50000.0)
        short = Position(symbol="AAPL", quantity=-50, avg_price=150.0, current_price=150.0)
        assert limit.check(short, 100000.0) == []

    def test_long_and_short_of_equal_size_are_equivalent(self) -> None:
        """The same limits apply to a long and a short of the same size."""
        limit = PositionLimit(max_size=0.1, max_value=50000.0)
        long = Position(symbol="AAPL", quantity=200, avg_price=100.0, current_price=100.0)
        short = Position(symbol="AAPL", quantity=-200, avg_price=100.0, current_price=100.0)
        assert limit.check(long, 100000.0) == limit.check(short, 100000.0)

    def test_gross_exposure_helper(self) -> None:
        """The gross exposure of a position is its absolute market value."""
        long = Position(symbol="AAPL", quantity=200, avg_price=100.0, current_price=100.0)
        short = Position(symbol="AAPL", quantity=-200, avg_price=100.0, current_price=100.0)
        assert gross_exposure(long) == pytest.approx(20000.0)
        assert gross_exposure(short) == pytest.approx(20000.0)


class TestPortfolioLimitGrossExposure:
    """Tests that the portfolio position size limit uses gross exposure."""

    def test_short_position_size_violation(self) -> None:
        """An oversized short is reported like an oversized long."""
        limit = PortfolioLimit(
            max_position_size=0.1,
            max_portfolio_risk=1.0,
            max_leverage=10.0,
        )
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=-400, avg_price=150.0, current_price=150.0),
        }
        violations = limit.check(positions, 100000.0, 100000.0)
        assert len(violations) == 1
        assert "AAPL" in violations[0]
        assert "60.00%" in violations[0]

    def test_short_position_within_limits(self) -> None:
        """A small short position produces no violation."""
        limit = PortfolioLimit(
            max_position_size=0.1,
            max_portfolio_risk=1.0,
            max_leverage=10.0,
        )
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=-50, avg_price=150.0, current_price=150.0),
        }
        assert limit.check(positions, 100000.0, 100000.0) == []

    def test_offsetting_short_does_not_hide_the_long(self) -> None:
        """A short does not offset a long for the per-position size limit."""
        limit = PortfolioLimit(
            max_position_size=0.1,
            max_portfolio_risk=1.0,
            max_leverage=10.0,
        )
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=400, avg_price=150.0, current_price=150.0),
            "MSFT": Position(symbol="MSFT", quantity=-400, avg_price=150.0, current_price=150.0),
        }
        violations = limit.check(positions, 100000.0, 100000.0)
        assert len(violations) == 2
        assert any("AAPL" in v for v in violations)
        assert any("MSFT" in v for v in violations)


class TestCheckResult:
    """Tests for CheckResult class."""

    def test_initialization_passed(self) -> None:
        """Test initialization with passed=True."""
        result = CheckResult(passed=True)
        assert result.passed is True
        assert result.violations == []
        assert result.ok is True
        assert result.timestamp is not None

    def test_initialization_failed(self) -> None:
        """Test initialization with passed=False."""
        result = CheckResult(passed=False, violations=["Error 1", "Error 2"])
        assert result.passed is False
        assert result.violations == ["Error 1", "Error 2"]
        assert result.ok is False

    def test_add_violation(self) -> None:
        """Test add_violation sets passed to False."""
        result = CheckResult(passed=True)
        result.add_violation("New violation")
        assert result.passed is False
        assert result.violations == ["New violation"]
        assert result.ok is False

    def test_add_multiple_violations(self) -> None:
        """Test adding multiple violations."""
        result = CheckResult(passed=True)
        result.add_violation("Violation 1")
        result.add_violation("Violation 2")
        assert result.passed is False
        assert result.violations == ["Violation 1", "Violation 2"]

    def test_default_timestamp_is_fixed_epoch(self) -> None:
        """A default-constructed CheckResult carries the fixed epoch timestamp."""
        result = CheckResult(passed=True)
        assert result.timestamp == datetime(1970, 1, 1)

    def test_default_timestamps_are_deterministic(self) -> None:
        """Two default-constructed results yield identical timestamps."""
        first = CheckResult(passed=True)
        second = CheckResult(passed=True)
        assert first.timestamp == second.timestamp

    def test_from_dict_missing_timestamp_uses_epoch(self) -> None:
        """A missing timestamp deserializes to the fixed epoch, not the wall clock."""
        result = CheckResult.from_dict({})
        assert result.timestamp == datetime(1970, 1, 1)

    def test_from_dict_explicit_timestamp_still_parses(self) -> None:
        """An explicit ISO-8601 timestamp is preserved through from_dict."""
        result = CheckResult.from_dict({"passed": False, "timestamp": "2024-01-02T03:04:05"})
        assert result.timestamp == datetime(2024, 1, 2, 3, 4, 5)


class TestCheckResultOkCoercion:
    """Tests for CheckResult.ok gating of mutated non-bool stored values."""

    def test_ok_passthrough_true_and_false(self) -> None:
        """Genuine bool stored values pass through unchanged."""
        assert CheckResult(passed=True).ok is True
        assert CheckResult(passed=False).ok is False

    @pytest.mark.parametrize(
        "bad_value",
        [None, 123, 1, "x", [1]],
    )
    def test_ok_bad_matrix_returns_false_and_preserves_stored(self, bad_value: object) -> None:
        """Every non-bool mutation returns plain False without mutating storage."""
        result = CheckResult(passed=True)
        result.passed = bad_value  # type: ignore[assignment]
        assert result.ok is False
        assert type(result.ok) is bool
        assert result.passed is bad_value

    def test_ok_deleted_returns_false_without_attr(self) -> None:
        """A deleted passed attribute yields plain False and leaves no attribute."""
        result = CheckResult(passed=True)
        del result.passed
        assert not hasattr(result, "passed")
        assert result.ok is False
        assert type(result.ok) is bool

    def test_ok_valid_replacement_returns_itself(self) -> None:
        """A valid bool replacement returns itself."""
        result = CheckResult(passed=False)
        result.passed = True
        assert result.ok is True
        result.passed = False
        assert result.ok is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


class TestPortfolioLimitEdgeCases:
    def test_portfolio_value_nonpositive_returns_zero_risk_and_leverage(self) -> None:
        pl = PortfolioLimit()
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=10, avg_price=100.0, current_price=100.0)
        }
        assert pl.portfolio_risk_pct(positions, 0.0) == 0.0
        assert pl.leverage(positions, -5.0) == 0.0

    def test_position_risk_zero_basis_returns_zero(self) -> None:
        pl = PortfolioLimit()
        pos = Position(symbol="AAPL", quantity=10, avg_price=0.0, current_price=0.0)
        assert pl.position_risk(pos) == 0.0

    def test_check_flat_position_skipped(self) -> None:
        pl = PortfolioLimit()
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=0, avg_price=100.0, current_price=100.0)
        }
        assert pl.check(positions, 100000.0, 100000.0) == []

    def test_gross_exposure_short(self) -> None:
        pos = Position(symbol="AAPL", quantity=-5, avg_price=100.0, current_price=100.0)
        assert gross_exposure(pos) == 500.0


class TestPositionLimitEdgeCases:
    def test_check_with_zero_portfolio_value_still_checks_max_value(self) -> None:
        limit = PositionLimit(max_size=0.1, max_value=10000.0)
        position = Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0)
        violations = limit.check(position, 0.0)
        assert len(violations) == 1
        assert "exceeds max" in violations[0]
        assert "$15,000.00" in violations[0]

    def test_check_with_negative_portfolio_value_still_checks_max_value(self) -> None:
        limit = PositionLimit(max_size=0.1, max_value=10000.0)
        position = Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0)
        violations = limit.check(position, -1000.0)
        assert len(violations) == 1
        assert "exceeds max" in violations[0]


class TestPortfolioLimitAdditionalEdgeCases:
    def test_position_risk_with_avg_price_zero_uses_current_price_positive(self) -> None:
        pl = PortfolioLimit(stop_loss_pct=0.05)
        pos = Position(symbol="AAPL", quantity=100, avg_price=0.0, current_price=200.0)
        assert pl.position_risk(pos) == 1000.0

    def test_position_risk_with_avg_price_positive_uses_avg_price(self) -> None:
        pl = PortfolioLimit(stop_loss_pct=0.05)
        pos = Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=300.0)
        assert pl.position_risk(pos) == 750.0

    def test_portfolio_risk_pct_with_zero_portfolio_value(self) -> None:
        pl = PortfolioLimit(max_portfolio_risk=0.02)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0)
        }
        assert pl.portfolio_risk_pct(positions, 0.0) == 0.0

    def test_leverage_with_zero_portfolio_value(self) -> None:
        pl = PortfolioLimit(max_leverage=1.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0)
        }
        assert pl.leverage(positions, 0.0) == 0.0

    def test_check_skips_zero_quantity_in_portfolio_loop(self) -> None:
        pl = PortfolioLimit(max_position_size=0.1, max_portfolio_risk=1.0, max_leverage=10.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=200, avg_price=150.0, current_price=155.0),
            "MSFT": Position(symbol="MSFT", quantity=0, avg_price=300.0, current_price=310.0),
        }
        violations = pl.check(positions, 100000.0, 100000.0)
        assert any("AAPL" in v for v in violations)

    def test_check_position_size_violation_in_portfolio_loop(self) -> None:
        pl = PortfolioLimit(max_position_size=0.1, max_portfolio_risk=1.0, max_leverage=10.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=200, avg_price=150.0, current_price=155.0),
        }
        violations = pl.check(positions, 100000.0, 100000.0)
        assert len(violations) == 1
        assert "AAPL" in violations[0]
        assert "exceeds max" in violations[0]

    def test_check_result_ok_property(self) -> None:
        result = CheckResult(passed=True)
        assert result.ok is True
        result2 = CheckResult(passed=False)
        assert result2.ok is False


class TestLimitsCoverageGaps:
    """Additional tests to cover specific lines."""

    def test_position_limit_check_zero_quantity_returns_empty(self) -> None:
        """Covers line ~90 in PositionLimit.check."""
        limit = PositionLimit()
        pos = Position(symbol="AAPL", quantity=0, avg_price=100, current_price=100)
        violations = limit.check(pos, 100000)
        assert violations == []

    def test_position_limit_check_portfolio_value_zero_skips_pct_violation_but_checks_value(
        self,
    ) -> None:
        """Covers branch where portfolio_value > 0 is false."""
        limit = PositionLimit(max_size=0.01, max_value=5000)
        pos = Position(symbol="AAPL", quantity=100, avg_price=100, current_price=100)  # value 10000
        violations = limit.check(pos, 0)
        # position_pct becomes 0, so size violation won't trigger; value violation will
        assert any("exceeds max" in v and "$" in v for v in violations)

    def test_position_limit_check_portfolio_value_negative_skips_pct_violation_but_checks_value(
        self,
    ) -> None:
        """Covers branch where portfolio_value > 0 is false (negative)."""
        limit = PositionLimit(max_size=0.01, max_value=5000)
        pos = Position(symbol="AAPL", quantity=100, avg_price=100, current_price=100)
        violations = limit.check(pos, -1000)
        assert any("exceeds max" in v for v in violations)

    def test_portfolio_limit_position_risk_quantity_zero(self) -> None:
        """Covers line ~196."""
        pl = PortfolioLimit()
        pos = Position(symbol="AAPL", quantity=0, avg_price=100, current_price=100)
        assert pl.position_risk(pos) == 0.0

    def test_portfolio_limit_position_risk_basis_zero(self) -> None:
        """Covers line ~200."""
        pl = PortfolioLimit()
        pos = Position(symbol="AAPL", quantity=10, avg_price=0, current_price=0)
        assert pl.position_risk(pos) == 0.0

    def test_portfolio_limit_portfolio_risk_pct_zero_portfolio(self) -> None:
        """Covers line ~229."""
        pl = PortfolioLimit()
        positions = {"AAPL": Position(symbol="AAPL", quantity=10, avg_price=100, current_price=100)}
        assert pl.portfolio_risk_pct(positions, 0) == 0.0

    def test_portfolio_limit_leverage_zero_portfolio(self) -> None:
        """Covers line ~248."""
        pl = PortfolioLimit()
        positions = {"AAPL": Position(symbol="AAPL", quantity=10, avg_price=100, current_price=100)}
        assert pl.leverage(positions, 0) == 0.0

    def test_portfolio_limit_check_skips_zero_quantity(self) -> None:
        """Covers line ~278."""
        pl = PortfolioLimit(max_position_size=0.05, max_portfolio_risk=1.0, max_leverage=10.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=200, avg_price=150, current_price=155),
            "MSFT": Position(symbol="MSFT", quantity=0, avg_price=100, current_price=100),
        }
        violations = pl.check(positions, 100000, 100000)
        assert any("AAPL" in v for v in violations)

    def test_portfolio_limit_check_position_size_violation_message(self) -> None:
        """Covers line ~281."""
        pl = PortfolioLimit(max_position_size=0.05)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=100, current_price=100)
        }  # 10% of 100k
        violations = pl.check(positions, 100000, 100000)
        assert any("exceeds max" in v and "AAPL" in v for v in violations)

    def test_check_result_ok_property(self) -> None:
        """Covers line ~337."""
        result = CheckResult(passed=True)
        assert result.ok is True
        result2 = CheckResult(passed=False)
        assert result2.ok is False

    def test_position_limit_both_violations_exact(self) -> None:
        """Ensure both violations are reported."""
        limit = PositionLimit(max_size=0.1, max_value=10000.0)
        position = Position(symbol="AAPL", quantity=200, avg_price=100.0, current_price=100.0)
        violations = limit.check(position, 100000.0)
        assert len(violations) == 2

    def test_portfolio_risk_pct_with_positive_portfolio(self) -> None:
        """Cover portfolio_risk_pct when portfolio_value > 0."""
        pl = PortfolioLimit(max_portfolio_risk=0.05)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150, current_price=150)
        }
        pct = pl.portfolio_risk_pct(positions, 100000.0)
        assert pct > 0

    def test_leverage_with_positive_portfolio(self) -> None:
        """Cover leverage when portfolio_value > 0."""
        pl = PortfolioLimit(max_leverage=2.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150, current_price=150)
        }
        lev = pl.leverage(positions, 100000.0)
        assert lev > 0


class TestFiniteHelper:
    """Tests for the _finite helper used in deserialization."""

    @pytest.mark.parametrize("value", [1.5, 0, -3.14, 42, 0.0])
    def test_finite_numbers_pass_through(self, value: float) -> None:
        assert _finite(value) == float(value)

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_numbers_return_default(self, value: float) -> None:
        assert _finite(value) == 0.0
        assert _finite(value, default=99.0) == 99.0

    @pytest.mark.parametrize("value", ["not a number", None, [], {}, object()])
    def test_non_numeric_values_return_default(self, value: object) -> None:
        assert _finite(value) == 0.0
        assert _finite(value, default=77.0) == 77.0

    def test_numeric_strings_are_parsed(self) -> None:
        assert _finite("3.14") == 3.14
        assert _finite("-2.5") == -2.5
        assert _finite("0") == 0.0

    def test_bool_is_not_treated_as_number(self) -> None:
        # bool is a subclass of int, but we explicitly exclude it
        assert _finite(True) == 0.0
        assert _finite(False) == 0.0

    @pytest.mark.parametrize("value", ["inf", "-inf", "nan", "1e999", "Infinity"])
    def test_non_finite_numeric_strings_return_default(self, value: str) -> None:
        # Numeric strings that convert to non-finite floats are sanitized too
        assert _finite(value) == 0.0
        assert _finite(value, default=5.5) == 5.5

    @pytest.mark.parametrize("value", [1e308, -1e308, "1e308", "1.5e-10"])
    def test_large_and_small_finite_values_pass_through(self, value: float) -> None:
        assert _finite(value) == float(value)


class TestCheckResultSerialization:
    """Tests for CheckResult.to_dict/from_dict branches."""

    def test_to_dict_serializes_timestamp(self) -> None:
        from datetime import datetime

        dt = datetime(2024, 1, 2, 3, 4, 5)
        res = CheckResult(passed=False, violations=["x"], timestamp=dt)
        d = res.to_dict()
        assert d["passed"] is False
        assert d["violations"] == ["x"]
        assert d["timestamp"] == "2024-01-02T03:04:05"

    def test_from_dict_missing_keys_use_defaults(self) -> None:
        from datetime import datetime

        res = CheckResult.from_dict({})
        assert res.passed is True
        assert res.violations == []
        assert isinstance(res.timestamp, datetime)

    def test_from_dict_coerces_iso_timestamp(self) -> None:
        from datetime import datetime

        res = CheckResult.from_dict(
            {"passed": False, "violations": ["v"], "timestamp": "2024-01-02T03:04:05"}
        )
        assert res.passed is False
        assert res.violations == ["v"]
        assert res.timestamp == datetime(2024, 1, 2, 3, 4, 5)

    def test_from_dict_invalid_timestamp_type_falls_back_to_now(self) -> None:
        from datetime import datetime

        res = CheckResult.from_dict({"passed": True, "timestamp": 12345})
        assert isinstance(res.timestamp, datetime)

    def test_add_violation_marks_failed(self) -> None:
        res = CheckResult(passed=True)
        assert res.ok is True
        res.add_violation("boom")
        assert res.passed is False
        assert res.ok is False
        assert res.violations == ["boom"]


class TestPositionLimitValidation:
    """Tests that PositionLimit rejects non-finite constructor values."""

    @pytest.mark.parametrize(
        "field",
        ["max_size", "max_value", "stop_loss_pct", "take_profit_pct"],
    )
    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_rejects_non_finite_values(self, field: str, value: float) -> None:
        with pytest.raises(ValueError, match="invalid "):
            PositionLimit(**{field: value})

    def test_accepts_finite_values(self) -> None:
        limit = PositionLimit(
            max_size=0.5,
            max_value=10000.0,
            stop_loss_pct=0.0,
            take_profit_pct=1.0,
        )
        assert limit.max_size == 0.5
        assert limit.max_value == 10000.0


class TestPortfolioLimitValidation:
    """Tests that PortfolioLimit rejects non-finite constructor values."""

    @pytest.mark.parametrize(
        "field",
        [
            "max_positions",
            "max_position_size",
            "max_portfolio_risk",
            "max_drawdown",
            "max_leverage",
            "stop_loss_pct",
        ],
    )
    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_rejects_non_finite_values(self, field: str, value: float) -> None:
        with pytest.raises(ValueError, match="invalid "):
            PortfolioLimit(**{field: value})  # type: ignore[arg-type]

    @pytest.mark.parametrize("max_positions", [-1, -5, float("nan"), float("inf"), float("-inf")])
    def test_rejects_invalid_max_positions(self, max_positions: int) -> None:
        with pytest.raises(ValueError, match="invalid max_positions"):
            PortfolioLimit(max_positions=max_positions)

    def test_accepts_zero_max_positions(self) -> None:
        # Zero means no positions may be opened; it must remain constructible.
        limit = PortfolioLimit(max_positions=0)
        assert limit.max_positions == 0

    @pytest.mark.parametrize("max_positions", [2.5, 1.5, 0.5, 3.0001])
    def test_rejects_fractional_max_positions(self, max_positions: float) -> None:
        # max_positions is an int limit compared against integer position
        # counts; a fractional float must be rejected with a clear ValueError
        # instead of being silently stored.
        with pytest.raises(ValueError, match="invalid max_positions"):
            PortfolioLimit(max_positions=cast(int, max_positions))

    @pytest.mark.parametrize("max_positions", [2.0, 1.0, 4.0, 0.0])
    def test_coerces_integer_valued_float_max_positions(self, max_positions: float) -> None:
        # An integer-valued float (e.g. 20.0) is accepted and stored as an int.
        limit = PortfolioLimit(max_positions=cast(int, max_positions))
        assert limit.max_positions == int(max_positions)
        assert isinstance(limit.max_positions, int)

    @pytest.mark.parametrize(
        "field,value",
        [
            ("max_leverage", 0.0),
            ("max_portfolio_risk", 0.0),
            ("max_drawdown", 0.0),
        ],
    )
    def test_accepts_disabled_limits(self, field: str, value: float) -> None:
        # Zero disables some limits and must remain constructible.
        limit = PortfolioLimit(**{field: value})  # type: ignore[arg-type]
        assert getattr(limit, field) == value


class TestPositionLimitBoolAndNonNumericRejection:
    """Tests that PositionLimit rejects bool and non-numeric constructor values."""

    @pytest.mark.parametrize(
        "field",
        ["max_size", "max_value", "stop_loss_pct", "take_profit_pct"],
    )
    @pytest.mark.parametrize("value", [True, False, "0.1", None])
    def test_rejects_bool_and_non_numeric_values(self, field: str, value: object) -> None:
        with pytest.raises(ValueError, match=f"invalid {field}:"):
            PositionLimit(**{field: value})  # type: ignore[arg-type]

    def test_accepts_integer_and_float_values(self) -> None:
        # Finite int/float inputs remain accepted; bool is not coerced to 1/0.
        limit = PositionLimit(max_size=1, max_value=10000, stop_loss_pct=0, take_profit_pct=1)
        assert limit.max_size == 1
        assert limit.max_value == 10000
        assert limit.stop_loss_pct == 0
        assert limit.take_profit_pct == 1


class TestPortfolioLimitBoolAndNonNumericRejection:
    """Tests that PortfolioLimit rejects bool and non-numeric constructor values."""

    @pytest.mark.parametrize(
        "field",
        [
            "max_positions",
            "max_position_size",
            "max_portfolio_risk",
            "max_drawdown",
            "max_leverage",
            "stop_loss_pct",
        ],
    )
    @pytest.mark.parametrize("value", [True, False, "20", None])
    def test_rejects_bool_and_non_numeric_values(self, field: str, value: object) -> None:
        with pytest.raises(ValueError, match=f"invalid {field}:"):
            PortfolioLimit(**{field: value})  # type: ignore[arg-type]

    @pytest.mark.parametrize("value", [True, False, "5", None])
    def test_rejects_bool_and_non_numeric_max_positions(self, value: object) -> None:
        with pytest.raises(ValueError, match="invalid max_positions:"):
            PortfolioLimit(max_positions=value)  # type: ignore[arg-type]

    def test_accepts_integer_and_float_values(self) -> None:
        # Finite int/float inputs remain accepted; bool is not coerced.
        limit = PortfolioLimit(
            max_positions=5,
            max_position_size=0.5,
            max_portfolio_risk=0.02,
            max_drawdown=0.20,
            max_leverage=1.0,
            stop_loss_pct=0.05,
        )
        assert limit.max_positions == 5
        assert limit.max_position_size == 0.5


class TestPositionLimitSerialization:
    """Tests for PositionLimit.to_dict/from_dict branches."""

    def test_to_dict_returns_all_fields(self) -> None:
        limit = PositionLimit(
            max_size=0.2,
            max_value=100000.0,
            stop_loss_pct=0.10,
            take_profit_pct=0.20,
        )
        d = limit.to_dict()
        assert d["max_size"] == 0.2
        assert d["max_value"] == 100000.0
        assert d["stop_loss_pct"] == 0.10
        assert d["take_profit_pct"] == 0.20

    def test_from_dict_restores_all_fields(self) -> None:
        limit = PositionLimit.from_dict(
            {
                "max_size": 0.2,
                "max_value": 100000.0,
                "stop_loss_pct": 0.10,
                "take_profit_pct": 0.20,
            }
        )
        assert limit.max_size == 0.2
        assert limit.max_value == 100000.0
        assert limit.stop_loss_pct == 0.10
        assert limit.take_profit_pct == 0.20

    def test_from_dict_defaults_missing_fields(self) -> None:
        limit = PositionLimit.from_dict({})
        assert limit.max_size == 0.1
        assert limit.max_value == 50000.0
        assert limit.stop_loss_pct == 0.05
        assert limit.take_profit_pct == 0.15

    def test_from_dict_partial_restores_with_defaults(self) -> None:
        limit = PositionLimit.from_dict({"max_size": 0.3})
        assert limit.max_size == 0.3
        assert limit.max_value == 50000.0
        assert limit.stop_loss_pct == 0.05
        assert limit.take_profit_pct == 0.15

    def test_round_trip_preserves_values(self) -> None:
        original = PositionLimit(
            max_size=0.15,
            max_value=75000.0,
            stop_loss_pct=0.08,
            take_profit_pct=0.25,
        )
        restored = PositionLimit.from_dict(original.to_dict())
        assert restored.max_size == original.max_size
        assert restored.max_value == original.max_value
        assert restored.stop_loss_pct == original.stop_loss_pct
        assert restored.take_profit_pct == original.take_profit_pct


class TestPortfolioLimitSerialization:
    """Tests for PortfolioLimit.to_dict/from_dict branches."""

    def test_to_dict_returns_all_fields(self) -> None:
        limit = PortfolioLimit(
            max_positions=10,
            max_position_size=0.15,
            max_portfolio_risk=0.05,
            max_drawdown=0.15,
            max_leverage=2.0,
            stop_loss_pct=0.08,
        )
        d = limit.to_dict()
        assert d["max_positions"] == 10
        assert d["max_position_size"] == 0.15
        assert d["max_portfolio_risk"] == 0.05
        assert d["max_drawdown"] == 0.15
        assert d["max_leverage"] == 2.0
        assert d["stop_loss_pct"] == 0.08

    def test_from_dict_restores_all_fields(self) -> None:
        limit = PortfolioLimit.from_dict(
            {
                "max_positions": 10,
                "max_position_size": 0.15,
                "max_portfolio_risk": 0.05,
                "max_drawdown": 0.15,
                "max_leverage": 2.0,
                "stop_loss_pct": 0.08,
            }
        )
        assert limit.max_positions == 10
        assert limit.max_position_size == 0.15
        assert limit.max_portfolio_risk == 0.05
        assert limit.max_drawdown == 0.15
        assert limit.max_leverage == 2.0
        assert limit.stop_loss_pct == 0.08

    def test_from_dict_defaults_missing_fields(self) -> None:
        limit = PortfolioLimit.from_dict({})
        assert limit.max_positions == 20
        assert limit.max_position_size == 0.1
        assert limit.max_portfolio_risk == 0.02
        assert limit.max_drawdown == 0.20
        assert limit.max_leverage == 1.0
        assert limit.stop_loss_pct == 0.05

    def test_from_dict_partial_restores_with_defaults(self) -> None:
        limit = PortfolioLimit.from_dict({"max_positions": 5, "max_leverage": 3.0})
        assert limit.max_positions == 5
        assert limit.max_leverage == 3.0
        assert limit.max_position_size == 0.1
        assert limit.max_portfolio_risk == 0.02
        assert limit.max_drawdown == 0.20
        assert limit.stop_loss_pct == 0.05

    def test_round_trip_preserves_values(self) -> None:
        original = PortfolioLimit(
            max_positions=15,
            max_position_size=0.12,
            max_portfolio_risk=0.03,
            max_drawdown=0.18,
            max_leverage=1.5,
            stop_loss_pct=0.07,
        )
        restored = PortfolioLimit.from_dict(original.to_dict())
        assert restored.max_positions == original.max_positions
        assert restored.max_position_size == original.max_position_size
        assert restored.max_portfolio_risk == original.max_portfolio_risk
        assert restored.max_drawdown == original.max_drawdown
        assert restored.max_leverage == original.max_leverage
        assert restored.stop_loss_pct == original.stop_loss_pct


class TestPositionLimitFromDictValidation:
    """Tests that PositionLimit.from_dict rejects invalid values like direct construction."""

    @pytest.mark.parametrize(
        "field",
        ["max_size", "max_value", "stop_loss_pct", "take_profit_pct"],
    )
    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_from_dict_rejects_non_finite_values(self, field: str, value: float) -> None:
        with pytest.raises(ValueError, match=f"invalid {field}:"):
            PositionLimit.from_dict({field: value})

    @pytest.mark.parametrize(
        "field",
        ["max_size", "max_value", "stop_loss_pct", "take_profit_pct"],
    )
    @pytest.mark.parametrize("value", [True, False, "0.1", None, [], {}])
    def test_from_dict_rejects_non_numeric_values(self, field: str, value: object) -> None:
        with pytest.raises(ValueError, match=f"invalid {field}:"):
            PositionLimit.from_dict({field: value})

    @pytest.mark.parametrize(
        "field,value",
        [
            ("max_size", 0.25),
            ("max_value", 75000.0),
            ("stop_loss_pct", 0.12),
            ("take_profit_pct", 0.30),
        ],
    )
    def test_from_dict_accepts_valid_values(self, field: str, value: float) -> None:
        limit = PositionLimit.from_dict({field: value})
        assert getattr(limit, field) == value

    def test_from_dict_missing_fields_use_defaults(self) -> None:
        limit = PositionLimit.from_dict({})
        assert limit.max_size == 0.1
        assert limit.max_value == 50000.0
        assert limit.stop_loss_pct == 0.05
        assert limit.take_profit_pct == 0.15


class TestPortfolioLimitFromDictValidation:
    """Tests that PortfolioLimit.from_dict rejects invalid values like direct construction."""

    @pytest.mark.parametrize(
        "field",
        [
            "max_position_size",
            "max_portfolio_risk",
            "max_drawdown",
            "max_leverage",
            "stop_loss_pct",
        ],
    )
    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_from_dict_rejects_non_finite_values(self, field: str, value: float) -> None:
        with pytest.raises(ValueError, match=f"invalid {field}:"):
            PortfolioLimit.from_dict({field: value})

    @pytest.mark.parametrize(
        "max_positions", [float("nan"), float("inf"), float("-inf"), -1, True, "10", None]
    )
    def test_from_dict_rejects_invalid_max_positions(self, max_positions: object) -> None:
        with pytest.raises(ValueError, match="invalid max_positions:"):
            PortfolioLimit.from_dict({"max_positions": max_positions})

    @pytest.mark.parametrize(
        "field",
        [
            "max_position_size",
            "max_portfolio_risk",
            "max_drawdown",
            "max_leverage",
            "stop_loss_pct",
        ],
    )
    @pytest.mark.parametrize("value", [True, False, "0.1", None, [], {}])
    def test_from_dict_rejects_non_numeric_values(self, field: str, value: object) -> None:
        with pytest.raises(ValueError, match=f"invalid {field}:"):
            PortfolioLimit.from_dict({field: value})

    @pytest.mark.parametrize(
        "field,value",
        [
            ("max_positions", 5),
            ("max_position_size", 0.18),
            ("max_portfolio_risk", 0.04),
            ("max_drawdown", 0.25),
            ("max_leverage", 2.5),
            ("stop_loss_pct", 0.08),
        ],
    )
    def test_from_dict_accepts_valid_values(self, field: str, value: float) -> None:
        limit = PortfolioLimit.from_dict({field: value})
        assert getattr(limit, field) == value

    def test_from_dict_missing_fields_use_defaults(self) -> None:
        limit = PortfolioLimit.from_dict({})
        assert limit.max_positions == 20
        assert limit.max_position_size == 0.1
        assert limit.max_portfolio_risk == 0.02
        assert limit.max_drawdown == 0.20
        assert limit.max_leverage == 1.0
        assert limit.stop_loss_pct == 0.05


class TestCheckResultSerializationHardening:
    """Regression tests for CheckResult.from_dict edge cases."""

    @pytest.mark.parametrize(
        "value",
        ["no", "false", "True", "yes", 0, 1, None, float("nan"), float("inf"), [], {}],
    )
    def test_from_dict_rejects_non_bool_passed(self, value: object) -> None:
        # bool() silently coerces many non-bool values to True/False, which can
        # misreport a failed risk check as passed. Reject all non-bool input.
        with pytest.raises(TypeError, match="passed must be a bool"):
            CheckResult.from_dict({"passed": value})

    def test_from_dict_accepts_bool_passed_and_defaults(self) -> None:
        assert CheckResult.from_dict({}).passed is True
        assert CheckResult.from_dict({"passed": True}).passed is True
        assert CheckResult.from_dict({"passed": False}).passed is False

    def test_from_dict_preserves_lenient_violations_and_timestamp(self) -> None:
        res = CheckResult.from_dict({"passed": True, "violations": "not a list"})
        assert isinstance(res.violations, list)
        res = CheckResult.from_dict({"passed": True, "timestamp": "not-a-date"})
        assert res.timestamp == datetime(1970, 1, 1)

    def test_from_dict_malformed_timestamp_falls_back_to_epoch(self) -> None:
        # A malformed timestamp string is uncoercible and must fall back to the
        # fixed epoch (deterministic), not raise, per the from_dict contract.
        res = CheckResult.from_dict({"passed": True, "timestamp": "not-a-date"})
        assert res.timestamp == datetime(1970, 1, 1)


class TestLimitDatetimeHelpers:
    """Coverage for the None/datetime branches of the datetime helpers."""

    def test_iso_returns_none_for_none_input(self) -> None:
        assert _iso(None) is None

    def test_iso_returns_isoformat_for_datetime_input(self) -> None:
        value = datetime(2024, 1, 2, 3, 4, 5)
        assert _iso(value) == "2024-01-02T03:04:05"

    def test_coerce_datetime_returns_datetime_unchanged(self) -> None:
        value = datetime(2024, 6, 15, 12, 0, 0)
        assert _coerce_datetime(value) is value

    def test_coerce_datetime_returns_none_for_malformed_string(self) -> None:
        # A non-ISO-8601 string is "not coercible" per the docstring and must
        # return None (not raise) so callers can apply their epoch/None default.
        assert _coerce_datetime("not-a-date") is None
        assert _coerce_datetime("2024-13-45T99:99:99") is None

    def test_coerce_datetime_parses_iso_string(self) -> None:
        assert _coerce_datetime("2024-01-15T12:30:45") == datetime(2024, 1, 15, 12, 30, 45)


class TestLimitsPlainTypeCoercion:
    """Risk limits coerce validated numerics to plain ``int``/``float``.

    ``__post_init__`` historically validated ``numbers.Real`` inputs without
    coercing them, so ``np.int64``/``np.float32``/``Fraction`` values stayed
    in fields declared ``float`` and broke ``json.dumps(to_dict())``;
    oversized ``Real`` inputs leaked ``OverflowError`` from
    ``math.isfinite`` instead of the documented ``ValueError``.
    """

    _POSITION_FLOAT_FIELDS = ("max_size", "max_value", "stop_loss_pct", "take_profit_pct")
    _PORTFOLIO_FLOAT_FIELDS = (
        "max_position_size",
        "max_portfolio_risk",
        "max_drawdown",
        "max_leverage",
        "stop_loss_pct",
    )

    @pytest.mark.parametrize(
        "field,value,expected",
        [
            ("max_size", np.int64(1), 1.0),
            ("max_size", np.float32(0.5), 0.5),
            ("max_size", Fraction(1, 2), 0.5),
            ("max_size", 1, 1.0),
            ("max_value", np.int64(10000), 10000.0),
            ("max_value", np.float32(10000.0), 10000.0),
            ("max_value", Fraction(10000, 1), 10000.0),
            ("stop_loss_pct", np.float32(0.5), 0.5),
            ("stop_loss_pct", Fraction(1, 20), 0.05),
            ("stop_loss_pct", np.int64(0), 0.0),
            ("take_profit_pct", np.float64(0.25), 0.25),
            ("take_profit_pct", Fraction(3, 20), 0.15),
        ],
    )
    def test_position_float_fields_coerced_to_plain_float(
        self, field: str, value: Any, expected: float
    ) -> None:
        limit = PositionLimit(**{field: value})
        coerced = getattr(limit, field)
        assert type(coerced) is float
        assert coerced == expected
        json.dumps(limit.to_dict())

    @pytest.mark.parametrize(
        "field,value,expected",
        [
            ("max_position_size", np.float32(0.5), 0.5),
            ("max_position_size", Fraction(1, 10), 0.1),
            ("max_position_size", np.int64(1), 1.0),
            ("max_portfolio_risk", np.float32(0.5), 0.5),
            ("max_portfolio_risk", Fraction(1, 50), 0.02),
            ("max_portfolio_risk", np.int64(0), 0.0),
            ("max_drawdown", np.float32(0.25), 0.25),
            ("max_drawdown", Fraction(1, 5), 0.2),
            ("max_drawdown", 0, 0.0),
            ("max_leverage", np.int64(2), 2.0),
            ("max_leverage", np.float32(2.0), 2.0),
            ("max_leverage", Fraction(3, 2), 1.5),
            ("stop_loss_pct", np.float32(0.5), 0.5),
            ("stop_loss_pct", Fraction(1, 20), 0.05),
        ],
    )
    def test_portfolio_float_fields_coerced_to_plain_float(
        self, field: str, value: Any, expected: float
    ) -> None:
        limit = PortfolioLimit(**{field: value})
        coerced = getattr(limit, field)
        assert type(coerced) is float
        assert coerced == expected
        json.dumps(limit.to_dict())

    @pytest.mark.parametrize(
        "value,expected",
        [(np.int64(5), 5), (np.int32(5), 5), (Fraction(5, 1), 5), (5.0, 5), (np.float32(5.0), 5)],
    )
    def test_portfolio_max_positions_coerced_to_plain_int(self, value: Any, expected: int) -> None:
        limit = PortfolioLimit(max_positions=value)
        assert type(limit.max_positions) is int
        assert limit.max_positions == expected
        json.dumps(limit.to_dict())

    def test_all_fields_plain_and_json_round_trip(self) -> None:
        position = PositionLimit(
            max_size=cast(float, np.int64(1)),
            max_value=cast(float, np.float32(10000.0)),
            stop_loss_pct=Fraction(1, 20),  # type: ignore[arg-type]
            take_profit_pct=cast(float, np.float32(0.25)),
        )
        for field_name, field_value in position.to_dict().items():
            assert type(field_value) is float, field_name
        assert PositionLimit.from_dict(json.loads(json.dumps(position.to_dict()))) == position

        portfolio = PortfolioLimit(
            max_positions=cast(int, np.int64(5)),
            max_position_size=cast(float, np.float32(0.5)),
            max_portfolio_risk=Fraction(1, 50),  # type: ignore[arg-type]
            max_drawdown=cast(float, np.float32(0.25)),
            max_leverage=cast(float, np.int64(2)),
            stop_loss_pct=Fraction(1, 20),  # type: ignore[arg-type]
        )
        for field_name, field_value in portfolio.to_dict().items():
            expected_type = int if field_name == "max_positions" else float
            assert type(field_value) is expected_type, field_name
        assert PortfolioLimit.from_dict(json.loads(json.dumps(portfolio.to_dict()))) == portfolio

    @pytest.mark.parametrize(
        "limit_class,field,value,fragment",
        [
            (PositionLimit, "max_size", 10**400, "the value must be finite"),
            (PositionLimit, "max_size", Fraction(10**400, 1), "the value must be finite"),
            (PositionLimit, "max_value", -(10**400), "the value must be finite"),
            (PositionLimit, "stop_loss_pct", Fraction(10**400, 1), "the value must be finite"),
            (PositionLimit, "take_profit_pct", 10**400, "the value must be finite"),
            (PortfolioLimit, "max_position_size", 10**400, "the value must be finite"),
            (
                PortfolioLimit,
                "max_portfolio_risk",
                Fraction(10**400, 1),
                "the value must be finite",
            ),
            (PortfolioLimit, "max_drawdown", -(10**400), "the value must be finite"),
            (PortfolioLimit, "max_leverage", Fraction(10**400, 1), "the value must be finite"),
            (PortfolioLimit, "stop_loss_pct", 10**400, "the value must be finite"),
            (PortfolioLimit, "max_positions", 10**400, "at least 0 and finite"),
            (PortfolioLimit, "max_positions", Fraction(10**400, 1), "at least 0 and finite"),
        ],
    )
    def test_oversized_real_raises_value_error_not_overflow_error(
        self, limit_class: Any, field: str, value: Any, fragment: str
    ) -> None:
        with pytest.raises(ValueError) as excinfo:
            limit_class(**{field: value})
        message = str(excinfo.value)
        assert message.startswith(f"invalid {field}: ")
        assert fragment in message

    @pytest.mark.parametrize(
        "limit_class,field,value",
        [(PositionLimit, field_name, Decimal("0.5")) for field_name in _POSITION_FLOAT_FIELDS]
        + [(PortfolioLimit, field_name, Decimal("0.5")) for field_name in _PORTFOLIO_FLOAT_FIELDS]
        + [(PortfolioLimit, "max_positions", Decimal(5))],
    )
    def test_decimal_stays_rejected(self, limit_class: Any, field: str, value: Any) -> None:
        """Decimal is not a ``numbers.Real``, so it stays rejected (unlike
        Fraction, which coerces)."""
        with pytest.raises(ValueError, match=f"invalid {field}:"):
            limit_class(**{field: value})

    @pytest.mark.parametrize(
        "limit_class,field,value",
        [
            (PositionLimit, "max_size", True),
            (PositionLimit, "max_value", np.bool_(True)),
            (PositionLimit, "stop_loss_pct", "0.5"),
            (PositionLimit, "take_profit_pct", None),
            (PortfolioLimit, "max_drawdown", True),
            (PortfolioLimit, "max_portfolio_risk", np.bool_(False)),
            (PortfolioLimit, "max_leverage", "2.0"),
            (PortfolioLimit, "max_position_size", None),
            (PortfolioLimit, "max_positions", np.bool_(True)),
        ],
    )
    def test_bool_str_none_rejections_preserved(
        self, limit_class: Any, field: str, value: Any
    ) -> None:
        with pytest.raises(ValueError, match=f"invalid {field}:"):
            limit_class(**{field: value})

    @pytest.mark.parametrize("value", [2.5, Fraction(5, 2), np.float32(2.5)])
    def test_fractional_max_positions_rejected(self, value: Any) -> None:
        with pytest.raises(
            ValueError, match=r"invalid max_positions: the value must be an integer"
        ):
            PortfolioLimit(max_positions=value)

    @pytest.mark.parametrize(
        "limit_class,field",
        [(PositionLimit, field_name) for field_name in _POSITION_FLOAT_FIELDS]
        + [(PortfolioLimit, field_name) for field_name in _PORTFOLIO_FLOAT_FIELDS],
    )
    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_rejections_preserved(
        self, limit_class: Any, field: str, value: float
    ) -> None:
        with pytest.raises(ValueError, match=f"invalid {field}:"):
            limit_class(**{field: value})


_DIRECT_CALL_BAD_VALUES: list[Any] = [
    pytest.param("100000", id="str"),
    pytest.param(Decimal(100000), id="decimal"),
    pytest.param(None, id="none"),
    pytest.param([100000], id="list"),
    pytest.param(True, id="bool-true"),
    pytest.param(np.bool_(True), id="np-bool-true"),
    pytest.param(float("nan"), id="nan"),
    pytest.param(float("inf"), id="inf"),
    pytest.param(float("-inf"), id="-inf"),
    pytest.param(10**400, id="oversized-int"),
    pytest.param(Fraction(10**400, 1), id="oversized-fraction"),
]

_DIRECT_CALL_GOOD_VALUES: list[Any] = [
    pytest.param(100000.0, id="float"),
    pytest.param(100000, id="int"),
    pytest.param(np.float64(100000.0), id="np-float64"),
    pytest.param(np.int64(100000), id="np-int64"),
    pytest.param(Fraction(100000, 1), id="fraction"),
]


class TestDirectCallValueCoercion:
    """Direct-call ``portfolio_value``/``peak_value`` coercion in limits.

    Internal callers pass coerced plain floats; only direct callers supply
    raw values. Finite non-bool ``Real`` values (including numpy/Fraction/
    int) are used as a plain ``float`` exactly as today; bool/``np.bool_``/
    ``Decimal``/``str``/``None``/list/non-finite/oversized values are
    unusable and take each method's existing invalid-value path instead of
    leaking ``TypeError``/``OverflowError``.
    """

    @staticmethod
    def _positions(quantity: int = 100) -> dict[str, Position]:
        return {
            "AAPL": Position(symbol="AAPL", quantity=quantity, avg_price=150.0, current_price=150.0)
        }

    @pytest.mark.parametrize("value", _DIRECT_CALL_GOOD_VALUES)
    def test_coerce_finite_float_good_values_become_plain_float(self, value: Any) -> None:
        result = _coerce_finite_float(value)
        assert result == 100000.0
        assert type(result) is float

    @pytest.mark.parametrize("value", _DIRECT_CALL_BAD_VALUES)
    def test_coerce_finite_float_bad_values_are_none(self, value: Any) -> None:
        assert _coerce_finite_float(value) is None

    def test_coerce_finite_float_stays_stricter_than_lenient_finite(self) -> None:
        # _finite (the from_dict path) parses strings/Decimal via float();
        # the direct-call helper must not reuse that leniency.
        assert _finite("100000") == 100000.0
        assert _coerce_finite_float("100000") is None
        assert _coerce_finite_float(Decimal(100000)) is None

    @pytest.mark.parametrize("value", _DIRECT_CALL_BAD_VALUES)
    def test_portfolio_risk_pct_bad_value_returns_plain_zero(self, value: Any) -> None:
        result = PortfolioLimit().portfolio_risk_pct(self._positions(), value)
        assert result == 0.0
        assert type(result) is float

    @pytest.mark.parametrize("value", _DIRECT_CALL_BAD_VALUES)
    def test_leverage_bad_value_returns_plain_zero(self, value: Any) -> None:
        result = PortfolioLimit().leverage(self._positions(), value)
        assert result == 0.0
        assert type(result) is float

    @pytest.mark.parametrize("value", [0, 0.0, -5, -5.0])
    def test_non_positive_finite_value_keeps_zero_paths(self, value: Any) -> None:
        limit = PortfolioLimit()
        positions = self._positions()
        assert limit.portfolio_risk_pct(positions, value) == 0.0
        assert limit.leverage(positions, value) == 0.0
        position = positions["AAPL"]
        assert PositionLimit(max_size=0.1, max_value=50000.0).check(position, value) == []

    @pytest.mark.parametrize("value", _DIRECT_CALL_GOOD_VALUES)
    def test_finite_real_values_match_plain_float_results(self, value: Any) -> None:
        limit = PortfolioLimit()
        positions = self._positions()
        assert limit.portfolio_risk_pct(positions, value) == 0.0075
        assert type(limit.portfolio_risk_pct(positions, value)) is float
        assert limit.leverage(positions, value) == 0.15
        assert type(limit.leverage(positions, value)) is float

    @pytest.mark.parametrize("value", _DIRECT_CALL_BAD_VALUES)
    def test_position_limit_check_bad_value_skips_size_but_not_max_value(self, value: Any) -> None:
        position = self._positions()["AAPL"]
        generous = PositionLimit(max_size=0.1, max_value=50000.0)
        assert generous.check(position, value) == []
        tight = PositionLimit(max_size=0.1, max_value=10000.0)
        assert tight.check(position, value) == ["Position value $15,000.00 exceeds max $10,000.00"]

    @pytest.mark.parametrize("value", _DIRECT_CALL_GOOD_VALUES)
    def test_position_limit_check_finite_real_matches_plain_float(self, value: Any) -> None:
        position = self._positions()["AAPL"]
        limit = PositionLimit(max_size=0.1, max_value=50000.0)
        assert limit.check(position, value) == limit.check(position, 100000.0)

    @pytest.mark.parametrize(
        "value", ["100000", None, Decimal(100000), True, float("nan"), 10**400]
    )
    def test_position_limit_check_zero_quantity_still_short_circuits(self, value: Any) -> None:
        flat = Position(symbol="AAPL", quantity=0, avg_price=150.0, current_price=150.0)
        assert PositionLimit().check(flat, value) == []

    @pytest.mark.parametrize("value", _DIRECT_CALL_BAD_VALUES)
    def test_portfolio_limit_check_bad_portfolio_value_no_leak_no_drawdown(
        self, value: Any
    ) -> None:
        # No per-position/risk/leverage violation and no fabricated -100%
        # drawdown from an unusable portfolio value, even with a good peak.
        assert PortfolioLimit().check(self._positions(), value, 100000.0) == []

    @pytest.mark.parametrize("value", _DIRECT_CALL_BAD_VALUES)
    def test_portfolio_limit_check_bad_peak_skips_only_drawdown(self, value: Any) -> None:
        # Per-position/risk/leverage checks still apply with a good portfolio
        # value; only the drawdown check is skipped, as for peak <= 0 / nan.
        result = PortfolioLimit().check(self._positions(), 100000.0, value)
        assert result == ["Position AAPL size 15.00% exceeds max 10.00%"]
        assert PortfolioLimit().check(self._positions(quantity=10), 100000.0, value) == []

    @pytest.mark.parametrize("value", _DIRECT_CALL_BAD_VALUES)
    def test_portfolio_limit_check_bad_value_still_counts_positions(self, value: Any) -> None:
        limit = PortfolioLimit(max_positions=0)
        assert limit.check(self._positions(), value, 100000.0) == [
            "Number of positions 1 exceeds max 0"
        ]

    @pytest.mark.parametrize("value", _DIRECT_CALL_GOOD_VALUES)
    def test_portfolio_limit_check_finite_real_matches_plain_float(self, value: Any) -> None:
        limit = PortfolioLimit()
        positions = self._positions()
        expected = [
            "Position AAPL size 30.00% exceeds max 10.00%",
            "Drawdown -50.00% exceeds max 20.00%",
        ]
        assert limit.check(positions, 50000.0, 100000.0) == expected
        # As portfolio value and as peak, finite Real variants are identical
        # to the plain-float call.
        assert limit.check(positions, value, 100000.0) == limit.check(positions, 100000.0, 100000.0)
        assert limit.check(positions, 50000.0, value) == expected

    def test_portfolio_limit_check_good_values_unchanged(self) -> None:
        limit = PortfolioLimit()
        assert limit.check(self._positions(quantity=10), 100000.0, 100000.0) == []
        assert limit.check(self._positions(), 100000.0, 100000.0) == [
            "Position AAPL size 15.00% exceeds max 10.00%"
        ]


class TestCheckResultIsoPostMutationCoercion:
    """Post-construction mutation of timestamps is sanitized at ``to_dict``.

    ``_iso`` (used by ``CheckResult.to_dict`` for the ``timestamp`` field)
    serializes a ``datetime`` (including ``pd.Timestamp``, a ``datetime``
    subclass) with a working ``isoformat`` as its ISO string and ``None``
    as ``None``, as before; every other value serializes as ``None`` —
    including a ``str`` (strings are never parsed at serialization time,
    even though the ``from_dict`` methods parse them), a plain
    ``date``/``time``, and a non-``datetime`` object that merely has an
    ``isoformat`` method. Stored fields are never mutated.
    """

    BAD_VALUES = (
        "2024-01-01T12:00:00",
        Decimal(5),
        123,
        1.5,
        True,
        False,
        np.int64(123),
        [1],
        {"iso": "2024-01-01T12:00:00"},
        date(2024, 1, 1),
        time(12, 0, 0),
    )

    GOOD_VALUES = (
        (datetime(2024, 1, 1, 12, 0, 0), "2024-01-01T12:00:00"),
        (pd.Timestamp("2024-01-01 12:00:00"), "2024-01-01T12:00:00"),
        (
            datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc),
            "2024-01-01T12:00:00+00:00",
        ),
    )

    @staticmethod
    def _make_result() -> CheckResult:
        return CheckResult(
            passed=False,
            violations=["test violation"],
            timestamp=datetime(2024, 1, 1, 12, 0, 0),
        )

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_iso_unusable_value_serializes_none(self, bad: object) -> None:
        """_iso emits None for a non-datetime value, without leaking."""
        assert _iso(bad) is None  # type: ignore[arg-type]

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_check_result_to_dict_unusable_timestamp_serializes_none(self, bad: object) -> None:
        """CheckResult.to_dict emits None for a non-datetime timestamp, no leak."""
        result = self._make_result()
        result.timestamp = bad  # type: ignore[assignment]
        data = result.to_dict()
        assert data["timestamp"] is None
        assert data["passed"] is False
        assert data["violations"] == ["test violation"]
        json.dumps(data)
        assert result.timestamp is bad
        # from_dict's string parsing is unchanged; a bad timestamp falls back to epoch.
        assert CheckResult.from_dict(data).timestamp == datetime(1970, 1, 1)

    def test_check_result_to_dict_none_timestamp_serializes_none(self) -> None:
        """Mutated-to-None timestamp serializes as None."""
        result = self._make_result()
        result.timestamp = None  # type: ignore[assignment]
        data = result.to_dict()
        assert data["timestamp"] is None
        assert data["passed"] is False
        json.dumps(data)
        assert result.timestamp is None
        assert CheckResult.from_dict(data).timestamp == datetime(1970, 1, 1)

    @pytest.mark.parametrize("mutated,expected", GOOD_VALUES)
    def test_iso_good_datetime_serializes_iso(self, mutated: object, expected: str) -> None:
        """_iso emits the ISO string for a real datetime, as before."""
        assert _iso(mutated) == expected  # type: ignore[arg-type]

    @pytest.mark.parametrize("mutated,expected", GOOD_VALUES)
    def test_check_result_good_timestamp_serializes_iso(
        self, mutated: object, expected: str
    ) -> None:
        """A mutated real datetime timestamp serializes as ISO, as before."""
        result = self._make_result()
        result.timestamp = mutated  # type: ignore[assignment]
        assert result.to_dict()["timestamp"] == expected
        json.dumps(result.to_dict())
        assert result.timestamp is mutated

    def test_to_dict_mutated_string_is_not_parsed(self) -> None:
        """A mutated str serializes as None even though from_dict parses strs."""
        mutated = "2024-01-01T12:00:00"
        result = self._make_result()
        result.timestamp = mutated  # type: ignore[assignment]
        assert result.to_dict()["timestamp"] is None
        assert result.timestamp is mutated
        # from_dict's string parsing is unchanged.
        assert CheckResult.from_dict(
            {"passed": True, "violations": [], "timestamp": mutated}
        ).timestamp == datetime(2024, 1, 1, 12, 0, 0)

    def test_iso_non_datetime_with_isoformat_serializes_none(self) -> None:
        """A duck-typed isoformat() on a non-datetime does not serialize."""

        class FakeDatetime:
            def isoformat(self) -> str:
                return "2024-01-01T12:00:00"

        mutated = FakeDatetime()
        assert _iso(mutated) is None  # type: ignore[arg-type]
        result = self._make_result()
        result.timestamp = mutated  # type: ignore[assignment]
        assert result.to_dict()["timestamp"] is None
        json.dumps(result.to_dict())
        assert result.timestamp is mutated

    def test_iso_broken_isoformat_serializes_none(self) -> None:
        """A datetime whose isoformat() fails serializes as None, no leak."""

        class BrokenTimestamp(datetime):
            def isoformat(self, *args: object, **kwargs: object) -> str:
                raise RuntimeError("boom")

        mutated = BrokenTimestamp(2024, 1, 1, 12, 0, 0)
        assert _iso(mutated) is None
        result = self._make_result()
        result.timestamp = mutated
        assert result.to_dict()["timestamp"] is None
        json.dumps(result.to_dict())
        assert result.timestamp is mutated

    @pytest.mark.parametrize("returned", [123, Decimal(5), None, b"2024-01-01"])
    def test_iso_non_str_isoformat_result_serializes_none(self, returned: object) -> None:
        """A datetime whose isoformat() returns a non-str serializes as None."""

        class WeirdTimestamp(datetime):
            def isoformat(self, *args: object, **kwargs: object) -> object:  # type: ignore[override]
                return returned

        mutated = WeirdTimestamp(2024, 1, 1, 12, 0, 0)
        assert _iso(mutated) is None
        result = self._make_result()
        result.timestamp = mutated
        assert result.to_dict()["timestamp"] is None
        json.dumps(result.to_dict())
        assert result.timestamp is mutated

    def test_constructed_state_serializes_unchanged(self) -> None:
        """Plain constructed state produces exactly the pre-fix dicts."""
        result = self._make_result()
        expected = {
            "passed": False,
            "violations": ["test violation"],
            "timestamp": "2024-01-01T12:00:00",
        }
        assert result.to_dict() == expected
        json.dumps(result.to_dict())
        restored = CheckResult.from_dict(result.to_dict())
        assert restored.passed is False
        assert restored.violations == ["test violation"]
        assert restored.timestamp == datetime(2024, 1, 1, 12, 0, 0)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
