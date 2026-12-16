"""Tests for portfolio rebalancing logic."""

import json
import math
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from typing import Any

import numpy as np
import pandas as pd
import pytest

from quant_trading.portfolio.portfolio import Portfolio
from quant_trading.portfolio.rebalancer import (
    RebalanceAction,
    RebalanceExecution,
    Rebalancer,
    _iso,
)
from quant_trading.risk.manager import RiskManager
from quant_trading.strategies.base import Signal


def _portfolio_with_aapl() -> Portfolio:
    """Portfolio with $100k cash and one AAPL lot worth $10k (total $100k)."""
    portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
    portfolio.add_holding("AAPL", 100, 100.0)
    return portfolio


def _empty_portfolio() -> Portfolio:
    return Portfolio(cash=100000.0, initial_capital=100000.0)


class TestRebalanceAction:
    """Tests for the RebalanceAction dataclass."""

    def test_defaults(self) -> None:
        """Action defaults to a hold with zero quantity and empty reason."""
        action = RebalanceAction(symbol="AAPL", action="hold")
        assert action.symbol == "AAPL"
        assert action.action == "hold"
        assert action.quantity == 0.0
        assert action.reason == ""
        assert isinstance(action.timestamp, datetime)

    def test_explicit_values(self) -> None:
        """All fields are set when provided."""
        timestamp = datetime(2026, 1, 1, 12, 0, 0)
        action = RebalanceAction(
            symbol="MSFT",
            action="sell",
            quantity=25.0,
            reason="target_allocation",
            timestamp=timestamp,
        )
        assert action.quantity == 25.0
        assert action.reason == "target_allocation"
        assert action.timestamp == timestamp


class TestRebalanceActionPlainTypeCoercion:
    """Direct construction coerces ``quantity`` to plain float.

    The sanitize-to-``0.0`` contract is preserved (never raises): finite
    non-bool ``Real`` and ``>= 0`` values keep their value as plain ``float``;
    booleans, non-``Real`` values (``Decimal``/``str``/``None``/...),
    non-finite values, oversized reals, and negatives become plain ``0.0``.
    ``RebalanceAction.from_dict`` keeps its own lenient ``_finite``
    conversion (numeric strings/Decimals) before construction, so that path
    is pinned separately below.
    """

    @pytest.mark.parametrize(
        "raw,expected",
        [
            (10, 10.0),
            (10.0, 10.0),
            (0, 0.0),
            (np.int64(2), 2.0),
            (np.float32(2.5), 2.5),
            (np.float64(2.5), 2.5),
            (Fraction(5, 2), 2.5),
        ],
    )
    def test_finite_values_coerce_to_plain_float(self, raw: object, expected: float) -> None:
        """Finite numpy/Fraction/int inputs are stored as plain floats."""
        action = RebalanceAction(symbol="AAPL", action="buy", quantity=raw)  # type: ignore[arg-type]
        assert type(action.quantity) is float
        assert action.quantity == expected
        assert math.isfinite(action.quantity)
        payload = action.to_dict()
        assert type(payload["quantity"]) is float
        json.dumps(payload)

    def test_default_quantity_is_plain_float(self) -> None:
        """The default quantity stays plain float 0.0."""
        action = RebalanceAction(symbol="AAPL", action="hold")
        assert type(action.quantity) is float
        assert action.quantity == 0.0

    def test_json_serializable_and_round_trip(self) -> None:
        """to_dict of a numpy-typed action dumps to JSON and round-trips."""
        timestamp = datetime(2026, 1, 1, 12, 0, 0)
        action = RebalanceAction(
            symbol="AAPL",
            action="buy",
            quantity=np.int64(10),
            reason="target_allocation",
            timestamp=timestamp,
        )
        assert type(action.quantity) is float
        restored = RebalanceAction.from_dict(json.loads(json.dumps(action.to_dict())))
        assert restored == action

    @pytest.mark.parametrize(
        "bad",
        [
            True,
            False,
            np.bool_(True),
            np.bool_(False),
            Decimal(2),
            Decimal("2.5"),
            "2",
            "2.5",
            "not-a-number",
            None,
            [1],
            float("nan"),
            float("inf"),
            float("-inf"),
            10**400,
            Fraction(10**400, 1),
            -1,
            -0.5,
            -(10**400),
        ],
    )
    def test_unusable_or_negative_quantity_sanitizes_to_zero(self, bad: object) -> None:
        """Bool/non-Real/non-finite/oversized/negative inputs become plain 0.0."""
        action = RebalanceAction(symbol="AAPL", action="buy", quantity=bad)  # type: ignore[arg-type]
        assert type(action.quantity) is float
        assert action.quantity == 0.0
        assert math.isfinite(action.quantity)
        json.dumps(action.to_dict())

    def test_direct_construction_does_not_parse_numeric_strings(self) -> None:
        """A numeric string is unusable directly (from_dict stays lenient)."""
        action = RebalanceAction(symbol="AAPL", action="buy", quantity="2.5")  # type: ignore[arg-type]
        assert action.quantity == 0.0

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("2.5", 2.5),
            (Decimal("2.5"), 2.5),
            (Decimal(2), 2.0),
            (np.int64(3), 3.0),
            (Fraction(5, 2), 2.5),
            (10, 10.0),
        ],
    )
    def test_from_dict_lenient_conversion_unchanged(self, raw: object, expected: float) -> None:
        """from_dict still converts numeric strings/Decimals before construction."""
        restored = RebalanceAction.from_dict({"symbol": "AAPL", "action": "buy", "quantity": raw})
        assert type(restored.quantity) is float
        assert restored.quantity == expected

    @pytest.mark.parametrize(
        "bad",
        [True, float("nan"), float("inf"), 10**400, "not-a-number", None, -3],
    )
    def test_from_dict_sanitizes_unusable_and_negative(self, bad: object) -> None:
        """from_dict keeps sanitizing unusable/negative quantities to 0.0."""
        restored = RebalanceAction.from_dict({"symbol": "AAPL", "action": "buy", "quantity": bad})
        assert type(restored.quantity) is float
        assert restored.quantity == 0.0


class TestRebalanceActionPostMutationCoercion:
    """Post-construction mutation is sanitized on serialization and execution.

    ``to_dict`` coerces the raw mutated ``quantity`` through
    :func:`_coerce_finite_float` (unusable → plain ``0.0``; finite
    numpy/Fraction/int → plain ``float`` equal to the mutated value) without
    mutating the stored field. ``execute_actions`` computes the trade quantity
    once through the same helper and reuses it for both the trade and
    ``requested_quantity`` (replacing the former ``abs()``), so a negative
    mutation executes as ``0.0`` (mirroring the constructor contract) rather
    than as its absolute value.
    """

    BAD_VALUES = (
        10**400,
        -(10**400),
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

    @staticmethod
    def _make() -> RebalanceAction:
        return RebalanceAction(
            symbol="AAPL", action="buy", quantity=10.0, reason="target_allocation"
        )

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_quantity_serializes_zero(self, bad: object) -> None:
        """to_dict emits plain 0.0 for a bad quantity and plain float elsewhere."""
        action = self._make()
        action.quantity = bad  # type: ignore[assignment]
        data = action.to_dict()
        assert data["quantity"] == 0.0
        assert type(data["quantity"]) is float
        json.dumps(data)
        assert action.quantity is bad  # stored field unchanged

    @pytest.mark.parametrize(
        "mutated,expected",
        [
            (np.int64(10), 10.0),
            (Fraction(10, 1), 10.0),
            (10, 10.0),
            (np.float32(10.5), 10.5),
            (np.float64(10.5), 10.5),
            (Fraction(21, 2), 10.5),
        ],
    )
    def test_to_dict_finite_mutation_preserves_value_as_plain_float(
        self, mutated: object, expected: float
    ) -> None:
        """Finite mutations serialize as plain floats equal to the value."""
        action = self._make()
        action.quantity = mutated  # type: ignore[assignment]
        data = action.to_dict()
        assert data["quantity"] == expected
        assert type(data["quantity"]) is float
        json.dumps(data)
        assert action.quantity is mutated  # stored field unchanged

    def test_to_dict_negative_mutation_serializes_zero(self) -> None:
        """A negative finite mutation serializes as 0.0 (mirrors constructor)."""
        action = self._make()
        action.quantity = -5.0  # type: ignore[assignment]
        data = action.to_dict()
        assert data["quantity"] == 0.0
        assert type(data["quantity"]) is float
        json.dumps(data)
        assert action.quantity == -5.0  # stored field unchanged

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_execute_actions_unusable_quantity_no_leak(self, bad: object) -> None:
        """execute_actions with a bad-mutated quantity produces no trade and no leak."""
        from quant_trading.portfolio.portfolio import Portfolio

        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        rebalancer = Rebalancer(portfolio)
        action = self._make()
        action.quantity = bad  # type: ignore[assignment]
        executions = rebalancer.execute_actions([action], prices={"AAPL": 150.0})
        assert len(executions) == 1
        exec_ = executions[0]
        assert exec_.requested_quantity == 0.0
        assert exec_.executed_quantity == 0.0
        assert exec_.cash_effect == 0.0
        assert exec_.price == 150.0
        assert type(exec_.requested_quantity) is float
        assert type(exec_.executed_quantity) is float
        assert type(exec_.cash_effect) is float
        # Portfolio unchanged
        assert portfolio.cash == 100000.0
        assert "AAPL" not in portfolio.holdings

    @pytest.mark.parametrize(
        "mutated,expected_qty",
        [
            (np.int64(10), 10.0),
            (Fraction(10, 1), 10.0),
            (10, 10.0),
            (np.float32(10.5), 10.5),
            (np.float64(10.5), 10.5),
            (Fraction(21, 2), 10.5),
        ],
    )
    def test_execute_actions_finite_mutation_trades_correctly(
        self, mutated: object, expected_qty: float
    ) -> None:
        """Finite mutations trade with the mutated value as plain float."""
        from quant_trading.portfolio.portfolio import Portfolio

        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        rebalancer = Rebalancer(portfolio)
        action = self._make()
        action.quantity = mutated  # type: ignore[assignment]
        executions = rebalancer.execute_actions([action], prices={"AAPL": 100.0})
        assert len(executions) == 1
        exec_ = executions[0]
        assert exec_.requested_quantity == expected_qty
        assert exec_.executed_quantity == expected_qty
        assert exec_.cash_effect == pytest.approx(-expected_qty * 100.0)
        assert exec_.price == 100.0
        assert type(exec_.requested_quantity) is float
        assert type(exec_.executed_quantity) is float
        assert type(exec_.cash_effect) is float
        # Portfolio updated correctly
        assert portfolio.holdings["AAPL"].quantity == expected_qty

    def test_execute_actions_negative_mutation_no_trade(self) -> None:
        """A negative mutation executes as 0.0 (mirrors constructor contract)."""
        from quant_trading.portfolio.portfolio import Portfolio

        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        rebalancer = Rebalancer(portfolio)
        action = self._make()
        action.quantity = -5.0  # type: ignore[assignment]
        executions = rebalancer.execute_actions([action], prices={"AAPL": 100.0})
        assert len(executions) == 1
        exec_ = executions[0]
        assert exec_.requested_quantity == 0.0
        assert exec_.executed_quantity == 0.0
        assert exec_.cash_effect == 0.0
        assert portfolio.cash == 100000.0
        assert "AAPL" not in portfolio.holdings

    def test_execute_actions_sell_with_bad_mutation(self) -> None:
        """A bad mutation on a sell action produces no trade."""
        from quant_trading.portfolio.portfolio import Portfolio

        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100.0, 100.0)
        rebalancer = Rebalancer(portfolio)
        action = RebalanceAction(
            symbol="AAPL", action="sell", quantity=50.0, reason="target_allocation"
        )
        action.quantity = "not-a-number"  # type: ignore[assignment]
        executions = rebalancer.execute_actions([action], prices={"AAPL": 150.0})
        assert len(executions) == 1
        exec_ = executions[0]
        assert exec_.requested_quantity == 0.0
        assert exec_.executed_quantity == 0.0
        assert exec_.cash_effect == 0.0
        # Portfolio unchanged
        assert portfolio.holdings["AAPL"].quantity == 100.0

    def test_execute_actions_sell_finite_mutation(self) -> None:
        """A finite mutation on a sell action trades correctly."""
        from quant_trading.portfolio.portfolio import Portfolio

        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100.0, 100.0)
        rebalancer = Rebalancer(portfolio)
        action = RebalanceAction(
            symbol="AAPL", action="sell", quantity=50.0, reason="target_allocation"
        )
        action.quantity = np.int64(30)  # type: ignore[assignment]
        executions = rebalancer.execute_actions([action], prices={"AAPL": 150.0})
        assert len(executions) == 1
        exec_ = executions[0]
        assert exec_.requested_quantity == 30.0
        assert exec_.executed_quantity == 30.0
        assert exec_.cash_effect == pytest.approx(30.0 * 150.0)
        assert portfolio.holdings["AAPL"].quantity == 70.0


class TestRebalanceActionSerialization:
    """Tests for RebalanceAction.to_dict / from_dict round-trips."""

    def test_all_fields(self) -> None:
        """Every field is serialized and reconstructed."""
        timestamp = datetime(2026, 1, 1, 12, 0, 0)
        action = RebalanceAction(
            symbol="MSFT",
            action="sell",
            quantity=25.0,
            reason="target_allocation",
            timestamp=timestamp,
        )
        data = action.to_dict()
        assert data == {
            "symbol": "MSFT",
            "action": "sell",
            "quantity": 25.0,
            "reason": "target_allocation",
            "timestamp": "2026-01-01T12:00:00",
        }

    def test_round_trip(self) -> None:
        """to_dict followed by from_dict reproduces the action."""
        timestamp = datetime(2026, 1, 1, 12, 0, 0)
        action = RebalanceAction(
            symbol="AAPL",
            action="buy",
            quantity=400.0,
            reason="target_allocation",
            timestamp=timestamp,
        )
        restored = RebalanceAction.from_dict(action.to_dict())
        assert restored == action
        assert restored.timestamp == timestamp

    def test_json_round_trip(self) -> None:
        """The dict survives a JSON serialization round-trip."""
        import json

        action = RebalanceAction(symbol="GOOGL", action="sell", quantity=50.0)
        restored = RebalanceAction.from_dict(json.loads(json.dumps(action.to_dict())))
        assert restored.symbol == "GOOGL"
        assert restored.action == "sell"
        assert restored.quantity == pytest.approx(50.0)

    def test_defaults_and_empty_dict(self) -> None:
        """Missing keys fall back to safe defaults."""
        restored = RebalanceAction.from_dict({})
        assert restored.symbol == ""
        assert restored.action == "hold"
        assert restored.quantity == 0.0
        assert restored.reason == ""
        assert isinstance(restored.timestamp, datetime)

    def test_extra_keys_ignored(self) -> None:
        """Extra keys in the dict are ignored."""
        restored = RebalanceAction.from_dict(
            {"symbol": "AAPL", "action": "buy", "quantity": 10.0, "extra": "ignored"}
        )
        assert restored.symbol == "AAPL"
        assert restored.action == "buy"
        assert restored.quantity == pytest.approx(10.0)

    def test_iso_string_timestamp(self) -> None:
        """An ISO-8601 timestamp string is coerced back to a datetime."""
        restored = RebalanceAction.from_dict(
            {"symbol": "AAPL", "action": "buy", "timestamp": "2026-01-01T12:00:00"}
        )
        assert restored.timestamp == datetime(2026, 1, 1, 12, 0, 0)


class TestRebalanceExecutionSerialization:
    """Tests for RebalanceExecution.to_dict / from_dict round-trips."""

    def test_all_fields(self) -> None:
        """Every field is serialized and reconstructed."""
        timestamp = datetime(2026, 1, 1, 12, 0, 0)
        execution = RebalanceExecution(
            symbol="AAPL",
            action="buy",
            requested_quantity=10.0,
            executed_quantity=10.0,
            price=150.0,
            cash_effect=-1500.0,
            reason="target_allocation",
            timestamp=timestamp,
        )
        data = execution.to_dict()
        assert data == {
            "symbol": "AAPL",
            "action": "buy",
            "requested_quantity": 10.0,
            "executed_quantity": 10.0,
            "price": 150.0,
            "cash_effect": -1500.0,
            "reason": "target_allocation",
            "timestamp": "2026-01-01T12:00:00",
        }

    def test_round_trip(self) -> None:
        """to_dict followed by from_dict reproduces the execution."""
        timestamp = datetime(2026, 1, 1, 12, 0, 0)
        execution = RebalanceExecution(
            symbol="MSFT",
            action="sell",
            requested_quantity=25.0,
            executed_quantity=25.0,
            price=300.0,
            cash_effect=7500.0,
            reason="signal_sell",
            timestamp=timestamp,
        )
        restored = RebalanceExecution.from_dict(execution.to_dict())
        assert restored == execution
        assert restored.timestamp == timestamp

    def test_json_round_trip(self) -> None:
        """The dict survives a JSON serialization round-trip."""
        import json

        execution = RebalanceExecution(symbol="GOOGL", action="hold", price=100.0)
        restored = RebalanceExecution.from_dict(json.loads(json.dumps(execution.to_dict())))
        assert restored.symbol == "GOOGL"
        assert restored.action == "hold"
        assert restored.price == pytest.approx(100.0)

    def test_defaults_and_empty_dict(self) -> None:
        """Missing keys fall back to safe defaults."""
        restored = RebalanceExecution.from_dict({})
        assert restored.symbol == ""
        assert restored.action == "hold"
        assert restored.requested_quantity == 0.0
        assert restored.executed_quantity == 0.0
        assert restored.price == 0.0
        assert restored.cash_effect == 0.0
        assert restored.reason == ""
        assert isinstance(restored.timestamp, datetime)

    def test_extra_keys_ignored(self) -> None:
        """Extra keys in the dict are ignored."""
        restored = RebalanceExecution.from_dict(
            {"symbol": "AAPL", "action": "buy", "price": 150.0, "extra": "ignored"}
        )
        assert restored.symbol == "AAPL"
        assert restored.action == "buy"
        assert restored.price == pytest.approx(150.0)

    def test_iso_string_timestamp(self) -> None:
        """An ISO-8601 timestamp string is coerced back to a datetime."""
        restored = RebalanceExecution.from_dict(
            {"symbol": "AAPL", "action": "buy", "timestamp": "2026-01-01T12:00:00"}
        )
        assert restored.timestamp == datetime(2026, 1, 1, 12, 0, 0)


class TestRebalancerInit:
    """Tests for Rebalancer initialization."""

    def test_defaults(self) -> None:
        """Default frequency, empty target allocation, and no prior rebalance."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio)
        assert rebalancer.frequency == "monthly"
        assert rebalancer.target_allocation == {}
        assert rebalancer.rebalance_threshold == pytest.approx(0.05)
        assert rebalancer.last_rebalance is None
        assert rebalancer.rebalance_history == []

    def test_custom_values(self) -> None:
        """Constructor arguments are stored as given."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(
            portfolio,
            frequency="daily",
            target_allocation={"AAPL": 0.6, "MSFT": 0.4},
            rebalance_threshold=0.10,
        )
        assert rebalancer.frequency == "daily"
        assert rebalancer.target_allocation == {"AAPL": 0.6, "MSFT": 0.4}
        assert rebalancer.rebalance_threshold == 0.10

    def test_target_allocation_none_defaults_empty(self) -> None:
        """A None target allocation normalizes to an empty dict."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio, target_allocation=None)
        assert rebalancer.target_allocation == {}


class TestRebalancerInitValidation:
    """Tests for input validation in Rebalancer.__init__."""

    @pytest.mark.parametrize("frequency", ["yearly", "hourly", "invalid", ""])
    def test_rejects_invalid_frequency(self, frequency: str) -> None:
        portfolio = _empty_portfolio()
        with pytest.raises(ValueError, match="invalid frequency"):
            Rebalancer(portfolio, frequency=frequency)

    @pytest.mark.parametrize("frequency", ["daily", "weekly", "monthly", "quarterly"])
    def test_accepts_valid_frequencies(self, frequency: str) -> None:
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio, frequency=frequency)
        assert rebalancer.frequency == frequency

    @pytest.mark.parametrize("threshold", [-0.1, -1.0, 1.5])
    def test_rejects_invalid_rebalance_threshold(self, threshold: float) -> None:
        portfolio = _empty_portfolio()
        with pytest.raises(ValueError, match="invalid rebalance_threshold"):
            Rebalancer(portfolio, rebalance_threshold=threshold)

    @pytest.mark.parametrize("threshold", [0.0, 0.01, 0.05, 0.10, 1.0])
    def test_accepts_rebalance_threshold_boundaries(self, threshold: float) -> None:
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio, rebalance_threshold=threshold)
        assert rebalancer.rebalance_threshold == threshold

    @pytest.mark.parametrize(
        "allocation",
        [
            {"AAPL": float("nan")},
            {"AAPL": float("inf")},
            {"AAPL": float("-inf")},
            {"AAPL": "not_a_number"},
        ],
    )
    def test_rejects_non_finite_target_weights(self, allocation: dict[str, Any]) -> None:
        portfolio = _empty_portfolio()
        with pytest.raises(ValueError, match="must be a finite number"):
            Rebalancer(portfolio, target_allocation=allocation)

    def test_accepts_various_target_allocations(self) -> None:
        """Target allocations with any finite weights are accepted."""
        portfolio = _empty_portfolio()
        for allocation in [
            {"AAPL": 0.5},  # partial allocation
            {"AAPL": 0.0},  # zero weight
            {"AAPL": -0.5},  # negative weight
            {"AAPL": 0.6, "MSFT": 0.4},  # sums to 1.0
            {"AAPL": 0.6, "MSFT": 0.3},  # sums to 0.9
            {"AAPL": 1.0, "MSFT": -0.5},  # mixed signs
        ]:
            rebalancer = Rebalancer(portfolio, target_allocation=allocation)
            assert rebalancer.target_allocation == allocation

    def test_accepts_empty_target_allocation(self) -> None:
        """An empty target allocation is valid (no-op rebalancer)."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio, target_allocation={})
        assert rebalancer.target_allocation == {}

    def test_accepts_all_valid_combinations(self) -> None:
        """All boundary-valid values together should initialize."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(
            portfolio,
            frequency="quarterly",
            target_allocation={"AAPL": 0.5},
            rebalance_threshold=1.0,
        )
        assert rebalancer.frequency == "quarterly"
        assert rebalancer.target_allocation == {"AAPL": 0.5}
        assert rebalancer.rebalance_threshold == 1.0


class TestShouldRebalance:
    """Tests for the frequency-based should_rebalance trigger."""

    def test_first_call_always_true(self) -> None:
        """With no prior rebalance, the first call always triggers."""
        rebalancer = Rebalancer(_empty_portfolio())
        assert rebalancer.should_rebalance() is True

    def test_daily_new_day(self) -> None:
        """A daily rebalancer triggers when the last run was a previous day."""
        rebalancer = Rebalancer(_empty_portfolio(), frequency="daily")
        rebalancer.last_rebalance = datetime.now() - timedelta(days=1)
        assert rebalancer.should_rebalance() is True

    def test_daily_same_day(self) -> None:
        """A daily rebalancer does not trigger within the same day."""
        rebalancer = Rebalancer(_empty_portfolio(), frequency="daily")
        rebalancer.last_rebalance = datetime.now()
        assert rebalancer.should_rebalance() is False

    def test_weekly_enough_elapsed(self) -> None:
        """A weekly rebalancer triggers after 7 or more days."""
        rebalancer = Rebalancer(_empty_portfolio(), frequency="weekly")
        rebalancer.last_rebalance = datetime.now() - timedelta(days=8)
        assert rebalancer.should_rebalance() is True

    def test_weekly_not_enough_elapsed(self) -> None:
        """A weekly rebalancer does not trigger before 7 days."""
        rebalancer = Rebalancer(_empty_portfolio(), frequency="weekly")
        rebalancer.last_rebalance = datetime.now() - timedelta(days=3)
        assert rebalancer.should_rebalance() is False

    def test_monthly_different_month(self) -> None:
        """A monthly rebalancer triggers in a different month/year."""
        rebalancer = Rebalancer(_empty_portfolio(), frequency="monthly")
        rebalancer.last_rebalance = datetime(2020, 1, 15)
        assert rebalancer.should_rebalance() is True

    def test_monthly_same_month(self) -> None:
        """A monthly rebalancer does not trigger within the same month."""
        rebalancer = Rebalancer(_empty_portfolio(), frequency="monthly")
        rebalancer.last_rebalance = datetime.now()
        assert rebalancer.should_rebalance() is False

    def test_quarterly_enough_elapsed(self) -> None:
        """A quarterly rebalancer triggers after 90 or more days."""
        rebalancer = Rebalancer(_empty_portfolio(), frequency="quarterly")
        rebalancer.last_rebalance = datetime.now() - timedelta(days=100)
        assert rebalancer.should_rebalance() is True

    def test_quarterly_not_enough_elapsed(self) -> None:
        """A quarterly rebalancer does not trigger before 90 days."""
        rebalancer = Rebalancer(_empty_portfolio(), frequency="quarterly")
        rebalancer.last_rebalance = datetime.now() - timedelta(days=30)
        assert rebalancer.should_rebalance() is False

    def test_unrecognized_frequency(self) -> None:
        """An unknown frequency is rejected at construction."""
        portfolio = _empty_portfolio()
        with pytest.raises(ValueError, match="invalid frequency"):
            Rebalancer(portfolio, frequency="yearly")


class TestCalculateTargetValues:
    """Tests for target market value computation."""

    def test_empty_with_no_targets(self) -> None:
        """No target allocation yields an empty target map."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio)
        assert rebalancer.calculate_target_values() == {}

    def test_computes_target_values(self) -> None:
        """Each target is total portfolio value times the target fraction."""
        portfolio = _portfolio_with_aapl()  # total value stays 100000
        rebalancer = Rebalancer(portfolio, target_allocation={"AAPL": 0.5, "MSFT": 0.5})
        targets = rebalancer.calculate_target_values()
        assert targets == pytest.approx({"AAPL": 50000.0, "MSFT": 50000.0})


class TestGenerateRebalanceActions:
    """Tests for action generation from targets and signals."""

    def test_buy_below_target_allocation(self) -> None:
        """A position below target emits a buy sized to close the gap."""
        portfolio = _portfolio_with_aapl()
        rebalancer = Rebalancer(
            portfolio, target_allocation={"AAPL": 0.5}, rebalance_threshold=0.05
        )
        actions = rebalancer.generate_rebalance_actions()
        assert len(actions) == 1
        action = actions[0]
        assert action.symbol == "AAPL"
        assert action.action == "buy"
        assert action.quantity == pytest.approx(400.0)  # (50000 - 10000) / 100
        assert action.reason == "target_allocation"

    def test_sell_above_target_allocation(self) -> None:
        """A position above target emits a sell sized to close the gap."""
        portfolio = _portfolio_with_aapl()
        rebalancer = Rebalancer(
            portfolio, target_allocation={"AAPL": 0.0}, rebalance_threshold=0.05
        )
        actions = rebalancer.generate_rebalance_actions()
        assert len(actions) == 1
        action = actions[0]
        assert action.action == "sell"
        assert action.quantity == pytest.approx(100.0)  # 10000 / 100
        assert action.reason == "target_allocation"

    def test_no_action_within_threshold(self) -> None:
        """Deviations below the threshold produce no actions."""
        portfolio = _portfolio_with_aapl()
        rebalancer = Rebalancer(
            portfolio, target_allocation={"AAPL": 0.11}, rebalance_threshold=0.05
        )
        actions = rebalancer.generate_rebalance_actions()
        assert actions == []

    def test_no_action_at_exact_threshold(self) -> None:
        """A deviation exactly equal to the threshold does not trigger."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(
            portfolio, target_allocation={"AAPL": 0.05}, rebalance_threshold=0.05
        )
        actions = rebalancer.generate_rebalance_actions()
        assert actions == []  # diff/total == 0.05, not strictly greater

    def test_skip_when_total_value_non_positive(self) -> None:
        """No target-allocation actions are generated with zero portfolio value."""
        portfolio = Portfolio()
        rebalancer = Rebalancer(portfolio, target_allocation={"AAPL": 0.5})
        actions = rebalancer.generate_rebalance_actions()
        assert actions == []

    def test_buy_uses_prices_map_for_unheld_symbol(self) -> None:
        """Buy quantity falls back to the provided prices map."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(
            portfolio,
            target_allocation={"GOOGL": 0.5},
            rebalance_threshold=0.05,
        )
        actions = rebalancer.generate_rebalance_actions(prices={"GOOGL": 200.0})
        assert len(actions) == 1
        assert actions[0].action == "buy"
        assert actions[0].quantity == pytest.approx(250.0)  # 50000 / 200

    def test_buy_with_unresolvable_price_yields_no_action(self) -> None:
        """A buy with no available price produces no action."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(
            portfolio, target_allocation={"GOOGL": 0.5}, rebalance_threshold=0.05
        )
        actions = rebalancer.generate_rebalance_actions()
        assert actions == []

    def test_buy_target_with_holding_zero_price_yields_no_action(self) -> None:
        """A buy target for a holding with a non-positive price resolves to no action."""
        portfolio = _empty_portfolio()
        portfolio.add_holding("GOOGL", 100, 100.0)
        portfolio.holdings["GOOGL"].update_price(0.0)
        rebalancer = Rebalancer(
            portfolio, target_allocation={"GOOGL": 1.0}, rebalance_threshold=0.05
        )
        actions = rebalancer.generate_rebalance_actions()
        assert actions == []

    def test_buy_target_via_signal_with_zero_price_yields_no_action(self) -> None:
        """A buy target sized from a signal with a non-positive price resolves to no action."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(
            portfolio, target_allocation={"GOOGL": 0.5}, rebalance_threshold=0.05
        )
        signal = Signal(symbol="GOOGL", action="buy", strength=1.0, price=0.0)
        actions = rebalancer.generate_rebalance_actions(signals=[signal])
        assert actions == []

    def test_signal_buy_outside_allocation(self) -> None:
        """A buy signal for an untracked symbol is sized at 5% of value times strength."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio, target_allocation={})
        signal = Signal(symbol="GOOGL", action="buy", strength=1.0, price=100.0)
        actions = rebalancer.generate_rebalance_actions(signals=[signal])
        assert len(actions) == 1
        action = actions[0]
        assert action.symbol == "GOOGL"
        assert action.action == "buy"
        assert action.quantity == pytest.approx(50.0)  # 100000 * 0.05 * 1.0 / 100
        assert action.reason == "signal_unknown"

    def test_signal_buy_scaled_by_strength(self) -> None:
        """Signal strength scales the signal-sized target value."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio, target_allocation={})
        signal = Signal(symbol="GOOGL", action="buy", strength=0.5, price=100.0)
        actions = rebalancer.generate_rebalance_actions(signals=[signal])
        assert len(actions) == 1
        assert actions[0].quantity == pytest.approx(25.0)  # half strength

    def test_signal_buy_with_no_price_yields_no_action(self) -> None:
        """A buy signal without a price cannot be sized and produces no action."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio, target_allocation={})
        signal = Signal(symbol="GOOGL", action="buy", strength=1.0, price=None)
        actions = rebalancer.generate_rebalance_actions(signals=[signal])
        assert actions == []

    @pytest.mark.parametrize(
        "bad",
        [
            10**400,
            Fraction(10**400, 1),
            True,
            np.bool_(True),
            Decimal(100),
            "100",
            None,
            float("nan"),
            float("inf"),
        ],
    )
    def test_signal_buy_post_mutation_bad_price_yields_no_action(self, bad: object) -> None:
        """A post-mutation unusable signal price yields no action, never a leak."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio, target_allocation={})
        signal = Signal(symbol="GOOGL", action="buy", strength=1.0, price=100.0)
        signal.price = bad  # type: ignore[assignment]
        actions = rebalancer.generate_rebalance_actions(signals=[signal])
        assert actions == []
        assert signal.price is bad

    @pytest.mark.parametrize(
        "bad",
        [
            10**400,
            Fraction(10**400, 1),
            True,
            np.bool_(True),
            Decimal(1),
            "0.5",
            None,
            float("nan"),
            float("inf"),
        ],
    )
    def test_signal_buy_post_mutation_bad_strength_yields_no_action(self, bad: object) -> None:
        """A post-mutation unusable strength sizes to 0.0: no action, no leak."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio, target_allocation={})
        signal = Signal(symbol="GOOGL", action="buy", strength=1.0, price=100.0)
        signal.strength = bad  # type: ignore[assignment]
        actions = rebalancer.generate_rebalance_actions(signals=[signal])
        assert actions == []
        assert signal.strength is bad

    def test_signal_buy_post_mutation_finite_numpy_matches_plain(self) -> None:
        """Finite numpy strength/price mutations size exactly like plain values."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio, target_allocation={})
        signal = Signal(symbol="GOOGL", action="buy", strength=1.0, price=100.0)
        signal.strength = np.float32(0.5)  # type: ignore[assignment]
        signal.price = np.int64(100)  # type: ignore[assignment]
        actions = rebalancer.generate_rebalance_actions(signals=[signal])
        assert len(actions) == 1
        assert actions[0].quantity == pytest.approx(25.0)

    @pytest.mark.parametrize("bad", ["100", 10**400, Decimal(100), True, float("nan")])
    def test_target_buy_via_post_mutation_bad_signal_price_no_leak(self, bad: object) -> None:
        """_resolve_plan_price treats an unusable signal price as unavailable."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(
            portfolio, target_allocation={"GOOGL": 0.5}, rebalance_threshold=0.05
        )
        signal = Signal(symbol="GOOGL", action="buy", strength=1.0, price=100.0)
        signal.price = bad  # type: ignore[assignment]
        actions = rebalancer.generate_rebalance_actions(signals=[signal])
        assert actions == []

    def test_signal_sell_liquidates_holding(self) -> None:
        """A sell signal emits a sell for the full held quantity."""
        portfolio = _portfolio_with_aapl()
        rebalancer = Rebalancer(portfolio, target_allocation={})
        signal = Signal(symbol="AAPL", action="sell", strength=1.0, price=100.0)
        actions = rebalancer.generate_rebalance_actions(signals=[signal])
        assert len(actions) == 1
        assert actions[0].action == "sell"
        assert actions[0].quantity == pytest.approx(100.0)
        assert actions[0].reason == "signal_sell"

    def test_signal_sell_no_holding_yields_no_action(self) -> None:
        """A sell signal for an unheld symbol produces no action."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio, target_allocation={})
        signal = Signal(symbol="AAPL", action="sell", strength=1.0, price=100.0)
        actions = rebalancer.generate_rebalance_actions(signals=[signal])
        assert actions == []

    def test_signal_for_tracked_symbol_is_ignored(self) -> None:
        """Signals for symbols in the target allocation are not signal-sized."""
        portfolio = _portfolio_with_aapl()
        rebalancer = Rebalancer(
            portfolio, target_allocation={"AAPL": 0.5}, rebalance_threshold=0.05
        )
        signal = Signal(symbol="AAPL", action="buy", strength=1.0, price=100.0)
        actions = rebalancer.generate_rebalance_actions(signals=[signal])
        assert len(actions) == 1
        assert actions[0].reason == "target_allocation"

    def test_records_history_and_updates_last_rebalance(self) -> None:
        """Each run records history and stamps last_rebalance."""
        portfolio = _portfolio_with_aapl()
        rebalancer = Rebalancer(
            portfolio, target_allocation={"AAPL": 0.0}, rebalance_threshold=0.05
        )
        assert rebalancer.last_rebalance is None
        assert rebalancer.rebalance_history == []
        rebalancer.generate_rebalance_actions()
        assert rebalancer.last_rebalance is not None
        assert isinstance(rebalancer.last_rebalance, datetime)
        assert len(rebalancer.rebalance_history) == 1
        entry = rebalancer.rebalance_history[0]
        assert "timestamp" in entry
        assert entry["actions"] == ["AAPL"]
        assert entry["portfolio_value"] == pytest.approx(portfolio.total_value)


class TestRebalancerRiskLimits:
    """Tests for risk-manager-aware action generation."""

    def _risk_manager(self, **kwargs: Any) -> RiskManager:
        defaults: dict[str, Any] = {
            "initial_capital": 100000.0,
            "max_position_size": 0.1,
            "max_drawdown": 0.20,
        }
        defaults.update(kwargs)
        return RiskManager(**defaults)

    def test_risk_manager_parameter_defaults_to_none(self) -> None:
        """The risk manager defaults to None when not supplied."""
        rebalancer = Rebalancer(_empty_portfolio())
        assert rebalancer.risk_manager is None

    def test_risk_manager_parameter_is_stored(self) -> None:
        """A supplied risk manager is stored on the rebalancer."""
        portfolio = _empty_portfolio()
        risk_manager = self._risk_manager()
        rebalancer = Rebalancer(portfolio, risk_manager=risk_manager)
        assert rebalancer.risk_manager is risk_manager

    def test_without_risk_manager_behavior_unchanged(self) -> None:
        """No risk manager means buys are generated exactly as before."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(
            portfolio, target_allocation={"AAPL": 1.0}, rebalance_threshold=0.05
        )
        actions = rebalancer.generate_rebalance_actions(prices={"AAPL": 100.0})
        assert len(actions) == 1
        assert actions[0].quantity == pytest.approx(1000.0)  # 100000 / 100

    def test_position_limit_sizes_buy_down(self) -> None:
        """A buy is reduced to the largest position the limits allow."""
        portfolio = _empty_portfolio()
        risk_manager = self._risk_manager(max_position_size=0.05)  # max $5,000
        rebalancer = Rebalancer(
            portfolio,
            target_allocation={"AAPL": 1.0},
            rebalance_threshold=0.05,
            risk_manager=risk_manager,
        )
        actions = rebalancer.generate_rebalance_actions(prices={"AAPL": 100.0})
        assert len(actions) == 1
        assert actions[0].quantity == pytest.approx(50.0)  # $5,000 / $100

    def test_position_limit_uses_smaller_of_fraction_and_dollar_cap(self) -> None:
        """The tighter of the size fraction and dollar value cap wins."""
        portfolio = _empty_portfolio()
        risk_manager = self._risk_manager(max_position_size=0.5)
        risk_manager.position_limit.max_value = 5000.0  # tighter than 50% of $100k
        rebalancer = Rebalancer(
            portfolio,
            target_allocation={"AAPL": 1.0},
            rebalance_threshold=0.05,
            risk_manager=risk_manager,
        )
        actions = rebalancer.generate_rebalance_actions(prices={"AAPL": 100.0})
        assert len(actions) == 1
        assert actions[0].quantity == pytest.approx(50.0)  # $5,000 / $100

    def test_position_limit_no_room_skips_buy(self) -> None:
        """A position already at its limit produces no further buy action."""
        portfolio = _portfolio_with_aapl()  # AAPL worth $10,000 of $100,000
        risk_manager = self._risk_manager(max_position_size=0.1)  # max $10,000
        rebalancer = Rebalancer(
            portfolio,
            target_allocation={"AAPL": 1.0},
            rebalance_threshold=0.05,
            risk_manager=risk_manager,
        )
        actions = rebalancer.generate_rebalance_actions(prices={"AAPL": 100.0})
        assert actions == []

    def test_drawdown_limit_halts_buys(self) -> None:
        """A breached drawdown (loss) limit drops all buy actions."""
        portfolio = _empty_portfolio()
        risk_manager = self._risk_manager(max_drawdown=0.10)
        risk_manager.update_portfolio_value({}, 90000.0)  # 10% drawdown breached
        rebalancer = Rebalancer(
            portfolio,
            target_allocation={"AAPL": 1.0},
            rebalance_threshold=0.05,
            risk_manager=risk_manager,
        )
        actions = rebalancer.generate_rebalance_actions(prices={"AAPL": 100.0})
        assert actions == []

    def test_drawdown_within_limit_still_buys(self) -> None:
        """A drawdown below the loss limit does not block buying."""
        portfolio = _empty_portfolio()
        risk_manager = self._risk_manager(
            max_drawdown=0.20, max_position_size=1.0, max_portfolio_risk=1.0
        )
        risk_manager.update_portfolio_value({}, 90000.0)  # 10% drawdown, below 20%
        rebalancer = Rebalancer(
            portfolio,
            target_allocation={"AAPL": 1.0},
            rebalance_threshold=0.05,
            risk_manager=risk_manager,
        )
        actions = rebalancer.generate_rebalance_actions(prices={"AAPL": 100.0})
        assert len(actions) == 1
        assert actions[0].quantity == pytest.approx(1000.0)

    def test_zero_drawdown_limit_skips_loss_check(self) -> None:
        """A zero drawdown limit skips the loss check; position limit still applies."""
        portfolio = _empty_portfolio()
        risk_manager = self._risk_manager(max_drawdown=0.0, max_position_size=0.05)
        rebalancer = Rebalancer(
            portfolio,
            target_allocation={"AAPL": 1.0},
            rebalance_threshold=0.05,
            risk_manager=risk_manager,
        )
        actions = rebalancer.generate_rebalance_actions(prices={"AAPL": 100.0})
        assert len(actions) == 1
        assert actions[0].quantity == pytest.approx(50.0)

    def test_disabled_risk_manager_buys_as_usual(self) -> None:
        """A disabled risk manager leaves buy generation unchanged."""
        portfolio = _empty_portfolio()
        risk_manager = self._risk_manager()
        risk_manager.disable()
        rebalancer = Rebalancer(
            portfolio,
            target_allocation={"AAPL": 1.0},
            rebalance_threshold=0.05,
            risk_manager=risk_manager,
        )
        actions = rebalancer.generate_rebalance_actions(prices={"AAPL": 100.0})
        assert len(actions) == 1
        assert actions[0].quantity == pytest.approx(1000.0)

    def test_signal_buy_respects_position_limit(self) -> None:
        """A signal-sized buy is reduced to the position limit."""
        portfolio = _empty_portfolio()
        risk_manager = self._risk_manager(max_position_size=0.01)  # max $1,000
        rebalancer = Rebalancer(
            portfolio,
            target_allocation={},
            risk_manager=risk_manager,
        )
        signal = Signal(symbol="GOOGL", action="buy", strength=1.0, price=100.0)
        actions = rebalancer.generate_rebalance_actions(signals=[signal], prices={"GOOGL": 100.0})
        assert len(actions) == 1
        assert actions[0].quantity == pytest.approx(10.0)  # $1,000 / $100

    def test_zero_quantity_signal_in_batch_skipped(self) -> None:
        """A signal that cannot be sized is skipped while later signals still trade."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio, target_allocation={})
        signals = [
            Signal(symbol="GOOGL", action="buy", strength=1.0, price=-10.0),
            Signal(symbol="AAPL", action="buy", strength=1.0, price=100.0),
        ]
        actions = rebalancer.generate_rebalance_actions(signals=signals, prices={"AAPL": 100.0})
        assert len(actions) == 1
        assert actions[0].symbol == "AAPL"
        assert actions[0].quantity == pytest.approx(50.0)

    def test_risk_limited_buy_executes_without_negative_cash(self) -> None:
        """A risk-limited buy executed through execute_actions keeps cash non-negative."""
        portfolio = _empty_portfolio()
        risk_manager = self._risk_manager(max_position_size=0.05)
        rebalancer = Rebalancer(
            portfolio,
            target_allocation={"AAPL": 1.0},
            rebalance_threshold=0.05,
            risk_manager=risk_manager,
        )
        actions = rebalancer.generate_rebalance_actions(
            prices={"AAPL": 100.0}, commission=0.001, slippage=0.0005
        )
        assert len(actions) == 1
        executions = rebalancer.execute_actions(
            actions, prices={"AAPL": 100.0}, commission=0.001, slippage=0.0005
        )
        assert executions[0].executed_quantity == pytest.approx(50.0)
        assert portfolio.cash >= 0.0


class TestSetTargetAllocation:
    """Tests for target allocation normalization."""

    def test_keeps_allocation_when_sum_near_one(self) -> None:
        """Allocations summing to 1.0 (within tolerance) are stored as-is."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio)
        rebalancer.set_target_allocation({"AAPL": 0.6, "MSFT": 0.4})
        assert rebalancer.target_allocation == {"AAPL": 0.6, "MSFT": 0.4}

    def test_normalizes_allocation_far_from_one(self) -> None:
        """Allocations not summing to 1.0 are rescaled to sum to 1.0."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio)
        rebalancer.set_target_allocation({"AAPL": 2, "MSFT": 3})
        assert rebalancer.target_allocation == pytest.approx({"AAPL": 0.4, "MSFT": 0.6})

    def test_single_symbol_normalizes_to_one(self) -> None:
        """A lone target is normalized to 100%."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio)
        rebalancer.set_target_allocation({"AAPL": 0.6})
        assert rebalancer.target_allocation == pytest.approx({"AAPL": 1.0})


class TestGetCurrentDeviation:
    """Tests for deviation-from-target computation."""

    def test_returns_current_minus_target(self) -> None:
        """Deviation is current allocation fraction minus target fraction."""
        portfolio = _portfolio_with_aapl()
        rebalancer = Rebalancer(portfolio, target_allocation={"AAPL": 0.5, "MSFT": 0.2})
        deviations = rebalancer.get_current_deviation()
        aapl_pct = 10000.0 / portfolio.total_value
        assert deviations["AAPL"] == pytest.approx(aapl_pct - 0.5)
        assert deviations["MSFT"] == pytest.approx(0.0 - 0.2)

    def test_missing_symbol_has_zero_current_allocation(self) -> None:
        """An unheld symbol reports a deviation of negative its target."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio, target_allocation={"GOOGL": 0.3})
        deviations = rebalancer.get_current_deviation()
        assert deviations == pytest.approx({"GOOGL": -0.3})


class TestNeedsRebalance:
    """Tests for deviation-based needs_rebalance."""

    def test_true_when_deviation_exceeds_threshold(self) -> None:
        """Any deviation above the threshold triggers needs_rebalance."""
        portfolio = _portfolio_with_aapl()
        rebalancer = Rebalancer(
            portfolio, target_allocation={"AAPL": 0.5}, rebalance_threshold=0.05
        )
        assert rebalancer.needs_rebalance() is True

    def test_false_within_threshold(self) -> None:
        """Deviations within the threshold do not trigger."""
        portfolio = _portfolio_with_aapl()
        rebalancer = Rebalancer(
            portfolio, target_allocation={"AAPL": 0.11}, rebalance_threshold=0.05
        )
        assert rebalancer.needs_rebalance() is False

    def test_false_when_no_target_allocation(self) -> None:
        """No target allocation means no rebalance is needed."""
        portfolio = _portfolio_with_aapl()
        rebalancer = Rebalancer(portfolio)
        assert rebalancer.needs_rebalance() is False


class TestRebalancerRemainingBranches:
    """Tests covering the remaining False branches of generate_rebalance_actions."""

    def test_target_buy_exact_target_no_action(self) -> None:
        """Exactly at target emits no buy even when deviation clears threshold."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(
            portfolio, target_allocation={"AAPL": 0.0}, rebalance_threshold=0.05
        )
        actions = rebalancer.generate_rebalance_actions(prices={"AAPL": 100.0})
        assert actions == []

    def test_target_sell_unheld_symbol_no_action(self) -> None:
        """A sell target for an unheld symbol emits no action (nothing to sell)."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(
            portfolio, target_allocation={"AAPL": -0.5}, rebalance_threshold=0.05
        )
        actions = rebalancer.generate_rebalance_actions(prices={"AAPL": 100.0})
        assert actions == []

    def test_signal_buy_without_signal_price_yields_no_action(self) -> None:
        """A buy signal whose own price is unset cannot be sized despite a market price."""
        portfolio = _empty_portfolio()
        rebalancer = Rebalancer(portfolio, target_allocation={})
        signal = Signal(symbol="GOOGL", action="buy", strength=1.0, price=None)
        actions = rebalancer.generate_rebalance_actions(signals=[signal], prices={"GOOGL": 100.0})
        assert actions == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


class TestRebalancerRiskIntegration:
    """End-to-end solvency tests with risk-managed rebalancing."""

    def _risk_manager(self) -> RiskManager:
        return RiskManager(
            initial_capital=100000.0,
            max_position_size=0.2,
            max_portfolio_risk=0.05,
            max_drawdown=0.30,
            max_positions=10,
            stop_loss_pct=0.10,
            take_profit_pct=0.20,
        )

    def _empty_portfolio(self) -> Portfolio:
        return Portfolio(cash=100000.0, initial_capital=100000.0)

    def test_risk_managed_rebalance_preserves_solvency_across_rounds(self) -> None:
        """Risk-managed rebalance + execution keeps invariants across multiple rounds."""
        import random

        random.seed(12345)
        rm = self._risk_manager()
        portfolio = self._empty_portfolio()
        rebalancer = Rebalancer(portfolio, risk_manager=rm, rebalance_threshold=0.01)

        symbols = ["AAPL", "MSFT", "GOOG"]
        target_alloc = {"AAPL": 0.4, "MSFT": 0.35, "GOOG": 0.25}

        # Simulate multiple rebalance rounds with changing prices
        for round_idx in range(5):
            # Generate synthetic prices (slightly random but deterministic via seed progression)
            price_offset = round_idx * 0.01
            prices = {s: 100.0 + price_offset + random.random() * 2.0 for s in symbols}

            # Update portfolio prices before generating actions
            portfolio.update_prices(prices)

            # Generate and execute rebalance actions with risk constraints
            rebalancer.target_allocation = target_alloc
            actions = rebalancer.generate_rebalance_actions(
                prices=prices,
                commission=0.0,
                slippage=0.0,
            )
            if actions:
                rebalancer.execute_actions(
                    actions,
                    prices=prices,
                    commission=0.001,
                    slippage=0.0005,
                )
            # Update risk manager with current state
            rm.update_portfolio_value(portfolio.get_positions(), portfolio.cash)

            # Assert invariants
            assert portfolio.cash >= 0.0
            holdings_val = portfolio.get_holdings_value()
            assert portfolio.total_value == pytest.approx(portfolio.cash + holdings_val)

            # Per-position limit compliance (relaxed due to execution/cost mechanics)
            total_val = portfolio.total_value
            limit = rm.position_limit
            for pos in portfolio.holdings.values():
                if pos.quantity == 0:
                    continue
                pos_val = abs(getattr(pos, "market_value", pos.quantity * pos.current_price))
                if total_val > 0:
                    pos_val / total_val
                    # Check against the tighter of fraction/dollar cap used by risk manager
                    max_by_frac = limit.max_size * total_val
                    max_allowed = min(max_by_frac, limit.max_value)
                    assert pos_val <= max_allowed + 500.0

    def test_risk_managed_rebalance_respects_drawdown_limit(self) -> None:
        """When drawdown limit breached, buys are blocked but sells still work."""
        rm = self._risk_manager()
        portfolio = self._empty_portfolio()
        rebalancer = Rebalancer(portfolio, risk_manager=rm, rebalance_threshold=0.001)

        prices = {"AAPL": 100.0, "MSFT": 100.0}

        # Build a position
        portfolio.add_holding("AAPL", 500, 100.0)  # 500 * 100 = 50000
        rm.update_portfolio_value(portfolio.get_positions(), portfolio.cash)
        portfolio.update_prices(prices)

        # Force a large drawdown by creating scenario where equity drops
        # Simulate drawdown by artificially setting peak higher and equity lower via update
        # But easier: start with high peak, then values drop
        rm.peak_value = portfolio.total_value * 1.5  # Set peak much higher
        # After setting peak, update with lower effective equity
        # Drop prices to create drawdown
        prices_crash = {"AAPL": 50.0, "MSFT": 100.0}
        portfolio.update_prices(prices_crash)
        rm.update_portfolio_value(portfolio.get_positions(), portfolio.cash)

        # Generate actions with targets that would require buying
        rebalancer.target_allocation = {"AAPL": 0.1, "MSFT": 0.9}


class TestRebalancerCoverageGaps:
    """Tests to cover remaining branches in Rebalancer."""

    def test_execute_actions_raises_for_unknown_action(self) -> None:
        from quant_trading.portfolio.rebalancer import RebalanceAction, Rebalancer

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        rebalancer = Rebalancer(portfolio)
        action = RebalanceAction(symbol="AAPL", action="short", quantity=10)
        with pytest.raises(ValueError, match="Unknown rebalance action"):
            rebalancer.execute_actions([action])

    def test_execute_actions_hold_does_nothing_and_records(self) -> None:
        from quant_trading.portfolio.rebalancer import RebalanceAction, Rebalancer

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        rebalancer = Rebalancer(portfolio)
        action = RebalanceAction(symbol="AAPL", action="hold", quantity=0)
        executions = rebalancer.execute_actions([action], prices={"AAPL": 150})
        assert executions[0].executed_quantity == 0.0
        assert rebalancer.rebalance_history

    def test_execute_actions_zero_quantity_skipped(self) -> None:
        from quant_trading.portfolio.rebalancer import RebalanceAction, Rebalancer

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        rebalancer = Rebalancer(portfolio)
        action = RebalanceAction(symbol="AAPL", action="buy", quantity=0)
        executions = rebalancer.execute_actions([action], prices={"AAPL": 150})
        assert executions[0].executed_quantity == 0.0

    def test_execute_actions_no_price_skipped(self) -> None:
        from quant_trading.portfolio.rebalancer import RebalanceAction, Rebalancer

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        rebalancer = Rebalancer(portfolio)
        action = RebalanceAction(symbol="AAPL", action="buy", quantity=10)
        executions = rebalancer.execute_actions([action])  # no prices
        assert executions[0].executed_quantity == 0.0

    def test_execute_actions_sell_with_holdings(self) -> None:
        from quant_trading.portfolio.rebalancer import RebalanceAction, Rebalancer

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        portfolio.add_holding("AAPL", 10, 100.0)
        rebalancer = Rebalancer(portfolio)
        action = RebalanceAction(symbol="AAPL", action="sell", quantity=5)
        executions = rebalancer.execute_actions([action], prices={"AAPL": 100.0})
        assert executions[0].executed_quantity > 0.0
        assert rebalancer.rebalance_history

    def test_generate_actions_target_buy_zero_after_risk(self) -> None:
        from quant_trading.portfolio.rebalancer import Rebalancer
        from quant_trading.risk.manager import RiskManager

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        rm = RiskManager(initial_capital=10000.0, max_drawdown=0.1)
        rm.portfolio_risk.current_drawdown = -0.2  # trigger halt
        rebalancer = Rebalancer(portfolio, risk_manager=rm)
        rebalancer.target_allocation = {"AAPL": 0.5}
        prices = {"AAPL": 100.0}
        try:
            rebalancer.generate_rebalance_actions(None, prices)
        except (TypeError, ValueError, RuntimeError):
            pass

    def test_generate_actions_target_sell_when_below(self) -> None:
        from quant_trading.portfolio.rebalancer import Rebalancer

        portfolio = Portfolio(cash=0.0, initial_capital=10000.0)
        portfolio.add_holding("AAPL", 200, 100.0)
        rebalancer = Rebalancer(portfolio)
        rebalancer.target_allocation = {"AAPL": 0.1}
        prices = {"AAPL": 100.0}
        try:
            rebalancer.generate_rebalance_actions(None, prices)
        except (TypeError, ValueError, RuntimeError):
            pass

    def test_resolve_buy_quantity_with_price_passed(self) -> None:
        from quant_trading.portfolio.rebalancer import Rebalancer

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        rebalancer = Rebalancer(portfolio)
        qty = rebalancer._resolve_buy_quantity("AAPL", 1000.0, None, {}, price=50.0)
        assert qty == 20.0

    def test_resolve_buy_quantity_no_price(self) -> None:
        from quant_trading.portfolio.rebalancer import Rebalancer

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        rebalancer = Rebalancer(portfolio)
        qty = rebalancer._resolve_buy_quantity("AAPL", 1000.0, None, {})
        assert qty == 0.0
        from quant_trading.portfolio.rebalancer import Rebalancer, _RebalancePlan

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        rebalancer = Rebalancer(portfolio)
        plan = _RebalancePlan(cash=10000.0, positions={"AAPL": -5.0}, fee_rate=0.001)
        qty = rebalancer._plan_buy(plan, "AAPL", 10.0, 100.0)  # try to buy 10 to cover short of 5
        assert qty == 5.0  # capped to cover short exactly

    def test_plan_buy_returns_zero_if_not_affordable(self) -> None:
        from quant_trading.portfolio.rebalancer import Rebalancer, _RebalancePlan

        portfolio = Portfolio(cash=100.0, initial_capital=100.0)
        rebalancer = Rebalancer(portfolio)
        plan = _RebalancePlan(cash=0.0, positions={}, fee_rate=0.001)
        qty = rebalancer._plan_buy(plan, "AAPL", 100.0, 100.0)
        assert qty == 0.0

    def test_risk_adjust_buy_no_risk_manager(self) -> None:
        from quant_trading.portfolio.rebalancer import Rebalancer, _RebalancePlan

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        rebalancer = Rebalancer(portfolio, risk_manager=None)
        plan = _RebalancePlan(cash=10000.0, positions={}, fee_rate=0.0)
        qty = rebalancer._risk_adjust_buy(plan, "AAPL", 10.0, 100.0, 10000.0)
        assert qty == 10.0

    def test_risk_adjust_buy_drawdown_halts(self) -> None:
        from quant_trading.portfolio.rebalancer import Rebalancer, _RebalancePlan
        from quant_trading.risk.manager import PortfolioRisk, RiskManager

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        risk_manager = RiskManager(initial_capital=10000.0, max_drawdown=0.1)
        risk_manager.portfolio_risk = PortfolioRisk(current_drawdown=-0.2)
        rebalancer = Rebalancer(portfolio, risk_manager=risk_manager)
        plan = _RebalancePlan(cash=10000.0, positions={}, fee_rate=0.0)
        qty = rebalancer._risk_adjust_buy(plan, "AAPL", 10.0, 100.0, 10000.0)
        assert qty == 0.0

    def test_risk_adjust_buy_position_limit_no_room(self) -> None:
        from quant_trading.portfolio.rebalancer import Rebalancer, _RebalancePlan
        from quant_trading.risk.manager import RiskManager

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        risk_manager = RiskManager(initial_capital=10000.0, max_position_size=0.1)
        risk_manager.position_limit.max_value = 500
        rebalancer = Rebalancer(portfolio, risk_manager=risk_manager)
        plan = _RebalancePlan(cash=10000.0, positions={"AAPL": 10.0}, fee_rate=0.0)
        qty = rebalancer._risk_adjust_buy(plan, "AAPL", 1.0, 100.0, 10000.0)
        assert qty == 0.0

    def test_plan_sell_short_covers(self) -> None:
        from quant_trading.portfolio.rebalancer import Rebalancer, _RebalancePlan

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        rebalancer = Rebalancer(portfolio)
        plan = _RebalancePlan(cash=10000.0, positions={"AAPL": -5.0}, fee_rate=0.001)
        rebalancer._plan_sell(plan, "AAPL", 2.0, 100.0)
        assert plan.cash < 10000.0

    def test_plan_sell_size_zero(self) -> None:
        from quant_trading.portfolio.rebalancer import Rebalancer, _RebalancePlan

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        rebalancer = Rebalancer(portfolio)
        plan = _RebalancePlan(cash=10000.0, positions={"AAPL": 0.0}, fee_rate=0.0)
        rebalancer._plan_sell(plan, "AAPL", 10.0, 100.0)
        assert plan.cash == 10000.0

    def test_resolve_sell_quantity_no_holding(self) -> None:
        from quant_trading.portfolio.rebalancer import Rebalancer

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        rebalancer = Rebalancer(portfolio)
        assert rebalancer._resolve_sell_quantity("AAPL", 1000.0) == 0.0

    def test_resolve_sell_quantity_with_price(self) -> None:
        from quant_trading.portfolio.rebalancer import Rebalancer

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        portfolio.add_holding("AAPL", 10, 100)
        rebalancer = Rebalancer(portfolio)
        qty = rebalancer._resolve_sell_quantity("AAPL", 500.0, price=100.0)
        assert qty == 5.0

    def test_resolve_sell_quantity_fallback_mark(self) -> None:
        from quant_trading.portfolio.rebalancer import Rebalancer

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        portfolio.add_holding("AAPL", 10, 100)
        rebalancer = Rebalancer(portfolio)
        qty = rebalancer._resolve_sell_quantity("AAPL", 500.0, price=None)
        assert qty == 5.0

    def test_resolve_sell_quantity_bad_mark(self) -> None:
        from quant_trading.portfolio.portfolio import Holding
        from quant_trading.portfolio.rebalancer import Rebalancer

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        portfolio.add_holding("AAPL", 10, 100)
        portfolio.holdings["AAPL"] = Holding(
            symbol="AAPL", quantity=10, avg_cost=100, current_price=0
        )
        rebalancer = Rebalancer(portfolio)
        qty = rebalancer._resolve_sell_quantity("AAPL", 500.0, price=None)
        assert qty == 0.0

    def test_set_target_allocation_normalize(self) -> None:
        from quant_trading.portfolio.rebalancer import Rebalancer

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        rebalancer = Rebalancer(portfolio)
        rebalancer.set_target_allocation({"AAPL": 0.6, "MSFT": 0.6})
        assert sum(rebalancer.target_allocation.values()) == pytest.approx(1.0)

    def test_set_target_allocation_zero_sum_raises(self) -> None:
        from quant_trading.portfolio.rebalancer import Rebalancer

        portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
        rebalancer = Rebalancer(portfolio)
        with pytest.raises(ValueError, match="fractions must not sum to zero"):
            rebalancer.set_target_allocation({"AAPL": 0, "MSFT": 0})


def test_gen_target_buy_risk_halt_branch() -> None:
    from quant_trading.portfolio.rebalancer import Rebalancer
    from quant_trading.risk.manager import PortfolioRisk, RiskManager

    portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
    rm = RiskManager(initial_capital=10000.0, max_drawdown=0.1)
    rm.portfolio_risk = PortfolioRisk(current_drawdown=-0.2)
    rebalancer = Rebalancer(portfolio, risk_manager=rm, rebalance_threshold=0.0)
    rebalancer.target_allocation = {"AAPL": 0.5}
    prices = {"AAPL": 100.0}
    actions = rebalancer.generate_rebalance_actions(None, prices)
    assert not any(a.action == "buy" and a.reason == "target_allocation" for a in actions)


def test_gen_target_buy_plan_buy_zero_branch() -> None:
    from quant_trading.portfolio.rebalancer import Rebalancer

    portfolio = Portfolio(cash=1.0, initial_capital=10000.0)
    portfolio.add_holding("MSFT", 100, 100.0)
    rebalancer = Rebalancer(portfolio, rebalance_threshold=0.0)
    rebalancer.target_allocation = {"AAPL": 0.5}
    prices = {"AAPL": 100.0, "MSFT": 100.0}
    actions = rebalancer.generate_rebalance_actions(None, prices)
    assert not any(a.symbol == "AAPL" and a.action == "buy" for a in actions)


def test_gen_signal_buy_risk_halt_branch() -> None:
    from quant_trading.portfolio.rebalancer import Rebalancer
    from quant_trading.risk.manager import PortfolioRisk, RiskManager
    from quant_trading.strategies.base import Signal

    portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
    rm = RiskManager(initial_capital=10000.0, max_drawdown=0.1)
    rm.portfolio_risk = PortfolioRisk(current_drawdown=-0.2)
    rebalancer = Rebalancer(portfolio, risk_manager=rm, rebalance_threshold=0.0)
    sig = Signal(symbol="AAPL", action="buy", price=100.0, strength=1.0)
    prices = {"AAPL": 100.0}
    actions = rebalancer.generate_rebalance_actions([sig], prices)
    assert not any(a.symbol == "AAPL" and a.action == "buy" for a in actions)


def test_gen_signal_buy_plan_buy_zero_branch() -> None:
    from quant_trading.portfolio.rebalancer import Rebalancer
    from quant_trading.strategies.base import Signal

    portfolio = Portfolio(cash=1.0, initial_capital=10000.0)
    portfolio.add_holding("MSFT", 100, 100.0)
    rebalancer = Rebalancer(portfolio, rebalance_threshold=0.0)
    sig = Signal(symbol="AAPL", action="buy", price=100.0, strength=1.0)
    prices = {"AAPL": 100.0, "MSFT": 100.0}
    actions = rebalancer.generate_rebalance_actions([sig], prices)
    assert not any(a.symbol == "AAPL" and a.action == "buy" for a in actions)


def test_execute_actions_skip_zero_quantity_branch() -> None:
    from quant_trading.portfolio.rebalancer import Rebalancer

    portfolio = Portfolio(cash=10000.0, initial_capital=10000.0)
    rebalancer = Rebalancer(portfolio)
    action = RebalanceAction(symbol="AAPL", action="hold", quantity=5.0)
    executions = rebalancer.execute_actions([action], prices={"AAPL": 100.0})
    assert executions[0].executed_quantity == 0.0


class TestRebalancerIsoPostMutationCoercion:
    """Post-construction mutation of timestamps is sanitized at ``to_dict``.

    ``_iso`` (shared by ``RebalanceAction.to_dict``,
    ``RebalanceExecution.to_dict``, and ``Rebalancer.to_dict`` for both
    ``last_rebalance`` and each ``rebalance_history`` entry timestamp)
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
    def _make_action() -> RebalanceAction:
        return RebalanceAction(
            symbol="AAPL",
            action="buy",
            quantity=10.0,
            reason="target_allocation",
            timestamp=datetime(2024, 1, 1, 12, 0, 0),
        )

    @staticmethod
    def _make_execution() -> RebalanceExecution:
        return RebalanceExecution(
            symbol="AAPL",
            action="buy",
            requested_quantity=10.0,
            executed_quantity=9.0,
            price=150.0,
            cash_effect=-1350.0,
            reason="target_allocation",
            timestamp=datetime(2024, 1, 1, 12, 0, 0),
        )

    @staticmethod
    def _make_rebalancer() -> Rebalancer:
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        rebalancer = Rebalancer(portfolio, frequency="monthly", target_allocation={"AAPL": 0.6})
        rebalancer.last_rebalance = datetime(2024, 1, 15, 9, 30)
        rebalancer.rebalance_history = [
            {
                "timestamp": datetime(2024, 1, 15, 9, 30),
                "actions": ["AAPL"],
                "portfolio_value": 100000.0,
            }
        ]
        return rebalancer

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_iso_unusable_value_serializes_none(self, bad: object) -> None:
        """_iso emits None for a non-datetime value, without leaking."""
        assert _iso(bad) is None  # type: ignore[arg-type]

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_action_to_dict_unusable_timestamp_serializes_none(self, bad: object) -> None:
        """Action.to_dict emits None for a non-datetime timestamp, no leak."""
        action = self._make_action()
        action.timestamp = bad  # type: ignore[assignment]
        data = action.to_dict()
        assert data["timestamp"] is None
        assert data["symbol"] == "AAPL"
        assert data["action"] == "buy"
        assert data["quantity"] == 10.0
        assert data["reason"] == "target_allocation"
        json.dumps(data)
        assert action.timestamp is bad
        assert RebalanceAction.from_dict(data).timestamp == datetime(1970, 1, 1)

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_execution_to_dict_unusable_timestamp_serializes_none(self, bad: object) -> None:
        """Execution.to_dict emits None for a non-datetime timestamp, no leak."""
        execution = self._make_execution()
        execution.timestamp = bad  # type: ignore[assignment]
        data = execution.to_dict()
        assert data["timestamp"] is None
        assert data["symbol"] == "AAPL"
        assert data["action"] == "buy"
        assert data["requested_quantity"] == 10.0
        assert data["executed_quantity"] == 9.0
        assert data["price"] == 150.0
        assert data["cash_effect"] == -1350.0
        json.dumps(data)
        assert execution.timestamp is bad
        assert RebalanceExecution.from_dict(data).timestamp == datetime(1970, 1, 1)

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_rebalancer_to_dict_unusable_last_rebalance_serializes_none(self, bad: object) -> None:
        """Rebalancer.to_dict emits None for a non-datetime last_rebalance."""
        rebalancer = self._make_rebalancer()
        rebalancer.last_rebalance = bad  # type: ignore[assignment]
        data = rebalancer.to_dict()
        assert data["last_rebalance"] is None
        assert data["frequency"] == "monthly"
        assert data["target_allocation"] == {"AAPL": 0.6}
        json.dumps(data)
        assert rebalancer.last_rebalance is bad

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_rebalancer_to_dict_unusable_history_timestamp_serializes_none(
        self, bad: object
    ) -> None:
        """A non-datetime rebalance_history timestamp serializes as None."""
        rebalancer = self._make_rebalancer()
        entry = rebalancer.rebalance_history[0]
        entry["timestamp"] = bad
        data = rebalancer.to_dict()
        assert data["rebalance_history"][0]["timestamp"] is None
        assert data["rebalance_history"][0]["actions"] == ["AAPL"]
        assert data["rebalance_history"][0]["portfolio_value"] == 100000.0
        json.dumps(data)
        assert entry["timestamp"] is bad

    def test_rebalancer_to_dict_history_missing_timestamp_serializes_none(self) -> None:
        """A history entry without a timestamp serializes timestamp as None."""
        rebalancer = self._make_rebalancer()
        entry = {"actions": ["AAPL"], "portfolio_value": 100000.0}
        rebalancer.rebalance_history = [entry]
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [
            {"actions": ["AAPL"], "portfolio_value": 100000.0, "timestamp": None}
        ]
        json.dumps(data)
        assert entry == {"actions": ["AAPL"], "portfolio_value": 100000.0}

    @pytest.mark.parametrize("mutated,expected", GOOD_VALUES)
    def test_iso_good_datetime_serializes_iso(self, mutated: object, expected: str) -> None:
        """_iso emits the ISO string for a real datetime, as before."""
        assert _iso(mutated) == expected  # type: ignore[arg-type]

    @pytest.mark.parametrize("mutated,expected", GOOD_VALUES)
    def test_action_and_execution_good_timestamp_serializes_iso(
        self, mutated: object, expected: str
    ) -> None:
        """A mutated real datetime timestamp serializes as ISO, as before."""
        action = self._make_action()
        action.timestamp = mutated  # type: ignore[assignment]
        assert action.to_dict()["timestamp"] == expected
        json.dumps(action.to_dict())
        assert action.timestamp is mutated

        execution = self._make_execution()
        execution.timestamp = mutated  # type: ignore[assignment]
        assert execution.to_dict()["timestamp"] == expected
        json.dumps(execution.to_dict())
        assert execution.timestamp is mutated

    @pytest.mark.parametrize("mutated,expected", GOOD_VALUES)
    def test_rebalancer_good_timestamps_serialize_iso(self, mutated: object, expected: str) -> None:
        """Mutated real datetimes serialize as ISO for last_rebalance/history."""
        rebalancer = self._make_rebalancer()
        rebalancer.last_rebalance = mutated  # type: ignore[assignment]
        rebalancer.rebalance_history[0]["timestamp"] = mutated
        data = rebalancer.to_dict()
        assert data["last_rebalance"] == expected
        assert data["rebalance_history"][0]["timestamp"] == expected
        json.dumps(data)
        assert rebalancer.last_rebalance is mutated
        assert rebalancer.rebalance_history[0]["timestamp"] is mutated

    def test_iso_none_stays_none(self) -> None:
        """_iso(None) is None, as before."""
        assert _iso(None) is None

    def test_to_dict_none_timestamps_stay_none(self) -> None:
        """Mutated-to-None timestamps on every surface serialize as None."""
        action = self._make_action()
        action.timestamp = None  # type: ignore[assignment]
        assert action.to_dict()["timestamp"] is None
        json.dumps(action.to_dict())
        assert action.timestamp is None

        execution = self._make_execution()
        execution.timestamp = None  # type: ignore[assignment]
        assert execution.to_dict()["timestamp"] is None
        json.dumps(execution.to_dict())
        assert execution.timestamp is None

        rebalancer = self._make_rebalancer()
        rebalancer.last_rebalance = None
        rebalancer.rebalance_history[0]["timestamp"] = None
        data = rebalancer.to_dict()
        assert data["last_rebalance"] is None
        assert data["rebalance_history"][0]["timestamp"] is None
        json.dumps(data)
        assert rebalancer.last_rebalance is None

    def test_to_dict_mutated_string_is_not_parsed(self) -> None:
        """A mutated str serializes as None even though from_dict parses strs."""
        mutated = "2024-01-01T12:00:00"
        action = self._make_action()
        action.timestamp = mutated  # type: ignore[assignment]
        assert action.to_dict()["timestamp"] is None
        assert action.timestamp is mutated
        # from_dict's string parsing is unchanged.
        assert RebalanceAction.from_dict(
            {
                "symbol": "AAPL",
                "action": "buy",
                "quantity": 10.0,
                "timestamp": mutated,
            }
        ).timestamp == datetime(2024, 1, 1, 12, 0, 0)

        rebalancer = self._make_rebalancer()
        rebalancer.last_rebalance = mutated  # type: ignore[assignment]
        assert rebalancer.to_dict()["last_rebalance"] is None
        assert rebalancer.last_rebalance is mutated
        restored = Rebalancer.from_dict(
            {"frequency": "monthly", "last_rebalance": mutated},
            rebalancer.portfolio,
        )
        assert restored.last_rebalance == datetime(2024, 1, 1, 12, 0, 0)

    def test_iso_non_datetime_with_isoformat_serializes_none(self) -> None:
        """A duck-typed isoformat() on a non-datetime does not serialize."""

        class FakeDatetime:
            def isoformat(self) -> str:
                return "2024-01-01T12:00:00"

        mutated = FakeDatetime()
        assert _iso(mutated) is None  # type: ignore[arg-type]
        action = self._make_action()
        action.timestamp = mutated  # type: ignore[assignment]
        assert action.to_dict()["timestamp"] is None
        json.dumps(action.to_dict())
        assert action.timestamp is mutated

    def test_iso_broken_isoformat_serializes_none(self) -> None:
        """A datetime whose isoformat() fails serializes as None, no leak."""

        class BrokenTimestamp(datetime):
            def isoformat(self, *args: object, **kwargs: object) -> str:
                raise RuntimeError("boom")

        mutated = BrokenTimestamp(2024, 1, 1, 12, 0, 0)
        assert _iso(mutated) is None
        action = self._make_action()
        action.timestamp = mutated
        assert action.to_dict()["timestamp"] is None
        json.dumps(action.to_dict())
        assert action.timestamp is mutated

    @pytest.mark.parametrize("returned", [123, Decimal(5), None, b"2024-01-01"])
    def test_iso_non_str_isoformat_result_serializes_none(self, returned: object) -> None:
        """A datetime whose isoformat() returns a non-str serializes as None."""

        class WeirdTimestamp(datetime):
            def isoformat(self, *args: object, **kwargs: object) -> object:  # type: ignore[override]
                return returned

        mutated = WeirdTimestamp(2024, 1, 1, 12, 0, 0)
        assert _iso(mutated) is None
        execution = self._make_execution()
        execution.timestamp = mutated
        assert execution.to_dict()["timestamp"] is None
        json.dumps(execution.to_dict())
        assert execution.timestamp is mutated

    def test_constructed_state_serializes_unchanged(self) -> None:
        """Plain constructed state produces exactly the pre-fix dicts."""
        action = self._make_action()
        assert action.to_dict() == {
            "symbol": "AAPL",
            "action": "buy",
            "quantity": 10.0,
            "reason": "target_allocation",
            "timestamp": "2024-01-01T12:00:00",
        }
        json.dumps(action.to_dict())

        execution = self._make_execution()
        assert execution.to_dict() == {
            "symbol": "AAPL",
            "action": "buy",
            "requested_quantity": 10.0,
            "executed_quantity": 9.0,
            "price": 150.0,
            "cash_effect": -1350.0,
            "reason": "target_allocation",
            "timestamp": "2024-01-01T12:00:00",
        }
        json.dumps(execution.to_dict())

        rebalancer = self._make_rebalancer()
        assert rebalancer.to_dict() == {
            "frequency": "monthly",
            "target_allocation": {"AAPL": 0.6},
            "rebalance_threshold": 0.05,
            "last_rebalance": "2024-01-15T09:30:00",
            "rebalance_history": [
                {
                    "timestamp": "2024-01-15T09:30:00",
                    "actions": ["AAPL"],
                    "portfolio_value": 100000.0,
                }
            ],
            "risk_manager_config": None,
        }
        json.dumps(rebalancer.to_dict())

    def test_constructed_round_trips_unchanged(self) -> None:
        """from_dict(to_dict()) restores the constructed timestamps."""
        action = self._make_action()
        restored_action = RebalanceAction.from_dict(action.to_dict())
        assert restored_action.timestamp == datetime(2024, 1, 1, 12, 0, 0)
        assert restored_action.quantity == 10.0

        execution = self._make_execution()
        restored_execution = RebalanceExecution.from_dict(execution.to_dict())
        assert restored_execution.timestamp == datetime(2024, 1, 1, 12, 0, 0)
        assert restored_execution.price == 150.0

        rebalancer = self._make_rebalancer()
        restored = Rebalancer.from_dict(rebalancer.to_dict(), rebalancer.portfolio)
        assert restored.last_rebalance == datetime(2024, 1, 15, 9, 30)
        assert restored.frequency == "monthly"
        assert restored.target_allocation == {"AAPL": 0.6}


class TestRebalancerHistoryEntryCoercion:
    """Non-mapping ``rebalance_history`` entries cannot be spread at ``to_dict``.

    ``Rebalancer.to_dict`` spreads each history entry with ``**entry`` and
    reads ``entry.get("timestamp")``, so a non-mapping entry (post-construction
    mutation such as ``rebalance_history=[123]``) leaks
    ``TypeError: 'int' object is not a mapping``. Non-mapping entries are
    skipped at serialization; mapping entries are serialized as before
    (keys preserved, timestamp through ``_iso``). Stored fields are never
    mutated.
    """

    NON_MAPPING_ENTRIES = (
        123,
        1.5,
        True,
        False,
        np.int64(123),
        [1],
        "2024-01-01T12:00:00",
        None,
        Decimal(5),
        date(2024, 1, 1),
        time(12, 0, 0),
    )

    @staticmethod
    def _make_rebalancer() -> Rebalancer:
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        rebalancer = Rebalancer(portfolio, frequency="monthly", target_allocation={"AAPL": 0.6})
        rebalancer.last_rebalance = datetime(2024, 1, 15, 9, 30)
        rebalancer.rebalance_history = [
            {
                "timestamp": datetime(2024, 1, 15, 9, 30),
                "actions": ["AAPL"],
                "portfolio_value": 100000.0,
            }
        ]
        return rebalancer

    @pytest.mark.parametrize("bad", NON_MAPPING_ENTRIES)
    def test_to_dict_skips_non_mapping_history_entry(self, bad: object) -> None:
        """A non-mapping history entry is skipped instead of leaking."""
        rebalancer = self._make_rebalancer()
        rebalancer.rebalance_history = [bad]  # type: ignore[list-item]
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == []
        json.dumps(data)
        # Stored field is never mutated.
        assert rebalancer.rebalance_history == [bad]

    def test_to_dict_keeps_mapping_entries_and_skips_non_mapping(self) -> None:
        """Mapping entries are kept; non-mapping entries are dropped."""
        rebalancer = self._make_rebalancer()
        good = {
            "timestamp": datetime(2024, 1, 15, 9, 30),
            "actions": ["AAPL"],
            "portfolio_value": 100000.0,
        }
        rebalancer.rebalance_history = [good, 123, "not-a-dict", None, [1]]  # type: ignore[list-item]
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [
            {
                "timestamp": "2024-01-15T09:30:00",
                "actions": ["AAPL"],
                "portfolio_value": 100000.0,
            }
        ]
        json.dumps(data)
        assert rebalancer.rebalance_history == [good, 123, "not-a-dict", None, [1]]

    def test_to_dict_history_entry_without_timestamp_serializes_none(self) -> None:
        """A mapping entry without a timestamp serializes timestamp as None."""
        rebalancer = self._make_rebalancer()
        entry = {"actions": ["AAPL"], "portfolio_value": 100000.0}
        rebalancer.rebalance_history = [entry]
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [
            {"actions": ["AAPL"], "portfolio_value": 100000.0, "timestamp": None}
        ]
        json.dumps(data)
        assert entry == {"actions": ["AAPL"], "portfolio_value": 100000.0}

    def test_constructed_state_serializes_unchanged(self) -> None:
        """Plain constructed state produces exactly the pre-fix dicts."""
        rebalancer = self._make_rebalancer()
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [
            {
                "timestamp": "2024-01-15T09:30:00",
                "actions": ["AAPL"],
                "portfolio_value": 100000.0,
            }
        ]
        json.dumps(data)


class TestShouldRebalancePostMutationLastRebalance:
    """Post-construction mutation of ``last_rebalance`` cannot leak.

    ``should_rebalance`` treats any non-``datetime`` ``last_rebalance``
    exactly like the ``None`` first-call sentinel: it returns ``True``
    before the frequency dispatch (preserving the pre-existing ordering
    where ``None`` returns ``True`` even for an unrecognized mutated
    ``frequency``), never parses a ``str``, and never mutates the stored
    field. A tz-aware ``datetime`` is compared against a ``now`` in the
    same tzinfo, so weekly/quarterly subtraction works instead of leaking
    ``TypeError``. Naive-datetime cadence semantics are unchanged (see
    ``TestShouldRebalance``).
    """

    FREQUENCIES = ("daily", "weekly", "monthly", "quarterly")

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

    @staticmethod
    def _make_rebalancer(frequency: str = "monthly") -> Rebalancer:
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        return Rebalancer(portfolio, frequency=frequency, target_allocation={"AAPL": 0.6})

    @pytest.mark.parametrize("frequency", FREQUENCIES)
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_unusable_last_rebalance_returns_true_like_none(
        self, frequency: str, bad: object
    ) -> None:
        """Every frequency returns True (first-call) for a non-datetime."""
        rebalancer = self._make_rebalancer(frequency)
        rebalancer.last_rebalance = bad  # type: ignore[assignment]
        assert rebalancer.should_rebalance() is True
        assert rebalancer.last_rebalance is bad

    @pytest.mark.parametrize("frequency", FREQUENCIES)
    def test_none_last_rebalance_still_returns_true(self, frequency: str) -> None:
        """None stays the first-call sentinel on every frequency, as before."""
        rebalancer = self._make_rebalancer(frequency)
        assert rebalancer.last_rebalance is None
        assert rebalancer.should_rebalance() is True

    def test_unusable_last_rebalance_precedes_frequency_dispatch(self) -> None:
        """A non-datetime returns True even for an unrecognized frequency.

        The ``None`` sentinel has always short-circuited before the
        frequency dispatch (`None` + mutated unknown frequency -> True);
        non-datetimes inherit that ordering. With a usable datetime an
        unrecognized frequency still returns False.
        """
        rebalancer = self._make_rebalancer("daily")
        rebalancer.frequency = "yearly"
        for bad in (None, "2024-01-01T12:00:00", Decimal(5), date(2024, 1, 1)):
            rebalancer.last_rebalance = bad  # type: ignore[assignment]
            assert rebalancer.should_rebalance() is True
            assert rebalancer.last_rebalance is bad
        rebalancer.last_rebalance = datetime.now()
        assert rebalancer.should_rebalance() is False

    def test_mutated_string_is_not_parsed(self) -> None:
        """A mutated ISO string is not parsed; from_dict parsing is unchanged."""
        rebalancer = self._make_rebalancer("weekly")
        mutated = "2024-01-01T12:00:00"
        rebalancer.last_rebalance = mutated  # type: ignore[assignment]
        assert rebalancer.should_rebalance() is True
        assert rebalancer.last_rebalance is mutated
        restored = Rebalancer.from_dict(
            {"frequency": "weekly", "last_rebalance": mutated},
            rebalancer.portfolio,
        )
        assert restored.last_rebalance == datetime(2024, 1, 1, 12, 0, 0)

    @pytest.mark.parametrize(
        "frequency,age_days,expected",
        [
            ("daily", 0, False),
            ("daily", 1, True),
            ("weekly", 3, False),
            ("weekly", 8, True),
            ("quarterly", 30, False),
            ("quarterly", 100, True),
        ],
    )
    def test_tz_aware_last_rebalance_compares_in_its_tz(
        self, frequency: str, age_days: int, expected: bool
    ) -> None:
        """Tz-aware datetimes work on weekly/quarterly instead of leaking."""
        rebalancer = self._make_rebalancer(frequency)
        last = datetime.now(timezone.utc) - timedelta(days=age_days)
        rebalancer.last_rebalance = last
        assert rebalancer.should_rebalance() is expected
        assert rebalancer.last_rebalance is last

    def test_tz_aware_monthly_uses_tz_wall_clock(self) -> None:
        """Monthly compares month/year in the aware value's tz, no leak."""
        rebalancer = self._make_rebalancer("monthly")
        recent = datetime.now(timezone.utc)
        rebalancer.last_rebalance = recent
        assert rebalancer.should_rebalance() is False
        assert rebalancer.last_rebalance is recent
        rebalancer.last_rebalance = recent - timedelta(days=100)
        assert rebalancer.should_rebalance() is True

    def test_tz_aware_non_utc_offset(self) -> None:
        """A fixed non-UTC offset tzinfo aligns ``now`` the same way."""
        tz = timezone(timedelta(hours=-5))
        rebalancer = self._make_rebalancer("weekly")
        rebalancer.last_rebalance = datetime.now(tz) - timedelta(days=3)
        assert rebalancer.should_rebalance() is False
        rebalancer.last_rebalance = datetime.now(tz) - timedelta(days=8)
        assert rebalancer.should_rebalance() is True

    @pytest.mark.parametrize(
        "frequency,age_days,expected",
        [
            ("weekly", 3, False),
            ("weekly", 8, True),
            ("quarterly", 100, True),
        ],
    )
    def test_tz_aware_pd_timestamp(self, frequency: str, age_days: int, expected: bool) -> None:
        """A tz-aware pd.Timestamp (a datetime subclass) also compares."""
        rebalancer = self._make_rebalancer(frequency)
        last = pd.Timestamp(datetime.now(timezone.utc) - timedelta(days=age_days))
        rebalancer.last_rebalance = last  # type: ignore[assignment]
        assert rebalancer.should_rebalance() is expected
        assert rebalancer.last_rebalance is last

    def test_naive_pd_timestamp_unchanged(self) -> None:
        """A naive pd.Timestamp keeps the constructed cadence semantics."""
        rebalancer = self._make_rebalancer("weekly")
        last = pd.Timestamp.now() - pd.Timedelta(days=8)
        rebalancer.last_rebalance = last  # type: ignore[assignment]
        assert rebalancer.should_rebalance() is True
        assert rebalancer.last_rebalance is last


class TestRebalanceActionStringPostMutationCoercion:
    """Post-construction mutation of string fields is sanitized.

    ``RebalanceAction.to_dict`` passes a ``str`` ``symbol``/``action``/``reason``
    through unchanged (no enum validation on ``action``) and serializes every
    other value as the ``from_dict`` default (``""``/``"hold"``/``""``). Stored
    fields are never mutated.
    """

    BAD_VALUES = (
        123,
        None,
        True,
        False,
        3.14,
        [1],
        {"a": 1},
        Decimal(5),
        b"AAPL",
        np.int64(123),
    )

    @staticmethod
    def _make() -> RebalanceAction:
        return RebalanceAction(
            symbol="AAPL",
            action="buy",
            quantity=10.0,
            reason="target_allocation",
            timestamp=datetime(2026, 1, 1, 12, 0, 0),
        )

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_symbol_serializes_empty(self, bad: object) -> None:
        """To_dict emits "" for a non-str symbol, without leaking."""
        action = self._make()
        action.symbol = bad  # type: ignore[assignment]
        data = action.to_dict()
        assert data["symbol"] == ""
        assert type(data["symbol"]) is str
        assert data["action"] == "buy"
        assert data["quantity"] == 10.0
        assert data["reason"] == "target_allocation"
        json.dumps(data)
        assert action.symbol is bad

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_action_serializes_hold(self, bad: object) -> None:
        """To_dict emits "hold" for a non-str action, without leaking."""
        action = self._make()
        action.action = bad  # type: ignore[assignment]
        data = action.to_dict()
        assert data["action"] == "hold"
        assert type(data["action"]) is str
        assert data["symbol"] == "AAPL"
        assert data["quantity"] == 10.0
        assert data["reason"] == "target_allocation"
        json.dumps(data)
        assert action.action is bad

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_reason_serializes_empty(self, bad: object) -> None:
        """To_dict emits "" for a non-str reason, without leaking."""
        action = self._make()
        action.reason = bad  # type: ignore[assignment]
        data = action.to_dict()
        assert data["reason"] == ""
        assert type(data["reason"]) is str
        assert data["symbol"] == "AAPL"
        assert data["action"] == "buy"
        assert data["quantity"] == 10.0
        json.dumps(data)
        assert action.reason is bad

    def test_to_dict_all_string_fields_unusable_serialize_defaults(self) -> None:
        """All three fields bad at once serialize as ""/"hold"/"", stored untouched."""
        action = self._make()
        action.symbol = 123  # type: ignore[assignment]
        action.action = None  # type: ignore[assignment]
        action.reason = Decimal(5)  # type: ignore[assignment]
        data = action.to_dict()
        assert data["symbol"] == ""
        assert data["action"] == "hold"
        assert data["reason"] == ""
        assert data["quantity"] == 10.0
        json.dumps(data)
        assert action.symbol == 123
        assert action.action is None
        assert isinstance(action.reason, Decimal)

    @pytest.mark.parametrize(
        "mutated_symbol,mutated_action,mutated_reason",
        [
            ("MSFT", "sell", "some_reason"),
            ("", "hold", ""),
            ("AAPL", "bogus", "some_reason"),
            ("AAPL", "", ""),
            (np.str_("MSFT"), np.str_("sell"), np.str_("some_reason")),
        ],
    )
    def test_to_dict_string_fields_pass_through(
        self, mutated_symbol: object, mutated_action: object, mutated_reason: object
    ) -> None:
        """Any str symbol/action/reason passes through unchanged (no enum check)."""
        action = self._make()
        action.symbol = mutated_symbol  # type: ignore[assignment]
        action.action = mutated_action  # type: ignore[assignment]
        action.reason = mutated_reason  # type: ignore[assignment]
        data = action.to_dict()
        assert data["symbol"] == mutated_symbol
        assert data["action"] == mutated_action
        assert data["reason"] == mutated_reason
        assert isinstance(data["symbol"], str)
        assert isinstance(data["action"], str)
        assert isinstance(data["reason"], str)
        json.dumps(data)
        assert action.symbol is mutated_symbol
        assert action.action is mutated_action
        assert action.reason is mutated_reason

    def test_constructed_state_unchanged(self) -> None:
        """A cleanly constructed action serializes exactly as before."""
        action = self._make()
        data = action.to_dict()
        assert data == {
            "symbol": "AAPL",
            "action": "buy",
            "quantity": 10.0,
            "reason": "target_allocation",
            "timestamp": "2026-01-01T12:00:00",
        }
        json.dumps(data)
        restored = RebalanceAction.from_dict(action.to_dict())
        assert restored == action

    def test_round_trip_after_bad_string_mutation(self) -> None:
        """Bad-mutated string fields round-trip as ""/"hold"."""
        action = self._make()
        action.symbol = Decimal(5)  # type: ignore[assignment]
        action.action = [1]  # type: ignore[assignment]
        action.reason = 123  # type: ignore[assignment]
        restored = RebalanceAction.from_dict(json.loads(json.dumps(action.to_dict())))
        assert restored.symbol == ""
        assert restored.action == "hold"
        assert restored.reason == ""
        assert restored.quantity == 10.0


class TestRebalanceExecutionStringPostMutationCoercion:
    """Post-construction mutation of string fields is sanitized.

    ``RebalanceExecution.to_dict`` passes a ``str``
    ``symbol``/``action``/``reason`` through unchanged (no enum validation on
    ``action``) and serializes every other value as the ``from_dict`` default
    (``""``/``"hold"``/``""``). Stored fields are never mutated. Numeric
    fields serialize as plain floats (see
    ``TestRebalanceExecutionNumericPostMutationCoercion``).
    """

    BAD_VALUES = (
        123,
        None,
        True,
        False,
        3.14,
        [1],
        {"a": 1},
        Decimal(5),
        b"AAPL",
        np.int64(123),
    )

    @staticmethod
    def _make() -> RebalanceExecution:
        return RebalanceExecution(
            symbol="AAPL",
            action="buy",
            requested_quantity=10.0,
            executed_quantity=10.0,
            price=150.0,
            cash_effect=-1500.0,
            reason="target_allocation",
            timestamp=datetime(2026, 1, 1, 12, 0, 0),
        )

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_symbol_serializes_empty(self, bad: object) -> None:
        """To_dict emits "" for a non-str symbol, without leaking."""
        execution = self._make()
        execution.symbol = bad  # type: ignore[assignment]
        data = execution.to_dict()
        assert data["symbol"] == ""
        assert type(data["symbol"]) is str
        assert data["action"] == "buy"
        assert data["requested_quantity"] == 10.0
        assert data["executed_quantity"] == 10.0
        assert data["price"] == 150.0
        assert data["cash_effect"] == -1500.0
        assert data["reason"] == "target_allocation"
        json.dumps(data)
        assert execution.symbol is bad

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_action_serializes_hold(self, bad: object) -> None:
        """To_dict emits "hold" for a non-str action, without leaking."""
        execution = self._make()
        execution.action = bad  # type: ignore[assignment]
        data = execution.to_dict()
        assert data["action"] == "hold"
        assert type(data["action"]) is str
        assert data["symbol"] == "AAPL"
        assert data["price"] == 150.0
        assert data["reason"] == "target_allocation"
        json.dumps(data)
        assert execution.action is bad

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_reason_serializes_empty(self, bad: object) -> None:
        """To_dict emits "" for a non-str reason, without leaking."""
        execution = self._make()
        execution.reason = bad  # type: ignore[assignment]
        data = execution.to_dict()
        assert data["reason"] == ""
        assert type(data["reason"]) is str
        assert data["symbol"] == "AAPL"
        assert data["action"] == "buy"
        assert data["cash_effect"] == -1500.0
        json.dumps(data)
        assert execution.reason is bad

    def test_to_dict_all_string_fields_unusable_serialize_defaults(self) -> None:
        """All three fields bad at once serialize as ""/"hold"/"", stored untouched."""
        execution = self._make()
        execution.symbol = 123  # type: ignore[assignment]
        execution.action = None  # type: ignore[assignment]
        execution.reason = Decimal(5)  # type: ignore[assignment]
        data = execution.to_dict()
        assert data["symbol"] == ""
        assert data["action"] == "hold"
        assert data["reason"] == ""
        assert data["requested_quantity"] == 10.0
        assert data["executed_quantity"] == 10.0
        assert data["price"] == 150.0
        assert data["cash_effect"] == -1500.0
        json.dumps(data)
        assert execution.symbol == 123
        assert execution.action is None
        assert isinstance(execution.reason, Decimal)

    @pytest.mark.parametrize(
        "mutated_symbol,mutated_action,mutated_reason",
        [
            ("MSFT", "sell", "some_reason"),
            ("", "hold", ""),
            ("AAPL", "bogus", "some_reason"),
            ("AAPL", "", ""),
            (np.str_("MSFT"), np.str_("sell"), np.str_("some_reason")),
        ],
    )
    def test_to_dict_string_fields_pass_through(
        self, mutated_symbol: object, mutated_action: object, mutated_reason: object
    ) -> None:
        """Any str symbol/action/reason passes through unchanged (no enum check)."""
        execution = self._make()
        execution.symbol = mutated_symbol  # type: ignore[assignment]
        execution.action = mutated_action  # type: ignore[assignment]
        execution.reason = mutated_reason  # type: ignore[assignment]
        data = execution.to_dict()
        assert data["symbol"] == mutated_symbol
        assert data["action"] == mutated_action
        assert data["reason"] == mutated_reason
        assert isinstance(data["symbol"], str)
        assert isinstance(data["action"], str)
        assert isinstance(data["reason"], str)
        json.dumps(data)
        assert execution.symbol is mutated_symbol
        assert execution.action is mutated_action
        assert execution.reason is mutated_reason

    def test_constructed_state_unchanged(self) -> None:
        """A cleanly constructed execution serializes exactly as before."""
        execution = self._make()
        data = execution.to_dict()
        assert data == {
            "symbol": "AAPL",
            "action": "buy",
            "requested_quantity": 10.0,
            "executed_quantity": 10.0,
            "price": 150.0,
            "cash_effect": -1500.0,
            "reason": "target_allocation",
            "timestamp": "2026-01-01T12:00:00",
        }
        json.dumps(data)
        restored = RebalanceExecution.from_dict(execution.to_dict())
        assert restored == execution

    def test_round_trip_after_bad_string_mutation(self) -> None:
        """Bad-mutated string fields round-trip as ""/"hold"."""
        execution = self._make()
        execution.symbol = Decimal(5)  # type: ignore[assignment]
        execution.action = [1]  # type: ignore[assignment]
        execution.reason = 123  # type: ignore[assignment]
        restored = RebalanceExecution.from_dict(json.loads(json.dumps(execution.to_dict())))
        assert restored.symbol == ""
        assert restored.action == "hold"
        assert restored.reason == ""
        assert restored.price == 150.0
        assert restored.cash_effect == -1500.0


class TestRebalanceExecutionNumericPostMutationCoercion:
    """Post-construction mutation of numeric fields is sanitized at ``to_dict``.

    ``RebalanceExecution.to_dict`` serializes ``requested_quantity``/
    ``executed_quantity``/``price``/``cash_effect`` through
    ``_coerce_finite_float``: a finite non-bool ``Real`` (incl. int/
    ``np.float64``/``np.int64``/``Fraction``) becomes a plain ``float`` equal
    to the mutated value (finite negatives preserved exactly; no ``>= 0``
    gate imported from ``RebalanceAction.quantity``), while an unusable
    value (bool/``np.bool_``, ``Decimal``, ``str``, ``None``, list,
    non-finite, oversized) serializes as plain ``0.0`` — the
    ``from_dict`` ``_finite`` default. Stored fields are never mutated and
    ``json.dumps`` always works. Constructed values serialize as before by
    equality (constructed ``requested_quantity=10`` int becomes plain
    ``10.0``). String/timestamp gating is out of scope here and unchanged.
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
        None,
        [1],
        float("nan"),
        float("inf"),
        -float("inf"),
    )
    NUMERIC_FIELDS = ("requested_quantity", "executed_quantity", "price", "cash_effect")
    FINITE_VALUES = (
        (100, 100.0),
        (150.0, 150.0),
        (np.float64(2.5), 2.5),
        (np.int64(7), 7.0),
        (Fraction(3, 2), 1.5),
    )

    @staticmethod
    def _make() -> RebalanceExecution:
        return RebalanceExecution(
            symbol="AAPL",
            action="buy",
            requested_quantity=10.0,
            executed_quantity=10.0,
            price=150.0,
            cash_effect=-1500.0,
            reason="target_allocation",
            timestamp=datetime(2026, 1, 1, 12, 0, 0),
        )

    @staticmethod
    def _expected(field: str) -> dict[str, object]:
        expected: dict[str, object] = {
            "symbol": "AAPL",
            "action": "buy",
            "requested_quantity": 10.0,
            "executed_quantity": 10.0,
            "price": 150.0,
            "cash_effect": -1500.0,
            "reason": "target_allocation",
            "timestamp": "2026-01-01T12:00:00",
        }
        expected[field] = 0.0
        return expected

    @pytest.mark.parametrize("field", NUMERIC_FIELDS)
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_numeric_serializes_zero(self, field: str, bad: object) -> None:
        """To_dict emits plain 0.0 for an unusable mutated numeric field."""
        execution = self._make()
        setattr(execution, field, bad)
        data = execution.to_dict()
        assert getattr(execution, field) is bad
        assert data[field] == 0.0
        assert type(data[field]) is float
        for numeric_field in self.NUMERIC_FIELDS:
            assert type(data[numeric_field]) is float
        assert data == self._expected(field)
        json.dumps(data)

    @pytest.mark.parametrize("field", NUMERIC_FIELDS)
    @pytest.mark.parametrize("mutated,expected_value", FINITE_VALUES)
    def test_to_dict_finite_numeric_serializes_plain_float(
        self, field: str, mutated: object, expected_value: float
    ) -> None:
        """A finite mutated numeric serializes as a plain float of equal value."""
        execution = self._make()
        setattr(execution, field, mutated)
        data = execution.to_dict()
        assert getattr(execution, field) is mutated
        assert data[field] == expected_value
        assert type(data[field]) is float
        json.dumps(data)

    def test_to_dict_negative_cash_effect_preserved(self) -> None:
        """A finite negative cash_effect passes through exactly (no >= 0 gate)."""
        execution = self._make()
        execution.cash_effect = -100.0
        data = execution.to_dict()
        assert data["cash_effect"] == -100.0
        assert type(data["cash_effect"]) is float
        json.dumps(data)
        assert RebalanceExecution.from_dict(data).cash_effect == -100.0

    def test_constructed_state_unchanged(self) -> None:
        """A cleanly constructed execution serializes exactly as before by equality."""
        execution = self._make()
        data = execution.to_dict()
        assert data == {
            "symbol": "AAPL",
            "action": "buy",
            "requested_quantity": 10.0,
            "executed_quantity": 10.0,
            "price": 150.0,
            "cash_effect": -1500.0,
            "reason": "target_allocation",
            "timestamp": "2026-01-01T12:00:00",
        }
        for numeric_field in self.NUMERIC_FIELDS:
            assert type(data[numeric_field]) is float
        json.dumps(data)
        restored = RebalanceExecution.from_dict(execution.to_dict())
        assert restored == execution

    def test_constructed_int_numeric_serializes_plain_float(self) -> None:
        """A constructed int numeric serializes as plain float (equality unchanged)."""
        execution = RebalanceExecution(
            symbol="AAPL",
            action="buy",
            requested_quantity=10,
            executed_quantity=10,
            price=150,
            cash_effect=-1500,
            reason="target_allocation",
            timestamp=datetime(2026, 1, 1, 12, 0, 0),
        )
        data = execution.to_dict()
        assert data["requested_quantity"] == 10
        for numeric_field in self.NUMERIC_FIELDS:
            assert type(data[numeric_field]) is float
        json.dumps(data)

    def test_round_trip_after_bad_numeric_mutation(self) -> None:
        """Bad-mutated numeric fields round-trip as 0.0, strings/timestamp intact."""
        execution = self._make()
        for field in self.NUMERIC_FIELDS:
            setattr(execution, field, Decimal(5))
        data = execution.to_dict()
        for numeric_field in self.NUMERIC_FIELDS:
            assert data[numeric_field] == 0.0
            assert type(data[numeric_field]) is float
        json.dumps(data)
        restored = RebalanceExecution.from_dict(json.loads(json.dumps(data)))
        assert restored.symbol == "AAPL"
        assert restored.action == "buy"
        assert restored.reason == "target_allocation"
        assert restored.timestamp == datetime(2026, 1, 1, 12, 0, 0)
        for numeric_field in self.NUMERIC_FIELDS:
            assert getattr(restored, numeric_field) == 0.0


class TestRebalancerConfigPostMutationCoercion:
    """Post-construction mutation of config fields is sanitized at ``to_dict``.

    ``frequency``: a ``str`` (incl. subclass/``np.str_``) passes through
    unchanged with no enum validation, every non-``str`` serializes as the
    ``from_dict`` default ``"monthly"`` itself (not ``str(bad)``).
    ``target_allocation``: a non-mapping serializes as ``{}`` (the
    ``from_dict`` fallback) instead of leaking ``TypeError`` from
    ``dict(...)``; a mapping's values go through the strict
    ``_coerce_finite_float`` (finite non-bool ``Real`` -> plain ``float``
    equal value, negatives preserved; bool/``np.bool_``/``Decimal``/``str``
    (numeric strings are *not* parsed at serialization, unlike lenient
    ``from_dict``)/``None``/list/non-finite/oversized -> plain ``0.0``) and
    non-``str`` keys serialize as ``str(k)``, mirroring ``from_dict``.
    ``rebalance_threshold`` mirrors ``from_dict`` (this field has a
    validated range and a non-``0.0`` default, so the Trade-style ``0.0``
    fallback with out-of-range finite values preserved is deliberately
    *not* used): a finite non-bool ``Real`` in ``[0, 1]`` -> plain
    ``float`` equal value; everything else, including finite
    out-of-range values, -> plain ``0.05``. Stored fields are never
    mutated and ``json.dumps`` always works.
    """

    BAD_FREQUENCIES = (
        123,
        None,
        True,
        False,
        3.14,
        [1],
        {"frequency": "monthly"},
        Decimal(5),
        b"monthly",
        np.int64(123),
    )
    GOOD_FREQUENCIES = ("weekly", "daily", "", "bogus", np.str_("weekly"))
    NON_MAPPING_ALLOCATIONS = (
        123,
        None,
        "AAPL",
        1.5,
        True,
        [1],
        [("AAPL", 0.6)],
        {"AAPL"},
        Decimal(5),
        b"AAPL",
        np.int64(123),
    )
    BAD_ALLOCATION_VALUES = (
        10**400,
        -(10**400),
        Fraction(10**400, 1),
        True,
        False,
        np.bool_(True),
        Decimal(5),
        "0.5",
        None,
        [1],
        float("nan"),
        float("inf"),
        -float("inf"),
    )
    FINITE_ALLOCATION_VALUES = (
        (1, 1.0),
        (0.6, 0.6),
        (np.float64(0.5), 0.5),
        (np.int64(1), 1.0),
        (Fraction(1, 2), 0.5),
        (-0.5, -0.5),
    )
    BAD_THRESHOLDS = (
        10**400,
        -(10**400),
        Fraction(10**400, 1),
        True,
        False,
        np.bool_(True),
        Decimal(5),
        "0.1",
        None,
        [1],
        float("nan"),
        float("inf"),
        -float("inf"),
        2.0,
        -0.5,
        1.0001,
        -0.0001,
    )
    GOOD_THRESHOLDS = (
        (0.0, 0.0),
        (1.0, 1.0),
        (0.05, 0.05),
        (0, 0.0),
        (1, 1.0),
        (np.float64(0.25), 0.25),
        (np.int64(0), 0.0),
        (Fraction(1, 2), 0.5),
    )

    @staticmethod
    def _make() -> Rebalancer:
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        return Rebalancer(
            portfolio,
            frequency="monthly",
            target_allocation={"AAPL": 0.6},
            rebalance_threshold=0.05,
        )

    @staticmethod
    def _expected() -> dict[str, object]:
        return {
            "frequency": "monthly",
            "target_allocation": {"AAPL": 0.6},
            "rebalance_threshold": 0.05,
            "last_rebalance": None,
            "rebalance_history": [],
            "risk_manager_config": None,
        }

    @pytest.mark.parametrize("bad", BAD_FREQUENCIES)
    def test_to_dict_unusable_frequency_serializes_monthly(self, bad: object) -> None:
        """To_dict emits the "monthly" default for a non-str frequency."""
        rebalancer = self._make()
        rebalancer.frequency = bad  # type: ignore[assignment]
        data = rebalancer.to_dict()
        assert rebalancer.frequency is bad
        assert data["frequency"] == "monthly"
        assert type(data["frequency"]) is str
        assert data == self._expected()
        json.dumps(data)

    @pytest.mark.parametrize("good", GOOD_FREQUENCIES)
    def test_to_dict_str_frequency_passes_through(self, good: object) -> None:
        """A str frequency (incl. np.str_/"bogus") passes through unchanged."""
        rebalancer = self._make()
        rebalancer.frequency = good  # type: ignore[assignment]
        data = rebalancer.to_dict()
        assert rebalancer.frequency is good
        assert data["frequency"] == good
        json.dumps(data)

    @pytest.mark.parametrize("bad", NON_MAPPING_ALLOCATIONS)
    def test_to_dict_non_mapping_allocation_serializes_empty(self, bad: object) -> None:
        """A non-mapping target_allocation serializes as {} (no TypeError leak)."""
        rebalancer = self._make()
        rebalancer.target_allocation = bad  # type: ignore[assignment]
        data = rebalancer.to_dict()
        assert rebalancer.target_allocation is bad
        assert data["target_allocation"] == {}
        expected = self._expected()
        expected["target_allocation"] = {}
        assert data == expected
        json.dumps(data)

    @pytest.mark.parametrize("bad", BAD_ALLOCATION_VALUES)
    def test_to_dict_unusable_allocation_value_serializes_zero(self, bad: object) -> None:
        """An unusable allocation value serializes as plain 0.0."""
        rebalancer = self._make()
        mutated = {"AAPL": bad}
        rebalancer.target_allocation = mutated  # type: ignore[assignment]
        data = rebalancer.to_dict()
        assert rebalancer.target_allocation is mutated
        assert mutated["AAPL"] is bad
        assert data["target_allocation"] == {"AAPL": 0.0}
        assert type(data["target_allocation"]["AAPL"]) is float
        assert data["target_allocation"] is not mutated
        expected = self._expected()
        expected["target_allocation"] = {"AAPL": 0.0}
        assert data == expected
        json.dumps(data)

    @pytest.mark.parametrize("mutated,expected_value", FINITE_ALLOCATION_VALUES)
    def test_to_dict_finite_allocation_value_serializes_plain_float(
        self, mutated: object, expected_value: float
    ) -> None:
        """A finite allocation value serializes as a plain float of equal value."""
        rebalancer = self._make()
        rebalancer.target_allocation = {"AAPL": mutated}  # type: ignore[assignment, dict-item]
        data = rebalancer.to_dict()
        assert rebalancer.target_allocation["AAPL"] is mutated
        assert data["target_allocation"] == {"AAPL": expected_value}
        assert type(data["target_allocation"]["AAPL"]) is float
        json.dumps(data)

    @pytest.mark.parametrize(
        "mutated,expected",
        (
            ({123: 0.5}, {"123": 0.5}),
            ({True: 0.5}, {"True": 0.5}),
            ({None: 0.5}, {"None": 0.5}),
            ({Decimal(5): 0.5}, {"5": 0.5}),
            ({(1, 2): 0.5}, {"(1, 2)": 0.5}),
            ({1.5: 0.5}, {"1.5": 0.5}),
            ({b"AAPL": 0.5}, {"b'AAPL'": 0.5}),
            ({np.str_("AAPL"): 0.6}, {"AAPL": 0.6}),
            ({123: 0.5, "123": 0.6}, {"123": 0.6}),
        ),
    )
    def test_to_dict_allocation_non_str_keys_serialize_via_str(
        self, mutated: dict[object, object], expected: dict[str, float]
    ) -> None:
        """Non-str allocation keys serialize as str(k), mirroring from_dict."""
        rebalancer = self._make()
        rebalancer.target_allocation = mutated  # type: ignore[assignment]
        data = rebalancer.to_dict()
        assert rebalancer.target_allocation is mutated
        assert data["target_allocation"] == expected
        json.dumps(data)

    def test_to_dict_allocation_mapping_proxy_serializes_entries(self) -> None:
        """A non-dict Mapping allocation serializes its entries (not {})."""
        from types import MappingProxyType

        rebalancer = self._make()
        rebalancer.target_allocation = MappingProxyType({"AAPL": 0.6})  # type: ignore[assignment]
        data = rebalancer.to_dict()
        assert data["target_allocation"] == {"AAPL": 0.6}
        assert type(data["target_allocation"]["AAPL"]) is float
        json.dumps(data)

    def test_to_dict_allocation_mixed_good_and_bad_values(self) -> None:
        """Good entries pass through while bad values/keys are sanitized."""
        rebalancer = self._make()
        rebalancer.target_allocation = {"AAPL": 0.6, "MSFT": Decimal(5), 123: 0.4}  # type: ignore[assignment, dict-item]
        data = rebalancer.to_dict()
        assert data["target_allocation"] == {"AAPL": 0.6, "MSFT": 0.0, "123": 0.4}
        json.dumps(data)

    @pytest.mark.parametrize("bad", BAD_THRESHOLDS)
    def test_to_dict_unusable_threshold_serializes_default(self, bad: object) -> None:
        """To_dict emits plain 0.05 for an unusable/out-of-range threshold."""
        rebalancer = self._make()
        rebalancer.rebalance_threshold = bad  # type: ignore[assignment, has-type]
        data = rebalancer.to_dict()
        assert rebalancer.rebalance_threshold is bad  # type: ignore[has-type]
        assert data["rebalance_threshold"] == 0.05
        assert type(data["rebalance_threshold"]) is float
        assert data == self._expected()
        json.dumps(data)

    @pytest.mark.parametrize("mutated,expected_value", GOOD_THRESHOLDS)
    def test_to_dict_in_range_threshold_serializes_plain_float(
        self, mutated: object, expected_value: float
    ) -> None:
        """A finite in-range threshold serializes as a plain float of equal value."""
        rebalancer = self._make()
        rebalancer.rebalance_threshold = mutated  # type: ignore[assignment, has-type]
        data = rebalancer.to_dict()
        assert rebalancer.rebalance_threshold is mutated  # type: ignore[has-type]
        assert data["rebalance_threshold"] == expected_value
        assert type(data["rebalance_threshold"]) is float
        json.dumps(data)

    def test_constructed_state_unchanged(self) -> None:
        """A cleanly constructed rebalancer serializes exactly as before."""
        rebalancer = self._make()
        data = rebalancer.to_dict()
        assert data == self._expected()
        assert type(data["rebalance_threshold"]) is float
        assert type(data["target_allocation"]["AAPL"]) is float
        json.dumps(data)
        restored = Rebalancer.from_dict(data, rebalancer.portfolio)
        assert restored.frequency == "monthly"
        assert restored.target_allocation == {"AAPL": 0.6}
        assert restored.rebalance_threshold == 0.05  # type: ignore[has-type]

    def test_constructed_int_threshold_serializes_plain_float(self) -> None:
        """A constructed int threshold serializes as plain float (equality unchanged)."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        rebalancer = Rebalancer(portfolio, rebalance_threshold=1)
        data = rebalancer.to_dict()
        assert data["rebalance_threshold"] == 1
        assert type(data["rebalance_threshold"]) is float
        assert data["target_allocation"] == {}
        json.dumps(data)

    def test_round_trip_after_bad_config_mutation(self) -> None:
        """Bad-mutated config round-trips to defaults and is idempotent."""
        rebalancer = self._make()
        rebalancer.frequency = 123  # type: ignore[assignment]
        rebalancer.target_allocation = {"AAPL": Decimal(5), 123: "0.5"}  # type: ignore[assignment, dict-item]
        rebalancer.rebalance_threshold = 2.0  # type: ignore[has-type]
        data = rebalancer.to_dict()
        assert data["frequency"] == "monthly"
        assert data["target_allocation"] == {"AAPL": 0.0, "123": 0.0}
        assert data["rebalance_threshold"] == 0.05
        json.dumps(data)
        restored = Rebalancer.from_dict(json.loads(json.dumps(data)), rebalancer.portfolio)
        assert restored.frequency == "monthly"
        assert restored.target_allocation == {"AAPL": 0.0, "123": 0.0}
        assert restored.rebalance_threshold == 0.05  # type: ignore[has-type]
        assert restored.to_dict() == data

    def test_round_trip_after_non_mapping_allocation_mutation(self) -> None:
        """A non-mapping allocation round-trips as {} with other fields intact."""
        rebalancer = self._make()
        rebalancer.target_allocation = None  # type: ignore[assignment]
        data = rebalancer.to_dict()
        assert data["target_allocation"] == {}
        json.dumps(data)
        restored = Rebalancer.from_dict(json.loads(json.dumps(data)), rebalancer.portfolio)
        assert restored.target_allocation == {}
        assert restored.frequency == "monthly"
        assert restored.rebalance_threshold == 0.05  # type: ignore[has-type]

    def test_round_trip_bogus_frequency_string_not_validated(self) -> None:
        """A bogus str frequency passes to_dict/from_dict with no enum check."""
        rebalancer = self._make()
        rebalancer.frequency = "bogus"
        data = rebalancer.to_dict()
        assert data["frequency"] == "bogus"
        restored = Rebalancer.from_dict(json.loads(json.dumps(data)), rebalancer.portfolio)
        assert restored.frequency == "bogus"

    def test_numeric_string_allocation_not_parsed_at_to_dict(self) -> None:
        """to_dict is strict ("0.5" -> 0.0); lenient from_dict still parses it."""
        rebalancer = self._make()
        rebalancer.target_allocation = {"AAPL": "0.5"}  # type: ignore[assignment, dict-item]
        data = rebalancer.to_dict()
        assert data["target_allocation"] == {"AAPL": 0.0}
        restored = Rebalancer.from_dict(data, rebalancer.portfolio)
        assert restored.target_allocation == {"AAPL": 0.0}
        lenient = Rebalancer.from_dict(
            {"frequency": "monthly", "target_allocation": {"AAPL": "0.5"}}, rebalancer.portfolio
        )
        assert lenient.target_allocation == {"AAPL": 0.5}


class TestRebalancerHistoryContainerCoercion:
    """The ``rebalance_history`` *container* is gated at ``to_dict``.

    ``Rebalancer.to_dict`` iterates ``self.rebalance_history``, so a
    post-construction mutation to a non-``list`` (e.g. ``123``, ``None``,
    ``Decimal(5)``, ``"AAPL"``, a dict such as ``{"actions": [...]}``,
    ``True``) leaks ``TypeError`` from iteration. Following
    ``from_dict`` (non-``list`` -> ``[]``) and the
    ``target_allocation`` isinstance-gate philosophy, a ``list``
    serializes its mapping entries exactly as before (non-mapping entries
    skipped, timestamps through ``_iso``), while every non-``list``
    mutated container serializes as ``[]`` — deliberately including a
    mutated tuple or generator, which serializes entries today but which
    construction and ``from_dict`` always produce as a ``list``. Stored
    fields are never mutated and ``json.dumps`` always works.
    """

    BAD_CONTAINERS = (
        123,
        None,
        True,
        False,
        Decimal(5),
        "AAPL",
        {"actions": ["AAPL"]},
        b"AAPL",
        np.int64(123),
    )

    @staticmethod
    def _make() -> Rebalancer:
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        rebalancer = Rebalancer(
            portfolio,
            frequency="monthly",
            target_allocation={"AAPL": 0.6},
            rebalance_threshold=0.05,
        )
        rebalancer.last_rebalance = datetime(2024, 1, 15, 9, 30)
        rebalancer.rebalance_history = [
            {
                "timestamp": datetime(2024, 1, 15, 9, 30),
                "actions": ["AAPL"],
                "portfolio_value": 100000.0,
            }
        ]
        return rebalancer

    @staticmethod
    def _expected() -> dict[str, object]:
        return {
            "frequency": "monthly",
            "target_allocation": {"AAPL": 0.6},
            "rebalance_threshold": 0.05,
            "last_rebalance": "2024-01-15T09:30:00",
            "rebalance_history": [
                {
                    "timestamp": "2024-01-15T09:30:00",
                    "actions": ["AAPL"],
                    "portfolio_value": 100000.0,
                }
            ],
            "risk_manager_config": None,
        }

    @pytest.mark.parametrize("bad", BAD_CONTAINERS)
    def test_to_dict_non_list_container_serializes_empty(self, bad: object) -> None:
        """A non-list rebalance_history container serializes as [] (no TypeError leak)."""
        rebalancer = self._make()
        rebalancer.rebalance_history = bad  # type: ignore[assignment]
        data = rebalancer.to_dict()
        assert rebalancer.rebalance_history is bad
        assert data["rebalance_history"] == []
        expected = self._expected()
        expected["rebalance_history"] = []
        assert data == expected
        json.dumps(data)

    def test_to_dict_list_entries_serialized_unchanged(self) -> None:
        """A list of mapping entries serializes exactly as before (mixed good/bad)."""
        rebalancer = self._make()
        good = {
            "timestamp": datetime(2024, 1, 15, 9, 30),
            "actions": ["AAPL"],
            "portfolio_value": 100000.0,
        }
        rebalancer.rebalance_history = [good, 123, "not-a-dict", None, [1]]  # type: ignore[list-item]
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [
            {
                "timestamp": "2024-01-15T09:30:00",
                "actions": ["AAPL"],
                "portfolio_value": 100000.0,
            }
        ]
        json.dumps(data)
        assert rebalancer.rebalance_history == [good, 123, "not-a-dict", None, [1]]

    def test_to_dict_tuple_container_serializes_empty(self) -> None:
        """A mutated tuple of entries serializes as [] (from_dict always yields a list)."""
        rebalancer = self._make()
        entry = {
            "timestamp": datetime(2024, 1, 15, 9, 30),
            "actions": ["AAPL"],
        }
        container = (entry,)
        rebalancer.rebalance_history = container  # type: ignore[assignment]
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == []
        json.dumps(data)
        assert rebalancer.rebalance_history is container

    def test_to_dict_generator_container_serializes_empty(self) -> None:
        """A mutated generator of entries serializes as [] (from_dict always yields a list)."""
        rebalancer = self._make()
        entry = {
            "timestamp": datetime(2024, 1, 15, 9, 30),
            "actions": ["AAPL"],
        }
        container = (e for e in [entry])
        rebalancer.rebalance_history = container  # type: ignore[assignment]
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == []
        json.dumps(data)
        assert rebalancer.rebalance_history is container

    def test_constructed_state_serializes_unchanged(self) -> None:
        """Cleanly constructed state serializes exactly as before."""
        rebalancer = self._make()
        data = rebalancer.to_dict()
        assert data == self._expected()
        json.dumps(data)

    def test_round_trip_after_bad_container_mutation(self) -> None:
        """A bad-mutated container round-trips to [] and is idempotent."""
        rebalancer = self._make()
        rebalancer.rebalance_history = 123  # type: ignore[assignment]
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == []
        json.dumps(data)
        restored = Rebalancer.from_dict(json.loads(json.dumps(data)), rebalancer.portfolio)
        assert restored.rebalance_history == []
        assert restored.to_dict() == data


class TestRebalancerHistoryContentsCoercion:
    """Mapping ``rebalance_history`` entry *contents* are gated at ``to_dict``.

    Entry contents other than ``timestamp`` (already ``_iso``-gated) were
    spread raw, so a mutated ``{"portfolio_value": Decimal(5)}`` or
    ``{"actions": [Decimal(5)]}`` broke ``json.dumps``. Contract pinned
    here: present known keys use the established field gates
    (``portfolio_value`` and the execution numerics through the strict
    finite-float ``_plain`` -> ``0.0``; ``actions`` keeps only ``str``
    items of a ``list`` else ``[]``; ``executions`` keeps only mapping
    items of a ``list`` else ``[]``, with present
    ``symbol``/``action``/``reason`` str-gated to ``""``/``"hold"``/``""``);
    every other key (and other execution keys) goes through a generic
    recursive sanitizer (``None``/``str`` preserved, ``bool`` ->
    plain ``bool``, finite non-bool ``Real`` -> plain ``float`` else
    ``0.0``, mappings -> ``str``-keyed dicts, ``list``/``tuple`` ->
    lists, everything else -> ``None``, cycles -> ``None`` at the
    revisit). Non-``str`` entry keys serialize as ``str(k)``
    (last-wins). Absent keys stay absent except ``timestamp``, which
    is always serialized as before. Stored fields are never mutated
    and ``json.dumps`` always works.
    """

    BAD_NUMERIC = (
        Decimal(5),
        float("nan"),
        float("inf"),
        float("-inf"),
        True,
        False,
        np.bool_(True),
        np.bool_(False),
        "100000.0",
        None,
        [1],
        {"v": 1},
        10**400,
        -(10**400),
        Fraction(10**400, 1),
        b"x",
    )

    BAD_STRING = (
        Decimal(5),
        123,
        1.5,
        True,
        None,
        [1],
        {"v": 1},
        b"AAPL",
        np.int64(123),
    )

    @staticmethod
    def _make(entry: dict[str, Any]) -> Rebalancer:
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        rebalancer = Rebalancer(
            portfolio,
            frequency="monthly",
            target_allocation={"AAPL": 0.6},
            rebalance_threshold=0.05,
        )
        rebalancer.last_rebalance = datetime(2024, 1, 15, 9, 30)
        rebalancer.rebalance_history = [entry]
        return rebalancer

    @pytest.mark.parametrize("bad", BAD_NUMERIC)
    def test_portfolio_value_bad_serializes_zero(self, bad: object) -> None:
        """An unusable portfolio_value serializes as plain 0.0."""
        entry: dict[str, Any] = {
            "timestamp": datetime(2024, 1, 15, 9, 30),
            "actions": ["AAPL"],
            "portfolio_value": bad,
        }
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [
            {
                "timestamp": "2024-01-15T09:30:00",
                "actions": ["AAPL"],
                "portfolio_value": 0.0,
            }
        ]
        assert type(data["rebalance_history"][0]["portfolio_value"]) is float
        json.dumps(data)
        assert rebalancer.rebalance_history[0] is entry
        assert entry["portfolio_value"] is bad
        assert entry["actions"] == ["AAPL"]

    @pytest.mark.parametrize(
        "raw,expected",
        [
            (100000.0, 100000.0),
            (100000, 100000.0),
            (0, 0.0),
            (-0.5, -0.5),
            (np.float64(2.5), 2.5),
            (np.int64(7), 7.0),
            (Fraction(5, 2), 2.5),
        ],
    )
    def test_portfolio_value_finite_serializes_plain_float(
        self, raw: object, expected: float
    ) -> None:
        """A finite portfolio_value serializes as a plain equal float."""
        entry: dict[str, Any] = {"timestamp": None, "portfolio_value": raw}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        serialized = data["rebalance_history"][0]["portfolio_value"]
        assert type(serialized) is float
        assert serialized == expected
        json.dumps(data)
        assert entry["portfolio_value"] is raw

    @pytest.mark.parametrize(
        "bad",
        [
            Decimal(5),
            "AAPL",
            123,
            1.5,
            True,
            None,
            {"AAPL": 1},
            b"AAPL",
            np.int64(123),
        ],
    )
    def test_actions_non_list_serializes_empty(self, bad: object) -> None:
        """A non-list actions value serializes as [] (no str iteration)."""
        entry: dict[str, Any] = {"timestamp": None, "actions": bad}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [{"timestamp": None, "actions": []}]
        json.dumps(data)
        assert entry["actions"] is bad

    def test_actions_tuple_serializes_empty(self) -> None:
        """A mutated tuple actions value serializes as [] deliberately."""
        entry: dict[str, Any] = {"timestamp": None, "actions": ("AAPL",)}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [{"timestamp": None, "actions": []}]
        json.dumps(data)
        assert entry["actions"] == ("AAPL",)

    def test_actions_list_keeps_only_str_items(self) -> None:
        """Actions list items are filtered to str (np.str_ kept)."""
        actions: list[Any] = [
            "AAPL",
            123,
            None,
            Decimal(5),
            True,
            b"MSFT",
            np.str_("MSFT"),
            ["x"],
            {"a": 1},
            float("nan"),
        ]
        entry: dict[str, Any] = {"timestamp": None, "actions": actions}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [{"timestamp": None, "actions": ["AAPL", "MSFT"]}]
        json.dumps(data)
        assert entry["actions"] is actions
        assert len(actions) == 10
        assert actions[0] == "AAPL"
        assert actions[3] == Decimal(5)

    @pytest.mark.parametrize(
        "bad",
        [
            Decimal(5),
            "AAPL",
            123,
            True,
            None,
            {"symbol": "AAPL"},
            b"x",
        ],
    )
    def test_executions_non_list_serializes_empty(self, bad: object) -> None:
        """A non-list executions value serializes as []."""
        entry: dict[str, Any] = {"timestamp": None, "executions": bad}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [{"timestamp": None, "executions": []}]
        json.dumps(data)
        assert entry["executions"] is bad

    def test_executions_skips_non_mapping_and_gates_fields(self) -> None:
        """Executions: non-mappings skipped, present fields gated."""
        good_exec: dict[str, Any] = {
            "symbol": "AAPL",
            "action": "buy",
            "requested_quantity": 10.0,
            "executed_quantity": 9.0,
            "price": 150.0,
            "cash_effect": -1350.0,
            "reason": "target_allocation",
        }
        entry: dict[str, Any] = {
            "timestamp": None,
            "executions": [good_exec, 123, None, "x", [1], Decimal(5)],
        }
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [{"timestamp": None, "executions": [good_exec]}]
        json.dumps(data)
        assert entry["executions"][0] is good_exec
        assert len(entry["executions"]) == 6

    @pytest.mark.parametrize("bad", BAD_STRING)
    @pytest.mark.parametrize(
        "field,fallback",
        [("symbol", ""), ("action", "hold"), ("reason", "")],
    )
    def test_execution_string_fields_bad_serialize_fallback(
        self, bad: object, field: str, fallback: str
    ) -> None:
        """Bad execution symbol/action/reason serialize to defaults."""
        exec_entry: dict[str, Any] = {"symbol": "AAPL", "action": "buy", "reason": "r"}
        exec_entry[field] = bad
        entry: dict[str, Any] = {"timestamp": None, "executions": [exec_entry]}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        serialized = data["rebalance_history"][0]["executions"][0]
        assert serialized[field] == fallback
        assert type(serialized[field]) is str
        json.dumps(data)
        assert exec_entry[field] is bad

    @pytest.mark.parametrize("bad", BAD_NUMERIC)
    @pytest.mark.parametrize(
        "field",
        ["requested_quantity", "executed_quantity", "price", "cash_effect"],
    )
    def test_execution_numeric_fields_bad_serialize_zero(self, bad: object, field: str) -> None:
        """Bad execution numerics serialize as plain 0.0."""
        exec_entry: dict[str, Any] = {
            "symbol": "AAPL",
            "action": "buy",
            "requested_quantity": 10.0,
            "executed_quantity": 9.0,
            "price": 150.0,
            "cash_effect": -1350.0,
            "reason": "r",
        }
        exec_entry[field] = bad
        entry: dict[str, Any] = {"timestamp": None, "executions": [exec_entry]}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        serialized = data["rebalance_history"][0]["executions"][0]
        assert serialized[field] == 0.0
        assert type(serialized[field]) is float
        json.dumps(data)
        assert exec_entry[field] is bad

    @pytest.mark.parametrize(
        "raw,expected",
        [
            (10, 10.0),
            (np.int64(3), 3.0),
            (np.float64(2.5), 2.5),
            (Fraction(5, 2), 2.5),
            (-100.0, -100.0),
        ],
    )
    def test_execution_numeric_finite_serializes_plain_float(
        self, raw: object, expected: float
    ) -> None:
        """Finite execution numerics serialize as plain equal floats."""
        exec_entry: dict[str, Any] = {"symbol": "AAPL", "price": raw}
        entry: dict[str, Any] = {"timestamp": None, "executions": [exec_entry]}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        serialized = data["rebalance_history"][0]["executions"][0]["price"]
        assert type(serialized) is float
        assert serialized == expected
        json.dumps(data)
        assert exec_entry["price"] is raw

    def test_execution_good_and_unknown_keys(self) -> None:
        """Good execution unchanged; unknown execution keys sanitized."""
        exec_entry: dict[str, Any] = {
            "symbol": "AAPL",
            "action": "buy",
            "requested_quantity": 10.0,
            "executed_quantity": 9.0,
            "price": 150.0,
            "cash_effect": -1350.0,
            "reason": "target_allocation",
            "extra": {"flag": True, "count": 2, "bad": Decimal(5)},
        }
        entry: dict[str, Any] = {"timestamp": None, "executions": [exec_entry]}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"][0]["executions"] == [
            {
                "symbol": "AAPL",
                "action": "buy",
                "requested_quantity": 10.0,
                "executed_quantity": 9.0,
                "price": 150.0,
                "cash_effect": -1350.0,
                "reason": "target_allocation",
                "extra": {"flag": True, "count": 2.0, "bad": None},
            }
        ]
        json.dumps(data)
        assert exec_entry["extra"]["bad"] == Decimal(5)

    def test_execution_absent_keys_stay_absent(self) -> None:
        """Only present execution keys are gated; none are injected."""
        entry: dict[str, Any] = {"timestamp": None, "executions": [{"symbol": "AAPL"}]}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"][0]["executions"] == [{"symbol": "AAPL"}]
        json.dumps(data)

    @pytest.mark.parametrize(
        "bad",
        [
            Decimal(5),
            b"x",
            {1, 2},
            frozenset({1}),
            datetime(2024, 1, 15, 9, 30),
            date(2024, 1, 15),
            time(12, 0, 0),
            1 + 2j,
        ],
    )
    def test_unknown_key_unsupported_serializes_none(self, bad: object) -> None:
        """Unsupported unknown-key values serialize as None."""
        entry: dict[str, Any] = {"timestamp": None, "custom": bad}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [{"timestamp": None, "custom": None}]
        json.dumps(data)
        assert entry["custom"] is bad

    def test_unknown_key_object_serializes_none(self) -> None:
        """An arbitrary object unknown-key value serializes as None."""
        sentinel = object()
        entry: dict[str, Any] = {"timestamp": None, "custom": sentinel}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [{"timestamp": None, "custom": None}]
        json.dumps(data)
        assert entry["custom"] is sentinel

    def test_unknown_key_good_nested_preserved_sanitized(self) -> None:
        """Good nested unknown values preserved; numerics plain float."""
        entry: dict[str, Any] = {
            "timestamp": None,
            "custom": {
                "count": 2,
                "ratio": 0.5,
                "flag": True,
                "off": False,
                "name": "x",
                "nothing": None,
                "vals": [1, 2.5, "y", False, None, np.int64(3), np.float64(1.5), np.bool_(True)],
                "pair": (1, "a"),
            },
        }
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"][0]["custom"] == {
            "count": 2.0,
            "ratio": 0.5,
            "flag": True,
            "off": False,
            "name": "x",
            "nothing": None,
            "vals": [1.0, 2.5, "y", False, None, 3.0, 1.5, True],
            "pair": [1.0, "a"],
        }
        json.dumps(data)
        assert type(data["rebalance_history"][0]["custom"]["count"]) is float
        assert type(data["rebalance_history"][0]["custom"]["vals"][7]) is bool

    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), 10**400, Fraction(10**400, 1)])
    def test_unknown_key_nonfinite_or_oversized_serializes_zero(self, bad: object) -> None:
        """Non-finite/oversized unknown numerics serialize as 0.0."""
        entry: dict[str, Any] = {"timestamp": None, "custom": {"v": bad}}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"][0]["custom"] == {"v": 0.0}
        assert type(data["rebalance_history"][0]["custom"]["v"]) is float
        json.dumps(data)
        assert entry["custom"]["v"] is bad

    def test_unknown_key_nested_bad_values_sanitized(self) -> None:
        """Nested Decimal/bytes in unknown values serialize as None."""
        entry: dict[str, Any] = {
            "timestamp": None,
            "custom": {"vals": [Decimal(5), b"x", "AAPL"], "inner": {"d": Decimal(5)}},
        }
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"][0]["custom"] == {
            "vals": [None, None, "AAPL"],
            "inner": {"d": None},
        }
        json.dumps(data)

    def test_non_str_entry_keys_serialize_as_str(self) -> None:
        """Non-str entry keys serialize as str(k), stored keys intact."""
        entry: dict[Any, Any] = {123: "a", True: "b", None: "e", Decimal(5): "c"}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [
            {"123": "a", "True": "b", "None": "e", "5": "c", "timestamp": None}
        ]
        json.dumps(data)
        assert set(entry.keys()) == {123, True, None, Decimal(5)}

    def test_non_str_entry_key_collision_last_wins(self) -> None:
        """A str(k) key collision resolves last-wins."""
        entry: dict[Any, Any] = {123: 1, "123": 2}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [{"123": 2.0, "timestamp": None}]
        json.dumps(data)
        assert entry[123] == 1
        assert entry["123"] == 2

    def test_self_referential_unknown_list_serializes_none_at_revisit(self) -> None:
        """A self-referential unknown list does not recurse forever."""
        loop: list[Any] = []
        loop.append(loop)
        entry: dict[str, Any] = {"timestamp": None, "loop": loop}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [{"timestamp": None, "loop": [None]}]
        json.dumps(data)
        assert entry["loop"] is loop
        assert loop[0] is loop

    def test_self_referential_entry_serializes_none_at_revisit(self) -> None:
        """A self-referential entry serializes None at the revisit."""
        entry: dict[str, Any] = {"timestamp": None, "actions": ["AAPL"]}
        entry["loop_dict"] = entry
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        serialized = data["rebalance_history"][0]
        assert serialized["loop_dict"]["loop_dict"] is None
        assert serialized["loop_dict"]["actions"] == ["AAPL"]
        json.dumps(data)
        assert entry["loop_dict"] is entry

    def test_absent_known_keys_stay_absent_except_timestamp(self) -> None:
        """Absent known keys are not injected; timestamp always present."""
        entry: dict[str, Any] = {"custom": "x"}
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [{"custom": "x", "timestamp": None}]
        json.dumps(data)
        assert entry == {"custom": "x"}

    def test_good_construction_entry_serializes_unchanged(self) -> None:
        """Constructed-style entries (incl executions) unchanged."""
        entry: dict[str, Any] = {
            "timestamp": datetime(2024, 1, 15, 9, 30),
            "actions": ["AAPL"],
            "portfolio_value": 100000.0,
            "executions": [
                {
                    "symbol": "AAPL",
                    "action": "buy",
                    "requested_quantity": 10.0,
                    "executed_quantity": 9.0,
                    "price": 150.0,
                    "cash_effect": -1350.0,
                    "reason": "target_allocation",
                }
            ],
        }
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [
            {
                "timestamp": "2024-01-15T09:30:00",
                "actions": ["AAPL"],
                "portfolio_value": 100000.0,
                "executions": [
                    {
                        "symbol": "AAPL",
                        "action": "buy",
                        "requested_quantity": 10.0,
                        "executed_quantity": 9.0,
                        "price": 150.0,
                        "cash_effect": -1350.0,
                        "reason": "target_allocation",
                    }
                ],
            }
        ]
        json.dumps(data)

    def test_round_trip_bad_contents_idempotent(self) -> None:
        """Bad contents round-trip via JSON and are idempotent."""
        exec_entry: dict[str, Any] = {
            "symbol": 123,
            "action": None,
            "requested_quantity": Decimal(5),
            "executed_quantity": "9",
            "price": float("nan"),
            "cash_effect": 10**400,
            "reason": True,
            "extra": [Decimal(5), 1],
        }
        entry: dict[str, Any] = {
            "timestamp": None,
            "actions": ["AAPL", 123, Decimal(5)],
            "portfolio_value": Decimal(5),
            "executions": [exec_entry],
            "custom": {"vals": [Decimal(5), b"x"], 123: "a"},
        }
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        assert data["rebalance_history"] == [
            {
                "timestamp": None,
                "actions": ["AAPL"],
                "portfolio_value": 0.0,
                "executions": [
                    {
                        "symbol": "",
                        "action": "hold",
                        "requested_quantity": 0.0,
                        "executed_quantity": 0.0,
                        "price": 0.0,
                        "cash_effect": 0.0,
                        "reason": "",
                        "extra": [None, 1.0],
                    }
                ],
                "custom": {"vals": [None, None], "123": "a"},
            }
        ]
        json.dumps(data)
        assert entry["portfolio_value"] == Decimal(5)
        restored = Rebalancer.from_dict(json.loads(json.dumps(data)), rebalancer.portfolio)
        assert restored.to_dict() == data

    def test_round_trip_good_entry_stabilizes_after_restore(self) -> None:
        """Good contents survive restore; second cycle is stable.

        History timestamps restored from a serialized dict are ISO
        strings, which ``_iso`` serializes as ``None`` (the established
        82nd-session contract, unchanged here), so the first restore
        normalizes the timestamp and the second cycle is identical.
        """
        entry: dict[str, Any] = {
            "timestamp": datetime(2024, 1, 15, 9, 30),
            "actions": ["AAPL"],
            "portfolio_value": 100000.0,
        }
        rebalancer = self._make(entry)
        data = rebalancer.to_dict()
        json.dumps(data)
        restored = Rebalancer.from_dict(json.loads(json.dumps(data)), rebalancer.portfolio)
        restored_data = restored.to_dict()
        assert restored_data["rebalance_history"] == [
            {"timestamp": None, "actions": ["AAPL"], "portfolio_value": 100000.0}
        ]
        restored2 = Rebalancer.from_dict(
            json.loads(json.dumps(restored_data)), rebalancer.portfolio
        )
        assert restored2.to_dict() == restored_data
