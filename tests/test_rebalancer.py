"""Tests for the portfolio rebalancer."""

from datetime import datetime
from typing import cast

import pytest

from quant_trading.portfolio.portfolio import Portfolio
from quant_trading.portfolio.rebalancer import (
    RebalanceAction,
    Rebalancer,
    _RebalancePlan,
)
from quant_trading.strategies.base import Signal


class TestRebalanceAction:
    """Tests for RebalanceAction dataclass."""

    def test_rebalance_action_creation(self) -> None:
        """Test creating a RebalanceAction."""
        action = RebalanceAction(
            symbol="AAPL",
            action="buy",
            quantity=10.0,
            reason="target_allocation",
        )
        assert action.symbol == "AAPL"
        assert action.action == "buy"
        assert action.quantity == 10.0
        assert action.reason == "target_allocation"
        assert action.timestamp is not None


class TestRebalancePlan:
    """Tests for the private _RebalancePlan batch-state helper."""

    def test_to_dict(self) -> None:
        plan = _RebalancePlan(cash=10000.0, fee_rate=0.001)
        d = plan.to_dict()
        assert d["cash"] == 10000.0
        assert d["fee_rate"] == 0.001
        assert d["positions"] == {}

    def test_to_dict_with_positions(self) -> None:
        plan = _RebalancePlan(cash=5000.0, fee_rate=0.002, positions={"AAPL": 10.0, "MSFT": 5.0})
        d = plan.to_dict()
        assert d["cash"] == 5000.0
        assert d["fee_rate"] == 0.002
        assert d["positions"] == {"AAPL": 10.0, "MSFT": 5.0}

    def test_from_dict(self) -> None:
        restored = _RebalancePlan.from_dict({"cash": 10000.0, "positions": {"AAPL": 5.0}})
        assert restored.cash == 10000.0
        assert restored.fee_rate == 0.0
        assert restored.positions == {"AAPL": 5.0}

    def test_from_dict_defaults(self) -> None:
        restored = _RebalancePlan.from_dict({})
        assert restored.cash == 0.0
        assert restored.fee_rate == 0.0
        assert restored.positions == {}


class TestRebalancer:
    """Tests for Rebalancer class."""

    def setup_method(self) -> None:
        """Set up test fixtures."""
        self.portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        self.rebalancer = Rebalancer(
            portfolio=self.portfolio,
            frequency="monthly",
            target_allocation={"AAPL": 0.4, "MSFT": 0.6},
            rebalance_threshold=0.05,
        )

    def test_rebalancer_initialization(self) -> None:
        """Test Rebalancer initialization."""
        assert self.rebalancer.portfolio is self.portfolio
        assert self.rebalancer.frequency == "monthly"
        assert self.rebalancer.target_allocation == {"AAPL": 0.4, "MSFT": 0.6}
        assert self.rebalancer.rebalance_threshold == 0.05
        assert self.rebalancer.last_rebalance is None
        assert self.rebalancer.rebalance_history == []

    def test_should_rebalance_first_time(self) -> None:
        """Test should_rebalance returns True on first call."""
        assert self.rebalancer.should_rebalance() is True

    def test_should_rebalance_daily(self) -> None:
        """Test should_rebalance with daily frequency."""
        rebalancer = Rebalancer(self.portfolio, frequency="daily")
        rebalancer.last_rebalance = datetime.now()
        assert rebalancer.should_rebalance() is False

    def test_should_rebalance_weekly(self) -> None:
        """Test should_rebalance with weekly frequency."""
        from datetime import timedelta

        rebalancer = Rebalancer(self.portfolio, frequency="weekly")
        rebalancer.last_rebalance = datetime.now() - timedelta(days=3)
        assert rebalancer.should_rebalance() is False
        rebalancer.last_rebalance = datetime.now() - timedelta(days=8)
        assert rebalancer.should_rebalance() is True

    def test_calculate_target_values(self) -> None:
        """Test calculate_target_values."""
        self.portfolio.cash = 100000.0
        self.portfolio.total_value = 100000.0
        targets = self.rebalancer.calculate_target_values()
        assert targets["AAPL"] == 40000.0
        assert targets["MSFT"] == 60000.0

    def test_generate_rebalance_actions_no_holdings(self) -> None:
        """Test generate_rebalance_actions with no current holdings."""
        self.portfolio.cash = 100000.0
        self.portfolio.total_value = 100000.0
        actions = self.rebalancer.generate_rebalance_actions(prices={"AAPL": 150.0, "MSFT": 300.0})
        assert len(actions) == 2
        buy_actions = [a for a in actions if a.action == "buy"]
        assert len(buy_actions) == 2

    def test_generate_rebalance_actions_with_holdings(self) -> None:
        """Test generate_rebalance_actions with existing holdings."""
        self.portfolio.add_holding("AAPL", 200, 150.0)  # $30,000
        self.portfolio.add_holding("MSFT", 100, 300.0)  # $30,000
        self.portfolio.total_value = self.portfolio.cash + self.portfolio.get_holdings_value()

        actions = self.rebalancer.generate_rebalance_actions()
        # AAPL: target 40% of 100k = 40k, current 30k -> buy 10k worth
        # MSFT: target 60% of 100k = 60k, current 30k -> buy 30k worth
        buy_actions = [a for a in actions if a.action == "buy"]
        assert len(buy_actions) == 2

    def test_generate_rebalance_actions_sell(self) -> None:
        """Test generate_rebalance_actions generates sell when over-allocated."""
        # Set up portfolio with too much AAPL
        self.portfolio.add_holding("AAPL", 500, 150.0)  # $75,000 (75%)
        self.portfolio.add_holding("MSFT", 100, 300.0)  # $30,000 (30%)
        self.portfolio.total_value = self.portfolio.cash + self.portfolio.get_holdings_value()

        actions = self.rebalancer.generate_rebalance_actions()
        sell_actions = [a for a in actions if a.action == "sell"]
        assert len(sell_actions) == 1
        assert sell_actions[0].symbol == "AAPL"

    def test_generate_rebalance_actions_with_signals(self) -> None:
        """Test generate_rebalance_actions processes signals."""
        self.portfolio.cash = 100000.0
        self.portfolio.total_value = 100000.0

        signals = [
            Signal(symbol="GOOGL", action="buy", strength=0.8, price=140.0),
        ]
        actions = self.rebalancer.generate_rebalance_actions(
            signals=signals, prices={"AAPL": 150.0, "MSFT": 300.0}
        )

        # Should have actions for AAPL, MSFT (target) + GOOGL (signal)
        assert len(actions) >= 3
        signal_actions = [a for a in actions if a.reason.startswith("signal_")]
        assert len(signal_actions) == 1
        assert signal_actions[0].symbol == "GOOGL"

    def test_generate_rebalance_actions_sell_signal_short(self) -> None:
        """Sell signals on short positions produce a buy-to-close action."""
        self.portfolio.add_holding("AAPL", -50, 150.0)
        self.portfolio.total_value = self.portfolio.cash + self.portfolio.get_holdings_value()
        self.rebalancer.set_target_allocation({})

        signals = [
            Signal(symbol="AAPL", action="sell", strength=1.0, price=150.0),
        ]
        actions = self.rebalancer.generate_rebalance_actions(signals=signals)

        sell_actions = [a for a in actions if a.action == "sell" and a.symbol == "AAPL"]
        assert len(sell_actions) == 1
        assert sell_actions[0].quantity == 50

    def test_generate_rebalance_actions_zero_price_holdings(self) -> None:
        """Test generate_rebalance_actions guards against zero prices in holdings."""
        self.portfolio.add_holding("AAPL", 100, 150.0)  # $15,000
        # Force the holding's current_price to 0 (e.g. stale quote)
        self.portfolio.holdings["AAPL"].current_price = 0.0
        self.portfolio.total_value = self.portfolio.cash + self.portfolio.get_holdings_value()

        actions = self.rebalancer.generate_rebalance_actions(prices={"AAPL": 150.0, "MSFT": 300.0})
        # AAPL target 40% of 100k = 40k, current 15k -> buy 25k worth.
        # With a zero holding price, the prices dict should be used.
        aapl_buys = [a for a in actions if a.symbol == "AAPL" and a.action == "buy"]
        assert len(aapl_buys) == 1
        assert aapl_buys[0].quantity > 0

    def test_generate_rebalance_actions_zero_price_no_prices(self) -> None:
        """Test generate_rebalance_actions produces no buy when no price source exists."""
        self.portfolio.cash = 100000.0
        self.portfolio.total_value = 100000.0
        actions = self.rebalancer.generate_rebalance_actions()
        # No holdings, no prices, no signals -> no actionable buys.
        buy_actions = [a for a in actions if a.action == "buy"]
        assert buy_actions == []

    def test_generate_rebalance_actions_zero_total_value(self) -> None:
        """Test generate_rebalance_actions is a no-op when total_value is zero."""
        self.portfolio.cash = 0.0
        self.portfolio.total_value = 0.0
        actions = self.rebalancer.generate_rebalance_actions(prices={"AAPL": 150.0})
        assert actions == []

    def test_resolve_sell_quantity_zero_price(self) -> None:
        """_resolve_sell_quantity returns 0 when the holding price is zero."""
        self.portfolio.add_holding("AAPL", 100, 150.0)
        self.portfolio.holdings["AAPL"].current_price = 0.0
        assert self.rebalancer._resolve_sell_quantity("AAPL", 1000.0) == 0.0

    def test_resolve_buy_quantity_no_price_source(self) -> None:
        """_resolve_buy_quantity returns 0 when no usable price is available."""
        self.portfolio.cash = 100000.0
        self.portfolio.total_value = 100000.0
        assert self.rebalancer._resolve_buy_quantity("AAPL", 1000.0, None, {}) == 0.0

    def test_generate_rebalance_actions_sell_zero_price(self) -> None:
        """Test sell actions are skipped when the holding price is zero."""
        self.portfolio.add_holding("AAPL", 500, 150.0)  # $75,000 (75%)
        self.portfolio.add_holding("MSFT", 100, 300.0)  # $30,000 (30%)
        self.portfolio.holdings["AAPL"].current_price = 0.0
        self.portfolio.total_value = self.portfolio.cash + self.portfolio.get_holdings_value()

        actions = self.rebalancer.generate_rebalance_actions()
        aapl_sells = [a for a in actions if a.symbol == "AAPL" and a.action == "sell"]
        assert aapl_sells == []

    def test_set_target_allocation(self) -> None:
        """Test set_target_allocation normalizes values."""
        self.rebalancer.set_target_allocation({"AAPL": 0.3, "MSFT": 0.3, "GOOGL": 0.3})
        # Should normalize to sum = 1.0
        total = sum(self.rebalancer.target_allocation.values())
        assert abs(total - 1.0) < 0.01

    def test_get_current_deviation(self) -> None:
        """Test get_current_deviation."""
        self.portfolio.add_holding("AAPL", 200, 150.0)  # $30,000
        self.portfolio.total_value = self.portfolio.cash + self.portfolio.get_holdings_value()

        deviations = self.rebalancer.get_current_deviation()
        # AAPL target 40%, actual 30% -> deviation -10%
        assert "AAPL" in deviations
        assert abs(deviations["AAPL"] - (-0.10)) < 0.02  # Approximately -10%

    def test_needs_rebalance(self) -> None:
        """Test needs_rebalance."""
        # No target allocation -> False
        rebalancer = Rebalancer(self.portfolio)
        assert rebalancer.needs_rebalance() is False

        # With target but no holdings -> True (0% vs target)
        rebalancer = Rebalancer(
            self.portfolio,
            target_allocation={"AAPL": 0.5},
            rebalance_threshold=0.05,
        )
        assert rebalancer.needs_rebalance() is True

        # With target and matching holdings -> False
        self.portfolio.add_holding("AAPL", 500, 100.0)  # $50,000 out of $100,000 = 50%
        self.portfolio.total_value = self.portfolio.cash + self.portfolio.get_holdings_value()
        assert rebalancer.needs_rebalance() is False

    def test_rebalance_history_tracking(self) -> None:
        """Test that rebalance history is tracked."""
        self.portfolio.cash = 100000.0
        self.portfolio.total_value = 100000.0
        self.rebalancer.generate_rebalance_actions()

        assert len(self.rebalancer.rebalance_history) == 1
        history_entry = self.rebalancer.rebalance_history[0]
        assert "timestamp" in history_entry
        assert "actions" in history_entry
        assert "portfolio_value" in history_entry

    def test_should_rebalance_monthly(self) -> None:
        """Test should_rebalance with monthly frequency triggers across month boundaries."""
        from datetime import timedelta

        rebalancer = Rebalancer(self.portfolio, frequency="monthly")
        # Same month -> False
        rebalancer.last_rebalance = datetime.now().replace(day=1)
        assert rebalancer.should_rebalance() is False
        # Previous month -> True
        rebalancer.last_rebalance = datetime.now() - timedelta(days=40)
        assert rebalancer.should_rebalance() is True

    def test_should_rebalance_quarterly(self) -> None:
        """Test should_rebalance with quarterly frequency."""
        from datetime import timedelta

        rebalancer = Rebalancer(self.portfolio, frequency="quarterly")
        # Less than 90 days -> False
        rebalancer.last_rebalance = datetime.now() - timedelta(days=30)
        assert rebalancer.should_rebalance() is False
        # >= 90 days -> True
        rebalancer.last_rebalance = datetime.now() - timedelta(days=95)
        assert rebalancer.should_rebalance() is True

    def test_should_rebalance_unknown_frequency(self) -> None:
        """An unknown frequency is rejected at construction."""
        with pytest.raises(ValueError, match="invalid frequency"):
            Rebalancer(self.portfolio, frequency="yearly")

    def test_rebalancer_invalid_target_allocation_weight(self) -> None:
        """Invalid target_allocation weight raises ValueError."""
        with pytest.raises(ValueError, match="invalid target_allocation"):
            Rebalancer(self.portfolio, target_allocation={"AAPL": float("nan")})
        with pytest.raises(ValueError, match="invalid target_allocation"):
            Rebalancer(self.portfolio, target_allocation={"AAPL": float("inf")})
        with pytest.raises(ValueError, match="invalid target_allocation"):
            Rebalancer(self.portfolio, target_allocation={"AAPL": float("-inf")})
        with pytest.raises(ValueError, match="invalid target_allocation"):
            Rebalancer(self.portfolio, target_allocation={"AAPL": True})
        with pytest.raises(ValueError, match="invalid target_allocation"):
            Rebalancer(self.portfolio, target_allocation={"AAPL": False})
        with pytest.raises(ValueError, match="invalid target_allocation"):
            Rebalancer(
                self.portfolio,
                target_allocation=cast("dict[str, float]", {"AAPL": "0.5"}),
            )

    def test_rebalancer_invalid_rebalance_threshold(self) -> None:
        """Invalid rebalance_threshold raises ValueError."""
        with pytest.raises(ValueError, match="invalid rebalance_threshold"):
            Rebalancer(self.portfolio, rebalance_threshold=-0.1)
        with pytest.raises(ValueError, match="invalid rebalance_threshold"):
            Rebalancer(self.portfolio, rebalance_threshold=1.5)
        with pytest.raises(ValueError, match="invalid rebalance_threshold"):
            Rebalancer(self.portfolio, rebalance_threshold=True)
        with pytest.raises(ValueError, match="invalid rebalance_threshold"):
            Rebalancer(self.portfolio, rebalance_threshold=False)
        with pytest.raises(ValueError, match="invalid rebalance_threshold"):
            Rebalancer(
                self.portfolio,
                rebalance_threshold=cast("float", "0.5"),
            )
        with pytest.raises(ValueError, match="invalid rebalance_threshold"):
            Rebalancer(
                self.portfolio,
                rebalance_threshold=cast("float", None),
            )

    def test_resolve_sell_quantity_uses_holding_price(self) -> None:
        """_resolve_sell_quantity uses holding.current_price when price is None."""
        self.portfolio.add_holding("AAPL", 100, 150.0)
        self.portfolio.holdings["AAPL"].current_price = 155.0
        qty = self.rebalancer._resolve_sell_quantity("AAPL", 1550.0, price=None)
        assert qty == pytest.approx(10.0)

    def test_set_target_allocation_zero_sum_raises(self) -> None:
        """set_target_allocation raises ValueError when fractions sum to zero."""
        with pytest.raises(ValueError, match="must not sum to zero"):
            self.rebalancer.set_target_allocation({"AAPL": 0.0, "MSFT": 0.0})

    def test_should_rebalance_mutated_frequency_returns_false(self) -> None:
        """An unrecognized frequency (e.g. after attribute mutation) returns False.

        The constructor rejects unknown frequencies, but ``frequency`` is a
        public attribute; the check still defends against a mutated value by
        falling through every branch to the final ``return False``
        (quant_trading/portfolio/rebalancer.py:482-485).
        """
        self.rebalancer.last_rebalance = datetime.now()
        self.rebalancer.frequency = "yearly"
        assert self.rebalancer.should_rebalance() is False

    def test_generate_rebalance_actions_zero_deviation_plans_nothing(self) -> None:
        """A symbol exactly at its target deviates by zero and plans no trade.

        When ``diff == 0`` the ``elif diff < 0`` arm is false and the loop
        moves on without an action (quant_trading/portfolio/rebalancer.py:630).
        With a valid non-negative threshold a zero deviation can never enter
        the deviation check (``0 > threshold`` is false), so the threshold is
        mutated to a negative value to make the zero-deviation case reachable
        and assert it still plans nothing.
        """
        portfolio = Portfolio(cash=1000.0, initial_capital=1000.0)
        portfolio.add_holding("AAPL", 10, 100.0)  # $1,000 at $100, cash $0
        rebalancer = Rebalancer(portfolio, target_allocation={"AAPL": 1.0})
        rebalancer.rebalance_threshold = -0.01
        actions = rebalancer.generate_rebalance_actions(prices={"AAPL": 100.0})
        assert actions == []

    def test_resolve_buy_quantity_from_signals(self) -> None:
        """_resolve_buy_quantity derives a price from matching signals when no
        holding or price dict is available."""
        self.portfolio.cash = 100000.0
        self.portfolio.total_value = 100000.0
        # No AAPL holding and no AAPL price in the prices dict, but a buy signal
        # provides a price. The average of matching signal prices is used.
        signals = [
            Signal(symbol="AAPL", action="buy", strength=1.0, price=150.0),
            Signal(symbol="AAPL", action="buy", strength=1.0, price=160.0),
        ]
        quantity = self.rebalancer._resolve_buy_quantity("AAPL", 1000.0, signals, {})
        assert quantity == pytest.approx(1000.0 / 155.0)

    def test_generate_rebalance_actions_within_threshold(self) -> None:
        """No action is generated when deviation is within the rebalance threshold."""
        # AAPL target 40% of 100k = 40k; hold ~40k -> deviation within 5%.
        # MSFT target 60% = 60k; hold exactly 60k.
        self.portfolio.add_holding("AAPL", 267, 150.0)  # $40,050 (~40.05%)
        self.portfolio.add_holding("MSFT", 200, 300.0)  # $60,000 (60%)
        self.portfolio.total_value = 100000.0

        actions = self.rebalancer.generate_rebalance_actions()
        assert actions == []

    def test_generate_rebalance_actions_exact_target_value(self) -> None:
        """No buy/sell when current value exactly equals target (diff == 0)."""
        # AAPL target 40k; hold exactly 40k. diff == 0 so neither buy nor sell arm.
        self.portfolio.add_holding("AAPL", 266, 150.0)  # $39,900
        self.portfolio.add_holding("MSFT", 200, 300.0)  # $60,000
        self.portfolio.holdings["AAPL"].update_price(40000.0 / 266)  # market_value -> 40k
        # The positions are worth exactly $100,000, so the portfolio is fully
        # invested and its total value is $100,000.
        self.portfolio.cash = 0.0

        actions = self.rebalancer.generate_rebalance_actions()
        assert actions == []

    def test_generate_rebalance_actions_buy_signal_in_target_allocation(self) -> None:
        """A buy signal for a symbol already in the target allocation is ignored
        (the buy branch requires the symbol NOT be in target_allocation)."""
        self.portfolio.cash = 100000.0
        self.portfolio.total_value = 100000.0

        signals = [
            Signal(symbol="AAPL", action="buy", strength=0.8, price=150.0),
        ]
        actions = self.rebalancer.generate_rebalance_actions(
            signals=signals, prices={"AAPL": 150.0, "MSFT": 300.0}
        )
        signal_actions = [a for a in actions if a.reason.startswith("signal_")]
        assert signal_actions == []

    def test_generate_rebalance_actions_sell_signal_no_holding(self) -> None:
        """A sell signal for a symbol with no holding produces no sell action."""
        self.portfolio.add_holding("AAPL", 100, 150.0)
        self.portfolio.total_value = self.portfolio.cash + self.portfolio.get_holdings_value()

        signals = [
            Signal(symbol="MSFT", action="sell", strength=1.0, price=300.0),
        ]
        actions = self.rebalancer.generate_rebalance_actions(signals=signals)
        signal_sells = [a for a in actions if a.action == "sell" and a.symbol == "MSFT"]
        assert signal_sells == []

    def test_resolve_buy_quantity_zero_avg_signal_price(self) -> None:
        """_resolve_buy_quantity returns 0 when the average signal price is <= 0."""
        self.portfolio.cash = 100000.0
        self.portfolio.total_value = 100000.0
        signals = [Signal(symbol="AAPL", action="buy", strength=1.0, price=0.0)]
        assert self.rebalancer._resolve_buy_quantity("AAPL", 1000.0, signals, {}) == 0.0

    def test_resolve_sell_quantity_no_holding(self) -> None:
        """_resolve_sell_quantity returns 0 when the symbol has no holding."""
        assert self.rebalancer._resolve_sell_quantity("AAPL", 1000.0) == 0.0

    def test_set_target_allocation_already_normalized(self) -> None:
        """set_target_allocation skips normalization when the sum is ~1.0."""
        self.rebalancer.set_target_allocation({"AAPL": 0.4, "MSFT": 0.6})
        assert self.rebalancer.target_allocation == {"AAPL": 0.4, "MSFT": 0.6}

    def test_generate_rebalance_actions_buy_signal_no_price(self) -> None:
        """A buy signal with no price and a positive diff produces no action
        (the `diff > 0 and signal.price` guard short-circuits to False)."""
        self.portfolio.cash = 100000.0
        self.portfolio.total_value = 100000.0

        signals = [
            Signal(symbol="GOOGL", action="buy", strength=0.8, price=None),
        ]
        actions = self.rebalancer.generate_rebalance_actions(
            signals=signals, prices={"AAPL": 150.0, "MSFT": 300.0}
        )
        signal_actions = [a for a in actions if a.reason.startswith("signal_")]
        assert signal_actions == []

    def test_generate_rebalance_actions_exact_diff_negative_threshold(self) -> None:
        """Positions exactly at target produce no actions (deviation is zero)."""
        rebalancer = Rebalancer(
            self.portfolio,
            target_allocation={"AAPL": 0.4, "MSFT": 0.6},
            rebalance_threshold=0.05,
        )
        self.portfolio.add_holding("AAPL", 266, 150.0)  # $39,900
        self.portfolio.add_holding("MSFT", 200, 300.0)  # $60,000
        self.portfolio.holdings["AAPL"].update_price(40000.0 / 266)  # -> $40,000
        # The positions are worth exactly $100,000, so the portfolio is fully
        # invested and its total value is $100,000.
        self.portfolio.cash = 0.0

        actions = rebalancer.generate_rebalance_actions()
        assert actions == []

    def test_resolve_buy_quantity_negative_signal_price(self) -> None:
        """_resolve_buy_quantity returns 0 when the averaged signal price is <= 0."""
        self.portfolio.cash = 100000.0
        self.portfolio.total_value = 100000.0
        signals = [Signal(symbol="AAPL", action="buy", strength=1.0, price=-5.0)]
        assert self.rebalancer._resolve_buy_quantity("AAPL", 1000.0, signals, {}) == 0.0


class TestFiniteHelper:
    """Tests for the module-level _finite sanitizer."""

    def test_finite_rejects_bool(self):
        """Booleans are rejected even though bool is a subclass of int."""
        from quant_trading.portfolio.rebalancer import _finite

        assert _finite(True) == 0.0
        assert _finite(False) == 0.0

    def test_finite_converts_numeric_string(self):
        """Numeric strings are converted to floats."""
        from quant_trading.portfolio.rebalancer import _finite

        assert _finite("3.14") == 3.14
        assert _finite("42") == 42.0

    def test_finite_rejects_unconvertible_string(self):
        """Unconvertible strings fall back to the default."""
        from quant_trading.portfolio.rebalancer import _finite

        assert _finite("not a number") == 0.0
        assert _finite(None) == 0.0
        assert _finite(object()) == 0.0


class TestRebalancePlanSanitization:
    """Tests for _RebalancePlan input sanitization."""

    def test_rebalance_plan_sanitizes_non_finite_cash(self):
        """Non-finite cash is replaced with 0.0."""
        plan = _RebalancePlan(cash=float("nan"))
        assert plan.cash == 0.0
        plan = _RebalancePlan(cash=float("inf"))
        assert plan.cash == 0.0
        plan = _RebalancePlan(cash=float("-inf"))
        assert plan.cash == 0.0

    def test_rebalance_plan_sanitizes_non_finite_fee_rate(self):
        """Non-finite fee_rate is replaced with 0.0."""
        plan = _RebalancePlan(cash=1000.0, fee_rate=float("nan"))
        assert plan.fee_rate == 0.0


class TestResolvePlanPrice:
    """Tests for _resolve_plan_price signal price resolution."""

    def setup_method(self) -> None:
        self.portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        self.rebalancer = Rebalancer(self.portfolio)

    def test_resolve_plan_price_from_single_signal(self):
        """A single matching signal provides the planning price."""
        self.portfolio.cash = 100000.0
        self.portfolio.total_value = 100000.0
        signals = [Signal(symbol="GOOGL", action="buy", strength=1.0, price=140.0)]
        price = self.rebalancer._resolve_plan_price("GOOGL", {}, signals)
        assert price == 140.0

    def test_resolve_plan_price_signal_avg_non_positive(self):
        """A non-positive averaged signal price falls through to 0.0."""
        self.portfolio.cash = 100000.0
        self.portfolio.total_value = 100000.0
        signals = [Signal(symbol="GOOGL", action="buy", strength=1.0, price=0.0)]
        assert self.rebalancer._resolve_plan_price("GOOGL", {}, signals) == 0.0

    def test_resolve_plan_price_no_signal_price_source(self):
        """No holding, no price, and no usable signal price yields 0.0."""
        self.portfolio.cash = 100000.0
        self.portfolio.total_value = 100000.0
        signals = [Signal(symbol="GOOGL", action="buy", strength=1.0, price=float("nan"))]
        assert self.rebalancer._resolve_plan_price("GOOGL", {}, signals) == 0.0


class TestRebalancerSerialization:
    """Tests for Rebalancer.to_dict / Rebalancer.from_dict."""

    def test_to_dict_contains_all_fields(self) -> None:
        """to_dict exposes all configuration and state fields."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        rebalancer = Rebalancer(
            portfolio,
            frequency="weekly",
            target_allocation={"AAPL": 0.4, "MSFT": 0.6},
            rebalance_threshold=0.05,
        )
        data = rebalancer.to_dict()
        assert set(data) == {
            "frequency",
            "target_allocation",
            "rebalance_threshold",
            "last_rebalance",
            "rebalance_history",
            "risk_manager_config",
        }
        assert data["frequency"] == "weekly"
        assert data["target_allocation"] == {"AAPL": 0.4, "MSFT": 0.6}
        assert data["rebalance_threshold"] == 0.05
        assert data["last_rebalance"] is None
        assert data["rebalance_history"] == []
        assert data["risk_manager_config"] is None

    def test_to_dict_with_history_and_last_rebalance(self) -> None:
        """to_dict serializes rebalance history and last_rebalance."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        rebalancer = Rebalancer(portfolio, frequency="monthly", target_allocation={"AAPL": 0.5})
        # Generate some actions to create history
        portfolio.cash = 100000.0
        portfolio.total_value = 100000.0
        rebalancer.generate_rebalance_actions(prices={"AAPL": 150.0})
        data = rebalancer.to_dict()
        assert data["last_rebalance"] is not None
        assert len(data["rebalance_history"]) == 1
        history_entry = data["rebalance_history"][0]
        assert "timestamp" in history_entry
        assert "actions" in history_entry
        assert "portfolio_value" in history_entry

    def test_to_dict_with_risk_manager(self) -> None:
        """to_dict includes risk_manager_config when a risk manager is configured."""
        from quant_trading.risk.manager import RiskManager

        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        risk_manager = RiskManager(
            initial_capital=100000.0,
            max_position_size=0.1,
            max_portfolio_risk=0.02,
        )
        rebalancer = Rebalancer(
            portfolio,
            frequency="monthly",
            target_allocation={"AAPL": 0.5},
            risk_manager=risk_manager,
        )
        data = rebalancer.to_dict()
        assert data["risk_manager_config"] is not None
        assert data["risk_manager_config"]["max_position_size"] == 0.1
        assert data["risk_manager_config"]["max_portfolio_risk"] == 0.02

    def test_from_dict_round_trip(self) -> None:
        """from_dict(to_dict(rebalancer)) restores the rebalancer configuration."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        rebalancer = Rebalancer(
            portfolio,
            frequency="quarterly",
            target_allocation={"AAPL": 0.3, "MSFT": 0.7},
            rebalance_threshold=0.02,
        )
        data = rebalancer.to_dict()
        restored = Rebalancer.from_dict(data, portfolio)
        assert restored.frequency == "quarterly"
        assert restored.target_allocation == {"AAPL": 0.3, "MSFT": 0.7}
        assert restored.rebalance_threshold == 0.02
        assert restored.last_rebalance is None
        assert restored.rebalance_history == []
        assert restored.risk_manager is None

    def test_from_dict_restores_history_and_last_rebalance(self) -> None:
        """from_dict restores rebalance history and last_rebalance."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        rebalancer = Rebalancer(portfolio, frequency="daily", target_allocation={"AAPL": 0.5})
        portfolio.cash = 100000.0
        portfolio.total_value = 100000.0
        rebalancer.generate_rebalance_actions(prices={"AAPL": 150.0})
        data = rebalancer.to_dict()
        restored = Rebalancer.from_dict(data, portfolio)
        assert restored.last_rebalance is not None
        assert len(restored.rebalance_history) == 1
        history_entry = restored.rebalance_history[0]
        assert "timestamp" in history_entry
        assert "actions" in history_entry
        assert "portfolio_value" in history_entry

    def test_from_dict_with_risk_manager_config(self) -> None:
        """from_dict reconstructs the risk manager from its config."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        rebalancer = Rebalancer(
            portfolio,
            frequency="monthly",
            target_allocation={"AAPL": 0.5},
            rebalance_threshold=0.05,
        )
        # Manually add a risk_manager_config to the serialized data
        data = rebalancer.to_dict()
        data["risk_manager_config"] = {
            "max_position_size": 0.2,
            "max_portfolio_risk": 0.03,
            "max_leverage": 1.0,
            "stop_loss_pct": 0.05,
            "take_profit_pct": 0.15,
            "max_drawdown": 0.2,
            "max_positions": 20,
        }
        restored = Rebalancer.from_dict(data, portfolio)
        assert restored.risk_manager is not None
        assert restored.risk_manager.portfolio_limit.max_position_size == 0.2
        assert restored.risk_manager.portfolio_limit.max_portfolio_risk == 0.03

    def test_from_dict_explicit_risk_manager_overrides_config(self) -> None:
        """An explicit risk_manager argument overrides the config."""
        from quant_trading.risk.manager import RiskManager

        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        rebalancer = Rebalancer(
            portfolio,
            frequency="monthly",
            target_allocation={"AAPL": 0.5},
        )
        data = rebalancer.to_dict()
        data["risk_manager_config"] = {
            "max_position_size": 0.1,
            "max_portfolio_risk": 0.02,
            "max_leverage": 1.0,
            "stop_loss_pct": 0.05,
            "take_profit_pct": 0.15,
            "max_drawdown": 0.2,
            "max_positions": 20,
        }
        explicit_rm = RiskManager(
            initial_capital=100000.0,
            max_position_size=0.5,
            max_portfolio_risk=0.1,
        )
        restored = Rebalancer.from_dict(data, portfolio, risk_manager=explicit_rm)
        assert restored.risk_manager is explicit_rm
        assert restored.risk_manager.portfolio_limit.max_position_size == 0.5
        assert restored.risk_manager.portfolio_limit.max_portfolio_risk == 0.1

    def test_from_dict_sanitizes_invalid_fields(self) -> None:
        """from_dict sanitizes invalid frequency, threshold, and allocation."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        data = {
            "frequency": "yearly",  # invalid
            "target_allocation": {"AAPL": "0.5", "MSFT": float("nan")},  # string and NaN
            "rebalance_threshold": 1.5,  # out of range
            "last_rebalance": "not-a-date",
            "rebalance_history": "not-a-list",
            "risk_manager_config": "not-a-dict",
        }
        restored = Rebalancer.from_dict(data, portfolio)
        assert restored.frequency == "yearly"  # stored as-is, validated on should_rebalance
        assert restored.target_allocation == {"AAPL": 0.5, "MSFT": 0.0}
        assert restored.rebalance_threshold == 0.05  # defaulted
        assert restored.last_rebalance is None
        assert restored.rebalance_history == []
        assert restored.risk_manager is None

    def test_from_dict_non_dict_target_allocation(self) -> None:
        """from_dict handles non-dict target_allocation by defaulting to empty dict."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        data = {
            "target_allocation": ["AAPL", "MSFT"],  # list instead of dict
        }
        restored = Rebalancer.from_dict(data, portfolio)
        assert restored.target_allocation == {}

    def test_from_dict_target_allocation_unconvertible_values(self) -> None:
        """from_dict handles unconvertible values in target_allocation."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        data = {
            "target_allocation": {
                "AAPL": "not-a-number",
                "MSFT": None,
                "GOOGL": object(),
            },
        }
        restored = Rebalancer.from_dict(data, portfolio)
        assert restored.target_allocation == {"AAPL": 0.0, "MSFT": 0.0, "GOOGL": 0.0}

    @pytest.mark.parametrize(
        "threshold",
        ["abc", None, [], {}, True, False, float("nan"), float("inf")],
    )
    def test_from_dict_sanitizes_invalid_threshold(self, threshold: object) -> None:
        """from_dict defaults an unconvertible/bool threshold to 0.05 instead of raising."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        data = {"rebalance_threshold": threshold}
        restored = Rebalancer.from_dict(data, portfolio)
        assert restored.rebalance_threshold == 0.05

    def test_from_dict_accepts_numeric_string_threshold(self) -> None:
        """from_dict keeps the lenient float() handling of numeric-string thresholds."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        restored = Rebalancer.from_dict({"rebalance_threshold": "0.5"}, portfolio)
        assert restored.rebalance_threshold == 0.5

    def test_from_dict_bool_target_allocation_values_sanitize_to_zero(self) -> None:
        """from_dict sanitizes bool allocation weights to 0.0, not 1.0/0.0-as-number."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        data = {"target_allocation": {"AAPL": True, "MSFT": False}}
        restored = Rebalancer.from_dict(data, portfolio)
        assert restored.target_allocation == {"AAPL": 0.0, "MSFT": 0.0}

    def test_from_dict_last_rebalance_as_datetime(self) -> None:
        """from_dict preserves datetime objects for last_rebalance."""
        from datetime import datetime

        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        dt = datetime(2024, 1, 15, 10, 30)
        data = {
            "last_rebalance": dt,
        }
        restored = Rebalancer.from_dict(data, portfolio)
        assert restored.last_rebalance == dt


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
