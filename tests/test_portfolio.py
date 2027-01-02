"""Tests for the portfolio data structures."""

import json
from datetime import date, datetime, time, timezone
from decimal import Decimal
from fractions import Fraction
from typing import cast

import numpy as np
import pandas as pd
import pytest

from quant_trading.portfolio.portfolio import Holding, Portfolio


class TestHolding:
    """Tests for the Holding dataclass."""

    def test_unrealized_pnl_zero_quantity(self) -> None:
        """unrealized_pnl returns 0 when quantity is zero."""
        holding = Holding(symbol="AAPL", quantity=0, avg_cost=100.0, current_price=150.0)
        assert holding.unrealized_pnl == 0.0

    def test_unrealized_pnl_zero_cost(self) -> None:
        """unrealized_pnl returns 0 when avg_cost is zero."""
        holding = Holding(symbol="AAPL", quantity=100, avg_cost=0.0, current_price=150.0)
        assert holding.unrealized_pnl == 0.0

    def test_unrealized_pnl_positive(self) -> None:
        """unrealized_pnl computes for a profitable holding."""
        holding = Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=150.0)
        assert holding.unrealized_pnl == 5000.0

    def test_unrealized_pnl_pct_zero_cost(self) -> None:
        """unrealized_pnl_pct returns 0 when avg_cost is zero."""
        holding = Holding(symbol="AAPL", quantity=100, avg_cost=0.0, current_price=150.0)
        assert holding.unrealized_pnl_pct == 0.0

    def test_unrealized_pnl_pct(self) -> None:
        """unrealized_pnl_pct computes the percentage gain."""
        holding = Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=150.0)
        assert holding.unrealized_pnl_pct == pytest.approx(0.5)

    def test_unrealized_pnl_pct_short(self) -> None:
        """unrealized_pnl_pct is the negation of the long's for a short."""
        holding = Holding(symbol="AAPL", quantity=-100, avg_cost=100.0, current_price=150.0)
        assert holding.unrealized_pnl == pytest.approx(-5000.0)
        assert holding.unrealized_pnl_pct == pytest.approx(-0.5)

    def test_unrealized_pnl_pct_zero_quantity(self) -> None:
        """unrealized_pnl_pct returns 0 when quantity is zero."""
        holding = Holding(symbol="AAPL", quantity=0, avg_cost=100.0, current_price=150.0)
        assert holding.unrealized_pnl_pct == 0.0

    def test_to_position(self) -> None:
        """to_position converts a Holding to a Position."""
        holding = Holding(
            symbol="AAPL", quantity=100, avg_cost=100.0, current_price=150.0, market_value=15000.0
        )
        position = holding.to_position()
        assert position.symbol == "AAPL"
        assert position.quantity == 100
        assert position.avg_price == 100.0
        assert position.current_price == 150.0
        assert position.unrealized_pnl == 5000.0

    def test_update_price(self) -> None:
        """update_price recalculates market value."""
        holding = Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=100.0)
        holding.update_price(120.0)
        assert holding.current_price == 120.0
        assert holding.market_value == 12000.0

    def test_update_price_non_finite_price(self) -> None:
        """update_price with a non-finite price keeps current_price and zeroes market value."""
        holding = Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=100.0)
        holding.update_price(float("nan"))
        assert holding.current_price == 100.0
        assert holding.market_value == 0.0
        holding.update_price(float("inf"))
        assert holding.current_price == 100.0
        assert holding.market_value == 0.0

    def test_update_price_finite_overflow_keeps_last_value(self) -> None:
        """A finite price whose value overflows keeps the last consistent price."""
        holding = Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=100.0)
        holding.update_price(1e308)  # 100 * 1e308 overflows to inf

        assert holding.current_price == 100.0
        assert holding.market_value == 10000.0


class TestPortfolio:
    """Tests for the Portfolio dataclass."""

    def test_portfolio_default_init(self) -> None:
        """Portfolio with no cash sets initial_capital to 0.0."""
        portfolio = Portfolio()
        assert portfolio.initial_capital == 0.0
        assert portfolio.cash == 0.0

    def test_portfolio_total_value_already_set(self) -> None:
        """When total_value is non-zero, __post_init__ skips the auto-derivation
        (the `if self.total_value == 0` False branch, 67->exit)."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0, total_value=250000.0)
        assert portfolio.total_value == 250000.0

    def test_portfolio_cash_only_init(self) -> None:
        """Portfolio infers initial_capital from cash when cash provided."""
        portfolio = Portfolio(cash=100000.0)
        assert portfolio.initial_capital == 100000.0

    def test_get_position_value_missing_symbol(self) -> None:
        """get_position_value returns 0 for unknown symbols."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        assert portfolio.get_position_value("MISSING") == 0.0

    def test_get_position_pct_zero_value(self) -> None:
        """get_position_pct returns 0 when total_value is non-positive."""
        portfolio = Portfolio()
        assert portfolio.get_position_pct("AAPL") == 0.0

    def test_get_position_pct(self) -> None:
        """get_position_pct computes percentage allocation."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 50.0)
        assert portfolio.get_position_pct("AAPL") == pytest.approx(5000.0 / portfolio.total_value)

    def test_get_allocation_zero_value(self) -> None:
        """get_allocation returns empty dict when total_value is non-positive."""
        portfolio = Portfolio()
        assert portfolio.get_allocation() == {}

    def test_add_holding_net_zero(self) -> None:
        """A position that is fully offset is removed from the portfolio."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        # Short to exactly offset the long position
        portfolio.add_holding("AAPL", -100, 100.0)
        assert "AAPL" not in portfolio.holdings

    def test_remove_holding_no_symbol(self) -> None:
        """remove_holding returns 0.0 for an unknown symbol."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        assert portfolio.remove_holding("MISSING", 10, 100.0) == 0.0

    def test_remove_holding_full(self) -> None:
        """remove_holding deletes the holding when fully sold."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        proceeds = portfolio.remove_holding("AAPL", 100, 110.0)
        assert "AAPL" not in portfolio.holdings
        assert proceeds == 11000.0

    def test_remove_holding_partial_keeps_pos(self) -> None:
        """remove_holding keeps the holding when partially sold."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.remove_holding("AAPL", 40, 110.0)
        assert "AAPL" in portfolio.holdings
        assert portfolio.holdings["AAPL"].quantity == 60

    def test_add_holding_existing_averaging(self) -> None:
        """add_holding to an existing holding averages the cost basis."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.add_holding("AAPL", 50, 120.0)
        assert portfolio.holdings["AAPL"].quantity == 150
        assert portfolio.holdings["AAPL"].avg_cost == pytest.approx((10000.0 + 6000.0) / 150)

    def test_add_holding_capitalizes_entry_fees(self) -> None:
        """A new long position costs at price including commission and slippage."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 10, 100.0, commission=0.001, slippage=0.0005)
        assert portfolio.holdings["AAPL"].quantity == 10
        assert portfolio.holdings["AAPL"].avg_cost == pytest.approx(100.0 * (1 + 0.001 + 0.0005))
        assert portfolio.cash == pytest.approx(100000.0 - 10 * 100.0 * (1 + 0.001 + 0.0005))

    def test_add_holding_averaging_includes_entry_fees(self) -> None:
        """Lots added to a long are averaged at their fee-inclusive cost."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0, commission=0.001, slippage=0.0005)
        portfolio.add_holding("AAPL", 50, 120.0, commission=0.001, slippage=0.0005)
        assert portfolio.holdings["AAPL"].quantity == 150
        expected = (100 * 100.0 * 1.0015 + 50 * 120.0 * 1.0015) / 150
        assert portfolio.holdings["AAPL"].avg_cost == pytest.approx(expected)

    def test_short_position_keeps_execution_price_as_basis(self) -> None:
        """A new short position keeps the execution price as its basis."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", -100, 100.0, commission=0.001, slippage=0.0005)
        assert portfolio.holdings["AAPL"].quantity == -100
        assert portfolio.holdings["AAPL"].avg_cost == pytest.approx(100.0)

    def test_add_holding_partial_reduction_keeps_basis(self) -> None:
        """Reducing a long leaves the remaining basis untouched."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.add_holding("AAPL", -40, 110.0)
        holding = portfolio.holdings["AAPL"]
        assert holding.quantity == 60
        assert holding.avg_cost == pytest.approx(100.0)
        # Cash is credited with the net proceeds of the reduction.
        assert portfolio.cash == pytest.approx(100000.0 - 100 * 100.0 + 40 * 110.0)

    def test_add_holding_reduction_larger_than_position_is_capped(self) -> None:
        """A reduction sells only what is held and credits only that much cash."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.add_holding("AAPL", -150, 110.0)
        assert "AAPL" not in portfolio.holdings
        assert portfolio.cash == pytest.approx(100000.0 - 100 * 100.0 + 100 * 110.0)

    def test_add_holding_grows_an_existing_short(self) -> None:
        """Selling more of an open short grows it instead of replacing it."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", -100, 100.0)
        portfolio.add_holding("AAPL", -50, 120.0)
        holding = portfolio.holdings["AAPL"]
        assert holding.quantity == -150
        assert holding.avg_cost == pytest.approx((100 * 100.0 + 120 * 50.0) / 150)
        assert portfolio.cash == pytest.approx(100000.0 + 100 * 100.0 + 50 * 120.0)

    def test_add_holding_reduces_an_existing_short(self) -> None:
        """Buying back an open short reduces it instead of flipping the sign."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", -100, 100.0)
        portfolio.add_holding("AAPL", 40, 90.0)
        holding = portfolio.holdings["AAPL"]
        assert holding.quantity == -60
        assert holding.avg_cost == pytest.approx(100.0)
        assert portfolio.cash == pytest.approx(100000.0 + 100 * 100.0 - 40 * 90.0)

    def test_add_holding_zero_quantity_creates_no_position(self) -> None:
        """A zero-sized trade does not create a position."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 0, 100.0)
        assert "AAPL" not in portfolio.holdings
        assert portfolio.cash == 100000.0

    def test_remove_holding_covers_a_short(self) -> None:
        """remove_holding buys back a short position."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", -100, 100.0)
        cash_effect = portfolio.remove_holding("AAPL", 40, 90.0)
        holding = portfolio.holdings["AAPL"]
        assert holding.quantity == -60
        assert holding.avg_cost == pytest.approx(100.0)
        assert cash_effect == pytest.approx(-40 * 90.0)
        assert portfolio.cash == pytest.approx(100000.0 + 100 * 100.0 - 40 * 90.0)

    def test_remove_holding_fully_covers_a_short(self) -> None:
        """remove_holding deletes the position when the short is fully covered."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", -100, 100.0)
        portfolio.remove_holding("AAPL", 100, 90.0)
        assert "AAPL" not in portfolio.holdings
        assert portfolio.cash == pytest.approx(100000.0 + 100 * 100.0 - 100 * 90.0)

    def test_update_prices_existing(self) -> None:
        """update_prices recalculates market value for held symbols."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.update_prices({"AAPL": 120.0})
        assert portfolio.holdings["AAPL"].current_price == 120.0
        assert portfolio.holdings["AAPL"].market_value == 12000.0

    def test_update_prices_unknown_symbol(self) -> None:
        """update_prices ignores unknown symbols in the price dict."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.update_prices({"UNKNOWN": 99.0})
        assert portfolio.holdings["AAPL"].current_price == 100.0

    def test_update_prices_finite_overflow_keeps_last_value(self) -> None:
        """update_prices skips a price that would overflow the position value."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.update_prices({"AAPL": 1e308})  # 100 * 1e308 overflows

        holding = portfolio.holdings["AAPL"]
        assert holding.current_price == 100.0
        assert holding.market_value == 10000.0
        assert portfolio.total_value == pytest.approx(100000.0)

    def test_get_positions(self) -> None:
        """get_positions returns Position objects for all holdings."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        positions = portfolio.get_positions()
        assert "AAPL" in positions
        assert positions["AAPL"].quantity == 100

    def test_get_position(self) -> None:
        """get_position returns the Position of a single held symbol."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 150.0)
        position = portfolio.get_position("AAPL")
        assert position is not None
        assert position.symbol == "AAPL"
        assert position.quantity == 100
        assert position.avg_price == 150.0

    def test_get_position_missing_symbol(self) -> None:
        """get_position returns None for a symbol that is not held."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        assert portfolio.get_position("AAPL") is None

    def test_reset(self) -> None:
        """reset clears the portfolio back to a single cash balance."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.reset(200000.0)
        assert portfolio.cash == 200000.0
        assert len(portfolio.holdings) == 0
        assert portfolio.total_value == 200000.0
        assert portfolio.initial_capital == 200000.0
        assert portfolio.last_rebalance is None

    def test_summary(self) -> None:
        """summary returns a populated summary dict."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)

        summary = portfolio.summary()
        assert "total_value" in summary
        assert summary["total_value"] == portfolio.total_value
        assert summary["cash"] == portfolio.cash
        assert summary["holdings_value"] == portfolio.get_holdings_value()
        assert summary["num_positions"] == 1
        assert "AAPL" in summary["allocation"]
        assert summary["pnl"] == pytest.approx(portfolio.total_value - 100000.0)
        assert summary["pnl_pct"] == pytest.approx(
            (portfolio.total_value - 100000.0) / 100000.0 * 100
        )

    def test_summary_zero_capital(self) -> None:
        """summary pnls are 0 when initial_capital is 0."""
        portfolio = Portfolio()
        summary = portfolio.summary()
        assert summary["pnl_pct"] == 0

    def test_get_allocation_short_positions_signed(self) -> None:
        """get_allocation with use_absolute=False returns signed weights for shorts."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", -100, 100.0)  # Short position
        allocation = portfolio.get_allocation(use_absolute=False)
        # Short position has negative market value
        assert "AAPL" in allocation
        assert allocation["AAPL"] < 0

    def test_get_allocation_short_positions_absolute(self) -> None:
        """get_allocation with use_absolute=True returns positive weights for shorts."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", -100, 100.0)  # Short position
        allocation = portfolio.get_allocation(use_absolute=True)
        assert "AAPL" in allocation
        assert allocation["AAPL"] > 0

    def test_get_net_allocation_short_positions(self) -> None:
        """get_net_allocation returns signed weights with shorts negative."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", -100, 100.0)
        net_alloc = portfolio.get_net_allocation()
        assert net_alloc["AAPL"] < 0
        assert net_alloc == portfolio.get_allocation(use_absolute=False)

    def test_get_gross_allocation_short_positions(self) -> None:
        """get_gross_allocation returns absolute weights with shorts positive."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", -100, 100.0)
        gross_alloc = portfolio.get_gross_allocation()
        assert gross_alloc["AAPL"] > 0
        assert gross_alloc == portfolio.get_allocation(use_absolute=True)

    def test_allocation_invariants_mixed_long_short(self) -> None:
        """Test allocation invariants with mixed long and short positions."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)  # Long
        portfolio.add_holding("GOOG", -50, 200.0)  # Short

        net_alloc = portfolio.get_net_allocation()
        gross_alloc = portfolio.get_gross_allocation()

        # Net allocation: long positive, short negative
        assert net_alloc["AAPL"] > 0
        assert net_alloc["GOOG"] < 0

        # Gross allocation: both positive
        assert gross_alloc["AAPL"] > 0
        assert gross_alloc["GOOG"] > 0

        # Invariants
        # Sum of absolute values for gross should equal sum of abs for all
        assert sum(gross_alloc.values()) == pytest.approx(sum(abs(v) for v in net_alloc.values()))
        # Net and gross should have same magnitude per position
        for sym in net_alloc:
            assert abs(net_alloc[sym]) == pytest.approx(abs(gross_alloc[sym]))

    def test_allocation_invariants_long_only(self) -> None:
        """Test allocation invariants for long-only portfolio."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)

        net_alloc = portfolio.get_net_allocation()
        gross_alloc = portfolio.get_gross_allocation()

        # For long positions, net and gross should be identical
        assert net_alloc["AAPL"] == pytest.approx(gross_alloc["AAPL"])
        assert net_alloc["AAPL"] > 0

    # -- Exact-value short position tests -----------------------------------

    def test_get_allocation_short_exact_values(self) -> None:
        """get_allocation computes exact signed weights for a short."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        # Shorting credits cash equal to market value, so total_value is unchanged.
        portfolio.add_holding("AAPL", -100, 100.0)
        alloc = portfolio.get_allocation(use_absolute=False)
        assert alloc["AAPL"] == pytest.approx(-10000.0 / 100000.0)

    def test_get_gross_allocation_short_exact_values(self) -> None:
        """get_gross_allocation computes exact absolute weights for a short."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", -100, 100.0)
        gross = portfolio.get_gross_allocation()
        assert gross["AAPL"] == pytest.approx(10000.0 / 100000.0)

    def test_get_net_allocation_equals_signed_allocation(self) -> None:
        """get_net_allocation is identical to get_allocation(use_absolute=False)."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", -100, 100.0)
        assert portfolio.get_net_allocation() == portfolio.get_allocation(use_absolute=False)

    def test_get_gross_allocation_equals_absolute_allocation(self) -> None:
        """get_gross_allocation is identical to get_allocation(use_absolute=True)."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", -100, 100.0)
        assert portfolio.get_gross_allocation() == portfolio.get_allocation(use_absolute=True)

    def test_allocation_invariants_short_only(self) -> None:
        """Invariants hold for a short-only portfolio."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", -100, 100.0)
        portfolio.add_holding("GOOG", -50, 200.0)

        net = portfolio.get_net_allocation()
        gross = portfolio.get_gross_allocation()

        # Shorts are negative in net, positive in gross
        assert net["AAPL"] < 0
        assert net["GOOG"] < 0
        assert gross["AAPL"] > 0
        assert gross["GOOG"] > 0

        # Magnitudes match per position
        for sym in net:
            assert abs(net[sym]) == pytest.approx(abs(gross[sym]))

        # Gross sum equals sum of absolute net values
        assert sum(gross.values()) == pytest.approx(sum(abs(v) for v in net.values()))

    def test_allocation_invariants_net_sum_equals_position_pct_sum(self) -> None:
        """Net allocation sums to (holdings_value / total_value)."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.add_holding("GOOG", -50, 200.0)
        net = portfolio.get_net_allocation()
        expected = portfolio.get_holdings_value() / portfolio.total_value
        assert sum(net.values()) == pytest.approx(expected)

    def test_allocation_invariants_gross_sum_exceeds_one_when_leveraged(self) -> None:
        """Gross exposure exceeds 100% when longs and shorts are both present."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)  # +10000
        portfolio.add_holding("GOOG", -50, 200.0)  # -10000
        gross = portfolio.get_gross_allocation()
        # total_value = 100000 + 10000 - 10000 = 100000; gross = (10000+10000)/100000 = 0.2
        assert sum(gross.values()) == pytest.approx(0.2)
        assert sum(gross.values()) > abs(sum(portfolio.get_net_allocation().values()))

    def test_remove_holding_non_finite_quantity(self) -> None:
        """remove_holding with a non-finite quantity does not mutate the portfolio."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        cash_before = portfolio.cash
        total_before = portfolio.total_value

        portfolio.remove_holding("AAPL", float("nan"), 100.0)

        assert "AAPL" in portfolio.holdings
        assert portfolio.holdings["AAPL"].quantity == pytest.approx(100.0)
        assert portfolio.cash == pytest.approx(cash_before)
        assert portfolio.total_value == pytest.approx(total_before)

    def test_remove_holding_non_finite_price(self) -> None:
        """remove_holding with a non-finite price does not mutate the portfolio."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        cash_before = portfolio.cash

        portfolio.remove_holding("AAPL", 50, float("nan"))

        assert "AAPL" in portfolio.holdings
        assert portfolio.holdings["AAPL"].quantity == pytest.approx(100.0)
        assert portfolio.cash == pytest.approx(cash_before)

    def test_remove_holding_non_finite_commission(self) -> None:
        """remove_holding with a non-finite commission is a no-op."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        cash_before = portfolio.cash

        portfolio.remove_holding("AAPL", 50, 110.0, commission=float("nan"))

        assert "AAPL" in portfolio.holdings
        assert portfolio.holdings["AAPL"].quantity == pytest.approx(100.0)
        assert portfolio.cash == pytest.approx(cash_before)

    def test_remove_holding_non_finite_slippage(self) -> None:
        """remove_holding with a non-finite slippage is a no-op."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        cash_before = portfolio.cash

        portfolio.remove_holding("AAPL", 50, 110.0, slippage=float("inf"))

        assert "AAPL" in portfolio.holdings
        assert portfolio.holdings["AAPL"].quantity == pytest.approx(100.0)
        assert portfolio.cash == pytest.approx(cash_before)

    def test_remove_holding_zero_quantity_is_noop(self) -> None:
        """remove_holding with quantity == 0 is a no-op (mirrors add_holding)."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        cash_before = portfolio.cash
        total_before = portfolio.total_value
        price_before = portfolio.holdings["AAPL"].current_price

        effect = portfolio.remove_holding("AAPL", 0, 250.0)

        assert effect == 0.0
        assert "AAPL" in portfolio.holdings
        assert portfolio.holdings["AAPL"].quantity == pytest.approx(100.0)
        assert portfolio.holdings["AAPL"].current_price == pytest.approx(price_before)
        assert portfolio.cash == pytest.approx(cash_before)
        assert portfolio.total_value == pytest.approx(total_before)

    def test_reset_non_finite_capital(self) -> None:
        """reset with a non-finite capital sanitizes it to 0.0."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)

        portfolio.reset(float("nan"))

        assert portfolio.cash == 0.0
        assert portfolio.total_value == 0.0
        assert portfolio.initial_capital == 0.0
        assert portfolio.holdings == {}

        portfolio.reset(float("inf"))
        assert portfolio.cash == 0.0
        assert portfolio.total_value == 0.0
        assert portfolio.initial_capital == 0.0

    def test_add_holding_non_finite_commission(self) -> None:
        """add_holding with a non-finite commission is a no-op."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        cash_before = portfolio.cash

        portfolio.add_holding("AAPL", 10, 100.0, commission=float("nan"))

        assert "AAPL" not in portfolio.holdings
        assert portfolio.cash == pytest.approx(cash_before)

    def test_add_holding_non_finite_slippage(self) -> None:
        """add_holding with a non-finite slippage is a no-op."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        cash_before = portfolio.cash

        portfolio.add_holding("AAPL", 10, 100.0, slippage=float("inf"))

        assert "AAPL" not in portfolio.holdings
        assert portfolio.cash == pytest.approx(cash_before)

    def test_add_holding_overflow_notional_is_no_op(self) -> None:
        """A trade whose notional overflows leaves the portfolio unchanged."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        cash_before = portfolio.cash
        total_before = portfolio.total_value

        # 1e308 shares at $100 costs 1e310, which overflows to inf.
        portfolio.add_holding("AAPL", 1e308, 100.0)

        assert "AAPL" not in portfolio.holdings
        assert portfolio.cash == cash_before
        assert portfolio.total_value == total_before
        assert np.isfinite(portfolio.total_value)
        assert portfolio.summary()["total_value"] == total_before

    def test_add_holding_overflow_resulting_position_is_no_op(self) -> None:
        """A trade that overflows the resulting position value is a no-op."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        # 1e308 shares at $1e-308 costs $1, so the first trade is valid.
        portfolio.add_holding("AAPL", 1e308, 1e-308)
        assert "AAPL" in portfolio.holdings
        cash_before = portfolio.cash
        holding = portfolio.holdings["AAPL"]
        quantity_before = holding.quantity
        price_before = holding.current_price
        value_before = holding.market_value

        # Adding another 1e308 shares makes the resulting position
        # 1e308 + 1e308 = inf, so the resulting value is not representable.
        portfolio.add_holding("AAPL", 1e308, 1e-308)

        assert portfolio.holdings["AAPL"].quantity == quantity_before
        assert portfolio.holdings["AAPL"].current_price == price_before
        assert portfolio.holdings["AAPL"].market_value == value_before
        assert portfolio.cash == cash_before
        assert portfolio.total_value == pytest.approx(cash_before + value_before)

    def test_add_holding_overflow_cash_effect_is_no_op(self) -> None:
        """A finite notional with an overflowing cash effect is a no-op."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        cash_before = portfolio.cash

        # The trade itself is $100, but the $1e308 commission makes the cash
        # effect overflow to inf.
        portfolio.add_holding("AAPL", 1, 100.0, commission=1e308)

        assert "AAPL" not in portfolio.holdings
        assert portfolio.cash == cash_before
        assert np.isfinite(portfolio.total_value)

    def test_add_holding_overflow_entry_price_is_no_op(self) -> None:
        """A non-representable fee-inclusive unit cost is a no-op.

        The total cash effect stays finite for a tiny quantity at a huge
        price with huge fees, but the per-unit cost basis is not
        representable; creating the position would zero its basis, so the
        trade must be rejected instead.
        """
        portfolio = Portfolio(cash=1e308, initial_capital=1e308)
        cash_before = portfolio.cash
        total_before = portfolio.total_value

        portfolio.add_holding("AAPL", 1e-308, 1e200, commission=1e200)

        assert "AAPL" not in portfolio.holdings
        assert portfolio.cash == cash_before
        assert portfolio.total_value == total_before
        assert np.isfinite(portfolio.total_value)

    def test_add_holding_overflow_average_cost_is_no_op(self) -> None:
        """Adding to a huge cost basis cannot overflow the weighted average."""
        portfolio = Portfolio(cash=1e308, initial_capital=1e308)
        portfolio.add_holding("AAPL", 1, 1e308)
        holding = portfolio.holdings["AAPL"]
        quantity_before = holding.quantity
        avg_cost_before = holding.avg_cost
        price_before = holding.current_price
        value_before = holding.market_value
        cash_before = portfolio.cash
        total_before = portfolio.total_value

        # A $1e308 basis plus a $1e308 add overflows the weighted cost basis,
        # while the new position value ($1e308) and cash effect are finite.
        portfolio.add_holding("AAPL", 1e308, 1.0)

        assert portfolio.holdings["AAPL"].quantity == quantity_before
        assert portfolio.holdings["AAPL"].avg_cost == avg_cost_before
        assert portfolio.holdings["AAPL"].current_price == price_before
        assert portfolio.holdings["AAPL"].market_value == value_before
        assert portfolio.cash == cash_before
        assert portfolio.total_value == total_before
        assert np.isfinite(portfolio.holdings["AAPL"].avg_cost)

    def test_remove_holding_overflow_is_no_op(self) -> None:
        """A sale whose gross value overflows leaves the position unchanged."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        cash_before = portfolio.cash
        holding = portfolio.holdings["AAPL"]
        quantity_before = holding.quantity
        price_before = holding.current_price
        value_before = holding.market_value

        # Selling 100 shares at $1e308 grosses $1e310, which overflows.
        effect = portfolio.remove_holding("AAPL", 100, 1e308)

        assert effect == 0.0
        assert portfolio.holdings["AAPL"].quantity == quantity_before
        assert portfolio.holdings["AAPL"].current_price == price_before
        assert portfolio.holdings["AAPL"].market_value == value_before
        assert portfolio.cash == cash_before
        assert portfolio.total_value == pytest.approx(cash_before + value_before)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


class TestHoldingMarketValue:
    """Tests for the market value derived when a holding is created."""

    def test_market_value_derived_for_long_position(self) -> None:
        """A long holding is worth quantity times its current price."""
        holding = Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=150.0)
        assert holding.market_value == pytest.approx(15000.0)

    def test_market_value_derived_for_short_position(self) -> None:
        """A short holding is worth the negative of quantity times its price."""
        holding = Holding(symbol="AAPL", quantity=-100, avg_cost=100.0, current_price=150.0)
        assert holding.market_value == pytest.approx(-15000.0)

    def test_market_value_derived_for_zero_cost_position(self) -> None:
        """A zero cost basis does not stop the market value from being derived."""
        holding = Holding(symbol="AAPL", quantity=100, avg_cost=0.0, current_price=150.0)
        assert holding.market_value == pytest.approx(15000.0)

    def test_market_value_is_zero_for_zero_quantity(self) -> None:
        """A holding without units has no market value."""
        holding = Holding(symbol="AAPL", quantity=0, avg_cost=100.0, current_price=150.0)
        assert holding.market_value == 0.0


class TestHoldingSerialization:
    """Tests for Holding.to_dict / Holding.from_dict."""

    def test_to_dict_contains_all_fields(self) -> None:
        """to_dict exposes every field the holding carries."""
        holding = Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=150.0)
        data = holding.to_dict()
        assert set(data) == {"symbol", "quantity", "avg_cost", "current_price", "market_value"}
        assert data["symbol"] == "AAPL"
        assert data["quantity"] == 100
        assert data["avg_cost"] == 100.0
        assert data["current_price"] == 150.0
        assert data["market_value"] == 15000.0

    def test_to_dict_short_position(self) -> None:
        """to_dict carries the signed values of a short holding."""
        holding = Holding(symbol="GOOG", quantity=-50, avg_cost=200.0, current_price=210.0)
        data = holding.to_dict()
        assert data["quantity"] == -50
        assert data["market_value"] == -10500.0

    def test_from_dict_round_trip_long(self) -> None:
        """from_dict(to_dict(holding)) restores the holding exactly."""
        holding = Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=150.0)
        restored = Holding.from_dict(holding.to_dict())
        assert restored.symbol == holding.symbol
        assert restored.quantity == holding.quantity
        assert restored.avg_cost == holding.avg_cost
        assert restored.current_price == holding.current_price
        assert restored.market_value == holding.market_value

    def test_from_dict_round_trip_short(self) -> None:
        """from_dict(to_dict(holding)) restores a short holding exactly."""
        holding = Holding(symbol="GOOG", quantity=-50, avg_cost=200.0, current_price=210.0)
        restored = Holding.from_dict(holding.to_dict())
        assert restored.quantity == -50
        assert restored.market_value == -10500.0

    def test_from_dict_defaults_missing_fields(self) -> None:
        """from_dict tolerates a dict that omits optional fields."""
        restored = Holding.from_dict({"symbol": "AAPL"})
        assert restored.symbol == "AAPL"
        assert restored.quantity == 0.0
        assert restored.avg_cost == 0.0
        assert restored.current_price == 0.0

    def test_from_dict_sanitizes_non_finite_values(self) -> None:
        """from_dict replaces non-finite numeric fields with 0.0."""
        restored = Holding.from_dict(
            {
                "symbol": "AAPL",
                "quantity": float("nan"),
                "avg_cost": float("inf"),
                "current_price": -float("inf"),
                "market_value": float("nan"),
            }
        )
        assert restored.quantity == 0.0
        assert restored.avg_cost == 0.0
        assert restored.current_price == 0.0
        assert restored.market_value == 0.0

    def test_from_dict_rejects_non_numeric_values(self) -> None:
        """from_dict replaces non-numeric values with 0.0."""
        restored = Holding.from_dict(
            {
                "symbol": "AAPL",
                "quantity": "not-a-number",
                "avg_cost": None,
                "current_price": [1, 2],
                "market_value": object(),
            }
        )
        assert restored.quantity == 0.0
        assert restored.avg_cost == 0.0
        assert restored.current_price == 0.0
        assert restored.market_value == 0.0

    def test_from_dict_converts_numeric_strings(self) -> None:
        """from_dict converts numeric strings to floats."""
        restored = Holding.from_dict(
            {
                "symbol": "AAPL",
                "quantity": "100",
                "avg_cost": "100.0",
                "current_price": "150.0",
                "market_value": "15000.0",
            }
        )
        assert restored.quantity == 100.0
        assert restored.avg_cost == 100.0
        assert restored.current_price == 150.0
        assert restored.market_value == 15000.0


class TestPortfolioSerialization:
    """Tests for Portfolio.to_dict / Portfolio.from_dict."""

    def test_to_dict_contains_all_fields(self) -> None:
        """to_dict exposes cash, holdings, total_value, initial_capital and last_rebalance."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        data = portfolio.to_dict()
        assert set(data) == {"cash", "holdings", "total_value", "initial_capital", "last_rebalance"}
        # Buying 100 shares at $100 debits $10,000 from cash.
        assert data["cash"] == 90000.0
        assert data["total_value"] == portfolio.total_value
        assert data["initial_capital"] == 100000.0
        assert data["last_rebalance"] is None
        assert set(data["holdings"]) == {"AAPL"}

    def test_to_dict_serializes_holdings_recursively(self) -> None:
        """Each holding in the dict is itself a serialized holding dict."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        data = portfolio.to_dict()
        holding_data = data["holdings"]["AAPL"]
        assert holding_data["symbol"] == "AAPL"
        assert holding_data["quantity"] == 100
        assert holding_data["market_value"] == 10000.0

    def test_to_dict_serializes_last_rebalance_isoformat(self) -> None:
        """last_rebalance is rendered as an ISO-8601 string when set."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.last_rebalance = datetime(2024, 1, 15, 9, 30)
        data = portfolio.to_dict()
        assert data["last_rebalance"] == "2024-01-15T09:30:00"

    def test_from_dict_round_trip_with_holdings_and_rebalance(self) -> None:
        """from_dict(to_dict(portfolio)) restores cash, holdings and the rebalance date."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.add_holding("GOOG", -50, 200.0)
        portfolio.last_rebalance = datetime(2024, 1, 15)

        restored = Portfolio.from_dict(portfolio.to_dict())
        assert restored.cash == portfolio.cash
        assert restored.initial_capital == portfolio.initial_capital
        assert restored.total_value == portfolio.total_value
        assert restored.last_rebalance == datetime(2024, 1, 15)
        assert set(restored.holdings) == {"AAPL", "GOOG"}
        assert restored.holdings["AAPL"].quantity == 100
        assert restored.holdings["GOOG"].quantity == -50

    def test_from_dict_round_trip_empty_portfolio(self) -> None:
        """from_dict(to_dict(portfolio)) works for a cash-only portfolio."""
        portfolio = Portfolio(cash=50000.0, initial_capital=50000.0)
        restored = Portfolio.from_dict(portfolio.to_dict())
        assert restored.cash == 50000.0
        assert restored.initial_capital == 50000.0
        assert restored.holdings == {}

    def test_from_dict_none_last_rebalance(self) -> None:
        """A missing or null last_rebalance restores to None."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        restored = Portfolio.from_dict(portfolio.to_dict())
        assert restored.last_rebalance is None

    def test_from_dict_invalid_last_rebalance_string(self) -> None:
        """An unparseable last_rebalance string is treated as None."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.last_rebalance = "not-a-date"  # type: ignore[assignment]
        restored = Portfolio.from_dict(portfolio.to_dict())
        assert restored.last_rebalance is None

    def test_from_dict_accepts_last_rebalance_as_datetime(self) -> None:
        """from_dict passes through datetime objects (branch at line 517)."""
        dt = datetime(2024, 2, 3, 10, 11, 12)
        data = {
            "cash": 1000.0,
            "holdings": {},
            "total_value": 1000.0,
            "initial_capital": 1000.0,
            "last_rebalance": dt,
        }
        restored = Portfolio.from_dict(data)
        assert restored.last_rebalance == dt

    def test_from_dict_sanitizes_non_finite_portfolio_fields(self) -> None:
        """from_dict replaces non-finite portfolio-level numerics with 0.0."""
        restored = Portfolio.from_dict(
            {
                "cash": float("nan"),
                "initial_capital": float("inf"),
                "total_value": -float("inf"),
                "holdings": {},
            }
        )
        assert restored.cash == 0.0
        assert restored.initial_capital == 0.0
        assert restored.total_value == 0.0

    def test_from_dict_sanitizes_non_finite_holdings(self) -> None:
        """from_dict sanitizes every holding's numeric fields."""
        restored = Portfolio.from_dict(
            {
                "cash": 100000.0,
                "initial_capital": 100000.0,
                "total_value": 100000.0,
                "holdings": {
                    "AAPL": {
                        "symbol": "AAPL",
                        "quantity": float("nan"),
                        "avg_cost": float("inf"),
                        "current_price": -float("inf"),
                        "market_value": float("nan"),
                    }
                },
            }
        )
        assert "AAPL" in restored.holdings
        holding = restored.holdings["AAPL"]
        assert holding.quantity == 0.0
        assert holding.avg_cost == 0.0
        assert holding.current_price == 0.0
        assert holding.market_value == 0.0

    def test_from_dict_rejects_non_numeric_portfolio_fields(self) -> None:
        """from_dict replaces non-numeric portfolio-level fields with 0.0."""
        restored = Portfolio.from_dict(
            {
                "cash": "not-a-number",
                "initial_capital": None,
                "total_value": object(),
                "holdings": {},
            }
        )
        assert restored.cash == 0.0
        assert restored.initial_capital == 0.0
        assert restored.total_value == 0.0

    def test_from_dict_recomputes_total_value_when_omitted(self) -> None:
        """A missing total_value is recomputed from cash and restored holdings."""
        restored = Portfolio.from_dict(
            {
                "cash": 0.0,
                "holdings": {
                    "AAPL": {
                        "symbol": "AAPL",
                        "quantity": 100,
                        "avg_cost": 100.0,
                        "current_price": 150.0,
                    }
                },
            }
        )
        # total_value must include the 15000.0 market value of the holding,
        # not just the (zero) cash balance.
        assert restored.total_value == 15000.0
        assert restored.total_value == restored.cash + restored.get_holdings_value()

    def test_from_dict_reconciles_stale_total_value(self) -> None:
        """A stale serialized total_value is reconciled with the restored holdings."""
        restored = Portfolio.from_dict(
            {
                "cash": 0.0,
                "total_value": 999.0,
                "holdings": {
                    "AAPL": {
                        "symbol": "AAPL",
                        "quantity": 100,
                        "avg_cost": 100.0,
                        "current_price": 150.0,
                    }
                },
            }
        )
        assert restored.total_value == 15000.0
        assert restored.total_value == restored.cash + restored.get_holdings_value()

    @pytest.mark.parametrize(
        ("cash", "quantity", "price"),
        [
            (0.0, 100, 150.0),
            (50000.0, 100, 100.0),
            (100000.0, -50, 200.0),
            (0.0, 0, 150.0),
        ],
    )
    def test_from_dict_total_value_invariant(
        self, cash: float, quantity: float, price: float
    ) -> None:
        """from_dict always upholds total_value == cash + holdings market value."""
        restored = Portfolio.from_dict(
            {
                "cash": cash,
                "holdings": {
                    "AAPL": {
                        "symbol": "AAPL",
                        "quantity": quantity,
                        "avg_cost": 100.0,
                        "current_price": price,
                    }
                },
            }
        )
        assert restored.total_value == restored.cash + restored.get_holdings_value()

    def test_from_dict_non_dict_holdings_data_reset(self) -> None:
        """A non-dict holdings payload is treated as empty."""
        restored = Portfolio.from_dict({"cash": 5.0, "holdings": "not-a-dict"})
        assert restored.holdings == {}
        assert restored.total_value == 5.0

    def test_from_dict_skips_non_dict_holding_entries(self) -> None:
        """Non-dict holding entries are skipped during restoration."""
        restored = Portfolio.from_dict(
            {"cash": 0.0, "holdings": {"AAPL": "not-a-dict", "MSFT": {"symbol": "MSFT"}}}
        )
        assert "AAPL" not in restored.holdings
        assert "MSFT" in restored.holdings

    def test_from_dict_requires_symbol(self) -> None:
        """Holding.from_dict raises when 'symbol' is missing."""
        import pytest

        with pytest.raises(ValueError, match="symbol"):
            Holding.from_dict({})


class TestHoldingNonFiniteSanitization:
    """Direct construction sanitizes non-finite numeric fields to 0.0.

    ``Holding.from_dict`` sanitizes before construction, so these tests exercise
    the ``__post_init__`` guards that protect a directly constructed holding from
    NaN/inf propagation.
    """

    def test_non_finite_quantity_is_zeroed(self) -> None:
        """A NaN quantity is replaced with 0.0 and yields no market value."""
        holding = Holding(symbol="AAPL", quantity=float("nan"), avg_cost=100.0, current_price=150.0)
        assert holding.quantity == 0.0
        assert holding.market_value == 0.0

    def test_non_finite_avg_cost_is_zeroed(self) -> None:
        """A non-finite average cost is replaced with 0.0; market value is unaffected."""
        holding = Holding(symbol="AAPL", quantity=10, avg_cost=float("inf"), current_price=150.0)
        assert holding.avg_cost == 0.0
        assert holding.market_value == pytest.approx(1500.0)

    def test_non_finite_current_price_is_zeroed(self) -> None:
        """A non-finite current price is replaced with 0.0 and zeroes market value."""
        holding = Holding(symbol="AAPL", quantity=10, avg_cost=100.0, current_price=float("nan"))
        assert holding.current_price == 0.0
        assert holding.market_value == 0.0

    def test_pnl_and_pct_zero_when_price_becomes_non_finite(self) -> None:
        """PnL and PnL% report 0.0 if the price is mutated to a non-finite value."""
        holding = Holding(symbol="AAPL", quantity=10, avg_cost=100.0, current_price=150.0)
        holding.current_price = float("inf")
        assert holding.unrealized_pnl == 0.0
        assert holding.unrealized_pnl_pct == 0.0


class TestPortfolioNonFiniteSanitization:
    """Construction and operations keep every portfolio numeric field finite."""

    def test_non_finite_cash_is_zeroed(self) -> None:
        """A NaN cash balance is replaced with 0.0 at construction."""
        portfolio = Portfolio(cash=float("nan"))
        assert portfolio.cash == 0.0
        assert portfolio.total_value == 0.0

    def test_non_finite_initial_capital_is_sanitized(self) -> None:
        """A non-finite initial capital is sanitized, then inferred from cash."""
        portfolio = Portfolio(cash=1000.0, initial_capital=float("inf"))
        assert portfolio.initial_capital == 1000.0
        assert portfolio.total_value == 1000.0

    def test_non_finite_total_value_falls_back_to_cash(self) -> None:
        """A non-finite total value falls back to the (finite) cash balance."""
        portfolio = Portfolio(cash=1000.0, total_value=float("inf"))
        assert portfolio.total_value == 1000.0

    def test_get_position_pct_zero_when_value_non_finite(self) -> None:
        """get_position_pct returns 0.0 when the position value is non-finite."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.holdings["AAPL"].market_value = float("nan")
        assert portfolio.get_position_pct("AAPL") == 0.0

    def test_add_holding_zero_quantity_falls_back_when_cash_non_finite(self) -> None:
        """A no-op trade still recomputes a finite total value from non-finite cash."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.cash = float("inf")
        portfolio.add_holding("AAPL", 0, 100.0)
        assert portfolio.total_value == 0.0

    def test_add_holding_overflow_is_no_op(self) -> None:
        """An overflowing buy leaves the portfolio unchanged instead of wiping cash."""
        portfolio = Portfolio(cash=1e308, initial_capital=1e308)
        cash_before = portfolio.cash
        total_before = portfolio.total_value

        portfolio.add_holding("AAPL", 1e308, 1e308)

        assert "AAPL" not in portfolio.holdings
        assert portfolio.cash == cash_before
        assert portfolio.total_value == total_before
        assert np.isfinite(portfolio.total_value)

    def test_add_holding_cash_credit_overflow_is_no_op(self) -> None:
        """A finite credit that would overflow cash leaves the portfolio unchanged."""
        portfolio = Portfolio(cash=1e308, initial_capital=1e308)
        cash_before = portfolio.cash
        total_before = portfolio.total_value

        portfolio.add_holding("AAA", -1e154, 1e154)

        assert "AAA" not in portfolio.holdings
        assert portfolio.cash == cash_before
        assert portfolio.total_value == total_before
        assert np.isfinite(portfolio.total_value)

    def test_remove_holding_cash_credit_overflow_is_no_op(self) -> None:
        """A finite sale credit that would overflow cash leaves the sale undone."""
        portfolio = Portfolio(cash=1e308, initial_capital=1e308)
        portfolio.add_holding("AAA", 1e154, 1e-100)
        portfolio.update_prices({"AAA": 1e154})
        cash_before = portfolio.cash
        market_value_before = portfolio.holdings["AAA"].market_value
        total_before = portfolio.total_value

        assert portfolio.remove_holding("AAA", 1e154, 1e154) == 0.0

        assert "AAA" in portfolio.holdings
        assert portfolio.holdings["AAA"].market_value == market_value_before
        assert portfolio.cash == cash_before
        assert portfolio.total_value == total_before
        assert np.isfinite(portfolio.total_value)

    def test_remove_holding_overflow_keeps_total_value_finite(self) -> None:
        """An overflowing sale leaves total_value finite (0.0) rather than inf."""
        portfolio = Portfolio(cash=0.0, initial_capital=0.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.remove_holding("AAPL", 1e308, 1e308)
        assert portfolio.total_value == 0.0

    def test_update_prices_falls_back_when_cash_non_finite(self) -> None:
        """update_prices recomputes a finite total value from non-finite cash."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.cash = float("inf")
        portfolio.update_prices({})
        assert portfolio.total_value == 0.0


class TestHoldingPlainTypeCoercion:
    """Direct construction coerces finite Real fields to plain float.

    The sanitize-to-0.0 contract is preserved (never raises): booleans,
    non-Real values (Decimal/str/None/...), non-finite values, and oversized
    reals all become plain ``0.0``. ``Holding.from_dict`` keeps its own
    lenient ``_finite`` conversion (numeric strings/Decimals) before
    construction, so that path is pinned separately below.
    """

    @staticmethod
    def _assert_all_plain_float(holding: Holding) -> None:
        assert type(holding.quantity) is float
        assert type(holding.avg_cost) is float
        assert type(holding.current_price) is float
        assert type(holding.market_value) is float

    def test_numpy_and_fraction_fields_coerce_to_plain_float(self) -> None:
        """numpy/Fraction inputs are stored as plain floats, market value derived."""
        holding = Holding(
            symbol="AAPL",
            quantity=cast(float, np.int64(2)),
            avg_cost=cast(float, np.float32(100.0)),
            current_price=Fraction(150, 1),  # type: ignore[arg-type]
        )
        self._assert_all_plain_float(holding)
        assert holding.quantity == 2.0
        assert holding.avg_cost == 100.0
        assert holding.current_price == 150.0
        assert holding.market_value == 300.0

    def test_int_fields_coerce_to_plain_float(self) -> None:
        """Plain int inputs are stored as plain floats."""
        holding = Holding(symbol="AAPL", quantity=2, avg_cost=100, current_price=150)
        self._assert_all_plain_float(holding)
        assert (holding.quantity, holding.avg_cost, holding.current_price) == (2.0, 100.0, 150.0)
        assert holding.market_value == 300.0

    def test_json_serializable_and_round_trip(self) -> None:
        """to_dict of a numpy-typed holding dumps to JSON and round-trips."""
        holding = Holding(
            symbol="AAPL",
            quantity=cast(float, np.int64(100)),
            avg_cost=cast(float, np.float32(100.0)),
            current_price=Fraction(150, 1),  # type: ignore[arg-type]
        )
        payload = json.dumps(holding.to_dict())
        restored = Holding.from_dict(json.loads(payload))
        self._assert_all_plain_float(restored)
        assert restored == holding

    def test_short_and_zero_quantity_preserved(self) -> None:
        """Short market value stays negative; zero quantity yields 0.0."""
        short = Holding(symbol="AAPL", quantity=-100, avg_cost=100.0, current_price=150.0)
        self._assert_all_plain_float(short)
        assert short.market_value == -15000.0
        flat = Holding(symbol="AAPL", quantity=0, avg_cost=100.0, current_price=150.0)
        self._assert_all_plain_float(flat)
        assert flat.market_value == 0.0

    @pytest.mark.parametrize("oversized", [10**400, -(10**400), Fraction(10**400, 1)])
    def test_oversized_quantity_sanitizes_to_zero(self, oversized: object) -> None:
        """An oversized quantity becomes plain 0.0 instead of OverflowError."""
        holding = Holding(
            symbol="AAPL", quantity=oversized, avg_cost=100.0, current_price=150.0  # type: ignore[arg-type]
        )
        self._assert_all_plain_float(holding)
        assert holding.quantity == 0.0
        assert holding.market_value == 0.0
        assert holding.current_price == 150.0

    @pytest.mark.parametrize("oversized", [10**400, -(10**400), Fraction(10**400, 1)])
    def test_oversized_avg_cost_sanitizes_to_zero(self, oversized: object) -> None:
        """An oversized avg_cost becomes plain 0.0; market value is unaffected."""
        holding = Holding(
            symbol="AAPL", quantity=2.0, avg_cost=oversized, current_price=150.0  # type: ignore[arg-type]
        )
        self._assert_all_plain_float(holding)
        assert holding.avg_cost == 0.0
        assert holding.market_value == 300.0

    @pytest.mark.parametrize("oversized", [10**400, -(10**400), Fraction(10**400, 1)])
    def test_oversized_current_price_sanitizes_to_zero(self, oversized: object) -> None:
        """An oversized current_price becomes plain 0.0 and zeroes market value."""
        holding = Holding(
            symbol="AAPL", quantity=2.0, avg_cost=100.0, current_price=oversized  # type: ignore[arg-type]
        )
        self._assert_all_plain_float(holding)
        assert holding.current_price == 0.0
        assert holding.market_value == 0.0

    @pytest.mark.parametrize("field", ["quantity", "avg_cost", "current_price"])
    @pytest.mark.parametrize("bad", [True, False, np.bool_(True), np.bool_(False)])
    def test_bool_fields_sanitize_to_zero(self, field: str, bad: object) -> None:
        """bool/np.bool_ inputs sanitize to 0.0 (mirroring the _finite precedent)."""
        kwargs: dict[str, object] = {
            "symbol": "AAPL",
            "quantity": 2.0,
            "avg_cost": 100.0,
            "current_price": 150.0,
        }
        kwargs[field] = bad
        holding = Holding(**kwargs)  # type: ignore[arg-type]
        self._assert_all_plain_float(holding)
        assert getattr(holding, field) == 0.0

    @pytest.mark.parametrize("field", ["quantity", "avg_cost", "current_price"])
    @pytest.mark.parametrize(
        "bad",
        [
            Decimal(2),
            Decimal(100),
            "2",
            "100",
            "not-a-number",
            None,
            [1],
        ],
    )
    def test_non_real_fields_sanitize_to_zero(self, field: str, bad: object) -> None:
        """Decimal/str/None/list inputs sanitize to 0.0 instead of leaking TypeError."""
        kwargs: dict[str, object] = {
            "symbol": "AAPL",
            "quantity": 2.0,
            "avg_cost": 100.0,
            "current_price": 150.0,
        }
        kwargs[field] = bad
        holding = Holding(**kwargs)  # type: ignore[arg-type]
        self._assert_all_plain_float(holding)
        assert getattr(holding, field) == 0.0
        json.dumps(holding.to_dict())

    @pytest.mark.parametrize("field", ["quantity", "avg_cost", "current_price"])
    @pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf")])
    def test_non_finite_fields_sanitize_to_zero(self, field: str, bad: float) -> None:
        """NaN/inf inputs still sanitize to plain 0.0 (doctest behavior preserved)."""
        kwargs: dict[str, object] = {
            "symbol": "AAPL",
            "quantity": 2.0,
            "avg_cost": 100.0,
            "current_price": 150.0,
        }
        kwargs[field] = bad
        holding = Holding(**kwargs)  # type: ignore[arg-type]
        self._assert_all_plain_float(holding)
        assert getattr(holding, field) == 0.0

    def test_finite_huge_market_value_overflow_sanitizes_to_zero(self) -> None:
        """qty*price overflowing to inf sanitizes market_value to plain 0.0."""
        holding = Holding(symbol="AAPL", quantity=1e308, avg_cost=100.0, current_price=1e308)
        self._assert_all_plain_float(holding)
        assert holding.market_value == 0.0
        json.dumps(holding.to_dict())

    def test_from_dict_still_converts_numeric_strings_and_decimal(self) -> None:
        """from_dict's lenient _finite conversion is unchanged (unlike direct ctor)."""
        restored = Holding.from_dict(
            {
                "symbol": "AAPL",
                "quantity": "2",
                "avg_cost": Decimal(100),
                "current_price": Fraction(150, 1),
            }
        )
        self._assert_all_plain_float(restored)
        assert (restored.quantity, restored.avg_cost, restored.current_price) == (
            2.0,
            100.0,
            150.0,
        )
        assert restored.market_value == 300.0

    def test_from_dict_bool_still_sanitizes_to_zero(self) -> None:
        """from_dict bool inputs sanitize to 0.0, matching direct construction."""
        restored = Holding.from_dict(
            {"symbol": "AAPL", "quantity": True, "avg_cost": 100.0, "current_price": 150.0}
        )
        assert restored.quantity == 0.0
        assert restored.market_value == 0.0

    @pytest.mark.parametrize("price", [np.float32(120.0), np.int64(120), Fraction(120, 1), 120])
    def test_update_price_coerces_to_plain_float(self, price: object) -> None:
        """update_price stores a plain float price and market value."""
        holding = Holding(symbol="AAPL", quantity=2, avg_cost=100.0, current_price=150.0)
        holding.update_price(price)  # type: ignore[arg-type]
        self._assert_all_plain_float(holding)
        assert holding.current_price == 120.0
        assert holding.market_value == 240.0
        json.dumps(holding.to_dict())

    @pytest.mark.parametrize(
        "price",
        [
            float("nan"),
            float("inf"),
            -float("inf"),
            10**400,
            Fraction(10**400, 1),
            True,
            np.bool_(True),
            Decimal(120),
            "120",
            None,
        ],
    )
    def test_update_price_invalid_keeps_current_price_and_zeroes_value(self, price: object) -> None:
        """update_price with an unusable price keeps current_price, zeroes value."""
        holding = Holding(symbol="AAPL", quantity=2, avg_cost=100.0, current_price=150.0)
        holding.update_price(price)  # type: ignore[arg-type]
        assert holding.current_price == 150.0
        assert type(holding.current_price) is float
        assert holding.market_value == 0.0
        assert type(holding.market_value) is float

    def test_update_price_finite_overflow_keeps_last_consistent_value(self) -> None:
        """A finite price whose product overflows keeps the last consistent value."""
        holding = Holding(symbol="AAPL", quantity=1e154, avg_cost=100.0, current_price=100.0)
        value_before = holding.market_value
        assert value_before > 0.0 and np.isfinite(value_before)

        holding.update_price(1e308)  # 1e154 * 1e308 overflows to inf

        assert holding.current_price == 100.0
        assert holding.market_value == value_before

    def test_pnl_fields_are_plain_float(self) -> None:
        """Unrealized PnL/PnL% from coerced fields are plain floats."""
        holding = Holding(
            symbol="AAPL",
            quantity=cast(float, np.int64(100)),
            avg_cost=cast(float, np.float32(100.0)),
            current_price=cast(float, np.float32(150.0)),
        )
        assert type(holding.unrealized_pnl) is float
        assert holding.unrealized_pnl == 5000.0
        assert type(holding.unrealized_pnl_pct) is float
        assert holding.unrealized_pnl_pct == pytest.approx(0.5)


class TestHoldingUnrealizedPnlMutationCoercion:
    """Property reads coerce mutated fields to plain float without mutating them.

    After direct attribute mutation, the ``unrealized_pnl``/``unrealized_pnl_pct``
    properties coerce ``quantity``/``avg_cost``/``current_price`` through the
    same sanitize contract: unusable fields report ``0.0``, usable numpy/Fraction
    fields yield plain-float results with the pre-mutation values, and a
    non-finite computed result is sanitized to ``0.0``.
    """

    @staticmethod
    def _base() -> Holding:
        return Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=150.0)

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("quantity", np.int64(100)),
            ("quantity", np.float64(100.0)),
            ("quantity", Fraction(100, 1)),
            ("avg_cost", np.float32(100.0)),
            ("avg_cost", np.float64(100.0)),
            ("avg_cost", Fraction(100, 1)),
            ("current_price", np.float32(150.0)),
            ("current_price", np.float64(150.0)),
            ("current_price", Fraction(150, 1)),
        ],
    )
    def test_mutated_field_yields_plain_float_result(self, field: str, value: object) -> None:
        """Mutating one field with a numpy/Fraction value keeps plain-float results."""
        holding = self._base()
        setattr(holding, field, value)
        assert type(holding.unrealized_pnl) is float
        assert type(holding.unrealized_pnl_pct) is float
        assert holding.unrealized_pnl == 5000.0
        assert holding.unrealized_pnl_pct == pytest.approx(0.5)

    @pytest.mark.parametrize(
        "value",
        [
            True,
            False,
            np.bool_(True),
            np.bool_(False),
            Decimal(2),
            "2",
            None,
            [1],
            10**400,
            Fraction(10**400, 1),
            float("nan"),
            float("inf"),
        ],
    )
    def test_mutated_bad_field_reports_zero(self, value: object) -> None:
        """Mutating any field with an unusable value reports 0.0 for both properties."""
        for field in ("quantity", "avg_cost", "current_price"):
            holding = self._base()
            setattr(holding, field, value)
            assert holding.unrealized_pnl == 0.0, field
            assert holding.unrealized_pnl_pct == 0.0, field

    def test_mutated_zero_quantity_reports_zero(self) -> None:
        """A zero-quantity mutation keeps the zero-report contract."""
        holding = self._base()
        holding.quantity = 0
        assert holding.unrealized_pnl == 0.0
        assert holding.unrealized_pnl_pct == 0.0

    def test_mutated_zero_avg_cost_reports_zero(self) -> None:
        """A zero-avg_cost mutation keeps the zero-report contract."""
        holding = self._base()
        holding.avg_cost = 0
        assert holding.unrealized_pnl == 0.0
        assert holding.unrealized_pnl_pct == 0.0

    def test_mutated_huge_product_sanitizes_pnl_to_zero(self) -> None:
        """An overflowing computed PnL sanitizes to 0.0 (pct stays finite)."""
        holding = self._base()
        holding.quantity = 1e308
        holding.current_price = 1e308
        assert holding.unrealized_pnl == 0.0
        assert type(holding.unrealized_pnl_pct) is float
        assert holding.unrealized_pnl_pct == pytest.approx(1e306)

    def test_mutated_pct_overflow_sanitizes_to_zero(self) -> None:
        """An overflowing computed PnL% sanitizes to 0.0 (PnL stays finite)."""
        holding = self._base()
        holding.avg_cost = 1e-308
        assert holding.unrealized_pnl_pct == 0.0
        assert type(holding.unrealized_pnl) is float
        assert holding.unrealized_pnl == pytest.approx(15000.0)

    def test_mutated_short_keeps_mirror_invariant(self) -> None:
        """A short mutated to np.int64 keeps the mirror-image invariant."""
        holding = Holding(symbol="AAPL", quantity=-100, avg_cost=100.0, current_price=150.0)
        holding.quantity = cast(float, np.int64(-100))
        assert type(holding.unrealized_pnl) is float
        assert holding.unrealized_pnl == -5000.0
        assert holding.unrealized_pnl_pct == pytest.approx(-0.5)

    def test_mutated_oversized_holding_to_position_no_raise(self) -> None:
        """to_position on a holding with an oversized mutated quantity does not raise."""
        holding = self._base()
        holding.quantity = 10**400
        position = holding.to_position()
        assert position.unrealized_pnl == 0.0


class TestPortfolioPlainTypeCoercion:
    """Direct construction/trades coerce finite Real fields to plain float.

    The sanitize contract is preserved (never raises): booleans, non-``Real``
    values (``Decimal``/``str``/``None``/...), non-finite values, and
    oversized reals sanitize to ``0.0`` in the constructor and ``reset``,
    and are no-ops in ``add_holding``/``remove_holding``.
    ``Portfolio.from_dict`` keeps its own lenient ``_finite`` conversion
    (numeric strings/Decimals) before construction.
    """

    @staticmethod
    def _assert_portfolio_plain(portfolio: Portfolio) -> None:
        assert type(portfolio.cash) is float
        assert type(portfolio.initial_capital) is float
        assert type(portfolio.total_value) is float

    @staticmethod
    def _assert_holding_plain(holding: Holding) -> None:
        assert type(holding.quantity) is float
        assert type(holding.avg_cost) is float
        assert type(holding.current_price) is float
        assert type(holding.market_value) is float

    def test_constructor_coerces_numpy_and_fraction_fields(self) -> None:
        """numpy/Fraction cash and capital are stored as plain floats."""
        portfolio = Portfolio(
            cash=cast(float, np.int64(100000)),
            initial_capital=Fraction(100000, 1),  # type: ignore[arg-type]
            total_value=cast(float, np.float32(100000.0)),
        )
        self._assert_portfolio_plain(portfolio)
        assert portfolio.cash == 100000.0
        assert portfolio.initial_capital == 100000.0
        assert portfolio.total_value == 100000.0

    def test_constructor_int_cash_infers_plain_initial_capital(self) -> None:
        """An int cash balance infers a plain float initial capital."""
        portfolio = Portfolio(cash=100000)
        self._assert_portfolio_plain(portfolio)
        assert (portfolio.cash, portfolio.initial_capital, portfolio.total_value) == (
            100000.0,
            100000.0,
            100000.0,
        )

    def test_constructor_derived_total_value_with_holdings_is_plain(self) -> None:
        """A derived total value includes holding market value as plain float."""
        holding = Holding(
            symbol="AAPL",
            quantity=cast(float, np.int64(100)),
            avg_cost=cast(float, np.int64(100)),
            current_price=Fraction(150, 1),  # type: ignore[arg-type]
        )
        portfolio = Portfolio(cash=cast(float, np.int64(1000)), holdings={"AAPL": holding})
        self._assert_portfolio_plain(portfolio)
        assert portfolio.total_value == 16000.0

    @pytest.mark.parametrize("field", ["cash", "initial_capital", "total_value"])
    @pytest.mark.parametrize(
        "bad",
        [
            10**400,
            -(10**400),
            Fraction(10**400, 1),
            True,
            False,
            np.bool_(True),
            Decimal(1000),
            "1000",
            "not-a-number",
            None,
            [1000],
            float("nan"),
            float("inf"),
            -float("inf"),
        ],
    )
    def test_constructor_unusable_fields_sanitize(self, field: str, bad: object) -> None:
        """Oversized/bool/Decimal/str/None/non-finite fields sanitize, never raise.

        Unusable cash/initial become 0.0 (initial then inferred from a
        positive cash balance); an unusable explicit total_value falls back
        to the cash balance, preserving the non-finite total behavior.
        Numeric strings are not parsed by direct construction.
        """
        kwargs: dict[str, object] = {
            "cash": 1000.0,
            "initial_capital": 1000.0,
            "total_value": 1000.0,
        }
        kwargs[field] = bad
        portfolio = Portfolio(**kwargs)  # type: ignore[arg-type]
        self._assert_portfolio_plain(portfolio)
        if field == "cash":
            assert portfolio.cash == 0.0
            assert portfolio.initial_capital == 1000.0
            assert portfolio.total_value == 1000.0
        elif field == "initial_capital":
            assert portfolio.cash == 1000.0
            assert portfolio.initial_capital == 1000.0
            assert portfolio.total_value == 1000.0
        else:
            assert portfolio.cash == 1000.0
            assert portfolio.initial_capital == 1000.0
            assert portfolio.total_value == 1000.0
        json.dumps(portfolio.to_dict())

    def test_json_serializable_and_round_trip(self) -> None:
        """to_dict of a numpy-typed portfolio dumps to JSON and round-trips."""
        portfolio = Portfolio(cash=np.int64(100000), initial_capital=Fraction(100000, 1))  # type: ignore[arg-type]
        portfolio.add_holding("AAPL", cast(float, np.int64(100)), cast(float, np.float32(100.0)))
        self._assert_portfolio_plain(portfolio)
        self._assert_holding_plain(portfolio.holdings["AAPL"])
        payload = json.dumps(portfolio.to_dict())
        restored = Portfolio.from_dict(json.loads(payload))
        self._assert_portfolio_plain(restored)
        self._assert_holding_plain(restored.holdings["AAPL"])
        assert restored.cash == portfolio.cash
        assert restored.initial_capital == portfolio.initial_capital
        assert restored.total_value == portfolio.total_value
        assert restored.holdings["AAPL"].quantity == 100.0

    def test_from_dict_still_converts_numeric_strings_and_decimal(self) -> None:
        """from_dict's lenient _finite conversion is unchanged (unlike direct ctor)."""
        restored = Portfolio.from_dict({"cash": "90000", "initial_capital": Decimal(90000)})
        self._assert_portfolio_plain(restored)
        assert restored.cash == 90000.0
        assert restored.initial_capital == 90000.0
        assert restored.total_value == 90000.0

    def test_add_holding_new_long_coerces_and_capitalizes_fees(self) -> None:
        """A new long from numpy/Fraction inputs stores plain floats, fees included."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding(
            "AAPL",
            cast(float, np.int64(100)),
            cast(float, np.float32(100.0)),
            commission=Fraction(1, 1000),  # type: ignore[arg-type]
            slippage=np.float64(0.0005),
        )
        self._assert_portfolio_plain(portfolio)
        holding = portfolio.holdings["AAPL"]
        self._assert_holding_plain(holding)
        assert holding.quantity == 100.0
        assert holding.avg_cost == pytest.approx(100.0 * (1 + 0.001 + 0.0005))
        assert holding.current_price == 100.0
        assert holding.market_value == 10000.0
        assert portfolio.cash == pytest.approx(100000.0 - 100 * 100.0 * 1.0015)
        assert portfolio.total_value == pytest.approx(portfolio.cash + 10000.0)
        json.dumps(portfolio.to_dict())

    def test_add_holding_new_short_coerces(self) -> None:
        """A new short from numpy/Fraction inputs stores plain floats."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", np.int64(-100), Fraction(100, 1))  # type: ignore[arg-type]
        self._assert_portfolio_plain(portfolio)
        holding = portfolio.holdings["AAPL"]
        self._assert_holding_plain(holding)
        assert holding.quantity == -100.0
        assert holding.avg_cost == 100.0
        assert holding.market_value == -10000.0
        assert portfolio.cash == 110000.0

    def test_add_holding_existing_long_coerces(self) -> None:
        """Adding to a long coerces quantity/avg_cost/cash/total to plain floats."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.add_holding("AAPL", cast(float, np.int64(50)), cast(float, np.float32(120.0)))
        self._assert_portfolio_plain(portfolio)
        holding = portfolio.holdings["AAPL"]
        self._assert_holding_plain(holding)
        assert holding.quantity == 150.0
        assert holding.avg_cost == pytest.approx((10000.0 + 6000.0) / 150)
        assert holding.current_price == 120.0
        assert holding.market_value == 18000.0
        assert portfolio.cash == 84000.0

    def test_add_holding_existing_short_coerces(self) -> None:
        """Adding to a short coerces quantity/avg_cost/cash/total to plain floats."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", -100, 100.0)
        portfolio.add_holding("AAPL", np.int64(-50), Fraction(120, 1))  # type: ignore[arg-type]
        self._assert_portfolio_plain(portfolio)
        holding = portfolio.holdings["AAPL"]
        self._assert_holding_plain(holding)
        assert holding.quantity == -150.0
        assert holding.avg_cost == pytest.approx((10000.0 + 6000.0) / 150)
        assert holding.market_value == -18000.0
        assert portfolio.cash == 116000.0

    def test_add_holding_reducing_long_coerces(self) -> None:
        """Reducing a long coerces the remaining quantity and cash to plain floats."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.add_holding("AAPL", np.float64(-40), Fraction(110, 1))  # type: ignore[arg-type]
        self._assert_portfolio_plain(portfolio)
        holding = portfolio.holdings["AAPL"]
        self._assert_holding_plain(holding)
        assert holding.quantity == 60.0
        assert holding.avg_cost == 100.0
        assert holding.current_price == 110.0
        assert holding.market_value == 6600.0
        assert portfolio.cash == 94400.0

    def test_add_holding_reducing_short_coerces(self) -> None:
        """Buying back a short via add_holding coerces to plain floats."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", -100, 100.0)
        portfolio.add_holding("AAPL", cast(float, np.int64(40)), cast(float, np.float32(90.0)))
        self._assert_portfolio_plain(portfolio)
        holding = portfolio.holdings["AAPL"]
        self._assert_holding_plain(holding)
        assert holding.quantity == -60.0
        assert holding.avg_cost == 100.0
        assert portfolio.cash == pytest.approx(100000.0 + 10000.0 - 3600.0)

    @pytest.mark.parametrize("field", ["quantity", "price", "commission", "slippage"])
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
    def test_add_holding_unusable_input_is_noop(self, field: str, bad: object) -> None:
        """An unusable trade input creates no position and never raises.

        In particular a bool quantity (previously passed the guard and
        created a zero-quantity holding while moving cash) is a no-op.
        """
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        kwargs: dict[str, object] = {
            "symbol": "AAPL",
            "quantity": 10,
            "price": 100.0,
            "commission": 0.0,
            "slippage": 0.0,
        }
        kwargs[field] = bad
        portfolio.add_holding(**kwargs)  # type: ignore[arg-type]
        self._assert_portfolio_plain(portfolio)
        assert "AAPL" not in portfolio.holdings
        assert portfolio.cash == 100000.0
        assert portfolio.total_value == 100000.0

    def test_add_holding_unusable_input_leaves_existing_position(self) -> None:
        """An unusable add to an existing position does not mutate it."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.add_holding("AAPL", Fraction(10**400, 1), 120.0)  # type: ignore[arg-type]
        self._assert_portfolio_plain(portfolio)
        holding = portfolio.holdings["AAPL"]
        self._assert_holding_plain(holding)
        assert holding.quantity == 100.0
        assert holding.avg_cost == 100.0
        assert holding.current_price == 100.0
        assert portfolio.cash == 90000.0

    def test_remove_holding_long_coerces(self) -> None:
        """Removing from a long coerces cash_effect, quantity, and cash."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        effect = portfolio.remove_holding(
            "AAPL", np.int64(50), np.float32(110.0), commission=Fraction(1, 100)  # type: ignore[arg-type]
        )
        self._assert_portfolio_plain(portfolio)
        holding = portfolio.holdings["AAPL"]
        self._assert_holding_plain(holding)
        assert type(effect) is float
        assert effect == pytest.approx(5500.0 * 0.99)
        assert holding.quantity == 50.0
        assert holding.avg_cost == 100.0
        assert holding.current_price == 110.0
        assert holding.market_value == 5500.0
        assert portfolio.cash == pytest.approx(90000.0 + 5500.0 * 0.99)
        json.dumps(portfolio.to_dict())

    def test_remove_holding_short_cover_coerces(self) -> None:
        """Covering a short coerces the (negative) cash effect and quantity."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", -100, 100.0)
        effect = portfolio.remove_holding("AAPL", np.int64(40), Fraction(90, 1))  # type: ignore[arg-type]
        self._assert_portfolio_plain(portfolio)
        holding = portfolio.holdings["AAPL"]
        self._assert_holding_plain(holding)
        assert type(effect) is float
        assert effect == -3600.0
        assert holding.quantity == -60.0
        assert holding.avg_cost == 100.0
        assert portfolio.cash == pytest.approx(110000.0 - 3600.0)

    def test_remove_holding_full_coerces_and_deletes(self) -> None:
        """A capped full removal deletes the holding with a plain cash effect."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        effect = portfolio.remove_holding(
            "AAPL", cast(float, np.int64(1000)), cast(float, np.float32(110.0))
        )
        self._assert_portfolio_plain(portfolio)
        assert type(effect) is float
        assert effect == 11000.0
        assert "AAPL" not in portfolio.holdings
        assert portfolio.cash == 101000.0

    @pytest.mark.parametrize("field", ["quantity", "price", "commission", "slippage"])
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
    def test_remove_holding_unusable_input_is_noop(self, field: str, bad: object) -> None:
        """An unusable removal input returns 0.0 and does not mutate the portfolio."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        kwargs: dict[str, object] = {
            "symbol": "AAPL",
            "quantity": 50,
            "price": 110.0,
            "commission": 0.0,
            "slippage": 0.0,
        }
        kwargs[field] = bad
        effect = portfolio.remove_holding(**kwargs)  # type: ignore[arg-type]
        self._assert_portfolio_plain(portfolio)
        holding = portfolio.holdings["AAPL"]
        self._assert_holding_plain(holding)
        assert type(effect) is float
        assert effect == 0.0
        assert holding.quantity == 100.0
        assert holding.avg_cost == 100.0
        assert holding.current_price == 100.0
        assert portfolio.cash == 90000.0
        assert portfolio.total_value == 100000.0

    def test_remove_holding_missing_symbol_with_unusable_inputs(self) -> None:
        """A missing symbol returns 0.0 even for oversized/str inputs."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        effect = portfolio.remove_holding("MSFT", 10**400, "110")  # type: ignore[arg-type]
        assert type(effect) is float
        assert effect == 0.0
        assert portfolio.cash == 100000.0

    @pytest.mark.parametrize(
        "capital", [np.int64(200000), Fraction(200000, 1), 200000, np.float32(200000.0)]
    )
    def test_reset_coerces_to_plain_float(self, capital: object) -> None:
        """reset with numpy/Fraction/int capital stores plain floats everywhere."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.reset(capital)  # type: ignore[arg-type]
        self._assert_portfolio_plain(portfolio)
        assert portfolio.cash == 200000.0
        assert portfolio.total_value == 200000.0
        assert portfolio.initial_capital == 200000.0
        assert portfolio.holdings == {}

    @pytest.mark.parametrize(
        "bad",
        [
            10**400,
            -(10**400),
            Fraction(10**400, 1),
            True,
            np.bool_(True),
            Decimal(200000),
            "200000",
            None,
            [200000],
            float("nan"),
            float("inf"),
        ],
    )
    def test_reset_unusable_capital_sanitizes_to_zero(self, bad: object) -> None:
        """reset with an unusable capital sanitizes to plain 0.0, never raises."""
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.reset(bad)  # type: ignore[arg-type]
        self._assert_portfolio_plain(portfolio)
        assert portfolio.cash == 0.0
        assert portfolio.total_value == 0.0
        assert portfolio.initial_capital == 0.0
        assert portfolio.holdings == {}
        json.dumps(portfolio.to_dict())


class TestPortfolioPostMutationCoercion:
    """Recompute/read paths coerce mutated fields instead of leaking.

    After direct attribute mutation of ``cash``/``total_value``/
    ``initial_capital``/``holding.market_value``: mutating operations
    (``add_holding``/``remove_holding`` cash accounting,
    ``update_prices``) sanitize ``cash`` in place (unusable -> plain
    ``0.0``) and refresh ``total_value`` (unusable cash -> ``0.0``
    total, an overflowing derived total -> cash fallback); read paths
    (``get_holdings_value``/``get_position_value``/``get_position_pct``/
    ``get_allocation``/``summary``) coerce locally without mutating the
    stored fields (unusable total -> ``0.0``/``{}``, unusable market
    value ignored, unusable initial capital -> ``pnl``/``pnl_pct``
    ``0.0``/``0``). Finite numpy/Fraction mutations yield plain-float
    results. These are the behaviours previously pinned only for plain
    ``inf`` cash mutations.
    """

    BAD_VALUES = (
        10**400,
        -(10**400),
        Fraction(10**400, 1),
        True,
        False,
        np.bool_(True),
        Decimal(1000),
        "1000",
        None,
        [1000],
        float("nan"),
        float("inf"),
        -float("inf"),
    )

    @staticmethod
    def _base() -> Portfolio:
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        return portfolio

    @staticmethod
    def _assert_cash_total_plain(portfolio: Portfolio) -> None:
        assert type(portfolio.cash) is float
        assert type(portfolio.total_value) is float

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_mutated_bad_cash_update_prices_sanitizes(self, bad: object) -> None:
        """update_prices with unusable mutated cash zeroes cash and total."""
        portfolio = self._base()
        portfolio.cash = bad  # type: ignore[assignment]
        portfolio.update_prices({})
        self._assert_cash_total_plain(portfolio)
        assert portfolio.cash == 0.0
        assert portfolio.total_value == 0.0

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_mutated_bad_cash_add_noop_sanitizes(self, bad: object) -> None:
        """A zero-quantity add with unusable mutated cash zeroes cash/total."""
        portfolio = self._base()
        portfolio.cash = bad  # type: ignore[assignment]
        portfolio.add_holding("AAPL", 0, 100.0)
        self._assert_cash_total_plain(portfolio)
        assert portfolio.cash == 0.0
        assert portfolio.total_value == 0.0
        assert portfolio.holdings["AAPL"].quantity == 100.0

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_mutated_bad_cash_add_trade_uses_zero_base(self, bad: object) -> None:
        """A traded add with unusable mutated cash accounts from a 0.0 base."""
        portfolio = self._base()
        portfolio.cash = bad  # type: ignore[assignment]
        portfolio.add_holding("MSFT", 10, 100.0)
        self._assert_cash_total_plain(portfolio)
        assert portfolio.cash == -1000.0
        assert portfolio.total_value == 10000.0
        assert portfolio.holdings["MSFT"].market_value == 1000.0

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_mutated_bad_cash_remove_uses_zero_base(self, bad: object) -> None:
        """A removal with unusable mutated cash credits a 0.0 base."""
        portfolio = self._base()
        portfolio.cash = bad  # type: ignore[assignment]
        effect = portfolio.remove_holding("AAPL", 50, 110.0)
        self._assert_cash_total_plain(portfolio)
        assert type(effect) is float
        assert effect == 5500.0
        assert portfolio.cash == 5500.0
        assert portfolio.total_value == 11000.0

    @pytest.mark.parametrize(
        "value", [np.float64(12345.0), np.float32(12345.0), np.int64(12345), Fraction(12345, 1)]
    )
    def test_mutated_finite_cash_coerces_to_plain(self, value: object) -> None:
        """Finite numpy/Fraction mutated cash is stored plain by mutating ops."""
        portfolio = self._base()
        portfolio.cash = value  # type: ignore[assignment]
        portfolio.update_prices({"AAPL": 120.0})
        self._assert_cash_total_plain(portfolio)
        assert portfolio.cash == 12345.0
        assert portfolio.total_value == 24345.0

        traded = self._base()
        traded.cash = value  # type: ignore[assignment]
        traded.add_holding("MSFT", 10, 100.0)
        self._assert_cash_total_plain(traded)
        assert traded.cash == 11345.0
        assert traded.total_value == 22345.0

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_mutated_bad_cash_summary_reports_zero_without_mutating(self, bad: object) -> None:
        """summary with unusable mutated cash reports 0.0 and leaves cash raw."""
        portfolio = self._base()
        portfolio.cash = bad  # type: ignore[assignment]
        summary = portfolio.summary()
        assert portfolio.cash is bad
        assert type(summary["cash"]) is float
        assert summary["cash"] == 0.0
        assert summary["total_value"] == 100000.0
        assert summary["holdings_value"] == 10000.0
        assert summary["pnl"] == 0.0
        assert summary["pnl_pct"] == 0.0
        json.dumps(summary)

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_mutated_bad_total_value_reads_fall_back(self, bad: object) -> None:
        """Unusable mutated total_value -> pct 0.0, allocation {}, summary 0.0."""
        portfolio = self._base()
        portfolio.total_value = bad  # type: ignore[assignment]
        assert portfolio.get_position_pct("AAPL") == 0.0
        assert portfolio.get_allocation() == {}
        assert portfolio.get_allocation(use_absolute=True) == {}
        assert portfolio.get_net_allocation() == {}
        assert portfolio.get_gross_allocation() == {}
        assert portfolio.total_value is bad
        summary = portfolio.summary()
        assert type(summary["total_value"]) is float
        assert summary["total_value"] == 0.0
        assert summary["allocation"] == {}
        assert summary["pnl"] == -100000.0
        assert summary["pnl_pct"] == -1.0
        json.dumps(summary)

    @pytest.mark.parametrize(
        "value",
        [np.float64(100000.0), np.float32(100000.0), np.int64(100000), Fraction(100000, 1)],
    )
    def test_mutated_finite_total_value_coerces_in_reads(self, value: object) -> None:
        """Finite numpy/Fraction mutated total_value yields plain-float reads."""
        portfolio = self._base()
        portfolio.total_value = value  # type: ignore[assignment]
        pct = portfolio.get_position_pct("AAPL")
        assert type(pct) is float
        assert pct == pytest.approx(0.1)
        allocation = portfolio.get_allocation()
        assert type(allocation["AAPL"]) is float
        assert allocation["AAPL"] == pytest.approx(0.1)
        summary = portfolio.summary()
        assert type(summary["total_value"]) is float
        assert summary["total_value"] == 100000.0
        assert summary["pnl"] == 0.0

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_mutated_bad_market_value_is_ignored(self, bad: object) -> None:
        """Unusable mutated market_value -> 0.0 value, 0.0 pct, excluded."""
        portfolio = self._base()
        portfolio.holdings["AAPL"].market_value = bad  # type: ignore[assignment]
        holdings_value = portfolio.get_holdings_value()
        assert type(holdings_value) is float
        assert holdings_value == 0.0
        assert portfolio.get_position_value("AAPL") == 0.0
        assert portfolio.get_position_pct("AAPL") == 0.0
        assert portfolio.get_allocation() == {}
        summary = portfolio.summary()
        assert summary["holdings_value"] == 0.0
        assert summary["allocation"] == {}
        json.dumps(summary)

    @pytest.mark.parametrize(
        "value", [np.float64(12345.0), np.float32(12345.0), np.int64(12345), Fraction(12345, 1)]
    )
    def test_mutated_finite_market_value_coerces_in_reads(self, value: object) -> None:
        """Finite numpy/Fraction mutated market_value yields plain-float reads."""
        portfolio = self._base()
        portfolio.holdings["AAPL"].market_value = value  # type: ignore[assignment]
        holdings_value = portfolio.get_holdings_value()
        assert type(holdings_value) is float
        assert holdings_value == 12345.0
        position_value = portfolio.get_position_value("AAPL")
        assert type(position_value) is float
        assert position_value == 12345.0
        pct = portfolio.get_position_pct("AAPL")
        assert type(pct) is float
        assert pct == pytest.approx(0.12345)
        assert portfolio.get_allocation()["AAPL"] == pytest.approx(0.12345)

    def test_mutated_bad_market_value_ignored_among_good_holdings(self) -> None:
        """A bad market value is skipped while good holdings still sum."""
        portfolio = self._base()
        portfolio.add_holding("MSFT", 10, 100.0)
        portfolio.holdings["MSFT"].market_value = "not-a-number"  # type: ignore[assignment]
        assert portfolio.get_holdings_value() == 10000.0
        assert portfolio.get_allocation()["AAPL"] == pytest.approx(0.1)

    def test_add_noop_refresh_ignores_bad_market_value(self) -> None:
        """The no-op refresh recomputes total from cash plus usable values only."""
        portfolio = self._base()
        portfolio.holdings["AAPL"].market_value = 10**400
        portfolio.add_holding("AAPL", 0, 100.0)
        self._assert_cash_total_plain(portfolio)
        assert portfolio.cash == 90000.0
        assert portfolio.total_value == 90000.0

    def test_refresh_derived_overflow_falls_back_to_cash(self) -> None:
        """An overflowing derived total falls back to the finite mutated cash."""
        portfolio = self._base()
        portfolio.cash = 1e308
        portfolio.holdings["AAPL"].market_value = 1e308
        portfolio.update_prices({})
        self._assert_cash_total_plain(portfolio)
        assert portfolio.cash == 1e308
        assert portfolio.total_value == 1e308

    def test_pct_and_allocation_overflow_sanitize(self) -> None:
        """A pct/allocation division overflowing to inf reports 0.0/excluded."""
        portfolio = self._base()
        portfolio.total_value = 1e-308
        portfolio.holdings["AAPL"].market_value = 1e308
        assert portfolio.get_position_pct("AAPL") == 0.0
        assert portfolio.get_allocation() == {}

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_mutated_bad_initial_capital_summary_pnl_zero(self, bad: object) -> None:
        """Unusable mutated initial_capital -> summary pnl/pnl_pct are 0."""
        portfolio = self._base()
        portfolio.initial_capital = bad  # type: ignore[assignment]
        summary = portfolio.summary()
        assert portfolio.initial_capital is bad
        assert summary["pnl"] == 0.0
        assert summary["pnl_pct"] == 0
        assert summary["total_value"] == 100000.0
        assert summary["cash"] == 90000.0
        json.dumps(summary)

    @pytest.mark.parametrize("value", [np.float64(12345.0), np.int64(12345), Fraction(12345, 1)])
    def test_mutated_finite_initial_capital_summary_plain(self, value: object) -> None:
        """Finite numpy/Fraction mutated initial capital yields plain pnl."""
        portfolio = self._base()
        portfolio.initial_capital = value  # type: ignore[assignment]
        summary = portfolio.summary()
        assert type(summary["pnl"]) is float
        assert summary["pnl"] == 87655.0
        assert type(summary["pnl_pct"]) is float
        assert summary["pnl_pct"] == pytest.approx(87655.0 / 12345.0)

    def test_summary_pnl_overflow_sanitizes_to_zero(self) -> None:
        """A summary pnl overflowing to inf sanitizes pnl/pnl_pct to 0.0."""
        portfolio = self._base()
        portfolio.total_value = 1e308
        portfolio.initial_capital = -1e308
        summary = portfolio.summary()
        assert summary["pnl"] == 0.0
        assert summary["pnl_pct"] == 0.0
        json.dumps(summary)


class TestToDictPostMutationCoercion:
    """``to_dict`` coerces mutated numeric fields without mutating them.

    After direct attribute mutation of a holding's
    ``quantity``/``avg_cost``/``current_price``/``market_value`` or a
    portfolio's ``cash``/``total_value``/``initial_capital`` fields,
    ``to_dict`` (``Holding`` directly and nested via ``Portfolio``)
    serializes each numeric field through ``_coerce_finite_float`` at
    serialization time: an unusable value (oversized, bool/``np.bool_``,
    ``Decimal``, ``str``, ``None``, list, NaN/inf) becomes plain ``0.0``,
    a finite numpy/Fraction/int value becomes a plain ``float`` equal to
    the mutated value, and the stored fields are left raw (identity
    asserts). The resulting dicts are ``json.dumps``-able and round-trip
    through the unchanged lenient ``from_dict`` paths (which re-derive
    ``Holding.market_value`` as ``quantity * current_price`` and
    ``Portfolio.total_value`` as ``cash + holdings value``, and infer a
    zero restored ``initial_capital`` from cash). Constructed (plain)
    state serializes exactly as before.
    """

    BAD_VALUES = (
        10**400,
        -(10**400),
        Fraction(10**400, 1),
        True,
        False,
        np.bool_(True),
        Decimal(1000),
        "1000",
        None,
        [1000],
        float("nan"),
        float("inf"),
        -float("inf"),
    )
    HOLDING_FIELDS = ("quantity", "avg_cost", "current_price", "market_value")
    PORTFOLIO_FIELDS = ("cash", "total_value", "initial_capital")

    @staticmethod
    def _holding() -> Holding:
        return Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=150.0)

    @staticmethod
    def _portfolio() -> Portfolio:
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        return portfolio

    @staticmethod
    def _assert_holding_dict_plain(data: dict) -> None:
        for field in ("quantity", "avg_cost", "current_price", "market_value"):
            assert type(data[field]) is float

    @staticmethod
    def _assert_portfolio_dict_plain(data: dict) -> None:
        for field in ("cash", "total_value", "initial_capital"):
            assert type(data[field]) is float
        for holding_data in data["holdings"].values():
            for field in ("quantity", "avg_cost", "current_price", "market_value"):
                assert type(holding_data[field]) is float

    def test_constructed_state_serializes_unchanged(self) -> None:
        """Plain constructed state produces exactly the pre-fix dicts."""
        holding = self._holding()
        assert holding.to_dict() == {
            "symbol": "AAPL",
            "quantity": 100.0,
            "avg_cost": 100.0,
            "current_price": 150.0,
            "market_value": 15000.0,
        }
        portfolio = self._portfolio()
        assert portfolio.to_dict() == {
            "cash": 90000.0,
            "holdings": {
                "AAPL": {
                    "symbol": "AAPL",
                    "quantity": 100.0,
                    "avg_cost": 100.0,
                    "current_price": 100.0,
                    "market_value": 10000.0,
                }
            },
            "total_value": 100000.0,
            "initial_capital": 100000.0,
            "last_rebalance": None,
        }
        json.dumps(portfolio.to_dict())

    @pytest.mark.parametrize("field", HOLDING_FIELDS)
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_holding_bad_mutation_serializes_zero_without_mutating(
        self, field: str, bad: object
    ) -> None:
        """Unusable mutated holding field -> plain 0.0, stored field raw."""
        holding = self._holding()
        setattr(holding, field, bad)
        data = holding.to_dict()
        assert getattr(holding, field) is bad
        self._assert_holding_dict_plain(data)
        assert data[field] == 0.0
        expected = {
            "symbol": "AAPL",
            "quantity": 100.0,
            "avg_cost": 100.0,
            "current_price": 150.0,
            "market_value": 15000.0,
        }
        expected[field] = 0.0
        assert data == expected
        json.dumps(data)
        restored = Holding.from_dict(data)
        if field == "market_value":
            # from_dict re-derives market value from quantity * current_price.
            assert restored.market_value == 15000.0
        else:
            assert getattr(restored, field) == 0.0

    @pytest.mark.parametrize(
        "field,value,expected",
        [
            ("quantity", np.int64(100), 100.0),
            ("quantity", Fraction(100, 1), 100.0),
            ("quantity", np.int64(50), 50.0),
            ("avg_cost", np.float64(100.0), 100.0),
            ("avg_cost", Fraction(100, 1), 100.0),
            ("current_price", np.float32(150.0), 150.0),
            ("current_price", np.float64(150.0), 150.0),
            ("market_value", np.int64(15000), 15000.0),
            ("market_value", Fraction(15000, 1), 15000.0),
            ("market_value", np.float64(15000.0), 15000.0),
            ("market_value", 15000, 15000.0),
        ],
    )
    def test_holding_finite_mutation_serializes_plain_without_mutating(
        self, field: str, value: object, expected: float
    ) -> None:
        """Finite mutated holding field -> plain float, stored field raw."""
        holding = self._holding()
        setattr(holding, field, value)
        data = holding.to_dict()
        assert getattr(holding, field) is value
        self._assert_holding_dict_plain(data)
        assert type(data[field]) is float
        assert data[field] == expected
        json.dumps(data)
        restored = Holding.from_dict(data)
        if field != "market_value":
            assert getattr(restored, field) == expected

    @pytest.mark.parametrize("field", PORTFOLIO_FIELDS)
    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_portfolio_bad_mutation_serializes_zero_without_mutating(
        self, field: str, bad: object
    ) -> None:
        """Unusable mutated portfolio field -> plain 0.0, stored field raw."""
        portfolio = self._portfolio()
        setattr(portfolio, field, bad)
        data = portfolio.to_dict()
        assert getattr(portfolio, field) is bad
        self._assert_portfolio_dict_plain(data)
        assert data[field] == 0.0
        expected = {
            "cash": 90000.0,
            "total_value": 100000.0,
            "initial_capital": 100000.0,
        }
        expected[field] = 0.0
        for other, value in expected.items():
            assert data[other] == value
        assert data["holdings"]["AAPL"]["quantity"] == 100.0
        assert data["holdings"]["AAPL"]["market_value"] == 10000.0
        json.dumps(data)
        restored = Portfolio.from_dict(data)
        if field == "cash":
            assert restored.cash == 0.0
            assert restored.total_value == 10000.0
            assert restored.initial_capital == 100000.0
        elif field == "total_value":
            # from_dict recomputes total_value as cash plus holdings value.
            assert restored.total_value == 100000.0
            assert restored.cash == 90000.0
        else:
            # A zero restored initial_capital is inferred from cash.
            assert restored.initial_capital == 90000.0
            assert restored.cash == 90000.0
            assert restored.total_value == 100000.0
        assert restored.holdings["AAPL"].market_value == 10000.0

    @pytest.mark.parametrize(
        "field,value,expected",
        [
            ("cash", np.int64(90000), 90000.0),
            ("cash", Fraction(12345, 1), 12345.0),
            ("cash", np.float64(90000.0), 90000.0),
            ("cash", np.float32(90000.0), 90000.0),
            ("total_value", np.int64(100000), 100000.0),
            ("total_value", Fraction(77777, 1), 77777.0),
            ("total_value", np.float64(100000.0), 100000.0),
            ("initial_capital", np.float64(100000.0), 100000.0),
            ("initial_capital", np.int64(12345), 12345.0),
            ("initial_capital", Fraction(100000, 1), 100000.0),
        ],
    )
    def test_portfolio_finite_mutation_serializes_plain_without_mutating(
        self, field: str, value: object, expected: float
    ) -> None:
        """Finite mutated portfolio field -> plain float, stored field raw."""
        portfolio = self._portfolio()
        setattr(portfolio, field, value)
        data = portfolio.to_dict()
        assert getattr(portfolio, field) is value
        self._assert_portfolio_dict_plain(data)
        assert type(data[field]) is float
        assert data[field] == expected
        json.dumps(data)

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_nested_holding_bad_mutation_serializes_zero(self, bad: object) -> None:
        """A bad mutated nested holding field serializes 0.0 via Portfolio."""
        portfolio = self._portfolio()
        holding = portfolio.holdings["AAPL"]
        holding.quantity = bad  # type: ignore[assignment]
        data = portfolio.to_dict()
        assert holding.quantity is bad
        self._assert_portfolio_dict_plain(data)
        assert data["holdings"]["AAPL"]["quantity"] == 0.0
        assert data["cash"] == 90000.0
        assert data["total_value"] == 100000.0
        json.dumps(data)
        restored = Portfolio.from_dict(data)
        assert restored.holdings["AAPL"].quantity == 0.0
        assert restored.holdings["AAPL"].market_value == 0.0

    def test_mixed_good_and_bad_holdings_serialize_independently(self) -> None:
        """A bad field on one holding does not affect the other holding."""
        portfolio = self._portfolio()
        portfolio.add_holding("MSFT", 10, 100.0)
        msft = portfolio.holdings["MSFT"]
        msft.avg_cost = Decimal(100)  # type: ignore[assignment]
        msft.current_price = np.float64(120.0)
        data = portfolio.to_dict()
        self._assert_portfolio_dict_plain(data)
        assert data["holdings"]["MSFT"]["avg_cost"] == 0.0
        assert data["holdings"]["MSFT"]["current_price"] == 120.0
        assert data["holdings"]["MSFT"]["quantity"] == 10.0
        assert data["holdings"]["AAPL"] == {
            "symbol": "AAPL",
            "quantity": 100.0,
            "avg_cost": 100.0,
            "current_price": 100.0,
            "market_value": 10000.0,
        }
        assert msft.avg_cost == Decimal(100)
        assert type(msft.current_price) is np.float64
        json.dumps(data)

    def test_last_rebalance_serialization_preserved_with_bad_cash(self) -> None:
        """last_rebalance ISO serialization is unchanged by numeric coercion."""
        portfolio = self._portfolio()
        portfolio.last_rebalance = datetime(2024, 1, 15, 9, 30)
        bad = np.int64(5)
        portfolio.cash = cast(float, bad)
        data = portfolio.to_dict()
        assert portfolio.cash is bad
        assert data["cash"] == 5.0
        assert data["last_rebalance"] == "2024-01-15T09:30:00"
        json.dumps(data)


class TestPortfolioLastRebalancePostMutationCoercion:
    """Post-construction mutation of ``last_rebalance`` is sanitized at ``to_dict``.

    ``to_dict`` serializes a ``datetime`` ``last_rebalance`` (including
    ``pd.Timestamp``, a ``datetime`` subclass) as its ISO string and ``None``
    as ``None``, as before; every other value serializes as ``None`` —
    including a ``str`` (strings are never parsed at serialization time,
    even though ``from_dict`` parses them), a plain ``date``/``time``, and a
    non-``datetime`` object that merely has an ``isoformat`` method. The
    stored field is never mutated.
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

    @staticmethod
    def _make() -> Portfolio:
        portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
        portfolio.add_holding("AAPL", 100, 100.0)
        portfolio.last_rebalance = datetime(2024, 1, 15, 9, 30)
        return portfolio

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_last_rebalance_serializes_none(self, bad: object) -> None:
        """To_dict emits None for a non-datetime last_rebalance, without leaking."""
        portfolio = self._make()
        portfolio.last_rebalance = bad  # type: ignore[assignment]
        data = portfolio.to_dict()
        assert data["last_rebalance"] is None
        assert data["cash"] == 90000.0
        assert data["total_value"] == 100000.0
        assert data["initial_capital"] == 100000.0
        json.dumps(data)
        assert portfolio.last_rebalance is bad
        assert Portfolio.from_dict(data).last_rebalance is None

    def test_to_dict_mutated_string_is_not_parsed(self) -> None:
        """A mutated str serializes as None even though from_dict parses strings."""
        portfolio = self._make()
        mutated = "2024-01-01T12:00:00"
        portfolio.last_rebalance = mutated  # type: ignore[assignment]
        data = portfolio.to_dict()
        assert data["last_rebalance"] is None
        json.dumps(data)
        assert portfolio.last_rebalance is mutated
        # from_dict's string parsing is unchanged.
        restored = Portfolio.from_dict(
            {"cash": 1000.0, "initial_capital": 1000.0, "last_rebalance": mutated}
        )
        assert restored.last_rebalance == datetime(2024, 1, 1, 12, 0, 0)

    def test_to_dict_none_last_rebalance_stays_none(self) -> None:
        """A last_rebalance mutated to None serializes as None, as constructed."""
        portfolio = self._make()
        portfolio.last_rebalance = None
        data = portfolio.to_dict()
        assert data["last_rebalance"] is None
        json.dumps(data)
        assert portfolio.last_rebalance is None

    @pytest.mark.parametrize(
        "mutated,expected",
        [
            (datetime(2024, 1, 1, 12, 0, 0), "2024-01-01T12:00:00"),
            (pd.Timestamp("2024-01-01 12:00:00"), "2024-01-01T12:00:00"),
            (
                datetime(2024, 1, 1, 12, 0, 0, tzinfo=timezone.utc),
                "2024-01-01T12:00:00+00:00",
            ),
        ],
    )
    def test_to_dict_datetime_last_rebalance_serializes_iso(
        self, mutated: object, expected: str
    ) -> None:
        """A mutated real datetime serializes as its ISO string, as before."""
        portfolio = self._make()
        portfolio.last_rebalance = mutated  # type: ignore[assignment]
        data = portfolio.to_dict()
        assert data["last_rebalance"] == expected
        json.dumps(data)
        assert portfolio.last_rebalance is mutated

    def test_to_dict_non_datetime_with_isoformat_serializes_none(self) -> None:
        """A duck-typed isoformat() on a non-datetime does not serialize."""

        class FakeDatetime:
            def isoformat(self) -> str:
                return "2024-01-01T12:00:00"

        portfolio = self._make()
        mutated = FakeDatetime()
        portfolio.last_rebalance = mutated  # type: ignore[assignment]
        data = portfolio.to_dict()
        assert data["last_rebalance"] is None
        json.dumps(data)
        assert portfolio.last_rebalance is mutated

    def test_to_dict_broken_isoformat_last_rebalance_serializes_none(self) -> None:
        """A datetime whose isoformat() fails serializes as None, no leak."""

        class BrokenTimestamp(datetime):
            def isoformat(self, *args: object, **kwargs: object) -> str:
                raise RuntimeError("boom")

        portfolio = self._make()
        mutated = BrokenTimestamp(2024, 1, 1, 12, 0, 0)
        portfolio.last_rebalance = mutated
        data = portfolio.to_dict()
        assert data["last_rebalance"] is None
        json.dumps(data)
        assert portfolio.last_rebalance is mutated

    @pytest.mark.parametrize("returned", [123, Decimal(5), None, b"2024-01-01"])
    def test_to_dict_non_str_isoformat_result_serializes_none(self, returned: object) -> None:
        """A datetime whose isoformat() returns a non-str serializes as None."""

        class WeirdTimestamp(datetime):
            def isoformat(self, *args: object, **kwargs: object) -> object:  # type: ignore[override]
                return returned

        portfolio = self._make()
        mutated = WeirdTimestamp(2024, 1, 1, 12, 0, 0)
        portfolio.last_rebalance = mutated
        data = portfolio.to_dict()
        assert data["last_rebalance"] is None
        json.dumps(data)
        assert portfolio.last_rebalance is mutated

    def test_constructed_state_serializes_unchanged(self) -> None:
        """Plain constructed state produces exactly the pre-fix dict."""
        portfolio = self._make()
        assert portfolio.to_dict() == {
            "cash": 90000.0,
            "holdings": {
                "AAPL": {
                    "symbol": "AAPL",
                    "quantity": 100.0,
                    "avg_cost": 100.0,
                    "current_price": 100.0,
                    "market_value": 10000.0,
                }
            },
            "total_value": 100000.0,
            "initial_capital": 100000.0,
            "last_rebalance": "2024-01-15T09:30:00",
        }
        json.dumps(portfolio.to_dict())

    def test_constructed_round_trip_unchanged(self) -> None:
        """from_dict(to_dict()) restores the constructed last_rebalance."""
        portfolio = self._make()
        restored = Portfolio.from_dict(portfolio.to_dict())
        assert restored.last_rebalance == datetime(2024, 1, 15, 9, 30)
        assert restored.cash == 90000.0
        assert restored.holdings["AAPL"].quantity == 100.0


class TestHoldingSymbolPostMutationCoercion:
    """Post-construction mutation of ``symbol`` is sanitized.

    ``Holding.to_dict`` passes a ``str`` ``symbol`` through unchanged and
    serializes every other value as the ``from_dict`` default ``""``. The
    stored field is never mutated. Scope is ``Holding.to_dict``'s ``symbol``
    only: ``Portfolio.to_dict`` keys holdings by the ``holdings`` dict key
    (separate from ``Holding.symbol``), and ``Holding.to_position`` passes
    ``symbol`` through to ``Position`` construction unchanged
    (``Position.to_dict`` is gated; construction is not).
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
    def _make() -> Holding:
        return Holding(
            symbol="AAPL",
            quantity=100,
            avg_cost=100.0,
            current_price=150.0,
        )

    @pytest.mark.parametrize("bad", BAD_VALUES)
    def test_to_dict_unusable_symbol_serializes_empty(self, bad: object) -> None:
        """To_dict emits "" for a non-str symbol, without leaking."""
        holding = self._make()
        holding.symbol = bad  # type: ignore[assignment]
        data = holding.to_dict()
        assert data["symbol"] == ""
        assert type(data["symbol"]) is str
        assert data["quantity"] == 100.0
        assert data["avg_cost"] == 100.0
        assert data["current_price"] == 150.0
        assert data["market_value"] == 15000.0
        json.dumps(data)
        assert holding.symbol is bad

    @pytest.mark.parametrize("mutated", ["MSFT", "", np.str_("MSFT")])
    def test_to_dict_string_symbol_passes_through(self, mutated: object) -> None:
        """Any str symbol passes through unchanged."""
        holding = self._make()
        holding.symbol = mutated  # type: ignore[assignment]
        data = holding.to_dict()
        assert data["symbol"] == mutated
        assert isinstance(data["symbol"], str)
        json.dumps(data)
        assert holding.symbol is mutated

    def test_constructed_state_unchanged(self) -> None:
        """A cleanly constructed holding serializes exactly as before."""
        holding = self._make()
        data = holding.to_dict()
        assert data == {
            "symbol": "AAPL",
            "quantity": 100.0,
            "avg_cost": 100.0,
            "current_price": 150.0,
            "market_value": 15000.0,
        }
        json.dumps(data)
        restored = Holding.from_dict(holding.to_dict())
        assert restored == holding

    def test_round_trip_after_bad_symbol_mutation(self) -> None:
        """A bad-mutated symbol round-trips as "" (key always emitted)."""
        holding = self._make()
        holding.symbol = Decimal(5)  # type: ignore[assignment]
        restored = Holding.from_dict(json.loads(json.dumps(holding.to_dict())))
        assert restored.symbol == ""
        assert restored.quantity == 100.0
        assert restored.market_value == 15000.0
