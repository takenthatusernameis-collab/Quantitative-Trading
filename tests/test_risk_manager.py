"""Tests for the risk manager."""

import json
import math
from decimal import Decimal
from fractions import Fraction
from typing import Any, ClassVar, cast

import numpy as np
import pandas as pd
import pytest

from quant_trading.risk.limits import CheckResult
from quant_trading.risk.manager import PortfolioRisk, RiskAttribution, RiskManager
from quant_trading.risk.metrics import (
    RiskMetrics,
    calculate_equal_risk_contribution_weights,
    calculate_returns,
    calculate_risk_budget_weights,
)
from quant_trading.strategies.base import Position, Signal


class TestRiskManagerInit:
    """Tests for RiskManager initialization."""

    def test_default_initialization(self) -> None:
        rm = RiskManager()
        assert rm.initial_capital == 100000.0
        assert rm.risk_enabled is True
        assert rm.risk_metrics is None
        assert rm.peak_value == 100000.0
        assert rm.positions == {}
        assert rm.equity_curve == [100000.0]
        assert rm.history == []
        assert rm.portfolio_risk.total_market_value == 100000.0
        assert rm.portfolio_risk.cash == 100000.0
        assert rm.portfolio_risk.peak_value == 100000.0

    def test_custom_initialization(self) -> None:
        rm = RiskManager(
            initial_capital=50000.0,
            max_position_size=0.2,
            max_portfolio_risk=0.05,
            max_drawdown=0.30,
            max_positions=5,
            stop_loss_pct=0.10,
            take_profit_pct=0.25,
        )
        assert rm.initial_capital == 50000.0
        assert rm.position_limit.max_size == 0.2
        assert rm.position_limit.max_value == 10000.0
        assert rm.position_limit.stop_loss_pct == 0.10
        assert rm.position_limit.take_profit_pct == 0.25
        assert rm.portfolio_limit.max_positions == 5
        assert rm.portfolio_limit.max_portfolio_risk == 0.05
        assert rm.portfolio_limit.max_drawdown == 0.30
        assert rm.portfolio_risk.total_market_value == 50000.0

    def test_portfolio_risk_total_value_property(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        assert rm.portfolio_risk.total_value == rm.portfolio_risk.total_market_value == 100000.0

    def test_portfolio_limit_receives_stop_loss_pct(self) -> None:
        """The stop loss distance is shared with the portfolio risk limit."""
        rm = RiskManager(initial_capital=100000.0, stop_loss_pct=0.10)
        assert rm.portfolio_limit.stop_loss_pct == 0.10

    def test_portfolio_limit_receives_max_leverage(self) -> None:
        """The leverage limit is forwarded to the portfolio limit."""
        rm = RiskManager(initial_capital=100000.0, max_leverage=2.5)
        assert rm.portfolio_limit.max_leverage == 2.5


class TestRiskManagerInitValidation:
    """Tests for input validation in RiskManager.__init__."""

    @pytest.mark.parametrize(
        "initial_capital", [0.0, -1000.0, -1.0, float("nan"), float("inf"), float("-inf")]
    )
    def test_rejects_invalid_initial_capital(self, initial_capital: Any) -> None:
        with pytest.raises(ValueError, match="invalid initial_capital"):
            RiskManager(initial_capital=initial_capital)

    @pytest.mark.parametrize(
        "max_position_size", [0.0, -0.1, 1.5, float("nan"), float("inf"), float("-inf")]
    )
    def test_rejects_invalid_max_position_size(self, max_position_size: Any) -> None:
        with pytest.raises(ValueError, match="invalid max_position_size"):
            RiskManager(max_position_size=max_position_size)

    @pytest.mark.parametrize(
        "max_portfolio_risk", [0.0, -0.5, 1.5, float("nan"), float("inf"), float("-inf")]
    )
    def test_rejects_invalid_max_portfolio_risk(self, max_portfolio_risk: Any) -> None:
        with pytest.raises(ValueError, match="invalid max_portfolio_risk"):
            RiskManager(max_portfolio_risk=max_portfolio_risk)

    @pytest.mark.parametrize("max_drawdown", [-0.1, 1.5, float("nan"), float("inf"), float("-inf")])
    def test_rejects_invalid_max_drawdown(self, max_drawdown: Any) -> None:
        with pytest.raises(ValueError, match="invalid max_drawdown"):
            RiskManager(max_drawdown=max_drawdown)

    @pytest.mark.parametrize("max_drawdown", [0.0, 1.0])
    def test_accepts_max_drawdown_boundaries(self, max_drawdown: float) -> None:
        rm = RiskManager(max_drawdown=max_drawdown)
        assert rm.portfolio_limit.max_drawdown == max_drawdown

    @pytest.mark.parametrize(
        "max_positions", [0, -1, -5, float("nan"), float("inf"), float("-inf")]
    )
    def test_rejects_invalid_max_positions(self, max_positions: Any) -> None:
        with pytest.raises(ValueError, match="invalid max_positions"):
            RiskManager(max_positions=max_positions)

    @pytest.mark.parametrize("max_positions", [2.5, 1.5, 3.0001])
    def test_rejects_fractional_max_positions(self, max_positions: float) -> None:
        # max_positions is an int limit; a fractional float must be rejected
        # with a clear ValueError instead of being silently stored.
        with pytest.raises(ValueError, match="invalid max_positions"):
            RiskManager(max_positions=cast(int, max_positions))

    @pytest.mark.parametrize("max_positions", [2.0, 1.0, 4.0])
    def test_coerces_integer_valued_float_max_positions(self, max_positions: float) -> None:
        # An integer-valued float (e.g. 20.0) is accepted and stored as an int.
        rm = RiskManager(max_positions=cast(int, max_positions))
        assert rm.portfolio_limit.max_positions == int(max_positions)
        assert isinstance(rm.portfolio_limit.max_positions, int)

    @pytest.mark.parametrize(
        "stop_loss_pct", [-0.1, 1.5, float("nan"), float("inf"), float("-inf")]
    )
    def test_rejects_invalid_stop_loss_pct(self, stop_loss_pct: Any) -> None:
        with pytest.raises(ValueError, match="invalid stop_loss_pct"):
            RiskManager(stop_loss_pct=stop_loss_pct)

    @pytest.mark.parametrize("stop_loss_pct", [0.0, 1.0])
    def test_accepts_stop_loss_pct_boundaries(self, stop_loss_pct: float) -> None:
        rm = RiskManager(stop_loss_pct=stop_loss_pct)
        assert rm.position_limit.stop_loss_pct == stop_loss_pct

    @pytest.mark.parametrize(
        "take_profit_pct", [-0.1, 1.5, float("nan"), float("inf"), float("-inf")]
    )
    def test_rejects_invalid_take_profit_pct(self, take_profit_pct: Any) -> None:
        with pytest.raises(ValueError, match="invalid take_profit_pct"):
            RiskManager(take_profit_pct=take_profit_pct)

    @pytest.mark.parametrize("take_profit_pct", [0.0, 1.0])
    def test_accepts_take_profit_pct_boundaries(self, take_profit_pct: float) -> None:
        rm = RiskManager(take_profit_pct=take_profit_pct)
        assert rm.position_limit.take_profit_pct == take_profit_pct

    @pytest.mark.parametrize("max_leverage", [0.0, -1.0, float("nan"), float("inf"), float("-inf")])
    def test_rejects_invalid_max_leverage(self, max_leverage: Any) -> None:
        with pytest.raises(ValueError, match="invalid max_leverage"):
            RiskManager(max_leverage=max_leverage)

    def test_accepts_minimal_positive_max_leverage(self) -> None:
        rm = RiskManager(max_leverage=1e-9)
        assert rm.portfolio_limit.max_leverage == 1e-9

    @pytest.mark.parametrize(
        "trailing_stop_pct", [-0.1, 1.5, float("nan"), float("inf"), float("-inf")]
    )
    def test_rejects_invalid_trailing_stop_pct(self, trailing_stop_pct: Any) -> None:
        with pytest.raises(ValueError, match="invalid trailing_stop_pct"):
            RiskManager(trailing_stop_pct=trailing_stop_pct)

    @pytest.mark.parametrize("trailing_stop_pct", [0.0, 1.0])
    def test_accepts_trailing_stop_pct_boundaries(self, trailing_stop_pct: float) -> None:
        rm = RiskManager(trailing_stop_pct=trailing_stop_pct)
        assert rm.trailing_stop_pct == trailing_stop_pct

    @pytest.mark.parametrize(
        "trailing_stop_activation_pct", [-0.1, 1.5, float("nan"), float("inf"), float("-inf")]
    )
    def test_rejects_invalid_trailing_stop_activation_pct(
        self, trailing_stop_activation_pct: Any
    ) -> None:
        with pytest.raises(ValueError, match="invalid trailing_stop_activation_pct"):
            RiskManager(trailing_stop_activation_pct=trailing_stop_activation_pct)

    @pytest.mark.parametrize("trailing_stop_activation_pct", [0.0, 1.0])
    def test_accepts_trailing_stop_activation_pct_boundaries(
        self, trailing_stop_activation_pct: float
    ) -> None:
        rm = RiskManager(trailing_stop_activation_pct=trailing_stop_activation_pct)
        assert rm.trailing_stop_activation_pct == trailing_stop_activation_pct

    def test_accepts_all_boundary_valid_values(self) -> None:
        rm = RiskManager(
            initial_capital=1.0,
            max_position_size=1.0,
            max_portfolio_risk=1.0,
            max_drawdown=0.0,
            max_positions=1,
            stop_loss_pct=0.0,
            take_profit_pct=0.0,
            max_leverage=1e-9,
            trailing_stop_pct=0.0,
            trailing_stop_activation_pct=0.0,
        )
        assert rm.initial_capital == 1.0
        assert rm.position_limit.max_size == 1.0
        assert rm.portfolio_limit.max_portfolio_risk == 1.0
        assert rm.portfolio_limit.max_drawdown == 0.0
        assert rm.portfolio_limit.max_positions == 1
        assert rm.portfolio_limit.max_leverage == 1e-9

    @pytest.mark.parametrize(
        "param,value",
        [
            ("risk_free_rate", True),
            ("risk_free_rate", False),
            ("risk_free_rate", "0.02"),
            ("risk_free_rate", None),
            ("initial_capital", True),
            ("initial_capital", False),
            ("initial_capital", "100000"),
            ("initial_capital", None),
            ("max_position_size", True),
            ("max_position_size", False),
            ("max_position_size", "0.1"),
            ("max_position_size", None),
            ("max_portfolio_risk", True),
            ("max_portfolio_risk", False),
            ("max_portfolio_risk", "0.02"),
            ("max_portfolio_risk", None),
            ("max_drawdown", True),
            ("max_drawdown", False),
            ("max_drawdown", "0.2"),
            ("max_drawdown", None),
            ("max_positions", True),
            ("max_positions", False),
            ("max_positions", "20"),
            ("max_positions", None),
            ("stop_loss_pct", True),
            ("stop_loss_pct", False),
            ("stop_loss_pct", "0.05"),
            ("stop_loss_pct", None),
            ("take_profit_pct", True),
            ("take_profit_pct", False),
            ("take_profit_pct", "0.15"),
            ("take_profit_pct", None),
            ("max_leverage", True),
            ("max_leverage", False),
            ("max_leverage", "1.0"),
            ("max_leverage", None),
            ("trailing_stop_pct", True),
            ("trailing_stop_pct", False),
            ("trailing_stop_pct", "0.0"),
            ("trailing_stop_pct", None),
            ("trailing_stop_activation_pct", True),
            ("trailing_stop_activation_pct", False),
            ("trailing_stop_activation_pct", "0.0"),
            ("trailing_stop_activation_pct", None),
        ],
    )
    def test_rejects_bool_and_non_numeric_init_params(self, param: str, value: Any) -> None:
        with pytest.raises(ValueError, match=f"invalid {param}"):
            RiskManager(**{param: value})

    def test_accepts_negative_finite_risk_free_rate(self) -> None:
        rm = RiskManager(risk_free_rate=-0.01)
        assert rm.risk_free_rate == -0.01


class TestPortfolioRiskSerialization:
    """Tests for PortfolioRisk.to_dict/from_dict serialization."""

    def test_to_dict_exposes_all_fields(self) -> None:
        pr = PortfolioRisk(
            total_market_value=100000.0,
            cash=50000.0,
            positions_value=50000.0,
            leverage=0.5,
            current_drawdown=-0.1,
            peak_value=110000.0,
        )
        assert pr.to_dict() == {
            "total_market_value": 100000.0,
            "cash": 50000.0,
            "positions_value": 50000.0,
            "leverage": 0.5,
            "current_drawdown": -0.1,
            "peak_value": 110000.0,
        }

    def test_to_dict_defaults(self) -> None:
        pr = PortfolioRisk()
        assert pr.to_dict() == {
            "total_market_value": 0.0,
            "cash": 0.0,
            "positions_value": 0.0,
            "leverage": 0.0,
            "current_drawdown": 0.0,
            "peak_value": 0.0,
        }

    def test_from_dict_round_trips(self) -> None:
        pr = PortfolioRisk(100000.0, 50000.0, 50000.0, 0.5, -0.1, 110000.0)
        assert PortfolioRisk.from_dict(pr.to_dict()) == pr

    def test_from_dict_json_round_trip(self) -> None:
        import json

        pr = PortfolioRisk(100000.0, 50000.0, 50000.0)
        decoded = json.loads(json.dumps(pr.to_dict()))
        restored = PortfolioRisk.from_dict(decoded)
        assert restored == pr

    def test_from_dict_defaults_missing_keys(self) -> None:
        restored = PortfolioRisk.from_dict({})
        assert restored == PortfolioRisk()

    def test_from_dict_ignores_extra_keys(self) -> None:
        data = PortfolioRisk(100000.0, 50000.0, 50000.0).to_dict()
        data["unknown"] = 123
        restored = PortfolioRisk.from_dict(data)
        assert restored == PortfolioRisk(100000.0, 50000.0, 50000.0)

    @pytest.mark.parametrize(
        "value,expected",
        [
            (float("nan"), 0.0),
            (float("inf"), 0.0),
            (float("-inf"), 0.0),
            ("100000.5", 100000.5),
            ("0.0", 0.0),
            ("abc", 0.0),
            (None, 0.0),
            ([1, 2, 3], 0.0),
            ({"a": 1}, 0.0),
            (True, 0.0),
            (False, 0.0),
        ],
    )
    def test_from_dict_sanitizes_non_finite_and_non_numeric_total_market_value(
        self, value: object, expected: float
    ) -> None:
        restored = PortfolioRisk.from_dict({"total_market_value": value})
        assert restored.total_market_value == expected

    @pytest.mark.parametrize(
        "field,value,expected",
        [
            ("cash", float("nan"), 0.0),
            ("cash", float("inf"), 0.0),
            ("cash", "50000.25", 50000.25),
            ("cash", "abc", 0.0),
            ("positions_value", float("-inf"), 0.0),
            ("positions_value", "25000.0", 25000.0),
            ("leverage", float("nan"), 0.0),
            ("leverage", "1.5", 1.5),
            ("current_drawdown", float("inf"), 0.0),
            ("current_drawdown", "-0.1", -0.1),
            ("peak_value", float("-inf"), 0.0),
            ("peak_value", "110000.0", 110000.0),
        ],
    )
    def test_from_dict_sanitizes_all_numeric_fields(
        self, field: str, value: object, expected: float
    ) -> None:
        restored = PortfolioRisk.from_dict({field: value})
        assert getattr(restored, field) == expected


class TestUpdatePortfolioValue:
    """Tests for update_portfolio_value."""

    def test_update_with_empty_positions(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.update_portfolio_value({}, 100000.0)
        assert rm.portfolio_risk.positions_value == 0.0
        assert rm.portfolio_risk.total_market_value == 100000.0
        assert rm.portfolio_risk.leverage == 0.0
        assert rm.portfolio_risk.current_drawdown == 0.0
        assert rm.equity_curve == [100000.0, 100000.0]
        assert rm.peak_value == 100000.0
        assert len(rm.history) == 1

    def test_update_with_positions(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150, current_price=160)
        }
        rm.update_portfolio_value(positions, 24000.0)
        assert rm.portfolio_risk.positions_value == 16000.0
        assert rm.portfolio_risk.total_market_value == 40000.0
        assert rm.portfolio_risk.leverage == pytest.approx(0.4)
        assert rm.portfolio_risk.current_drawdown == pytest.approx((40000 - 100000) / 100000)
        assert rm.equity_curve[-1] == 40000.0
        assert len(rm.history) == 1

    def test_update_tracks_drawdown_and_peak(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.update_portfolio_value({}, 120000.0)
        assert rm.peak_value == 120000.0
        # A new high is not a drawdown. The drawdown is measured against the
        # peak the portfolio is actually at, so it is 0.0 at the peak.
        assert rm.portfolio_risk.current_drawdown == 0.0
        assert rm.portfolio_risk.peak_value == 120000.0
        rm.update_portfolio_value({}, 90000.0)
        assert rm.peak_value == 120000.0
        assert rm.portfolio_risk.current_drawdown == pytest.approx((90000 - 120000) / 120000)

    def test_update_at_new_peak_reports_no_drawdown(self) -> None:
        """A portfolio at a new high reports a zero drawdown, never a positive one."""
        rm = RiskManager(initial_capital=100000.0)
        for value in (120000.0, 150000.0, 200000.0):
            rm.update_portfolio_value({}, value)
            assert rm.portfolio_risk.current_drawdown == 0.0
            assert rm.portfolio_risk.peak_value == value
            assert rm.peak_value == value
            assert rm.history[-1]["drawdown"] == 0.0

    def test_update_reports_drawdown_below_the_peak(self) -> None:
        """Below the peak the drawdown is negative and matches the peak."""
        rm = RiskManager(initial_capital=100000.0)
        rm.update_portfolio_value({}, 120000.0)
        rm.update_portfolio_value({}, 90000.0)
        assert rm.portfolio_risk.current_drawdown == pytest.approx((90000 - 120000) / 120000)
        assert rm.portfolio_risk.current_drawdown < 0.0
        assert rm.portfolio_risk.peak_value == 120000.0

    def test_update_zero_value_no_leverage(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.update_portfolio_value({}, 0.0)
        assert rm.portfolio_risk.leverage == 0.0
        assert rm.portfolio_risk.current_drawdown == pytest.approx((0 - 100000) / 100000)

    def test_short_position_reports_gross_leverage(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        positions = {"AAPL": Position("AAPL", -100, 150.0, 152.0)}
        rm.update_portfolio_value(positions, 50000.0)
        mv = positions["AAPL"].market_value
        total = 50000.0 + mv
        assert rm.portfolio_risk.leverage == pytest.approx(abs(mv) / total)
        assert rm.portfolio_risk.leverage > 0


class TestCheckSignal:
    """Tests for check_signal."""

    def test_risk_disabled_returns_passed(self) -> None:
        rm = RiskManager()
        rm.disable()
        signal = Signal(symbol="AAPL", action="buy", price=150.0)
        result = rm.check_signal(signal)
        assert isinstance(result, CheckResult)
        assert result.passed is True
        assert result.violations == []

    def test_portfolio_value_zero_or_negative(self) -> None:
        rm = RiskManager()
        signal = Signal(symbol="AAPL", action="buy", price=150.0)
        result = rm.check_signal(signal, portfolio_value=-1.0)
        assert result.passed is False
        assert any("zero or negative" in v for v in result.violations)

    def test_explicit_zero_portfolio_value_is_rejected(self) -> None:
        """An explicit portfolio value of 0.0 is rejected, not treated as unset.

        The internal portfolio value is only used when the argument is None,
        so a wiped-out portfolio is caught by the zero-value guard.
        """
        rm = RiskManager(initial_capital=100000.0)
        rm.update_portfolio_value({}, 100000.0)
        signal = Signal(symbol="AAPL", action="buy", price=150.0)
        result = rm.check_signal(signal, portfolio_value=0.0)
        assert result.passed is False
        assert any("zero or negative" in v for v in result.violations)

    def test_missing_portfolio_value_uses_the_internal_value(self) -> None:
        """A None portfolio value falls back to the manager's own value."""
        rm = RiskManager(initial_capital=100000.0)
        rm.update_portfolio_value({}, 100000.0)
        signal = Signal(symbol="AAPL", action="buy", price=150.0, strength=1.0)
        result = rm.check_signal(signal, portfolio_value=None)
        assert result.passed is True
        assert result.violations == []

    def test_buy_no_price(self) -> None:
        rm = RiskManager()
        rm.positions = {}
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=None)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("no price" in v for v in result.violations)

    def test_buy_within_limits(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        signal = Signal(symbol="AAPL", action="buy", strength=0.5, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is True
        assert result.violations == []

    def test_buy_exceeds_max_position_value(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        signal = Signal(symbol="AAPL", action="buy", strength=2.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("exceed max position value" in v for v in result.violations)
        assert any("exceed max position size" in v for v in result.violations)

    def test_buy_exceeds_max_position_size_only(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        signal = Signal(symbol="AAPL", action="buy", strength=1.1, price=150.0)
        result = rm.check_signal(signal, portfolio_value=50000.0)
        assert result.passed is False
        assert any("exceed max position size" in v for v in result.violations)
        assert not any("exceed max position value" in v for v in result.violations)

    def test_buy_with_an_oversized_existing_position(self) -> None:
        """A position that is already over the position limit is reported.

        The exposure is measured after the trade, so a position that is
        already above the limit is reported even when the signal would not
        add any exposure to it.
        """
        rm = RiskManager(initial_capital=100000.0)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150, current_price=150)
        }
        signal = Signal(symbol="AAPL", action="buy", strength=0.5, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("exceed max position value" in v for v in result.violations)

    def test_sell_no_holdings(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.positions = {}
        signal = Signal(symbol="AAPL", action="sell", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("no holdings" in v for v in result.violations)

    def test_sell_with_holdings(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150, current_price=160)
        }
        signal = Signal(symbol="AAPL", action="sell", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is True
        assert result.violations == []

    def test_hold_signal_passes(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        signal = Signal(symbol="AAPL", action="hold", price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is True
        assert result.violations == []

    def test_buy_exceeds_portfolio_risk_budget(self) -> None:
        """A buy that would push open risk above the budget is rejected at the signal gate."""
        rm = RiskManager(
            initial_capital=100000.0,
            max_portfolio_risk=0.02,
            max_position_size=1.0,
            max_leverage=10.0,
            stop_loss_pct=0.05,
        )
        # Existing 200 AAPL @ 150 -> risk 1.5% of 100000, leaving little budget.
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=200, avg_price=150.0, current_price=150.0),
        }
        signal = Signal(symbol="MSFT", action="buy", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("exceed max portfolio risk" in v for v in result.violations)

    def test_buy_exceeds_leverage_limit(self) -> None:
        """A buy that would push gross exposure above the leverage limit is rejected at the signal gate."""
        rm = RiskManager(
            initial_capital=100000.0,
            max_portfolio_risk=1.0,
            max_position_size=1.0,
            max_leverage=1.0,
            stop_loss_pct=0.05,
        )
        # Existing 400 AAPL @ 150 -> gross 60000 = 0.6x leverage.
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=400, avg_price=150.0, current_price=150.0),
        }
        signal = Signal(symbol="MSFT", action="buy", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("exceed max leverage" in v for v in result.violations)


class TestMaxPositionsGate:
    """The signal gate enforces the number of open positions before a trade.

    ``max_positions`` is the only one of the four portfolio limits that was
    not checked before a trade: the position size, the risk budget and the
    leverage limit are all gated in :meth:`RiskManager.check_signal`, but the
    number of open positions was only detected after the bar by the
    report-only :meth:`RiskManager.check_portfolio`. A ``"buy"`` or a
    ``"short"`` that would open a **new** position is now rejected when the
    portfolio already holds ``max_positions`` positions.

    A signal that tops up a position that is already open does not add a
    position and stays allowed, and a ``"buy"`` that covers an open short
    reduces the gross exposure instead of adding a position, so both stay
    allowed too.
    """

    def test_buy_that_would_open_a_position_beyond_the_limit_is_rejected(self) -> None:
        rm = RiskManager(initial_capital=100000.0, max_positions=1)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0),
        }
        signal = Signal(symbol="MSFT", action="buy", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("exceed max positions" in v for v in result.violations)

    def test_short_that_would_open_a_position_beyond_the_limit_is_rejected(self) -> None:
        rm = RiskManager(initial_capital=100000.0, max_positions=1)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0),
        }
        signal = Signal(symbol="MSFT", action="short", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("exceed max positions" in v for v in result.violations)

    def test_buy_that_tops_up_an_open_position_is_allowed_at_the_limit(self) -> None:
        """Topping up a position that is already open does not add a position."""
        rm = RiskManager(initial_capital=100000.0, max_positions=1)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=50, avg_price=100.0, current_price=100.0),
        }
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=100.0)
        result = rm.check_signal(signal, portfolio_value=100000.0)
        assert result.passed is True
        assert result.violations == []

    def test_buy_that_covers_an_open_short_is_allowed_at_the_limit(self) -> None:
        """Covering a short reduces gross exposure, so it is not gated."""
        rm = RiskManager(
            initial_capital=100000.0,
            max_positions=1,
            max_position_size=0.1,
            max_leverage=1.0,
            max_portfolio_risk=0.001,
        )
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=-100, avg_price=150.0, current_price=150.0),
        }
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is True
        assert result.violations == []

    def test_buy_that_opens_a_position_below_the_limit_is_allowed(self) -> None:
        rm = RiskManager(initial_capital=100000.0, max_positions=2)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0),
        }
        signal = Signal(symbol="MSFT", action="buy", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is True
        assert result.violations == []

    def test_short_that_tops_up_an_open_short_is_allowed_at_the_limit(self) -> None:
        """A short is topped up to its target like a long, without adding a position."""
        rm = RiskManager(initial_capital=100000.0, max_positions=1, max_position_size=0.1)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=-50, avg_price=100.0, current_price=100.0),
        }
        signal = Signal(symbol="AAPL", action="short", strength=1.0, price=100.0)
        result = rm.check_signal(signal, portfolio_value=100000.0)
        assert result.passed is True
        assert result.violations == []

    def test_gate_uses_the_positions_the_manager_currently_knows_about(self) -> None:
        """The gate counts ``self.positions``, refreshed by ``sync_position``."""
        rm = RiskManager(initial_capital=100000.0, max_positions=1)
        rm.sync_position("AAPL", Position("AAPL", 100, 150.0, 150.0))
        signal = Signal(symbol="MSFT", action="buy", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("exceed max positions" in v for v in result.violations)


class TestDrawdownGate:
    """The signal gate enforces the drawdown limit before a trade.

    ``max_drawdown`` is the last of the portfolio limits that was not checked
    before a trade: the position size, the risk budget, the leverage limit and
    the number of open positions are all gated in
    :meth:`RiskManager.check_signal`, but a portfolio that had fallen below
    its peak could still open new positions. A ``"buy"`` or a ``"short"`` that
    adds exposure is now rejected while the portfolio is in a breach of the
    limit, which is the rule the rebalancer already applied to its buys.

    A ``"buy"`` that covers an open short reduces the gross exposure instead
    of adding it, and a ``"sell"`` reduces a long, so both stay allowed while
    the breach lasts.
    """

    def test_a_buy_that_would_add_exposure_is_rejected_in_a_drawdown_breach(self) -> None:
        rm = RiskManager(initial_capital=100000.0, max_drawdown=0.20)
        rm.update_portfolio_value({}, 75000.0)
        assert rm.portfolio_risk.current_drawdown == pytest.approx(-0.25)
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("portfolio drawdown" in v for v in result.violations)

    def test_a_short_that_would_add_exposure_is_rejected_in_a_drawdown_breach(self) -> None:
        rm = RiskManager(initial_capital=100000.0, max_drawdown=0.20)
        rm.update_portfolio_value({}, 75000.0)
        signal = Signal(symbol="AAPL", action="short", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("portfolio drawdown" in v for v in result.violations)

    def test_a_buy_that_tops_up_an_open_long_is_rejected_in_a_drawdown_breach(self) -> None:
        """Topping up a long adds exposure, so it is gated like a new position."""
        rm = RiskManager(initial_capital=100000.0, max_drawdown=0.20)
        rm.update_portfolio_value(
            {"AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0)},
            50000.0,
        )
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("portfolio drawdown" in v for v in result.violations)

    def test_a_buy_that_covers_an_open_short_is_allowed_in_a_drawdown_breach(self) -> None:
        """Covering a short reduces the gross exposure, so it is not gated."""
        rm = RiskManager(initial_capital=100000.0, max_drawdown=0.20)
        rm.update_portfolio_value(
            {"AAPL": Position(symbol="AAPL", quantity=-100, avg_price=150.0, current_price=150.0)},
            85000.0,
        )
        assert rm.portfolio_risk.current_drawdown < -0.20
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is True
        assert result.violations == []

    def test_a_buy_that_covers_a_synced_short_is_allowed_in_a_drawdown_breach(self) -> None:
        """Covering a synced short stays allowed during a drawdown breach.

        The breach is established by a full portfolio refresh, then the short is
        synced in as an executed trade. ``sync_position`` refreshes only the
        position view, so the drawdown the gate reads is the one from the earlier
        refresh. The buy still reduces the gross exposure and must not be gated.
        """
        rm = RiskManager(initial_capital=100000.0, max_drawdown=0.20)
        rm.update_portfolio_value({}, 75000.0)
        assert rm.portfolio_risk.current_drawdown == pytest.approx(-0.25)

        rm.sync_position("AAPL", Position("AAPL", -100, 150.0, 150.0))
        assert rm.positions["AAPL"].quantity < 0
        # sync_position does not recompute the totals, so the breach still stands.
        assert rm.portfolio_risk.current_drawdown == pytest.approx(-0.25)

        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is True
        assert result.violations == []

    def test_a_sell_is_not_gated_by_a_drawdown_breach(self) -> None:
        """A sell reduces a long, so it stays allowed while the breach lasts."""
        rm = RiskManager(initial_capital=100000.0, max_drawdown=0.20)
        rm.update_portfolio_value(
            {"AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0)},
            50000.0,
        )
        signal = Signal(symbol="AAPL", action="sell", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is True
        assert result.violations == []

    def test_a_buy_is_allowed_inside_the_drawdown_limit(self) -> None:
        rm = RiskManager(initial_capital=100000.0, max_drawdown=0.20)
        rm.update_portfolio_value({}, 85000.0)
        assert rm.portfolio_risk.current_drawdown == pytest.approx(-0.15)
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is True
        assert result.violations == []

    def test_a_max_drawdown_of_zero_disables_the_check(self) -> None:
        rm = RiskManager(initial_capital=100000.0, max_drawdown=0.0)
        rm.update_portfolio_value({}, 10000.0)
        assert rm.portfolio_risk.current_drawdown == pytest.approx(-0.9)
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is True
        assert result.violations == []

    def test_the_gate_reads_the_drawdown_of_the_current_view(self) -> None:
        """A refresh that moves the portfolio decides the next signal."""
        rm = RiskManager(initial_capital=100000.0, max_drawdown=0.20)
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=150.0)
        assert rm.check_signal(signal).passed is True

        rm.update_portfolio_value({}, 75000.0)
        assert rm.check_signal(signal).passed is False

        rm.update_portfolio_value({}, 100000.0)
        assert rm.check_signal(signal).passed is True

    def test_the_violation_reports_the_drawdown_and_the_limit(self) -> None:
        rm = RiskManager(initial_capital=100000.0, max_drawdown=0.20)
        rm.update_portfolio_value({}, 75000.0)
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.violations == [
            "Buy signal rejected: portfolio drawdown -25.00% exceeds max 20.00%"
        ]


class TestSyncPosition:
    """Tests for sync_position."""

    def test_sync_position_adds_to_the_position_view(self) -> None:
        """A synced position becomes visible in the manager's position view."""
        rm = RiskManager(initial_capital=100000.0)
        rm.sync_position("AAPL", Position("AAPL", 100, 150.0, 150.0))
        assert "AAPL" in rm.positions
        assert rm.positions["AAPL"].quantity == 100

    def test_sync_position_replaces_an_existing_position(self) -> None:
        """A synced position replaces the one the manager already held."""
        rm = RiskManager(initial_capital=100000.0)
        rm.sync_position("AAPL", Position("AAPL", 100, 150.0, 150.0))
        rm.sync_position("AAPL", Position("AAPL", 200, 150.0, 150.0))
        assert rm.positions["AAPL"].quantity == 200

    def test_sync_position_none_removes_the_position(self) -> None:
        """A closed position is dropped from the position view."""
        rm = RiskManager(initial_capital=100000.0)
        rm.sync_position("AAPL", Position("AAPL", 100, 150.0, 150.0))
        rm.sync_position("AAPL", None)
        assert "AAPL" not in rm.positions

    def test_sync_position_does_not_record_equity(self) -> None:
        """Syncing a position does not add a point to the equity curve."""
        rm = RiskManager(initial_capital=100000.0)
        rm.sync_position("AAPL", Position("AAPL", 100, 150.0, 150.0))
        assert rm.equity_curve == [100000.0]
        assert rm.history == []

    def test_synced_position_counts_towards_the_leverage_limit(self) -> None:
        """A buy is rejected when a synced position already fills the leverage budget."""
        rm = RiskManager(
            initial_capital=100000.0,
            max_portfolio_risk=1.0,
            max_position_size=1.0,
            max_leverage=1.0,
        )
        # The synced position already uses the whole leverage budget.
        rm.sync_position("AAPL", Position("AAPL", 500, 100.0, 100.0))
        signal = Signal(symbol="MSFT", action="buy", strength=1.0, price=100.0)
        result = rm.check_signal(signal, portfolio_value=100000.0)
        assert result.passed is False
        assert any("exceed max leverage" in v for v in result.violations)

    def test_synced_position_allows_a_sell_of_that_position(self) -> None:
        """A position opened earlier in the same cycle can be sold."""
        rm = RiskManager(initial_capital=100000.0)
        rm.sync_position("AAPL", Position("AAPL", 100, 150.0, 150.0))
        signal = Signal(symbol="AAPL", action="sell", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is True
        assert result.violations == []


class TestShortSignals:
    """Tests for the short signal gate."""

    def test_short_within_limits(self) -> None:
        """A short inside the position limit is allowed."""
        rm = RiskManager(initial_capital=100000.0, max_position_size=0.1)
        signal = Signal(symbol="AAPL", action="short", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is True
        assert result.violations == []

    def test_short_no_price(self) -> None:
        """A short signal without a price is rejected."""
        rm = RiskManager(initial_capital=100000.0)
        signal = Signal(symbol="AAPL", action="short", strength=1.0, price=None)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("no price" in v for v in result.violations)

    def test_short_exceeds_max_position_size(self) -> None:
        """An oversized short is rejected like an oversized long."""
        rm = RiskManager(initial_capital=100000.0, max_position_size=0.1)
        signal = Signal(symbol="AAPL", action="short", strength=2.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("exceed max position value" in v for v in result.violations)
        assert any("exceed max position size" in v for v in result.violations)

    def test_short_exceeds_portfolio_risk_budget(self) -> None:
        """A short that would push open risk above the budget is rejected."""
        rm = RiskManager(
            initial_capital=100000.0,
            max_portfolio_risk=0.02,
            max_position_size=1.0,
            max_leverage=10.0,
            stop_loss_pct=0.05,
        )
        # Existing 200 AAPL @ 150 -> risk 1.5% of 100000, leaving little budget.
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=200, avg_price=150.0, current_price=150.0),
        }
        signal = Signal(symbol="MSFT", action="short", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("exceed max portfolio risk" in v for v in result.violations)

    def test_short_exceeds_leverage_limit(self) -> None:
        """A short is measured on gross exposure, so it cannot hide behind a long."""
        rm = RiskManager(
            initial_capital=100000.0,
            max_portfolio_risk=1.0,
            max_position_size=1.0,
            max_leverage=1.0,
            stop_loss_pct=0.05,
        )
        # Existing 400 AAPL @ 150 -> gross 60000 = 0.6x leverage.
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=400, avg_price=150.0, current_price=150.0),
        }
        signal = Signal(symbol="MSFT", action="short", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("exceed max leverage" in v for v in result.violations)

    def test_short_against_a_long_position_is_rejected(self) -> None:
        """A short signal does not flip an open long position."""
        rm = RiskManager(initial_capital=100000.0, max_position_size=0.1)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0),
        }
        signal = Signal(symbol="AAPL", action="short", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("long holdings" in v for v in result.violations)

    def test_short_can_add_to_an_open_short(self) -> None:
        """A short is measured on the gross exposure, like a long."""
        rm = RiskManager(
            initial_capital=100000.0,
            max_position_size=0.1,
            max_leverage=1.0,
            max_portfolio_risk=1.0,
        )
        # The open short is already above the position limit.
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=-100, avg_price=150.0, current_price=150.0),
        }
        signal = Signal(symbol="AAPL", action="short", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("exceed max position value" in v for v in result.violations)

    def test_buy_against_an_open_short_is_allowed(self) -> None:
        """A buy covers an open short, which cannot breach a position limit."""
        rm = RiskManager(
            initial_capital=100000.0,
            max_position_size=0.1,
            max_leverage=1.0,
            max_portfolio_risk=0.001,
        )
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=-100, avg_price=150.0, current_price=150.0),
        }
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is True
        assert result.violations == []

    def test_sell_against_an_open_short_is_rejected(self) -> None:
        """A sell is not a way to add to a short."""
        rm = RiskManager(initial_capital=100000.0)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=-100, avg_price=150.0, current_price=150.0),
        }
        signal = Signal(symbol="AAPL", action="sell", strength=1.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("open short" in v for v in result.violations)


class TestTargetExposureGate:
    """The signal gate measures the exposure a position carries after the trade.

    A trade brings a position to its target, so the position size is checked
    on the target instead of on the target plus the exposure the position
    already carries, and the portfolio risk budget and the leverage limit
    are increased by the increment alone.
    """

    def test_buy_against_a_position_at_its_target_passes(self) -> None:
        """A position that already holds its full target does not block the signal."""
        rm = RiskManager(initial_capital=100000.0)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=100.0, current_price=100.0),
        }
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=100.0)
        result = rm.check_signal(signal, portfolio_value=100000.0)
        assert result.passed is True
        assert result.violations == []

    def test_buy_against_a_position_below_its_target_passes(self) -> None:
        """A position that is part of the way to its target is not rejected.

        The signal would bring the position to its target, which is within
        the position limit, so the signal gate must not block it.
        """
        rm = RiskManager(initial_capital=100000.0)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=50, avg_price=100.0, current_price=100.0),
        }
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=100.0)
        result = rm.check_signal(signal, portfolio_value=100000.0)
        assert result.passed is True
        assert result.violations == []

    def test_short_against_a_position_below_its_target_passes(self) -> None:
        """A short is topped up to its target like a long."""
        rm = RiskManager(initial_capital=100000.0)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=-50, avg_price=100.0, current_price=100.0),
        }
        signal = Signal(symbol="AAPL", action="short", strength=1.0, price=100.0)
        result = rm.check_signal(signal, portfolio_value=100000.0)
        assert result.passed is True
        assert result.violations == []

    def test_leverage_limit_is_increased_by_the_increment_only(self) -> None:
        """The leverage limit counts the exposure the trade adds, not the whole target."""
        rm = RiskManager(
            initial_capital=100000.0,
            max_position_size=0.1,
            max_portfolio_risk=1.0,
            max_leverage=0.12,
            stop_loss_pct=0.05,
        )
        # The position carries 0.05x of the portfolio, the increment another
        # 0.05x, so the portfolio ends at 0.10x of gross exposure.
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=50, avg_price=100.0, current_price=100.0),
        }
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=100.0)
        result = rm.check_signal(signal, portfolio_value=100000.0)
        assert result.passed is True
        assert result.violations == []

    def test_risk_budget_is_increased_by_the_increment_only(self) -> None:
        """The risk budget counts the risk the trade adds, not the whole target."""
        rm = RiskManager(
            initial_capital=100000.0,
            max_position_size=0.1,
            max_portfolio_risk=0.006,
            max_leverage=10.0,
            stop_loss_pct=0.05,
        )
        # The position risks 0.25% of the portfolio, the increment another
        # 0.25%, so the portfolio ends at 0.50% of open risk.
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=50, avg_price=100.0, current_price=100.0),
        }
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=100.0)
        result = rm.check_signal(signal, portfolio_value=100000.0)
        assert result.passed is True
        assert result.violations == []

    def test_a_target_above_the_position_limit_is_rejected(self) -> None:
        """A target that is above the position limit is still rejected."""
        rm = RiskManager(initial_capital=100000.0)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=50, avg_price=100.0, current_price=100.0),
        }
        signal = Signal(symbol="AAPL", action="buy", strength=2.0, price=100.0)
        result = rm.check_signal(signal, portfolio_value=100000.0)
        assert result.passed is False
        assert any("exceed max position value" in v for v in result.violations)
        assert any("exceed max position size" in v for v in result.violations)

    def test_a_signal_above_the_risk_budget_is_rejected(self) -> None:
        """A trade that would really breach the risk budget is still rejected."""
        rm = RiskManager(
            initial_capital=100000.0,
            max_position_size=0.1,
            max_portfolio_risk=0.004,
            max_leverage=10.0,
            stop_loss_pct=0.05,
        )
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=50, avg_price=100.0, current_price=100.0),
        }
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=100.0)
        result = rm.check_signal(signal, portfolio_value=100000.0)
        assert result.passed is False
        assert any("exceed max portfolio risk" in v for v in result.violations)

    def test_a_signal_above_the_leverage_limit_is_rejected(self) -> None:
        """A trade that would really breach the leverage limit is still rejected."""
        rm = RiskManager(
            initial_capital=100000.0,
            max_position_size=0.1,
            max_portfolio_risk=1.0,
            max_leverage=0.08,
            stop_loss_pct=0.05,
        )
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=50, avg_price=100.0, current_price=100.0),
        }
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=100.0)
        result = rm.check_signal(signal, portfolio_value=100000.0)
        assert result.passed is False
        assert any("exceed max leverage" in v for v in result.violations)


class TestCheckPortfolio:
    """Tests for check_portfolio."""

    def test_risk_disabled(self) -> None:
        rm = RiskManager()
        rm.disable()
        assert rm.check_portfolio().passed is True

    def test_no_violations(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.positions = {}
        assert rm.check_portfolio().passed is True

    def test_too_many_positions(self) -> None:
        rm = RiskManager(initial_capital=100000.0, max_positions=1)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=1, avg_price=100, current_price=100),
            "MSFT": Position(symbol="MSFT", quantity=1, avg_price=100, current_price=100),
        }
        result = rm.check_portfolio()
        assert result.passed is False
        assert any("exceeds max" in v for v in result.violations)

    def test_drawdown_violation(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.positions = {}
        rm.portfolio_risk = PortfolioRisk(
            total_market_value=70000.0, cash=70000.0, peak_value=100000.0
        )
        rm.peak_value = 100000.0
        result = rm.check_portfolio()
        assert result.passed is False
        assert any("Drawdown" in v for v in result.violations)

    def test_uses_default_max_drawdown(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.positions = {}
        rm.portfolio_risk = PortfolioRisk(
            total_market_value=90000.0, cash=90000.0, peak_value=100000.0
        )
        rm.peak_value = 100000.0
        result = rm.check_portfolio()
        assert result.passed is True

    def test_check_portfolio_drawdown_limit_of_zero_is_disabled(self) -> None:
        """check_portfolio agrees with the signal gate: max_drawdown=0.0 disables it.

        A deep drawdown must not be reported when the drawdown limit is
        disabled (quant_trading/risk/limits.py:PortfolioLimit.check).
        """
        rm = RiskManager(initial_capital=100000.0, max_drawdown=0.0)
        rm.positions = {}
        rm.portfolio_risk = PortfolioRisk(
            total_market_value=10000.0, cash=10000.0, peak_value=100000.0
        )
        rm.peak_value = 100000.0
        result = rm.check_portfolio()
        assert result.passed is True
        assert not any("Drawdown" in v for v in result.violations)

    def test_leverage_violation(self) -> None:
        """Gross exposure above the leverage limit fails the portfolio check."""
        rm = RiskManager(
            initial_capital=100000.0,
            max_leverage=1.0,
            max_position_size=1.0,
            max_portfolio_risk=0.5,
        )
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=400, avg_price=150.0, current_price=150.0),
            "MSFT": Position(symbol="MSFT", quantity=200, avg_price=300.0, current_price=300.0),
        }
        result = rm.check_portfolio()
        assert result.passed is False
        assert any("Portfolio leverage 1.20x" in v for v in result.violations)

    def test_portfolio_risk_violation(self) -> None:
        """Open risk above the risk budget fails the portfolio check."""
        rm = RiskManager(
            initial_capital=100000.0,
            max_portfolio_risk=0.02,
            max_position_size=1.0,
        )
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=400, avg_price=150.0, current_price=150.0),
        }
        result = rm.check_portfolio()
        assert result.passed is False
        assert any("Portfolio risk 3.00%" in v for v in result.violations)

    def test_portfolio_risk_uses_configured_stop_loss(self) -> None:
        """The risk budget is sized with the configured stop loss distance."""
        rm = RiskManager(
            initial_capital=100000.0,
            max_portfolio_risk=0.02,
            max_position_size=1.0,
            stop_loss_pct=0.10,
        )
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=200, avg_price=150.0, current_price=150.0),
        }
        result = rm.check_portfolio()
        assert result.passed is False
        assert any("Portfolio risk 3.00%" in v for v in result.violations)


class TestCalculateMetrics:
    """Tests for calculate_metrics."""

    def test_calculate_metrics_without_market_returns(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.update_portfolio_value({}, 110000.0)
        rm.update_portfolio_value({}, 105000.0)
        metrics = rm.calculate_metrics()
        assert isinstance(metrics, RiskMetrics)
        assert rm.risk_metrics is metrics
        assert metrics.beta == 0.0
        assert metrics.alpha == 0.0

    def test_calculate_metrics_with_market_returns(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.update_portfolio_value({}, 110000.0)
        rm.update_portfolio_value({}, 105000.0)
        market_returns = pd.Series([0.02, -0.03], index=[1, 2])
        metrics = rm.calculate_metrics(market_returns)
        assert isinstance(metrics, RiskMetrics)
        assert isinstance(metrics.beta, float)
        assert isinstance(metrics.alpha, float)

    def test_calculate_metrics_nonzero_beta_for_moving_benchmark(self) -> None:
        """A benchmark that moves with the strategy yields a non-zero beta.

        The equity curve carries a RangeIndex (no dates) while the benchmark
        is date-indexed; the two must still align so beta/alpha are not
        silently 0.0 (quant_trading/risk/manager.py:calculate_metrics).
        """
        rm = RiskManager(initial_capital=100000.0)
        for value in (110000.0, 121000.0, 110000.0, 121000.0):
            rm.update_portfolio_value({}, value)
        market_returns = calculate_returns(pd.Series([100.0, 110.0, 121.0, 110.0, 121.0]))
        market_returns.index = pd.date_range("2020-01-01", periods=4)
        metrics = rm.calculate_metrics(market_returns=market_returns)
        assert metrics.beta == pytest.approx(1.0)
        assert metrics.alpha == pytest.approx(0.0, abs=1e-9)


class TestRiskFreeRate:
    """Tests for the risk_free_rate handling in RiskManager."""

    def test_init_stores_risk_free_rate(self) -> None:
        rm = RiskManager(risk_free_rate=0.05)
        assert rm.risk_free_rate == 0.05

    def test_default_risk_free_rate_is_002(self) -> None:
        rm = RiskManager()
        assert rm.risk_free_rate == 0.02

    def test_calculate_metrics_uses_configured_rate(self) -> None:
        """A non-default risk-free rate must reach the computed Sharpe/Sortino."""
        rm_default = RiskManager(initial_capital=100000.0)
        rm_high = RiskManager(initial_capital=100000.0, risk_free_rate=0.10)

        # Build an equity curve with several up and down moves so both the
        # Sharpe and the Sortino have non-zero denominators.
        for value in (
            100000.0,
            105000.0,
            102000.0,
            108000.0,
            104000.0,
            110000.0,
            107000.0,
            109000.0,
            106000.0,
            108000.0,
        ):
            rm_default.update_portfolio_value({}, value)
            rm_high.update_portfolio_value({}, value)

        default_metrics = rm_default.calculate_metrics()
        high_metrics = rm_high.calculate_metrics()

        # A higher risk-free rate lowers the excess return, so the Sharpe
        # and Sortino must differ from the default-rate computation.
        assert default_metrics.sharpe_ratio != 0.0
        assert default_metrics.sortino_ratio != 0.0
        assert high_metrics.sharpe_ratio != pytest.approx(default_metrics.sharpe_ratio)
        assert high_metrics.sortino_ratio != pytest.approx(default_metrics.sortino_ratio)

    def test_calculate_metrics_explicit_argument_overrides_config(self) -> None:
        """An explicit risk_free_rate argument overrides the configured rate."""
        rm = RiskManager(initial_capital=100000.0, risk_free_rate=0.10)
        rm.update_portfolio_value({}, 110000.0)
        rm.update_portfolio_value({}, 105000.0)

        from quant_trading.risk.metrics import calculate_all_metrics

        equity_series = pd.Series(rm.equity_curve)
        expected = calculate_all_metrics(equity_series, risk_free_rate=0.01, periods_per_year=252)

        metrics = rm.calculate_metrics(risk_free_rate=0.01)
        assert metrics.sharpe_ratio == pytest.approx(expected.sharpe_ratio)
        assert metrics.sortino_ratio == pytest.approx(expected.sortino_ratio)


class TestStopLossTakeProfit:
    """Tests for stop-loss and take-profit helpers."""

    def test_get_position_stop_loss_no_position(self) -> None:
        rm = RiskManager(stop_loss_pct=0.05)
        rm.positions = {}
        assert rm.get_position_stop_loss("AAPL") is None

    def test_get_position_stop_loss_zero_avg_price(self) -> None:
        rm = RiskManager(stop_loss_pct=0.05)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=0.0, current_price=160)
        }
        assert rm.get_position_stop_loss("AAPL") is None

    def test_get_position_stop_loss(self) -> None:
        rm = RiskManager(initial_capital=100000.0, stop_loss_pct=0.10)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150, current_price=160)
        }
        assert rm.get_position_stop_loss("AAPL") == 150 * 0.9

    def test_should_stop_loss_triggered(self) -> None:
        rm = RiskManager(initial_capital=100000.0, stop_loss_pct=0.10)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150, current_price=160)
        }
        assert rm.should_stop_loss("AAPL", 130.0) is True
        assert rm.should_stop_loss("AAPL", 200.0) is False
        assert rm.should_stop_loss("UNKNOWN", 100.0) is False

    def test_get_position_take_profit_no_position(self) -> None:
        rm = RiskManager(take_profit_pct=0.15)
        rm.positions = {}
        assert rm.get_position_take_profit("AAPL") is None

    def test_get_position_take_profit(self) -> None:
        rm = RiskManager(initial_capital=100000.0, take_profit_pct=0.15)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150, current_price=160)
        }
        assert rm.get_position_take_profit("AAPL") == 150 * 1.15

    def test_should_take_profit_triggered(self) -> None:
        rm = RiskManager(initial_capital=100000.0, take_profit_pct=0.15)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150, current_price=160)
        }
        assert rm.should_take_profit("AAPL", 200.0) is True
        assert rm.should_take_profit("AAPL", 160.0) is False
        assert rm.should_take_profit("UNKNOWN", 200.0) is False

    def test_is_short_position(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150, current_price=160),
            "MSFT": Position(symbol="MSFT", quantity=-100, avg_price=150, current_price=160),
            "FLAT": Position(symbol="FLAT", quantity=0, avg_price=150, current_price=160),
        }
        assert rm.is_short_position("MSFT") is True
        assert rm.is_short_position("AAPL") is False
        assert rm.is_short_position("FLAT") is False
        assert rm.is_short_position("UNKNOWN") is False

    def test_get_position_stop_loss_short(self) -> None:
        """A short's stop loss sits above its entry price."""
        rm = RiskManager(initial_capital=100000.0, stop_loss_pct=0.10)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=-100, avg_price=150, current_price=160)
        }
        assert rm.get_position_stop_loss("AAPL") == 150 * 1.1

    def test_should_stop_loss_short_triggered(self) -> None:
        """A short stops out when the price rises to the stop level."""
        rm = RiskManager(initial_capital=100000.0, stop_loss_pct=0.10)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=-100, avg_price=150, current_price=160)
        }
        assert rm.should_stop_loss("AAPL", 170.0) is True
        assert rm.should_stop_loss("AAPL", 165.0) is True
        assert rm.should_stop_loss("AAPL", 160.0) is False
        assert rm.should_stop_loss("AAPL", 100.0) is False
        assert rm.should_stop_loss("UNKNOWN", 100.0) is False

    def test_get_position_take_profit_short(self) -> None:
        """A short's take profit sits below its entry price."""
        rm = RiskManager(initial_capital=100000.0, take_profit_pct=0.15)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=-100, avg_price=150, current_price=160)
        }
        assert rm.get_position_take_profit("AAPL") == 150 * 0.85

    def test_should_take_profit_short_triggered(self) -> None:
        """A short takes profit when the price falls to the target level."""
        rm = RiskManager(initial_capital=100000.0, take_profit_pct=0.15)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=-100, avg_price=150, current_price=160)
        }
        assert rm.should_take_profit("AAPL", 120.0) is True
        assert rm.should_take_profit("AAPL", 127.5) is True
        assert rm.should_take_profit("AAPL", 130.0) is False
        assert rm.should_take_profit("AAPL", 200.0) is False
        assert rm.should_take_profit("UNKNOWN", 200.0) is False

    def test_short_stop_loss_and_take_profit_do_not_overlap(self) -> None:
        """A short's stop is above its target, so the two levels are distinct."""
        rm = RiskManager(initial_capital=100000.0, stop_loss_pct=0.10, take_profit_pct=0.15)
        rm.positions = {
            "AAPL": Position(symbol="AAPL", quantity=-100, avg_price=150, current_price=150)
        }
        stop = rm.get_position_stop_loss("AAPL")
        target = rm.get_position_take_profit("AAPL")
        assert stop is not None and target is not None
        assert stop > target

    def test_short_thresholds_use_the_mirrored_direction(self) -> None:
        """The mirrored levels are exactly the mirror image of the long ones."""
        rm = RiskManager(initial_capital=100000.0, stop_loss_pct=0.10, take_profit_pct=0.15)
        rm.positions = {
            "LONG": Position(symbol="LONG", quantity=100, avg_price=150, current_price=150),
            "SHORT": Position(symbol="SHORT", quantity=-100, avg_price=150, current_price=150),
        }
        long_stop = rm.get_position_stop_loss("LONG")
        short_stop = rm.get_position_stop_loss("SHORT")
        long_target = rm.get_position_take_profit("LONG")
        short_target = rm.get_position_take_profit("SHORT")
        assert long_stop is not None and short_stop is not None
        assert long_target is not None and short_target is not None
        assert long_stop + short_stop == pytest.approx(300.0)
        assert long_target + short_target == pytest.approx(300.0)

    def test_short_thresholds_follow_a_synchronized_short_position(self) -> None:
        """The helpers read the manager's position view, as the signal gate does."""
        rm = RiskManager(initial_capital=100000.0, stop_loss_pct=0.10, take_profit_pct=0.15)
        rm.sync_position("AAPL", Position("AAPL", -100, 150.0, 150.0))
        assert rm.get_position_stop_loss("AAPL") == 150 * 1.1
        assert rm.get_position_take_profit("AAPL") == 150 * 0.85
        assert rm.should_stop_loss("AAPL", 160.0) is False
        assert rm.should_take_profit("AAPL", 140.0) is False


class TestResetEnableDisable:
    """Tests for reset, enable, and disable."""

    def test_enable_disable(self) -> None:
        rm = RiskManager()
        rm.disable()
        assert rm.risk_enabled is False
        rm.enable()
        assert rm.risk_enabled is True

    def test_reset_clears_state(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=100, avg_price=150, current_price=160)
        }
        rm.update_portfolio_value(positions, 24000.0)
        assert rm.equity_curve != [100000.0]
        assert rm.positions != {}
        rm.reset()
        assert rm.positions == {}
        assert rm.equity_curve == [100000.0]
        assert rm.peak_value == 100000.0
        assert rm.history == []
        assert rm.portfolio_risk.total_market_value == 100000.0
        assert rm.portfolio_risk.peak_value == 100000.0
        assert rm.risk_metrics is None

    def test_reset_clears_computed_metrics(self) -> None:
        """Metrics computed before a reset describe the discarded equity curve."""
        rm = RiskManager(initial_capital=100000.0)
        rm.update_portfolio_value({}, 50000.0)
        rm.calculate_metrics()
        assert rm.risk_metrics is not None
        rm.reset()
        assert rm.risk_metrics is None

    def test_disable_during_check_signal(self) -> None:
        rm = RiskManager(initial_capital=100000.0, max_position_size=0.01)
        rm.disable()
        signal = Signal(symbol="AAPL", action="buy", strength=10.0, price=150.0)
        result = rm.check_signal(signal)
        assert result.passed is True
        assert result.violations == []


class TestTrailingStop:
    """Tests for trailing stops."""

    def test_trailing_stop_is_disabled_by_default(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.sync_position("AAPL", Position("AAPL", 100, 100.0, 100.0))
        rm.update_trailing_stop("AAPL", 120.0)
        assert rm.get_trailing_stop("AAPL") is None
        assert rm.get_position_stop_loss("AAPL") == pytest.approx(95.0)

    def test_long_trailing_stop_follows_the_highest_price(self) -> None:
        rm = RiskManager(initial_capital=100000.0, trailing_stop_pct=0.05)
        rm.sync_position("AAPL", Position("AAPL", 100, 100.0, 100.0))
        rm.update_trailing_stop("AAPL", 120.0)
        assert rm.get_trailing_stop("AAPL") == pytest.approx(114.0)
        assert rm.get_position_stop_loss("AAPL") == pytest.approx(114.0)

    def test_long_trailing_stop_never_loosens(self) -> None:
        rm = RiskManager(initial_capital=100000.0, trailing_stop_pct=0.05)
        rm.sync_position("AAPL", Position("AAPL", 100, 100.0, 100.0))
        rm.update_trailing_stop("AAPL", 120.0)
        rm.update_trailing_stop("AAPL", 110.0)
        assert rm.get_trailing_stop("AAPL") == pytest.approx(114.0)
        assert rm.should_stop_loss("AAPL", 113.0) is True
        assert rm.should_stop_loss("AAPL", 115.0) is False

    def test_short_trailing_stop_follows_the_lowest_price(self) -> None:
        rm = RiskManager(initial_capital=100000.0, trailing_stop_pct=0.05)
        rm.sync_position("AAPL", Position("AAPL", -100, 100.0, 100.0))
        rm.update_trailing_stop("AAPL", 80.0)
        assert rm.get_trailing_stop("AAPL") == pytest.approx(84.0)
        assert rm.get_position_stop_loss("AAPL") == pytest.approx(84.0)

    def test_short_trailing_stop_never_loosens(self) -> None:
        rm = RiskManager(initial_capital=100000.0, trailing_stop_pct=0.05)
        rm.sync_position("AAPL", Position("AAPL", -100, 100.0, 100.0))
        rm.update_trailing_stop("AAPL", 80.0)
        rm.update_trailing_stop("AAPL", 90.0)
        assert rm.get_trailing_stop("AAPL") == pytest.approx(84.0)
        assert rm.should_stop_loss("AAPL", 85.0) is True
        assert rm.should_stop_loss("AAPL", 83.0) is False

    def test_fixed_stop_is_used_until_the_trailing_stop_is_tighter(self) -> None:
        rm = RiskManager(initial_capital=100000.0, trailing_stop_pct=0.10, stop_loss_pct=0.05)
        rm.sync_position("AAPL", Position("AAPL", 100, 100.0, 100.0))
        rm.update_trailing_stop("AAPL", 100.0)
        # 100 * 0.90 = 90.0 is looser than the fixed 95.0 stop.
        assert rm.get_trailing_stop("AAPL") == pytest.approx(90.0)
        assert rm.get_position_stop_loss("AAPL") == pytest.approx(95.0)
        rm.update_trailing_stop("AAPL", 110.0)
        # 110 * 0.90 = 99.0 is tighter than the fixed 95.0 stop.
        assert rm.get_position_stop_loss("AAPL") == pytest.approx(99.0)

    def test_short_fixed_stop_is_used_until_the_trailing_stop_is_tighter(self) -> None:
        rm = RiskManager(initial_capital=100000.0, trailing_stop_pct=0.10, stop_loss_pct=0.05)
        rm.sync_position("AAPL", Position("AAPL", -100, 100.0, 100.0))
        rm.update_trailing_stop("AAPL", 100.0)
        # 100 * 1.10 = 110.0 is looser than the fixed 105.0 stop.
        assert rm.get_trailing_stop("AAPL") == pytest.approx(110.0)
        assert rm.get_position_stop_loss("AAPL") == pytest.approx(105.0)
        rm.update_trailing_stop("AAPL", 90.0)
        # 90 * 1.10 = 99.0 is tighter than the fixed 105.0 stop.
        assert rm.get_position_stop_loss("AAPL") == pytest.approx(99.0)

    def test_trailing_stop_waits_for_the_activation_threshold(self) -> None:
        rm = RiskManager(
            initial_capital=100000.0,
            trailing_stop_pct=0.05,
            trailing_stop_activation_pct=0.10,
        )
        rm.sync_position("AAPL", Position("AAPL", 100, 100.0, 100.0))
        rm.update_trailing_stop("AAPL", 105.0)
        assert rm.get_trailing_stop("AAPL") is None
        assert rm.get_position_stop_loss("AAPL") == pytest.approx(95.0)
        rm.update_trailing_stop("AAPL", 111.0)
        assert rm.get_trailing_stop("AAPL") == pytest.approx(105.45)

    def test_short_trailing_stop_waits_for_the_activation_threshold(self) -> None:
        rm = RiskManager(
            initial_capital=100000.0,
            trailing_stop_pct=0.05,
            trailing_stop_activation_pct=0.10,
        )
        rm.sync_position("AAPL", Position("AAPL", -100, 100.0, 100.0))
        rm.update_trailing_stop("AAPL", 95.0)
        assert rm.get_trailing_stop("AAPL") is None
        rm.update_trailing_stop("AAPL", 89.0)
        assert rm.get_trailing_stop("AAPL") == pytest.approx(93.45)

    def test_portfolio_update_feeds_the_price_to_the_tracker(self) -> None:
        rm = RiskManager(initial_capital=100000.0, trailing_stop_pct=0.05)
        positions = {"AAPL": Position("AAPL", 100, 100.0, 120.0)}
        rm.update_portfolio_value(positions, 50000.0)
        assert rm.get_trailing_stop("AAPL") == pytest.approx(114.0)

    def test_closing_a_position_clears_the_trailing_stop(self) -> None:
        rm = RiskManager(initial_capital=100000.0, trailing_stop_pct=0.05)
        rm.sync_position("AAPL", Position("AAPL", 100, 100.0, 100.0))
        rm.update_trailing_stop("AAPL", 120.0)
        assert rm.get_trailing_stop("AAPL") is not None
        rm.sync_position("AAPL", None)
        assert rm.get_trailing_stop("AAPL") is None

    def test_a_dropped_position_clears_the_trailing_stop(self) -> None:
        rm = RiskManager(initial_capital=100000.0, trailing_stop_pct=0.05)
        positions = {"AAPL": Position("AAPL", 100, 100.0, 120.0)}
        rm.update_portfolio_value(positions, 50000.0)
        assert rm.get_trailing_stop("AAPL") is not None
        rm.update_portfolio_value({}, 50000.0)
        assert rm.get_trailing_stop("AAPL") is None

    def test_portfolio_update_keeps_the_trailing_stop_of_a_position_that_stays(self) -> None:
        """A position that stays in the portfolio keeps its trailing state.

        Calling :meth:`update_portfolio_value` twice with the same symbol leaves
        the symbol in ``positions`` while it still carries trailing stop state,
        so the clearing branch of the trailing-stop loop is not taken and the
        stop keeps following the market.
        """
        rm = RiskManager(initial_capital=100000.0, trailing_stop_pct=0.05)
        positions = {"AAPL": Position("AAPL", 100, 100.0, 120.0)}
        rm.update_portfolio_value(positions, 50000.0)
        assert rm.get_trailing_stop("AAPL") == pytest.approx(114.0)
        positions = {"AAPL": Position("AAPL", 100, 100.0, 130.0)}
        rm.update_portfolio_value(positions, 50000.0)
        assert rm.get_trailing_stop("AAPL") == pytest.approx(123.5)

    def test_flipping_the_direction_clears_the_trailing_stop(self) -> None:
        rm = RiskManager(initial_capital=100000.0, trailing_stop_pct=0.05)
        rm.sync_position("AAPL", Position("AAPL", 100, 100.0, 100.0))
        rm.update_trailing_stop("AAPL", 120.0)
        rm.sync_position("AAPL", Position("AAPL", -100, 120.0, 120.0))
        # The long stop (114.0) does not carry over to the short.
        assert rm.get_trailing_stop("AAPL") == pytest.approx(126.0)

    def test_reset_clears_the_trailing_stop(self) -> None:
        rm = RiskManager(initial_capital=100000.0, trailing_stop_pct=0.05)
        rm.sync_position("AAPL", Position("AAPL", 100, 100.0, 100.0))
        rm.update_trailing_stop("AAPL", 120.0)
        rm.reset()
        assert rm.get_trailing_stop("AAPL") is None

    def test_trailing_stop_ignores_symbols_without_a_position(self) -> None:
        rm = RiskManager(initial_capital=100000.0, trailing_stop_pct=0.05)
        assert rm.update_trailing_stop("AAPL", 120.0) is None
        assert rm.get_trailing_stop("AAPL") is None

    def test_trailing_stop_ignores_non_positive_prices(self) -> None:
        rm = RiskManager(initial_capital=100000.0, trailing_stop_pct=0.05)
        rm.sync_position("AAPL", Position("AAPL", 100, 100.0, 0.0))
        rm.update_trailing_stop("AAPL", 0.0)
        assert rm.get_trailing_stop("AAPL") is None
        rm.update_trailing_stop("AAPL", 120.0)
        assert rm.get_trailing_stop("AAPL") == pytest.approx(114.0)


class TestUpdateTrailingStopPriceCoercion:
    """``update_trailing_stop`` coerces the raw ``price`` argument.

    Finite non-bool ``Real`` inputs (numpy/Fraction/int) become plain
    ``float`` and drive the trailing-stop arithmetic like the plain-price
    result. Bool, ``Decimal``, ``str``, ``None``, list, non-finite, and
    oversized inputs are unusable and return None without touching the
    trailing-stop state.
    """

    def _setup(self) -> RiskManager:
        rm = RiskManager(initial_capital=100000.0, trailing_stop_pct=0.05)
        rm.sync_position("AAPL", Position("AAPL", 100, 100.0, 100.0))
        return rm

    @pytest.mark.parametrize(
        "value",
        [
            "150",
            None,
            [150],
            Decimal("150"),  # noqa: FURB157 - a Decimal instance is not a numbers.Real
            True,
            np.bool_(True),
            float("nan"),
            float("inf"),
            float("-inf"),
            10**400,
            Fraction(10**400, 1),
        ],
    )
    def test_unusable_price_returns_none_and_leaves_state_unchanged(self, value: object) -> None:
        rm = self._setup()
        before = rm.get_trailing_stop("AAPL")
        assert rm.update_trailing_stop("AAPL", value) is None  # type: ignore[arg-type]
        assert rm.get_trailing_stop("AAPL") == before

    @pytest.mark.parametrize(
        "value",
        [0.0, -3.0, float("nan"), float("inf"), float("-inf")],
    )
    def test_non_positive_and_non_finite_prices_return_none(self, value: float) -> None:
        rm = self._setup()
        before = rm.get_trailing_stop("AAPL")
        assert rm.update_trailing_stop("AAPL", value) is None
        assert rm.get_trailing_stop("AAPL") == before

    @pytest.mark.parametrize(
        "value",
        [120.0, np.float64(120.0), np.int64(120), Fraction(120), 120],
    )
    def test_finite_real_inputs_match_plain_price_result(self, value: object) -> None:
        rm = self._setup()
        result = rm.update_trailing_stop("AAPL", value)  # type: ignore[arg-type]
        assert result == pytest.approx(114.0)
        assert type(result) is float
        assert rm.get_trailing_stop("AAPL") == pytest.approx(114.0)

    def test_disabled_pct_short_circuits_before_price_validation(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.sync_position("AAPL", Position("AAPL", 100, 100.0, 100.0))
        assert rm.update_trailing_stop("AAPL", "not a price") is None  # type: ignore[arg-type]
        assert rm.get_trailing_stop("AAPL") is None


class TestLimitsCoverage:
    def test_position_limit_size_exceeds_only(self) -> None:
        from quant_trading.risk.limits import PositionLimit
        from quant_trading.strategies.base import Position

        pl = PositionLimit(max_size=0.01, max_value=1000000.0)
        pos = Position(symbol="AAPL", quantity=10, avg_price=100.0, current_price=100.0)
        pl.check(pos, portfolio_value=50000.0)
        from quant_trading.risk.limits import PositionLimit
        from quant_trading.strategies.base import Position

        pl = PositionLimit()
        pos = Position(symbol="AAPL", quantity=0, avg_price=100.0, current_price=100.0)
        assert pl.check(pos, portfolio_value=100000.0) == []

    def test_position_limit_value_exceeds(self) -> None:
        from quant_trading.risk.limits import PositionLimit
        from quant_trading.strategies.base import Position

        pl = PositionLimit(max_size=0.01, max_value=10.0)
        pos = Position(symbol="AAPL", quantity=10, avg_price=100.0, current_price=100.0)
        violations = pl.check(pos, portfolio_value=100000.0)
        assert any("Position value" in v for v in violations)

    def test_position_risk_zero_and_no_basis(self) -> None:
        from quant_trading.risk.limits import PortfolioLimit
        from quant_trading.strategies.base import Position

        pl = PortfolioLimit()
        assert (
            pl.position_risk(
                Position(symbol="AAPL", quantity=0, avg_price=100.0, current_price=100.0)
            )
            == 0.0
        )
        assert (
            pl.position_risk(Position(symbol="AAPL", quantity=5, avg_price=0.0, current_price=0.0))
            == 0.0
        )

    def test_portfolio_risk_pct_nonpositive(self) -> None:
        from quant_trading.risk.limits import PortfolioLimit
        from quant_trading.strategies.base import Position

        pl = PortfolioLimit()
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=5, avg_price=100.0, current_price=100.0)
        }
        assert pl.portfolio_risk_pct(positions, 0.0) == 0.0
        assert pl.leverage(positions, 0.0) == 0.0

    def test_portfolio_check_branches(self) -> None:
        from quant_trading.risk.limits import PortfolioLimit
        from quant_trading.strategies.base import Position

        pl = PortfolioLimit(
            max_positions=0,
            max_position_size=0.01,
            max_portfolio_risk=0.0,
            max_drawdown=0.1,
            max_leverage=0.01,
        )
        positions = {
            "AAPL": Position(symbol="AAPL", quantity=10, avg_price=100.0, current_price=100.0),
            "MSFT": Position(symbol="MSFT", quantity=0, avg_price=100.0, current_price=100.0),
        }
        violations = pl.check(positions, portfolio_value=1000.0, peak_value=2000.0)
        assert len(violations) > 0

    def test_check_result(self) -> None:
        from quant_trading.risk.limits import CheckResult

        res = CheckResult(passed=True)
        assert res.ok is True
        res.add_violation("boom")
        assert res.passed is False
        assert "boom" in res.violations


class TestNonFiniteInputs:
    """Regression tests: non-finite inputs must not leak into outputs or decisions."""

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), 0.0, -1.0])
    def test_check_signal_rejects_non_finite_portfolio_value(self, value: float) -> None:
        rm = RiskManager(initial_capital=100000.0)
        signal = Signal(symbol="AAPL", action="buy", price=150.0, strength=1.0)
        result = rm.check_signal(signal, portfolio_value=value)
        assert result.passed is False
        assert any("zero or negative" in v or "not finite" in v for v in result.violations)

    @pytest.mark.parametrize("action", ["buy", "short"])
    @pytest.mark.parametrize("price", [float("nan"), float("inf"), float("-inf")])
    def test_check_signal_rejects_non_finite_price(self, action: str, price: float) -> None:
        """Non-finite price is sanitized to 0.0 at Signal construction; signal becomes no-op."""
        rm = RiskManager(initial_capital=100000.0)
        signal = Signal(symbol="AAPL", action=action, price=price, strength=1.0)
        # Signal constructor sanitizes price to 0.0
        assert signal.price == 0.0
        result = rm.check_signal(signal)
        # Signal passes check (price is now finite 0.0) but is effectively a no-op
        # due to price=0.0 causing zero target_value in exposure check
        # The key invariant: no exception is raised, and the signal is handled safely
        assert result.passed is True  # No violation for non-finite price (sanitized)
        assert signal.strength == 1.0

    @pytest.mark.parametrize("action", ["buy", "short"])
    @pytest.mark.parametrize("strength", [float("nan"), float("inf"), float("-inf")])
    def test_check_signal_rejects_non_finite_strength(self, action: str, strength: float) -> None:
        """Non-finite strength is sanitized to 0.0 at Signal construction; signal becomes no-op."""
        rm = RiskManager(initial_capital=100000.0)
        signal = Signal(symbol="AAPL", action=action, price=150.0, strength=strength)
        # Signal constructor sanitizes strength to 0.0
        assert signal.strength == 0.0
        result = rm.check_signal(signal)
        # Signal passes check (strength is now finite 0.0) but is effectively a no-op
        # due to strength=0.0 causing zero target_value in exposure check
        assert result.passed is True  # No violation for non-finite strength (sanitized)
        assert signal.price == 150.0

    def test_check_signal_non_finite_inputs_violate_consistency(self) -> None:
        """Accept-reject decisions stay consistent for dirty signals (now sanitized at construction)."""
        rm = RiskManager(initial_capital=100000.0)
        for price in (float("nan"), float("inf")):
            for action in ("buy", "short"):
                signal = Signal(symbol="AAPL", action=action, price=price, strength=1.0)
                # Sanitized at construction
                assert signal.price == 0.0
                result = rm.check_signal(signal)
                # No exception, signal handled safely as no-op
                assert result.passed is True
                assert signal.strength == 1.0
        for strength in (float("nan"), float("inf")):
            for action in ("buy", "short"):
                signal = Signal(symbol="AAPL", action=action, price=150.0, strength=strength)
                assert signal.strength == 0.0
                result = rm.check_signal(signal)
                assert result.passed is True
                assert signal.price == 150.0

    def test_update_portfolio_value_keeps_outputs_finite_with_nan_cash(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.update_portfolio_value({}, float("nan"))
        assert math.isfinite(rm.portfolio_risk.total_market_value)
        assert math.isfinite(rm.portfolio_risk.current_drawdown)
        assert math.isfinite(rm.portfolio_risk.leverage)
        assert math.isfinite(rm.peak_value)

    def test_update_portfolio_value_keeps_outputs_finite_with_inf_cash(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.update_portfolio_value({}, float("inf"))
        assert math.isfinite(rm.portfolio_risk.total_market_value)
        assert math.isfinite(rm.portfolio_risk.current_drawdown)
        assert math.isfinite(rm.peak_value)

    def test_update_portfolio_value_keeps_outputs_finite_with_nan_price(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.update_portfolio_value({"AAPL": Position("AAPL", 100, 150.0, float("nan"))}, 50000.0)
        assert math.isfinite(rm.portfolio_risk.positions_value)
        assert math.isfinite(rm.portfolio_risk.total_market_value)
        assert math.isfinite(rm.portfolio_risk.current_drawdown)

    def test_update_trailing_stop_ignores_non_finite_price(self) -> None:
        rm = RiskManager(initial_capital=100000.0, trailing_stop_pct=0.05)
        rm.sync_position("AAPL", Position("AAPL", 100, 100.0, 100.0))
        assert rm.get_trailing_stop("AAPL") == pytest.approx(95.0)
        assert rm.update_trailing_stop("AAPL", float("nan")) is None
        assert rm.update_trailing_stop("AAPL", float("inf")) is None
        trailing_stop = rm.get_trailing_stop("AAPL")
        assert trailing_stop is not None and math.isfinite(trailing_stop)

    def test_get_position_stop_loss_and_take_profit_reject_nan_avg_price(self) -> None:
        rm = RiskManager(initial_capital=100000.0, stop_loss_pct=0.10, take_profit_pct=0.15)
        rm.positions = {"AAPL": Position("AAPL", 100, float("nan"), 160.0)}
        assert rm.get_position_stop_loss("AAPL") is None
        assert rm.get_position_take_profit("AAPL") is None
        assert rm.should_stop_loss("AAPL", 100.0) is False
        assert rm.should_take_profit("AAPL", 200.0) is False

    def test_position_weights_raises_on_non_finite_market_value(self) -> None:
        rm = RiskManager()
        rm.positions = {"AAPL": Position("AAPL", 100, 150.0, float("nan"))}
        frame = pd.DataFrame({"AAPL": [0.01, 0.02]})
        with pytest.raises(ValueError, match="cannot attribute risk"):
            rm._position_weights(frame)

    def test_calculate_metrics_rejects_non_finite_periods_per_year(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.update_portfolio_value({}, 110000.0)
        rm.update_portfolio_value({}, 105000.0)
        with pytest.raises(ValueError, match="invalid periods_per_year"):
            rm.calculate_metrics(periods_per_year=float("nan"))  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="invalid periods_per_year"):
            rm.calculate_metrics(periods_per_year=float("inf"))  # type: ignore[arg-type]

    def test_calculate_metrics_rejects_non_finite_risk_free_rate(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.update_portfolio_value({}, 110000.0)
        with pytest.raises(ValueError, match="invalid risk_free_rate"):
            rm.calculate_metrics(risk_free_rate=float("nan"))

    def test_init_rejects_non_finite_risk_free_rate(self) -> None:
        with pytest.raises(ValueError, match="invalid risk_free_rate"):
            RiskManager(risk_free_rate=float("nan"))  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="invalid risk_free_rate"):
            RiskManager(risk_free_rate=float("inf"))

    def test_check_portfolio_rejects_non_finite_state(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        rm.portfolio_risk = PortfolioRisk(total_market_value=float("nan"), peak_value=float("nan"))
        rm.peak_value = float("nan")
        result = rm.check_portfolio()
        assert result.passed is False
        assert any("not finite" in v for v in result.violations)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


class TestRiskAttributionIntegration:
    """Tests for RiskManager risk attribution integration."""

    @staticmethod
    def _rm_with_positions() -> RiskManager:
        rm = RiskManager(initial_capital=100000.0)
        rm.update_portfolio_value(
            {
                "AAPL": Position("AAPL", 100, 150.0, 150.0),
                "MSFT": Position("MSFT", 50, 300.0, 300.0),
            },
            70000.0,
        )
        return rm

    @staticmethod
    def _returns(seed: int = 42, n: int = 200) -> pd.DataFrame:
        rng = np.random.default_rng(seed)
        data: dict[str, np.ndarray] = {
            "AAPL": rng.normal(0.001, 0.02, n),
            "MSFT": rng.normal(0.001, 0.015, n),
        }
        return pd.DataFrame(data)  # type: ignore[no-any-return]

    def test_calculate_risk_attribution_with_returns_frame(self) -> None:
        rm = self._rm_with_positions()
        data = self._returns()
        attr = rm.calculate_risk_attribution(data, confidence=0.95, annualize=True)
        assert isinstance(attr, RiskAttribution)
        assert attr.confidence == 0.95
        assert list(attr.weights.index) == ["AAPL", "MSFT"]
        assert attr.weights.sum() == pytest.approx(1.0)
        assert attr.positions_value == pytest.approx(30000.0)
        assert attr.portfolio_value == pytest.approx(100000.0)
        assert attr.portfolio_var > 0
        assert attr.portfolio_volatility > 0
        assert set(attr.marginal_var.index) == {"AAPL", "MSFT"}
        assert set(attr.component_var.index) == {"AAPL", "MSFT"}
        assert set(attr.volatility_contributions.index) == {"AAPL", "MSFT"}
        assert attr.volatility_contributions.sum() == pytest.approx(attr.portfolio_volatility)

    def test_calculate_risk_attribution_uses_recorded_returns(self) -> None:
        rm = self._rm_with_positions()
        for row in self._returns().itertuples(index=False):
            rm.record_returns({"AAPL": float(row.AAPL), "MSFT": float(row.MSFT)})  # type: ignore[arg-type]
        attr = rm.calculate_risk_attribution()
        assert list(attr.weights.index) == ["AAPL", "MSFT"]
        assert attr.portfolio_volatility > 0

    def test_calculate_risk_attribution_no_positions_or_insufficient_data(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        attr = rm.calculate_risk_attribution()
        assert attr.weights.empty
        assert attr.portfolio_var == 0.0
        rm2 = self._rm_with_positions()
        attr2 = rm2.calculate_risk_attribution(pd.DataFrame({"AAPL": [0.01], "MSFT": [0.02]}))
        assert attr2.weights.empty

    def test_suggest_erc_weights(self) -> None:
        rm = self._rm_with_positions()
        data = self._returns()
        weights = rm.suggest_erc_weights(data, annualize=False)
        expected = calculate_equal_risk_contribution_weights(
            data[["AAPL", "MSFT"]], annualize=False, long_only=True
        )
        pd.testing.assert_series_equal(weights, expected)
        assert weights.sum() == pytest.approx(1.0)
        assert (weights >= -1e-12).all()

    def test_suggest_risk_budget_weights_mapping(self) -> None:
        rm = self._rm_with_positions()
        data = self._returns()
        budget = {"AAPL": 0.5, "MSFT": 0.5}
        weights = rm.suggest_risk_budget_weights(budget, data, annualize=False)
        expected = calculate_risk_budget_weights(
            data[["AAPL", "MSFT"]],
            pd.Series([0.5, 0.5], index=["AAPL", "MSFT"]),
            annualize=False,
            long_only=True,
        )
        pd.testing.assert_series_equal(weights, expected)
        assert weights.sum() == pytest.approx(1.0)
        assert (weights >= -1e-12).all()

    def test_suggest_risk_budget_weights_missing_symbol_raises(self) -> None:
        rm = self._rm_with_positions()
        data = self._returns()
        with pytest.raises(KeyError):
            rm.suggest_risk_budget_weights({"AAPL": 1.0}, data, annualize=False)

    def test_suggest_weights_empty_without_positions(self) -> None:
        rm = RiskManager(initial_capital=100000.0)
        assert rm.suggest_erc_weights().empty
        assert rm.suggest_risk_budget_weights({"AAPL": 1.0}).empty

    def test_portfolio_risk_optional_risk_attribution_roundtrip(self) -> None:
        rm = self._rm_with_positions()
        attr = rm.calculate_risk_attribution(self._returns(), annualize=False)
        pr = PortfolioRisk(
            total_market_value=100000.0,
            cash=70000.0,
            positions_value=30000.0,
            risk_attribution=attr,
        )
        data = pr.to_dict()
        assert "risk_attribution" in data
        restored = PortfolioRisk.from_dict(data)
        assert restored.risk_attribution is not None
        assert restored.risk_attribution.portfolio_var == pytest.approx(attr.portfolio_var)
        assert restored.risk_attribution.weights.to_dict() == attr.weights.to_dict()
        # backward compat: no field
        plain = PortfolioRisk.from_dict({"total_market_value": 1.0})
        assert plain.risk_attribution is None


class TestMappingToSeries:
    """Tests for the _mapping_to_series helper."""

    def test_empty_dict_returns_empty_series(self) -> None:
        from quant_trading.risk.manager import _mapping_to_series

        result = _mapping_to_series({})
        assert isinstance(result, pd.Series)
        assert len(result) == 0
        assert result.dtype == float

    def test_nonempty_dict_returns_series(self) -> None:
        from quant_trading.risk.manager import _mapping_to_series

        result = _mapping_to_series({"AAPL": 1.0, "MSFT": 2.0})
        assert isinstance(result, pd.Series)
        assert len(result) == 2
        assert result.loc["AAPL"] == 1.0
        assert result.loc["MSFT"] == 2.0
        assert result.dtype == float

    def test_list_tuple_index_values_returns_series(self) -> None:
        from quant_trading.risk.manager import _mapping_to_series

        result = _mapping_to_series((["AAPL", "MSFT"], [1.0, 2.0]))
        assert isinstance(result, pd.Series)
        assert len(result) == 2
        assert result.loc["AAPL"] == 1.0
        assert result.loc["MSFT"] == 2.0

    def test_invalid_input_returns_empty_series(self) -> None:
        from quant_trading.risk.manager import _mapping_to_series

        assert _mapping_to_series(None).empty
        assert _mapping_to_series("not a mapping").empty
        assert _mapping_to_series([1, 2, 3]).empty
        assert _mapping_to_series(([1, 2], "not a list")).empty
        assert _mapping_to_series(("not a list", [1, 2])).empty
        # Mismatched lengths raises ValueError from pandas, not handled by the function
        with pytest.raises(ValueError):
            _mapping_to_series(([1, 2], [1, 2, 3]))


class TestValidationHelpers:
    """Tests for validation helper functions."""

    def test_validate_confidence_rejects_invalid(self) -> None:
        from quant_trading.risk.manager import _validate_confidence

        with pytest.raises(ValueError, match="invalid confidence"):
            _validate_confidence(0.0)
        with pytest.raises(ValueError, match="invalid confidence"):
            _validate_confidence(1.0)
        with pytest.raises(ValueError, match="invalid confidence"):
            _validate_confidence(-0.1)
        with pytest.raises(ValueError, match="invalid confidence"):
            _validate_confidence(1.5)
        with pytest.raises(ValueError, match="invalid confidence"):
            _validate_confidence(float("nan"))
        with pytest.raises(ValueError, match="invalid confidence"):
            _validate_confidence(float("inf"))
        with pytest.raises(ValueError, match="invalid confidence"):
            _validate_confidence(float("-inf"))

    def test_validate_confidence_accepts_valid(self) -> None:
        from quant_trading.risk.manager import _validate_confidence

        _validate_confidence(0.01)
        _validate_confidence(0.5)
        _validate_confidence(0.99)

    def test_validate_periods_per_year_rejects_invalid(self) -> None:
        from quant_trading.risk.manager import _validate_periods_per_year

        with pytest.raises(ValueError, match="invalid periods_per_year"):
            _validate_periods_per_year(0)
        with pytest.raises(ValueError, match="invalid periods_per_year"):
            _validate_periods_per_year(-1)
        with pytest.raises(ValueError, match="invalid periods_per_year"):
            _validate_periods_per_year(float("nan"))  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="invalid periods_per_year"):
            _validate_periods_per_year(float("inf"))  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="invalid periods_per_year"):
            _validate_periods_per_year(float("-inf"))  # type: ignore[arg-type]
        for bad in (252.5, 2.5, 1.5, 252.0001):
            with pytest.raises(ValueError, match="invalid periods_per_year"):
                _validate_periods_per_year(bad)  # type: ignore[arg-type]

    def test_validate_periods_per_year_coerces_integer_valued_float(self) -> None:
        from quant_trading.risk.manager import _validate_periods_per_year

        assert _validate_periods_per_year(252.0) == 252
        assert _validate_periods_per_year(1.0) == 1
        assert _validate_periods_per_year(4.0) == 4
        assert isinstance(_validate_periods_per_year(252.0), int)

    def test_validate_periods_per_year_accepts_valid(self) -> None:
        from quant_trading.risk.manager import _validate_periods_per_year

        _validate_periods_per_year(1)
        _validate_periods_per_year(252)
        _validate_periods_per_year(365)


class TestRiskAttributionMethods:
    """Tests for RiskAttribution methods with edge cases."""

    def test_total_component_var_empty(self) -> None:
        attr = RiskAttribution(component_var=pd.Series(dtype=float))
        assert attr.total_component_var() == 0.0

    def test_total_component_var_with_values(self) -> None:
        attr = RiskAttribution(component_var=pd.Series([0.01, 0.02], index=["A", "B"]))
        assert attr.total_component_var() == pytest.approx(0.03)

    def test_total_volatility_contribution_empty(self) -> None:
        attr = RiskAttribution(volatility_contributions=pd.Series(dtype=float))
        assert attr.total_volatility_contribution() == 0.0

    def test_total_volatility_contribution_with_values(self) -> None:
        attr = RiskAttribution(volatility_contributions=pd.Series([0.1, 0.2], index=["A", "B"]))
        assert attr.total_volatility_contribution() == pytest.approx(0.3)

    def test_as_frame(self) -> None:
        weights = pd.Series([0.5, 0.5], index=["AAPL", "MSFT"])
        marginal_var = pd.Series([0.01, 0.02], index=["AAPL", "MSFT"])
        component_var = pd.Series([0.005, 0.01], index=["AAPL", "MSFT"])
        vol_contrib = pd.Series([0.1, 0.2], index=["AAPL", "MSFT"])
        attr = RiskAttribution(
            weights=weights,
            marginal_var=marginal_var,
            component_var=component_var,
            volatility_contributions=vol_contrib,
        )
        frame = attr.as_frame()
        assert list(frame.columns) == [
            "weight",
            "marginal_var",
            "component_var",
            "volatility_contribution",
        ]
        assert len(frame) == 2
        assert list(frame.index) == ["AAPL", "MSFT"]

    def test_as_frame_with_missing_alignment(self) -> None:
        """Test as_frame when series have different indices."""
        weights = pd.Series([0.5, 0.5], index=["AAPL", "MSFT"])
        marginal_var = pd.Series([0.01], index=["AAPL"])
        component_var = pd.Series([0.005], index=["AAPL"])
        vol_contrib = pd.Series([0.1], index=["AAPL"])
        attr = RiskAttribution(
            weights=weights,
            marginal_var=marginal_var,
            component_var=component_var,
            volatility_contributions=vol_contrib,
        )
        frame = attr.as_frame()
        assert len(frame) == 2
        # reindex introduces NaN for missing values
        import math

        assert math.isnan(float(frame.loc["MSFT", "marginal_var"]))  # type: ignore[arg-type]
        assert math.isnan(float(frame.loc["MSFT", "component_var"]))  # type: ignore[arg-type]
        assert math.isnan(float(frame.loc["MSFT", "volatility_contribution"]))  # type: ignore[arg-type]


class TestRiskAttributionSerialization:
    """Tests for RiskAttribution.to_dict/from_dict serialization edge cases."""

    @pytest.mark.parametrize(
        "value,expected",
        [
            (float("nan"), 0.0),
            (float("inf"), 0.0),
            (float("-inf"), 0.0),
            ("0.02", 0.02),
            ("0.0", 0.0),
            ("abc", 0.0),
            (None, 0.0),
            ([1, 2, 3], 0.0),
            ({"a": 1}, 0.0),
            (True, 0.0),
            (False, 0.0),
        ],
    )
    def test_from_dict_sanitizes_non_finite_and_non_numeric_portfolio_var(
        self, value: object, expected: float
    ) -> None:
        restored = RiskAttribution.from_dict({"portfolio_var": value})
        assert restored.portfolio_var == expected

    @pytest.mark.parametrize(
        "field,value,expected",
        [
            ("confidence", float("nan"), 0.95),
            ("confidence", float("inf"), 0.95),
            ("confidence", "0.99", 0.99),
            ("confidence", "abc", 0.95),
            ("positions_value", float("-inf"), 0.0),
            ("positions_value", "50000.0", 50000.0),
            ("portfolio_value", float("nan"), 0.0),
            ("portfolio_value", "100000.5", 100000.5),
            ("portfolio_volatility", float("inf"), 0.0),
            ("portfolio_volatility", "0.15", 0.15),
        ],
    )
    def test_from_dict_sanitizes_all_numeric_fields(
        self, field: str, value: object, expected: float
    ) -> None:
        restored = RiskAttribution.from_dict({field: value})
        assert getattr(restored, field) == expected

    def test_from_dict_defaults_missing_keys(self) -> None:
        restored = RiskAttribution.from_dict({})
        assert restored.confidence == 0.95
        assert restored.positions_value == 0.0
        assert restored.portfolio_value == 0.0
        assert restored.portfolio_var == 0.0
        assert restored.portfolio_volatility == 0.0
        assert restored.weights.empty
        assert restored.marginal_var.empty
        assert restored.component_var.empty
        assert restored.volatility_contributions.empty

    def test_from_dict_ignores_extra_keys(self) -> None:
        data = {"portfolio_var": 0.02, "unknown": 123}
        restored = RiskAttribution.from_dict(data)
        assert restored.portfolio_var == 0.02


class TestRiskManagerReturnsRecording:
    """Tests for return recording and related methods."""

    def test_record_return_rejects_non_finite(self) -> None:
        rm = RiskManager()
        with pytest.raises(ValueError, match="invalid return"):
            rm.record_return("AAPL", float("nan"))
        with pytest.raises(ValueError, match="invalid return"):
            rm.record_return("AAPL", float("inf"))
        with pytest.raises(ValueError, match="invalid return"):
            rm.record_return("AAPL", float("-inf"))

    def test_record_return_accepts_finite(self) -> None:
        rm = RiskManager()
        rm.record_return("AAPL", 0.01)
        rm.record_return("AAPL", -0.02)
        assert rm.returns["AAPL"] == [0.01, -0.02]

    def test_record_returns_delegates_to_record_return(self) -> None:
        rm = RiskManager()
        rm.record_returns({"AAPL": 0.01, "MSFT": -0.02})
        assert rm.returns["AAPL"] == [0.01]
        assert rm.returns["MSFT"] == [-0.02]

    def test_returns_property_returns_copy(self) -> None:
        rm = RiskManager()
        rm.record_return("AAPL", 0.01)
        returns_copy = rm.returns
        returns_copy["AAPL"].append(0.02)
        assert rm.returns["AAPL"] == [0.01]

    def test_reset_returns(self) -> None:
        rm = RiskManager()
        rm.record_return("AAPL", 0.01)
        rm.reset_returns()
        assert rm.returns == {}

    def test_clear_returns_alias(self) -> None:
        rm = RiskManager()
        rm.record_return("AAPL", 0.01)
        rm.clear_returns()
        assert rm.returns == {}

    @pytest.mark.parametrize("bad", [None, 123, "abc", [1], (1, 2), True])
    def test_returns_deleted_or_non_dict_yields_empty(self, bad: Any) -> None:
        rm = RiskManager()
        rm._returns = bad  # type: ignore[assignment]
        assert rm.returns == {}
        assert rm._returns is bad
        assert rm.returns is not rm.returns

    def test_returns_deleted_yields_empty(self) -> None:
        rm = RiskManager()
        del rm._returns
        assert rm.returns == {}
        assert not hasattr(rm, "_returns")

    @pytest.mark.parametrize(
        "bad_values",
        [(0.01, 0.02), "xy", None, 123, {"x": 0.01}, True],
    )
    def test_returns_non_list_values_yield_empty_list(self, bad_values: Any) -> None:
        rm = RiskManager()
        stored: Any = {"AAPL": bad_values, "MSFT": [0.02]}
        rm._returns = stored  # type: ignore[assignment]
        assert rm.returns == {"AAPL": [], "MSFT": [0.02]}
        assert rm._returns is stored
        assert rm._returns["AAPL"] is bad_values

    def test_returns_non_str_symbol_dropped(self) -> None:
        rm = RiskManager()
        stored: Any = {123: [0.01], True: [0.02], None: [0.03], "AAPL": [0.01]}
        rm._returns = stored  # type: ignore[assignment]
        assert rm.returns == {"AAPL": [0.01]}
        assert rm._returns is stored

    def test_returns_bad_elements_dropped_stored_not_mutated(self) -> None:
        rm = RiskManager()
        bad_elements: list[Any] = [
            "x",
            None,
            True,
            False,
            np.bool_(True),
            "3.14",
            float("nan"),
            float("inf"),
            float("-inf"),
            10**400,
            Decimal("0.01"),
            [0.01],
            {"x": 0.01},
        ]
        stored_list: list[Any] = [0.01, *bad_elements, -0.02]
        stored: Any = {"AAPL": stored_list}
        rm._returns = stored  # type: ignore[assignment]
        assert rm.returns == {"AAPL": [0.01, -0.02]}
        assert rm._returns is stored
        assert rm._returns["AAPL"] is stored_list
        assert stored_list == [0.01, *bad_elements, -0.02]

    def test_returns_finite_variants_coerced_to_plain_floats(self) -> None:
        rm = RiskManager()
        stored: Any = {
            "AAPL": [1, np.float64(0.02), Fraction(1, 100), -0.5, np.int64(2)],
            "MSFT": [],
        }
        rm._returns = stored  # type: ignore[assignment]
        result = rm.returns
        assert result == {"AAPL": [1.0, 0.02, 0.01, -0.5, 2.0], "MSFT": []}
        assert all(type(value) is float for value in result["AAPL"])
        assert rm._returns is stored

    def test_returns_valid_copy_isolation_after_gate(self) -> None:
        rm = RiskManager()
        rm.record_return("AAPL", 0.01)
        stored = rm._returns
        result = rm.returns
        assert result == {"AAPL": [0.01]}
        assert result is not stored
        assert result["AAPL"] is not stored["AAPL"]
        result["AAPL"].append(0.02)
        result["MSFT"] = [0.03]
        assert rm.returns == {"AAPL": [0.01]}
        assert stored == {"AAPL": [0.01]}


class TestOpenReturnsFrame:
    """Tests for _open_returns_frame internal method."""

    def test_empty_frame_returns_empty(self) -> None:
        rm = RiskManager()
        rm.positions = {}
        frame = rm._open_returns_frame(None, None)
        assert frame.empty

    def test_missing_return_data_raises_keyerror(self) -> None:
        rm = RiskManager()
        rm.positions = {"AAPL": Position("AAPL", 100, 150.0, 150.0)}
        returns = pd.DataFrame({"MSFT": [0.01, 0.02]})
        with pytest.raises(KeyError, match="missing return data for open positions"):
            rm._open_returns_frame(returns, None)

    def test_no_positions_with_frame_returns_empty(self) -> None:
        rm = RiskManager()
        rm.positions = {}
        returns = pd.DataFrame({"AAPL": [0.01, 0.02]})
        frame = rm._open_returns_frame(returns, None)
        assert frame.empty

    def test_lookback_validation_rejects_invalid(self) -> None:
        rm = RiskManager()
        rm.positions = {"AAPL": Position("AAPL", 100, 150.0, 150.0)}
        returns = pd.DataFrame({"AAPL": [0.01, 0.02, 0.03]})
        with pytest.raises(ValueError, match="invalid lookback"):
            rm._open_returns_frame(returns, 0)
        with pytest.raises(ValueError, match="invalid lookback"):
            rm._open_returns_frame(returns, -1)
        with pytest.raises(ValueError, match="invalid lookback"):
            rm._open_returns_frame(returns, float("nan"))  # type: ignore[arg-type]

    @pytest.mark.parametrize("lookback", [2.5, 1.5, 0.5, 3.0001])
    def test_lookback_rejects_fractional_float(self, lookback: float) -> None:
        rm = RiskManager()
        rm.positions = {"AAPL": Position("AAPL", 100, 150.0, 150.0)}
        returns = pd.DataFrame({"AAPL": [0.01, 0.02, 0.03]})
        with pytest.raises(ValueError, match="invalid lookback"):
            rm._open_returns_frame(returns, cast(int, lookback))

    @pytest.mark.parametrize("lookback", [2.0, 1.0, 4.0])
    def test_lookback_coerces_integer_valued_float(self, lookback: float) -> None:
        rm = RiskManager()
        rm.positions = {"AAPL": Position("AAPL", 100, 150.0, 150.0)}
        returns = pd.DataFrame({"AAPL": [0.01, 0.02, 0.03, 0.04, 0.05]})
        frame = rm._open_returns_frame(returns, cast(int, lookback))
        assert len(frame) == int(lookback)

    def test_lookback_limits_rows(self) -> None:
        rm = RiskManager()
        rm.positions = {"AAPL": Position("AAPL", 100, 150.0, 150.0)}
        returns = pd.DataFrame({"AAPL": [0.01, 0.02, 0.03, 0.04, 0.05]})
        frame = rm._open_returns_frame(returns, 2)
        assert len(frame) == 2
        assert frame.iloc[-1, 0] == 0.05

    def test_cleans_inf_and_nan(self) -> None:
        rm = RiskManager()
        rm.positions = {"AAPL": Position("AAPL", 100, 150.0, 150.0)}
        returns = pd.DataFrame({"AAPL": [0.01, float("inf"), float("-inf"), float("nan"), 0.02]})
        frame = rm._open_returns_frame(returns, None)
        assert len(frame) == 2  # only the finite values remain


class TestPositionWeights:
    """Tests for _position_weights internal method."""

    def test_no_market_value_raises_valueerror(self) -> None:
        rm = RiskManager()
        rm.positions = {"AAPL": Position("AAPL", 0, 150.0, 150.0)}
        frame = pd.DataFrame({"AAPL": [0.01, 0.02]})
        with pytest.raises(ValueError, match="cannot attribute risk"):
            rm._position_weights(frame)

    def test_computes_weights_correctly(self) -> None:
        rm = RiskManager()
        rm.positions = {
            "AAPL": Position("AAPL", 100, 150.0, 150.0),
            "MSFT": Position("MSFT", 50, 300.0, 300.0),
        }
        frame = pd.DataFrame({"AAPL": [0.01, 0.02], "MSFT": [0.02, 0.01]})
        weights = rm._position_weights(frame)
        assert weights[0] == pytest.approx(15000 / 30000)  # AAPL
        assert weights[1] == pytest.approx(15000 / 30000)  # MSFT
        assert sum(weights) == pytest.approx(1.0)


class TestSuggestWeightsEdgeCases:
    """Tests for suggest_erc_weights and suggest_risk_budget_weights edge cases."""

    def test_suggest_erc_weights_insufficient_data(self) -> None:
        rm = RiskManager()
        rm.update_portfolio_value(
            {"AAPL": Position("AAPL", 100, 150.0, 150.0)},
            85000.0,
        )
        # Only one row of data
        returns = pd.DataFrame({"AAPL": [0.01]})
        weights = rm.suggest_erc_weights(returns)
        assert weights.empty

    def test_suggest_risk_budget_weights_insufficient_data(self) -> None:
        rm = RiskManager()
        rm.update_portfolio_value(
            {"AAPL": Position("AAPL", 100, 150.0, 150.0)},
            85000.0,
        )
        returns = pd.DataFrame({"AAPL": [0.01]})
        weights = rm.suggest_risk_budget_weights({"AAPL": 1.0}, returns)
        assert weights.empty

    def test_suggest_risk_budget_weights_non_dict_budget(self) -> None:
        rm = RiskManager()
        rm.update_portfolio_value(
            {
                "AAPL": Position("AAPL", 100, 150.0, 150.0),
                "MSFT": Position("MSFT", 50, 300.0, 300.0),
            },
            70000.0,
        )
        returns = pd.DataFrame(
            {
                "AAPL": np.random.normal(0.001, 0.02, 200),
                "MSFT": np.random.normal(0.001, 0.015, 200),
            }
        )
        # Pass budget as array (positional matching)
        budget = np.array([0.5, 0.5])
        weights = rm.suggest_risk_budget_weights(budget, returns, annualize=False)
        assert weights.sum() == pytest.approx(1.0)
        assert len(weights) == 2

    @pytest.mark.parametrize("max_iter", [-1, 0, -100])
    def test_suggest_erc_weights_rejects_invalid_max_iter(self, max_iter: int) -> None:
        rm = RiskManager()
        rm.update_portfolio_value(
            {"AAPL": Position("AAPL", 100, 150.0, 150.0)},
            85000.0,
        )
        returns = pd.DataFrame({"AAPL": np.random.normal(0.001, 0.02, 200)})
        with pytest.raises(ValueError, match="invalid max_iter"):
            rm.suggest_erc_weights(returns, max_iter=max_iter)

    @pytest.mark.parametrize("max_iter", [2.5, 1.5, 0.5, 3.0001])
    def test_suggest_erc_weights_rejects_fractional_max_iter(self, max_iter: float) -> None:
        rm = RiskManager()
        rm.update_portfolio_value(
            {"AAPL": Position("AAPL", 100, 150.0, 150.0)},
            85000.0,
        )
        returns = pd.DataFrame({"AAPL": np.random.normal(0.001, 0.02, 200)})
        with pytest.raises(ValueError, match="invalid max_iter"):
            rm.suggest_erc_weights(returns, max_iter=cast(int, max_iter))

    @pytest.mark.parametrize("max_iter", [2.0, 1.0, 4.0])
    def test_suggest_erc_weights_coerces_integer_valued_float_max_iter(
        self, max_iter: float
    ) -> None:
        rm = RiskManager()
        rm.update_portfolio_value(
            {"AAPL": Position("AAPL", 100, 150.0, 150.0)},
            85000.0,
        )
        returns = pd.DataFrame({"AAPL": np.random.normal(0.001, 0.02, 200)})
        # Should not raise
        weights = rm.suggest_erc_weights(returns, max_iter=cast(int, max_iter))
        assert weights is not None

    @pytest.mark.parametrize("max_iter", [-1, 0, -100])
    def test_suggest_risk_budget_weights_rejects_invalid_max_iter(self, max_iter: int) -> None:
        rm = RiskManager()
        rm.update_portfolio_value(
            {"AAPL": Position("AAPL", 100, 150.0, 150.0)},
            85000.0,
        )
        returns = pd.DataFrame({"AAPL": np.random.normal(0.001, 0.02, 200)})
        with pytest.raises(ValueError, match="invalid max_iter"):
            rm.suggest_risk_budget_weights({"AAPL": 1.0}, returns, max_iter=max_iter)

    @pytest.mark.parametrize("max_iter", [2.5, 1.5, 0.5, 3.0001])
    def test_suggest_risk_budget_weights_rejects_fractional_max_iter(self, max_iter: float) -> None:
        rm = RiskManager()
        rm.update_portfolio_value(
            {"AAPL": Position("AAPL", 100, 150.0, 150.0)},
            85000.0,
        )
        returns = pd.DataFrame({"AAPL": np.random.normal(0.001, 0.02, 200)})
        with pytest.raises(ValueError, match="invalid max_iter"):
            rm.suggest_risk_budget_weights({"AAPL": 1.0}, returns, max_iter=cast(int, max_iter))

    @pytest.mark.parametrize("max_iter", [2.0, 1.0, 4.0])
    def test_suggest_risk_budget_weights_coerces_integer_valued_float_max_iter(
        self, max_iter: float
    ) -> None:
        rm = RiskManager()
        rm.update_portfolio_value(
            {"AAPL": Position("AAPL", 100, 150.0, 150.0)},
            85000.0,
        )
        returns = pd.DataFrame({"AAPL": np.random.normal(0.001, 0.02, 200)})
        # Should not raise
        weights = rm.suggest_risk_budget_weights(
            {"AAPL": 1.0}, returns, max_iter=cast(int, max_iter)
        )
        assert weights is not None

        assert weights is not None


class TestSanitizePositionPostMutationCoercion:
    """Post-construction mutation is sanitized by ``_sanitize_position``.

    The raw ``quantity``/``avg_price``/``current_price`` fields are coerced
    through ``_coerce_finite_float`` (unusable -> plain ``0.0``; finite
    numpy/Fraction/int -> plain ``float`` equal to the mutated value)
    instead of leaking ``TypeError``/``OverflowError`` from ``isfinite``.
    A position whose three fields are already plain finite floats is
    returned unchanged (identity); the mutated input is never modified.
    ``sync_position`` sanitizes before its flip check and
    ``update_portfolio_value`` coerces ``cash`` and feeds trailing stops
    from the sanitized positions.
    """

    BAD_VALUES = (
        10**400,
        Fraction(10**400, 1),
        True,
        False,
        np.bool_(True),
        np.bool_(False),
        Decimal(100),
        "100",
        "not-a-number",
        None,
        [1],
        float("nan"),
        float("inf"),
        float("-inf"),
    )
    FIELDS = ("quantity", "avg_price", "current_price")
    BASE: ClassVar[dict[str, float]] = {
        "quantity": 100.0,
        "avg_price": 150.0,
        "current_price": 160.0,
    }

    @staticmethod
    def _make() -> Position:
        return Position("AAPL", 100.0, 150.0, 160.0)

    def test_clean_position_returned_unchanged(self) -> None:
        """A constructed (already plain) position keeps its identity."""
        rm = RiskManager()
        pos = self._make()
        assert rm._sanitize_position(pos) is pos

    @pytest.mark.parametrize("field", FIELDS)
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_unusable_mutation_sanitizes_field_to_zero(self, field: str, bad: object) -> None:
        """An unusable mutated field becomes plain 0.0; the others survive."""
        rm = RiskManager()
        pos = self._make()
        setattr(pos, field, bad)
        out = rm._sanitize_position(pos)
        assert out is not pos
        for name in self.FIELDS:
            value = getattr(out, name)
            assert type(value) is float
            assert value == (0.0 if name == field else self.BASE[name])
        assert getattr(pos, field) is bad  # input never mutated
        assert math.isfinite(out.market_value)

    @pytest.mark.parametrize("field", FIELDS)
    @pytest.mark.parametrize(
        "make_mutated",
        [
            lambda base: np.int64(int(base)),
            lambda base: np.float64(base),
            lambda base: Fraction(int(base), 1),
            lambda base: int(base),
        ],
    )
    def test_finite_mutation_coerced_to_plain_float(self, field: str, make_mutated: Any) -> None:
        """Finite mutations sanitize to plain floats with the value preserved."""
        rm = RiskManager()
        pos = self._make()
        mutated = make_mutated(self.BASE[field])
        setattr(pos, field, mutated)
        out = rm._sanitize_position(pos)
        assert out is not pos
        for name in self.FIELDS:
            value = getattr(out, name)
            assert type(value) is float
            assert value == self.BASE[name]
        assert getattr(pos, field) is mutated  # input never mutated

    def test_all_fields_bad_sanitize_to_zero(self) -> None:
        """A fully corrupt position sanitizes to a flat, flat-priced copy."""
        rm = RiskManager()
        pos = self._make()
        pos.quantity = "x"  # type: ignore[assignment]
        pos.avg_price = None  # type: ignore[assignment]
        pos.current_price = 10**400  # type: ignore[assignment]
        out = rm._sanitize_position(pos)
        assert (out.quantity, out.avg_price, out.current_price) == (0.0, 0.0, 0.0)
        assert out.market_value == 0.0

    def test_copy_sanitizes_pnl_fields(self) -> None:
        """A sanitized copy carries plain-finite PnL fields."""
        rm = RiskManager()
        pos = self._make()
        pos.quantity = Decimal(100)  # type: ignore[assignment]  # trigger the copy path
        pos.unrealized_pnl = Decimal(5)  # type: ignore[assignment]
        pos.realized_pnl = "5"  # type: ignore[assignment]
        out = rm._sanitize_position(pos)
        assert out.unrealized_pnl == 0.0
        assert out.realized_pnl == 0.0
        assert type(out.unrealized_pnl) is float
        assert type(out.realized_pnl) is float

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_sync_position_unusable_quantity_no_leak(self, bad: object) -> None:
        """sync_position stores a sanitized position for a bad mutation."""
        rm = RiskManager()
        rm.sync_position("AAPL", Position("AAPL", 100.0, 150.0, 160.0))
        pos = self._make()
        pos.quantity = bad  # type: ignore[assignment]
        rm.sync_position("AAPL", pos)
        stored = rm.positions["AAPL"]
        assert stored.quantity == 0.0
        assert type(stored.quantity) is float
        assert stored.avg_price == 150.0
        assert stored.current_price == 160.0
        assert pos.quantity is bad

    def test_sync_position_finite_mutation_stored_plain(self) -> None:
        """sync_position stores finite mutations as plain floats (flip intact)."""
        rm = RiskManager()
        rm.sync_position("AAPL", Position("AAPL", 100.0, 150.0, 160.0))
        pos = self._make()
        pos.quantity = np.int64(-50)
        rm.sync_position("AAPL", pos)
        stored = rm.positions["AAPL"]
        assert stored.quantity == -50.0
        assert type(stored.quantity) is float

    def test_sync_position_mutated_previous_quantity_no_leak(self) -> None:
        """A mutated previous quantity cannot leak through the flip check."""
        rm = RiskManager()
        previous = Position("AAPL", 100.0, 150.0, 160.0)
        rm.sync_position("AAPL", previous)
        previous.quantity = "x"  # type: ignore[assignment]
        rm.sync_position("AAPL", Position("AAPL", -50.0, 150.0, 160.0))
        assert rm.positions["AAPL"].quantity == -50.0

    @pytest.mark.parametrize(
        "bad_cash",
        [10**400, True, Decimal(5), "5000", None, float("nan"), float("inf")],
    )
    def test_update_portfolio_value_unusable_cash_no_leak(self, bad_cash: object) -> None:
        """Unusable cash sanitizes to plain 0.0 instead of leaking."""
        rm = RiskManager(trailing_stop_pct=0.05)
        pos = self._make()
        pos.current_price = "bad"  # type: ignore[assignment]
        rm.update_portfolio_value({"AAPL": pos}, cash=cast(float, bad_cash))
        assert rm.portfolio_risk.cash == 0.0
        assert type(rm.portfolio_risk.cash) is float
        assert rm.positions["AAPL"].current_price == 0.0
        assert math.isfinite(rm.portfolio_risk.total_market_value)

    def test_update_portfolio_value_finite_cash_plain(self) -> None:
        """Finite numpy cash is stored as a plain float."""
        rm = RiskManager()
        rm.update_portfolio_value({}, cash=cast(float, np.int64(5000)))
        assert rm.portfolio_risk.cash == 5000.0
        assert type(rm.portfolio_risk.cash) is float


class TestCheckSignalPostMutationCoercion:
    """A Signal mutated after construction is coerced at check time.

    ``check_signal`` coerces the raw ``strength``/``price`` through the
    finite-float contract instead of ``math.isfinite`` on them (which leaked
    ``TypeError`` for str/None/list and ``OverflowError`` for oversized
    values, and passed bool/Decimal through to leak at the exposure
    arithmetic). An unusable price keeps the "no price" rejection and an
    unusable strength keeps the "invalid strength" rejection — the same
    violations plain NaN/inf already produced — while finite
    numpy/Fraction/int values pass with their plain-float value. A signal
    constructed with NaN was already sanitized to ``0.0`` by the constructor
    slice, so it still passes (pinned by ``TestNonFiniteInputs``); the
    stored signal fields are never mutated here.
    """

    BAD_VALUES = (
        10**400,
        Fraction(10**400, 1),
        True,
        np.bool_(True),
        Decimal(150),
        "150",
        [1],
        float("nan"),
        float("inf"),
        float("-inf"),
    )

    @staticmethod
    def _make(action: str = "buy") -> Signal:
        return Signal(symbol="AAPL", action=action, strength=0.5, price=150.0)

    @pytest.mark.parametrize("action", ["buy", "short"])
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_unusable_price_rejected_without_leak(self, action: str, bad: object) -> None:
        """A post-mutation bad price is the existing 'no price' violation."""
        rm = RiskManager(initial_capital=100000.0)
        signal = self._make(action)
        signal.price = bad  # type: ignore[assignment]
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("no price" in v for v in result.violations)
        assert signal.price is bad

    @pytest.mark.parametrize("action", ["buy", "short"])
    @pytest.mark.parametrize("bad", BAD_VALUES + (None,))
    def test_unusable_strength_rejected_without_leak(self, action: str, bad: object) -> None:
        """A post-mutation bad strength is the existing 'invalid strength' violation."""
        rm = RiskManager(initial_capital=100000.0)
        signal = self._make(action)
        signal.strength = bad  # type: ignore[assignment]
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("invalid strength" in v for v in result.violations)
        assert signal.strength is bad

    @pytest.mark.parametrize("bad_price", [None, "150"])
    def test_buy_none_price_rejected(self, bad_price: object) -> None:
        """A price mutated to None keeps the 'no price' rejection (buy)."""
        rm = RiskManager(initial_capital=100000.0)
        signal = self._make("buy")
        signal.price = bad_price  # type: ignore[assignment]
        result = rm.check_signal(signal)
        assert result.passed is False
        assert any("no price" in v for v in result.violations)

    def test_bad_price_reported_before_bad_strength(self) -> None:
        """Price is validated before strength, as before (single violation)."""
        rm = RiskManager(initial_capital=100000.0)
        signal = self._make("buy")
        signal.price = "150"  # type: ignore[assignment]
        signal.strength = 10**400  # type: ignore[assignment]
        result = rm.check_signal(signal)
        assert result.passed is False
        assert len(result.violations) == 1
        assert "no price" in result.violations[0]

    @pytest.mark.parametrize(
        "field,mutated",
        [
            ("strength", np.int64(1)),
            ("strength", np.float32(0.5)),
            ("strength", Fraction(1, 2)),
            ("strength", 1),
            ("price", np.int64(150)),
            ("price", np.float64(150.0)),
            ("price", Fraction(150, 1)),
            ("price", 150),
        ],
    )
    @pytest.mark.parametrize("action", ["buy", "short"])
    def test_finite_mutation_passes_with_value_preserved(
        self, action: str, field: str, mutated: object
    ) -> None:
        """Finite numpy/Fraction/int mutations pass exactly like plain values."""
        rm = RiskManager(initial_capital=100000.0)
        signal = self._make(action)
        setattr(signal, field, mutated)
        result = rm.check_signal(signal)
        assert result.passed is True
        assert result.violations == []
        assert getattr(signal, field) is mutated

    def test_cover_buy_bad_strength_still_passes_check(self) -> None:
        """A buy covering an open short returns before the strength check.

        That pre-existing short-circuit is preserved: the engine coerces the
        strength to 0.0 there, so no cover trade happens (pinned in the
        engine tests).
        """
        rm = RiskManager(initial_capital=100000.0)
        rm.sync_position("AAPL", Position("AAPL", -100.0, 150.0, 150.0))
        signal = self._make("buy")
        signal.strength = "0.5"  # type: ignore[assignment]
        result = rm.check_signal(signal)
        assert result.passed is True

    def test_constructed_nan_still_sanitized_and_passes(self) -> None:
        """Constructor-sanitized 0.0 values are plain floats and pass."""
        rm = RiskManager(initial_capital=100000.0)
        signal = Signal(symbol="AAPL", action="buy", price=float("nan"), strength=float("inf"))
        assert signal.price == 0.0
        assert signal.strength == 0.0
        result = rm.check_signal(signal)
        assert result.passed is True


class TestCheckSignalPortfolioValueCoercion:
    """``check_signal`` coerces the explicit ``portfolio_value`` argument.

    The caller-supplied value is coerced through ``_coerce_finite_float``
    instead of the former raw ``math.isfinite(value)`` guard (which leaked
    ``TypeError`` for str/list and ``OverflowError`` for oversized values,
    accepted ``True`` as a portfolio value of 1, and passed ``Decimal``
    through to leak at the exposure arithmetic). Finite non-bool ``Real``
    inputs (numpy/Fraction/int) are used as plain ``float`` and give the
    same result as the plain value; bool, ``Decimal``, ``str``, list,
    non-finite, and oversized inputs take the existing zero-or-negative
    violation path. ``None`` remains the sentinel for the manager's
    internal value and never reaches the coercion.
    """

    BAD_VALUES = (
        "100000",
        [100000],
        Decimal(100000),
        True,
        np.bool_(True),
        float("nan"),
        float("inf"),
        float("-inf"),
        10**400,
        Fraction(10**400, 1),
    )

    @staticmethod
    def _make(action: str = "buy") -> Signal:
        return Signal(symbol="AAPL", action=action, strength=0.5, price=150.0)

    @pytest.mark.parametrize("action", ["buy", "short", "sell", "hold"])
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_unusable_portfolio_value_rejected_without_leak(self, action: str, bad: object) -> None:
        """A bad explicit value is the existing zero-or-negative violation.

        The value gate runs before every signal branch, so even a
        sell/hold (which would not size against the value) is rejected.
        """
        rm = RiskManager(initial_capital=100000.0)
        result = rm.check_signal(self._make(action), portfolio_value=cast(float, bad))
        assert result.passed is False
        assert result.violations == ["Portfolio value is zero or negative"]

    @pytest.mark.parametrize("value", [0.0, 0, -1.0, -5, np.int64(0), Fraction(0)])
    def test_non_positive_portfolio_value_rejected(self, value: object) -> None:
        rm = RiskManager(initial_capital=100000.0)
        result = rm.check_signal(self._make(), portfolio_value=cast(float, value))
        assert result.passed is False
        assert result.violations == ["Portfolio value is zero or negative"]

    @pytest.mark.parametrize(
        "value",
        [50000.0, 50000, np.float64(50000.0), np.int64(50000), Fraction(50000)],
    )
    def test_finite_real_inputs_match_plain_value_result(self, value: object) -> None:
        """Finite Real inputs give exactly the plain-50000.0 result.

        Strength 1.1 against a 50000.0 portfolio breaches only the
        position-size limit (pinned in ``TestCheckSignal``), so the
        coerced value — not the raw input type — drives the outcome.
        """
        plain = RiskManager(initial_capital=100000.0).check_signal(
            Signal(symbol="AAPL", action="buy", strength=1.1, price=150.0),
            portfolio_value=50000.0,
        )
        rm = RiskManager(initial_capital=100000.0)
        result = rm.check_signal(
            Signal(symbol="AAPL", action="buy", strength=1.1, price=150.0),
            portfolio_value=cast(float, value),
        )
        assert result.passed is plain.passed is False
        assert result.violations == plain.violations
        assert any("exceed max position size" in v for v in result.violations)

    @pytest.mark.parametrize(
        "value",
        [100000.0, 100000, np.float64(100000.0), np.int64(100000), Fraction(100000)],
    )
    @pytest.mark.parametrize("action", ["buy", "short"])
    def test_finite_real_inputs_pass_like_plain_value(self, action: str, value: object) -> None:
        rm = RiskManager(initial_capital=100000.0)
        result = rm.check_signal(self._make(action), portfolio_value=cast(float, value))
        assert result.passed is True
        assert result.violations == []

    def test_none_still_uses_the_internal_value(self) -> None:
        """``None`` (explicit or omitted) is the internal-value sentinel."""
        rm = RiskManager(initial_capital=100000.0)
        rm.update_portfolio_value({}, 100000.0)
        assert rm.check_signal(self._make(), portfolio_value=None).passed is True
        assert rm.check_signal(self._make()).passed is True

    @pytest.mark.parametrize("bad", ["100000", Decimal(100000), 10**400])
    def test_unusable_internal_value_rejected_without_leak(self, bad: object) -> None:
        """A mutated internal total is coerced on the same path: no leak."""
        rm = RiskManager(initial_capital=100000.0)
        rm.portfolio_risk.total_market_value = bad  # type: ignore[assignment]
        result = rm.check_signal(self._make())
        assert result.passed is False
        assert result.violations == ["Portfolio value is zero or negative"]

    def test_bad_portfolio_value_reported_before_signal_price(self) -> None:
        """The value gate runs first: a priceless buy reports only the value."""
        rm = RiskManager(initial_capital=100000.0)
        signal = Signal(symbol="AAPL", action="buy", strength=0.5, price=None)
        result = rm.check_signal(signal, portfolio_value=cast(float, "100000"))
        assert result.passed is False
        assert result.violations == ["Portfolio value is zero or negative"]

    def test_risk_disabled_short_circuits_before_coercion(self) -> None:
        """With risk disabled a bad value passes, as before the coercion."""
        rm = RiskManager(initial_capital=100000.0)
        rm.disable()
        result = rm.check_signal(self._make(), portfolio_value=cast(float, "100000"))
        assert result.passed is True
        assert result.violations == []


class TestRiskAttributionToDictPostMutationCoercion:
    """Post-construction mutation of ``RiskAttribution`` fields is sanitized.

    ``RiskAttribution.to_dict`` gates every field it reads: each aggregate
    float field through the strict local ``_plain`` (a finite non-bool
    ``Real`` --- including ``int``/``np.float64``/``np.int64``/``Fraction``
    --- becomes a plain ``float`` equal to the stored value, finite
    negatives preserved exactly; bool/``np.bool_``/``Decimal``/``str``/
    ``None``/list/non-finite/oversized -> plain ``0.0``), and each
    per-position series through ``_series_to_mapping`` (plain-``float``
    values keyed by ``str(symbol)``; a non-Series/mapping value, or a
    deleted series attribute, serializes as ``{}``). Numeric strings are
    never parsed at serialization (``from_dict``, by contrast, still
    parses them --- pinned by ``TestRiskAttributionSerialization``).
    Stored fields are never mutated and ``json.dumps`` always works.
    """

    BAD_VALUES: ClassVar[tuple[Any, ...]] = (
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
    FLOAT_FIELDS: ClassVar[tuple[str, ...]] = (
        "confidence",
        "positions_value",
        "portfolio_value",
        "portfolio_var",
        "portfolio_volatility",
    )
    SERIES_FIELDS: ClassVar[tuple[str, ...]] = (
        "weights",
        "marginal_var",
        "component_var",
        "volatility_contributions",
    )
    BAD_SERIES_CONTAINERS: ClassVar[tuple[Any, ...]] = (
        123,
        None,
        "AAPL",
        [0.5],
        (0.5,),
        {0.5},
        Decimal(5),
        True,
        b"AAPL",
    )
    FINITE_VALUES: ClassVar[tuple[tuple[Any, float], ...]] = (
        (100, 100.0),
        (150.0, 150.0),
        (np.float64(2.5), 2.5),
        (np.int64(7), 7.0),
        (Fraction(3, 2), 1.5),
        (-0.5, -0.5),
    )

    @staticmethod
    def _constructed_expected() -> dict[str, Any]:
        """Expected dict for a freshly constructed (default) attribution."""
        return {
            "confidence": 0.95,
            "positions_value": 0.0,
            "portfolio_value": 0.0,
            "portfolio_var": 0.0,
            "portfolio_volatility": 0.0,
            "weights": {},
            "marginal_var": {},
            "component_var": {},
            "volatility_contributions": {},
        }

    @pytest.mark.parametrize("field", FLOAT_FIELDS)
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_float_field_unusable_serializes_zero(self, field: str, bad: Any) -> None:
        """A mutated unusable float field serializes as plain ``0.0``."""
        attribution = RiskAttribution()
        setattr(attribution, field, bad)
        data = attribution.to_dict()
        assert getattr(attribution, field) is bad
        assert data[field] == 0.0
        assert type(data[field]) is float
        expected = self._constructed_expected()
        expected[field] = 0.0
        assert data == expected
        json.dumps(data)

    @pytest.mark.parametrize("field", FLOAT_FIELDS)
    @pytest.mark.parametrize("mutated,expected_value", FINITE_VALUES)
    def test_float_field_finite_serializes_plain_float(
        self, field: str, mutated: Any, expected_value: float
    ) -> None:
        """A finite mutated float field serializes as a plain ``float``."""
        attribution = RiskAttribution()
        setattr(attribution, field, mutated)
        data = attribution.to_dict()
        assert getattr(attribution, field) is mutated
        assert data[field] == expected_value
        assert type(data[field]) is float
        expected = self._constructed_expected()
        expected[field] = expected_value
        assert data == expected
        json.dumps(data)

    @pytest.mark.parametrize("field", SERIES_FIELDS)
    @pytest.mark.parametrize("bad", BAD_SERIES_CONTAINERS)
    def test_series_field_non_series_serializes_empty(self, field: str, bad: Any) -> None:
        """A mutated non-Series/mapping series field serializes as ``{}``."""
        attribution = RiskAttribution()
        setattr(attribution, field, bad)
        data = attribution.to_dict()
        assert getattr(attribution, field) is bad
        assert data[field] == {}
        expected = self._constructed_expected()
        assert data == expected
        json.dumps(data)

    @pytest.mark.parametrize("field", SERIES_FIELDS)
    def test_deleted_series_field_serializes_empty(self, field: str) -> None:
        """A deleted series attribute serializes as ``{}`` (no AttributeError)."""
        attribution = RiskAttribution()
        delattr(attribution, field)
        data = attribution.to_dict()
        assert field not in vars(attribution)
        assert data[field] == {}
        assert data == self._constructed_expected()
        json.dumps(data)

    @pytest.mark.parametrize("field", SERIES_FIELDS)
    def test_series_bad_values_serialize_zero(self, field: str) -> None:
        """Unusable values inside a Series serialize as plain ``0.0``."""
        bad_series = pd.Series(
            [Decimal(5), float("nan"), float("inf"), True, "0.5", None, 10**400, np.bool_(True)],
            index=["A", "B", "C", "D", "E", "F", "G", "H"],
            dtype=object,
        )
        attribution = RiskAttribution()
        setattr(attribution, field, bad_series)
        data = attribution.to_dict()
        assert getattr(attribution, field) is bad_series
        assert data[field] == {label: 0.0 for label in "ABCDEFGH"}
        assert all(type(value) is float for value in data[field].values())
        json.dumps(data)

    @pytest.mark.parametrize("field", SERIES_FIELDS)
    def test_series_finite_values_serialize_plain_float(self, field: str) -> None:
        """Finite values inside a Series serialize as plain equal ``float``s."""
        series = pd.Series(
            [1, np.int64(2), Fraction(3, 2), -0.25],
            index=["A", "B", "C", "D"],
            dtype=object,
        )
        attribution = RiskAttribution()
        setattr(attribution, field, series)
        data = attribution.to_dict()
        assert getattr(attribution, field) is series
        assert data[field] == {"A": 1.0, "B": 2.0, "C": 1.5, "D": -0.25}
        assert all(type(value) is float for value in data[field].values())
        json.dumps(data)

    def test_series_mapping_and_non_str_keys(self) -> None:
        """A mutated mapping/Series serializes with ``str(label)`` keys."""
        attribution = RiskAttribution()
        attribution.weights = {  # type: ignore[assignment]
            "AAPL": Decimal(5),
            123: 0.5,
            "MSFT": np.int64(1),
        }
        attribution.component_var = pd.Series(  # type: ignore[assignment]
            [-0.01, 0.02], index=[123, True]
        )
        data = attribution.to_dict()
        assert data["weights"] == {"AAPL": 0.0, "123": 0.5, "MSFT": 1.0}
        assert data["component_var"] == {"123": -0.01, "True": 0.02}
        json.dumps(data)

    def test_series_label_collision_last_wins(self) -> None:
        """Labels colliding after ``str()`` conversion resolve last-wins."""
        attribution = RiskAttribution()
        attribution.weights = pd.Series([0.5, 0.6], index=[123, "123"])  # type: ignore[assignment]
        assert attribution.to_dict()["weights"] == {"123": 0.6}

    def test_numeric_string_not_parsed_at_serialization(self) -> None:
        """Strict ``to_dict`` never parses numeric strings (unlike ``from_dict``)."""
        attribution = RiskAttribution()
        attribution.confidence = "0.95"  # type: ignore[assignment]
        data = attribution.to_dict()
        assert data["confidence"] == 0.0
        assert type(data["confidence"]) is float
        # The lenient from_dict path still parses the same string.
        assert RiskAttribution.from_dict({"confidence": "0.99"}).confidence == 0.99

    def test_constructed_state_byte_identical(self) -> None:
        """A constructed attribution serializes to the expected dict."""
        attribution = RiskAttribution(
            confidence=0.9,
            positions_value=50000.0,
            portfolio_value=100000.0,
            portfolio_var=-0.02,
            portfolio_volatility=0.15,
            weights=pd.Series([0.5, 0.5], index=["AAPL", "MSFT"]),
            component_var=pd.Series([-0.01], index=["AAPL"]),
        )
        data = attribution.to_dict()
        assert data == {
            "confidence": 0.9,
            "positions_value": 50000.0,
            "portfolio_value": 100000.0,
            "portfolio_var": -0.02,
            "portfolio_volatility": 0.15,
            "weights": {"AAPL": 0.5, "MSFT": 0.5},
            "marginal_var": {},
            "component_var": {"AAPL": -0.01},
            "volatility_contributions": {},
        }
        json.dumps(data)

    def test_round_trip_constructed(self) -> None:
        """A constructed attribution round-trips through from_dict/to_dict."""
        attribution = RiskAttribution(
            confidence=0.9,
            portfolio_var=-0.02,
            weights=pd.Series([0.5], index=["AAPL"]),
        )
        data = attribution.to_dict()
        restored = RiskAttribution.from_dict(data)
        assert restored.to_dict() == data

    def test_all_bad_mutation_round_trip_idempotent(self) -> None:
        """All-bad mutations sanitize to defaults that round-trip exactly."""
        attribution = RiskAttribution()
        for field in self.FLOAT_FIELDS:
            setattr(attribution, field, Decimal(5))
        for field in self.SERIES_FIELDS:
            setattr(attribution, field, 123)
        data = attribution.to_dict()
        expected = self._constructed_expected()
        expected["confidence"] = 0.0
        assert data == expected
        json.dumps(data)
        restored = RiskAttribution.from_dict(data)
        assert restored.to_dict() == data


class TestPortfolioRiskToDictPostMutationCoercion:
    """Post-construction mutation of ``PortfolioRisk`` fields is sanitized.

    ``PortfolioRisk.to_dict`` gates every field it reads: the six float
    fields through the strict local ``_plain`` (a finite non-bool ``Real``
    --- including ``int``/``np.float64``/``np.int64``/``Fraction`` ---
    becomes a plain ``float`` equal to the stored value, finite negatives
    preserved exactly incl. negative ``current_drawdown``;
    bool/``np.bool_``/``Decimal``/``str``/``None``/list/non-finite/
    oversized -> plain ``0.0``), and ``risk_attribution`` is emitted only
    when the stored value's callable ``to_dict()`` succeeds and returns a
    ``Mapping``, recursively sanitized by an int-preserving ``_safe``
    (``None``/``str`` preserved, bool -> plain ``bool``, ints stay plain
    ``int``, other finite reals -> plain ``float``, mappings recursed with
    ``str(k)`` for non-``str`` keys, lists/tuples -> lists, everything
    else -> ``None``, cycles -> ``None`` at the revisit). A ``None``/
    missing value, a non-callable or raising ``to_dict``, or a
    non-mapping result omits the key entirely (the ``from_dict``
    non-dict -> ``None`` fallback). Numeric strings are never parsed at
    serialization (``from_dict``, by contrast, still parses them).
    Stored fields are never mutated and ``json.dumps`` always works.
    """

    FLOAT_FIELDS: ClassVar[tuple[str, ...]] = (
        "total_market_value",
        "cash",
        "positions_value",
        "leverage",
        "current_drawdown",
        "peak_value",
    )
    BAD_VALUES: ClassVar[tuple[Any, ...]] = (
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
    FINITE_VALUES: ClassVar[tuple[tuple[Any, float], ...]] = (
        (100, 100.0),
        (150.0, 150.0),
        (np.float64(2.5), 2.5),
        (np.int64(7), 7.0),
        (Fraction(3, 2), 1.5),
        (-0.5, -0.5),
    )
    BAD_ATTRIBUTION_VALUES: ClassVar[tuple[Any, ...]] = (
        Decimal(5),
        123,
        1.5,
        "x",
        True,
        float("nan"),
        b"x",
        {1},
        [1],
        [{"a": 1}],
        {"confidence": 0.9},
        ({"a": 1},),
    )
    NON_MAPPING_RESULTS: ClassVar[tuple[Any, ...]] = (
        Decimal(5),
        [{"a": 1}],
        "x",
        123,
        None,
        True,
        1.5,
    )

    @staticmethod
    def _make() -> PortfolioRisk:
        return PortfolioRisk(
            total_market_value=100000.0,
            cash=50000.0,
            positions_value=50000.0,
            leverage=1.5,
            current_drawdown=-0.1,
            peak_value=110000.0,
        )

    @staticmethod
    def _constructed_expected() -> dict[str, Any]:
        """Expected dict for a freshly constructed portfolio risk."""
        return {
            "total_market_value": 100000.0,
            "cash": 50000.0,
            "positions_value": 50000.0,
            "leverage": 1.5,
            "current_drawdown": -0.1,
            "peak_value": 110000.0,
        }

    @pytest.mark.parametrize("field", FLOAT_FIELDS)
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_float_field_unusable_serializes_zero(self, field: str, bad: Any) -> None:
        """A mutated unusable float field serializes as plain ``0.0``."""
        pr = self._make()
        setattr(pr, field, bad)
        data = pr.to_dict()
        assert getattr(pr, field) is bad
        assert data[field] == 0.0
        assert type(data[field]) is float
        expected = self._constructed_expected()
        expected[field] = 0.0
        assert data == expected
        json.dumps(data)

    @pytest.mark.parametrize("field", FLOAT_FIELDS)
    @pytest.mark.parametrize("mutated,expected_value", FINITE_VALUES)
    def test_float_field_finite_serializes_plain_float(
        self, field: str, mutated: Any, expected_value: float
    ) -> None:
        """A finite mutated float field serializes as a plain ``float``."""
        pr = self._make()
        setattr(pr, field, mutated)
        data = pr.to_dict()
        assert getattr(pr, field) is mutated
        assert data[field] == expected_value
        assert type(data[field]) is float
        expected = self._constructed_expected()
        expected[field] = expected_value
        assert data == expected
        json.dumps(data)

    @pytest.mark.parametrize("field", FLOAT_FIELDS)
    def test_deleted_float_field_serializes_zero(self, field: str) -> None:
        """A deleted float attribute falls back to the class default ``0.0``."""
        pr = self._make()
        delattr(pr, field)
        data = pr.to_dict()
        assert field not in vars(pr)
        expected = self._constructed_expected()
        expected[field] = 0.0
        assert data == expected
        json.dumps(data)

    def test_numeric_string_not_parsed_at_serialization(self) -> None:
        """Strict ``to_dict`` never parses numeric strings (unlike ``from_dict``)."""
        pr = self._make()
        pr.cash = "50000.0"  # type: ignore[assignment]
        data = pr.to_dict()
        assert data["cash"] == 0.0
        assert type(data["cash"]) is float
        assert pr.cash == "50000.0"
        # The lenient from_dict path still parses the same string.
        assert PortfolioRisk.from_dict({"cash": "50000.0"}).cash == 50000.0

    @pytest.mark.parametrize("bad", BAD_ATTRIBUTION_VALUES)
    def test_unusable_attribution_omitted(self, bad: Any) -> None:
        """A mutated unusable ``risk_attribution`` serializes as absent."""
        pr = self._make()
        field = "risk_attribution"
        setattr(pr, field, bad)
        data = pr.to_dict()
        assert getattr(pr, field) is bad
        assert "risk_attribution" not in data
        assert data == self._constructed_expected()
        json.dumps(data)

    def test_bare_object_attribution_omitted(self) -> None:
        """A bare ``object()`` attribution is omitted, not raw."""
        pr = self._make()
        sentinel = object()
        pr.risk_attribution = sentinel  # type: ignore[assignment]
        data = pr.to_dict()
        assert pr.risk_attribution is sentinel
        assert "risk_attribution" not in data
        assert data == self._constructed_expected()
        json.dumps(data)

    def test_none_and_deleted_attribution_omitted(self) -> None:
        """``None`` and a deleted attribution attribute stay absent."""
        pr = self._make()
        assert "risk_attribution" not in pr.to_dict()
        delattr(pr, "risk_attribution")
        data = pr.to_dict()
        assert "risk_attribution" not in vars(pr)
        assert "risk_attribution" not in data
        assert data == self._constructed_expected()
        json.dumps(data)

    def test_raising_to_dict_omitted(self) -> None:
        """A ``to_dict()`` that raises omits the key instead of leaking."""

        class BadAttribution:
            def to_dict(self) -> dict[str, Any]:
                raise RuntimeError("boom")

        pr = self._make()
        bad = BadAttribution()
        pr.risk_attribution = bad  # type: ignore[assignment]
        data = pr.to_dict()
        assert pr.risk_attribution is bad
        assert "risk_attribution" not in data
        assert data == self._constructed_expected()
        json.dumps(data)

    def test_non_callable_to_dict_omitted(self) -> None:
        """A non-callable ``to_dict`` attribute omits the key."""

        class NonCallableAttribution:
            to_dict = 123

        pr = self._make()
        bad = NonCallableAttribution()
        pr.risk_attribution = bad  # type: ignore[assignment]
        data = pr.to_dict()
        assert pr.risk_attribution is bad
        assert "risk_attribution" not in data
        assert data == self._constructed_expected()
        json.dumps(data)

    @pytest.mark.parametrize("returned", NON_MAPPING_RESULTS)
    def test_non_mapping_to_dict_result_omitted(self, returned: Any) -> None:
        """A ``to_dict()`` returning a non-mapping omits the key."""

        class WeirdAttribution:
            def to_dict(self) -> object:
                return returned

        pr = self._make()
        pr.risk_attribution = WeirdAttribution()  # type: ignore[assignment]
        data = pr.to_dict()
        assert "risk_attribution" not in data
        assert data == self._constructed_expected()
        json.dumps(data)

    def test_mapping_with_bad_leaves_sanitized(self) -> None:
        """A mapping result is recursively sanitized, ints preserved."""

        class MixedAttribution:
            def to_dict(self) -> dict[str, Any]:
                return {
                    "bad_decimal": Decimal(5),
                    "bad_object": object(),
                    "bad_bytes": b"x",
                    "bad_set": {1},
                    "non_finite": float("nan"),
                    "oversized_fraction": Fraction(10**400, 1),
                    "count": 5,
                    "np_count": np.int64(7),
                    "ratio": Fraction(3, 2),
                    "np_ratio": np.float64(2.5),
                    "flag": True,
                    "np_flag": np.bool_(True),
                    "nothing": None,
                    "label": "bull",
                    "pair": (1, "a"),
                    "nested": {"amount": Decimal(5), "n": 2},
                }

        pr = self._make()
        attribution = MixedAttribution()
        pr.risk_attribution = attribution  # type: ignore[assignment]
        data = pr.to_dict()
        assert pr.risk_attribution is attribution
        assert data["risk_attribution"] == {
            "bad_decimal": None,
            "bad_object": None,
            "bad_bytes": None,
            "bad_set": None,
            "non_finite": 0.0,
            "oversized_fraction": 0.0,
            "count": 5,
            "np_count": 7,
            "ratio": 1.5,
            "np_ratio": 2.5,
            "flag": True,
            "np_flag": True,
            "nothing": None,
            "label": "bull",
            "pair": [1, "a"],
            "nested": {"amount": None, "n": 2},
        }
        nested = data["risk_attribution"]
        assert type(nested["count"]) is int
        assert type(nested["np_count"]) is int
        assert type(nested["ratio"]) is float
        assert type(nested["np_ratio"]) is float
        assert type(nested["flag"]) is bool
        json.dumps(data)

    def test_non_str_keys_and_collision(self) -> None:
        """Non-``str`` mapping keys serialize via ``str(k)``, last-wins."""

        class KeyedAttribution:
            def to_dict(self) -> dict[Any, Any]:
                return {123: 0.5, "123": 0.6, True: 1}

        pr = self._make()
        pr.risk_attribution = KeyedAttribution()  # type: ignore[assignment]
        data = pr.to_dict()
        assert data["risk_attribution"] == {"123": 0.6, "True": 1}
        json.dumps(data)

    def test_cycle_sanitized_to_none_at_revisit(self) -> None:
        """A self-referential mapping breaks the cycle with ``None``."""

        class CyclicAttribution:
            def to_dict(self) -> dict[str, Any]:
                raw: dict[str, Any] = {"name": "loop"}
                raw["self"] = raw
                return raw

        pr = self._make()
        pr.risk_attribution = CyclicAttribution()  # type: ignore[assignment]
        data = pr.to_dict()
        assert data["risk_attribution"] == {"name": "loop", "self": None}
        json.dumps(data)

    def test_shared_submapping_serializes_fully_twice(self) -> None:
        """Shared (non-cyclic) submappings are not mistaken for cycles."""

        class SharedAttribution:
            def to_dict(self) -> dict[str, Any]:
                shared = {"n": 1}
                return {"a": shared, "b": shared}

        pr = self._make()
        pr.risk_attribution = SharedAttribution()  # type: ignore[assignment]
        data = pr.to_dict()
        assert data["risk_attribution"] == {"a": {"n": 1}, "b": {"n": 1}}
        json.dumps(data)

    def test_real_attribution_byte_identical(self) -> None:
        """A real attribution serializes exactly as its own ``to_dict``."""
        pr = self._make()
        attribution = RiskAttribution(
            confidence=0.9,
            portfolio_var=-0.02,
            weights=pd.Series([0.5, 0.5], index=["AAPL", "MSFT"]),
        )
        pr.risk_attribution = attribution
        data = pr.to_dict()
        assert pr.risk_attribution is attribution
        assert data["risk_attribution"] == attribution.to_dict()
        expected = self._constructed_expected()
        expected["risk_attribution"] = attribution.to_dict()
        assert data == expected
        json.dumps(data)

    def test_mutated_real_attribution_serializes_sanitized(self) -> None:
        """A mutated real attribution emits its own sanitized dict."""
        pr = self._make()
        attribution = RiskAttribution(portfolio_var=0.03)
        attribution.portfolio_var = Decimal(5)  # type: ignore[assignment]
        pr.risk_attribution = attribution
        data = pr.to_dict()
        assert attribution.portfolio_var == Decimal(5)
        assert data["risk_attribution"] == attribution.to_dict()
        assert data["risk_attribution"]["portfolio_var"] == 0.0
        json.dumps(data)

    def test_constructed_state_byte_identical(self) -> None:
        """A constructed portfolio risk serializes to the expected dict."""
        assert self._make().to_dict() == self._constructed_expected()
        pr = self._make()
        pr.risk_attribution = RiskAttribution()
        expected = self._constructed_expected()
        expected["risk_attribution"] = RiskAttribution().to_dict()
        assert pr.to_dict() == expected

    def test_round_trip_constructed_no_attribution(self) -> None:
        """A constructed state without attribution round-trips exactly."""
        pr = self._make()
        data = pr.to_dict()
        restored = PortfolioRisk.from_dict(data)
        assert restored.to_dict() == data
        assert restored == pr

    def test_round_trip_with_real_attribution(self) -> None:
        """A constructed state with a real attribution round-trips."""
        pr = self._make()
        pr.risk_attribution = RiskAttribution(
            portfolio_var=-0.02,
            weights=pd.Series([0.5], index=["AAPL"]),
        )
        data = pr.to_dict()
        restored = PortfolioRisk.from_dict(data)
        assert restored.to_dict() == data

    def test_omitted_attribution_round_trip_idempotent(self) -> None:
        """An omitted attribution stays omitted across a round-trip."""
        pr = self._make()
        field = "risk_attribution"
        setattr(pr, field, Decimal(5))
        data = pr.to_dict()
        assert "risk_attribution" not in data
        restored = PortfolioRisk.from_dict(data)
        assert restored.risk_attribution is None
        assert restored.to_dict() == data
        assert "risk_attribution" not in restored.to_dict()

    def test_all_bad_mutation_round_trip_idempotent(self) -> None:
        """All-bad mutations sanitize to defaults that round-trip exactly."""
        pr = self._make()
        for field in self.FLOAT_FIELDS:
            setattr(pr, field, Decimal(5))
        bad_attribution = Decimal(5)
        pr.risk_attribution = bad_attribution  # type: ignore[assignment]
        data = pr.to_dict()
        assert data == {field: 0.0 for field in self.FLOAT_FIELDS}
        assert pr.risk_attribution is bad_attribution
        json.dumps(data)
        restored = PortfolioRisk.from_dict(data)
        assert restored.to_dict() == data


class TestPortfolioRiskTotalValueCoercion:
    """The ``total_value`` property sanitizes a mutated ``total_market_value`` instead of leaking.

    ``PortfolioRisk.total_value`` reads ``total_market_value`` via
    ``getattr`` (so a deleted attribute falls back to the dataclass
    class default) and coerces it through the module's strict
    ``_plain``: a finite non-bool ``Real`` becomes a plain ``float``
    equal to the stored value (finite negatives preserved); bool/
    ``np.bool_``, ``Decimal``, ``str`` (numeric strings are never
    parsed), ``None``, list, non-finite, and oversized values become
    plain ``0.0``. The stored ``total_market_value`` is never mutated.
    """

    @pytest.mark.parametrize(
        "value",
        [
            "x",
            [1],
            None,
            True,
            False,
            np.bool_(True),
            Decimal(5),
            "1.5",
            float("nan"),
            float("inf"),
            float("-inf"),
            10**400,
        ],
    )
    def test_mutated_non_finite_or_non_real_returns_zero(self, value: object) -> None:
        pr = PortfolioRisk(total_market_value=100000.0, cash=50000.0, positions_value=50000.0)
        pr.total_market_value = value  # type: ignore[assignment]
        assert pr.total_value == 0.0
        assert type(pr.total_value) is float
        # Stored value is never mutated or coerced in place.
        assert pr.total_market_value is value

    @pytest.mark.parametrize(
        "value,expected",
        [
            (250.0, 250.0),
            (-25.0, -25.0),
            (0, 0.0),
            (100, 100.0),
            (np.float64(2.5), 2.5),
            (np.int64(7), 7.0),
            (Fraction(5, 2), 2.5),
        ],
    )
    def test_finite_value_passes_through_as_plain_float(
        self, value: object, expected: float
    ) -> None:
        pr = PortfolioRisk(total_market_value=100000.0, cash=50000.0, positions_value=50000.0)
        pr.total_market_value = value  # type: ignore[assignment]
        assert pr.total_value == expected
        assert type(pr.total_value) is float

    def test_deleted_total_market_value_returns_zero(self) -> None:
        pr = PortfolioRisk(total_market_value=100000.0, cash=50000.0, positions_value=50000.0)
        del pr.total_market_value
        assert pr.total_value == 0.0
        assert type(pr.total_value) is float


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
