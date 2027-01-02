"""Portfolio and holding data structures.

>>> from quant_trading.portfolio.portfolio import Portfolio
>>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
>>> portfolio.add_holding("AAPL", 100, 150.0)
>>> portfolio.update_prices({"AAPL": 160.0})
>>> portfolio.get_position_value("AAPL")
16000.0
>>> portfolio.get_position_pct("AAPL") > 0.0
True

Reset the portfolio to a fresh cash balance::

>>> portfolio.reset(200000.0)
>>> portfolio.cash
200000.0
>>> len(portfolio.holdings)
0

Produce a serializable summary of portfolio state::

>>> summary = portfolio.summary()
>>> summary["num_positions"]
0
>>> summary["pnl"]
0.0

"""

import numbers
from dataclasses import dataclass, field
from datetime import datetime
from math import copysign, isfinite
from typing import Any

import numpy as np

from quant_trading.strategies.base import Position


def _coerce_finite_float(value: Any) -> float | None:
    """Return ``value`` as a plain ``float`` if it is a finite non-bool Real.

    Booleans (including ``np.bool_``), non-``Real`` values (``Decimal``,
    ``str``, ``None``, ...), non-finite values, and oversized reals whose
    ``float()`` conversion overflows all return ``None`` so callers can
    sanitize them to ``0.0`` instead of leaking ``TypeError``/``OverflowError``.

    Args:
        value: The value to coerce to a finite float.

    Returns:
        A plain ``float`` if ``value`` is a finite non-bool ``Real``, otherwise ``None``.

    Examples:
        >>> _coerce_finite_float(1.5)
        1.5
        >>> _coerce_finite_float(42)
        42.0
        >>> _coerce_finite_float(float("nan"))
        >>> _coerce_finite_float(float("inf"))
        >>> _coerce_finite_float("not a number")
        >>> _coerce_finite_float(None)
        >>> _coerce_finite_float(True)
        >>> _coerce_finite_float(False)
        >>> _coerce_finite_float("3.14")
    """
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, numbers.Real):
        return None
    try:
        result = float(value)
    except OverflowError:
        return None
    return result if isfinite(result) else None


@dataclass
class Holding:
    """Represents a holding in the portfolio.

    Attributes:
        symbol: Ticker symbol of the held asset.
        quantity: Number of units held (positive for long, negative for short).
        avg_cost: Average cost basis per unit.
        current_price: Latest market price per unit.
        market_value: Current market value (quantity * current_price).

    Examples:
        Create a holding and inspect its unrealized PnL::

            >>> from quant_trading.portfolio.portfolio import Holding
            >>> holding = Holding(
            ...     symbol="AAPL", quantity=100, avg_cost=100.0, current_price=150.0
            ... )
            >>> holding.unrealized_pnl
            5000.0
            >>> holding.unrealized_pnl_pct
            0.5

        A short with the same prices is the mirror image: its PnL and its
        percentage are the negation of the long's::

            >>> holding = Holding(
            ...     symbol="AAPL", quantity=-100, avg_cost=100.0, current_price=150.0
            ... )
            >>> holding.unrealized_pnl
            -5000.0
            >>> holding.unrealized_pnl_pct
            -0.5

        A zero-quantity holding reports 0.0 for both::

            >>> holding = Holding(symbol="AAPL", quantity=0, avg_cost=100.0, current_price=150.0)
            >>> holding.unrealized_pnl
            0.0
            >>> holding.unrealized_pnl_pct
            0.0

    """

    symbol: str
    quantity: float = 0.0
    avg_cost: float = 0.0
    current_price: float = 0.0
    market_value: float = 0.0

    def __post_init__(self) -> None:
        """Derive market value from quantity and current price when initialized.

        The market value of a position is always ``quantity *
        current_price``, for longs and for shorts alike, so it is derived
        here rather than left to the caller. A zero-quantity holding has no
        market value and keeps the ``0.0`` default. Non-finite inputs are
        sanitized to 0.0 to prevent NaN/inf propagation.

        Finite ``numbers.Real`` inputs are coerced to plain ``float`` so the
        stored fields (and the derived market value) stay JSON-serializable
        for numpy/Fraction/int inputs. Booleans, non-``Real`` values
        (``Decimal``, ``str``, ``None``, ...), non-finite values, and
        oversized reals are sanitized to ``0.0`` rather than raising.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Holding
            >>> h = Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=150.0)
            >>> h.market_value
            15000.0
            >>> h = Holding(symbol="AAPL", quantity=-50, avg_cost=100.0, current_price=150.0)
            >>> h.market_value
            -7500.0
            >>> h = Holding(symbol="AAPL", quantity=0, avg_cost=100.0, current_price=150.0)
            >>> h.market_value
            0.0
            >>> h = Holding(symbol="AAPL", quantity=float("nan"), current_price=150.0)
            >>> h.quantity, h.market_value
            (0.0, 0.0)
            >>> h = Holding(symbol="AAPL", quantity=100, current_price=float("inf"))
            >>> h.current_price, h.market_value
            (0.0, 0.0)
            >>> h = Holding(symbol="AAPL", quantity=100, avg_cost=100, current_price=150)
            >>> h.quantity, h.avg_cost, h.current_price
            (100.0, 100.0, 150.0)
            >>> h = Holding(symbol="AAPL", quantity=True, current_price=150.0)
            >>> h.quantity, h.market_value
            (0.0, 0.0)
            >>> h = Holding(symbol="AAPL", quantity=10**400, current_price=150.0)
            >>> h.quantity, h.market_value
            (0.0, 0.0)

        """
        quantity = _coerce_finite_float(self.quantity)
        self.quantity = quantity if quantity is not None else 0.0
        avg_cost = _coerce_finite_float(self.avg_cost)
        self.avg_cost = avg_cost if avg_cost is not None else 0.0
        current_price = _coerce_finite_float(self.current_price)
        self.current_price = current_price if current_price is not None else 0.0
        if self.quantity != 0:
            market_value = self.quantity * self.current_price
            self.market_value = market_value if isfinite(market_value) else 0.0
        else:
            self.market_value = 0.0

    @property
    def unrealized_pnl(self) -> float:
        """Unrealized profit and loss for this holding.

        After direct attribute mutation, ``quantity``/``avg_cost``/``current_price``
        are coerced through the module sanitize contract (unusable values report
        ``0.0``), and a non-finite computed PnL is sanitized to ``0.0``.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Holding
            >>> holding = Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=150.0)
            >>> holding.unrealized_pnl
            5000.0

        """
        quantity = _coerce_finite_float(self.quantity)
        avg_cost = _coerce_finite_float(self.avg_cost)
        current_price = _coerce_finite_float(self.current_price)
        if quantity is None or avg_cost is None or current_price is None:
            return 0.0
        if quantity == 0 or avg_cost == 0:
            return 0.0
        pnl = quantity * (current_price - avg_cost)
        return pnl if isfinite(pnl) else 0.0

    @property
    def unrealized_pnl_pct(self) -> float:
        """Unrealized profit and loss as a percentage of cost basis.

        The percentage carries the sign of the position's PnL, so a long and a
        short with the same prices are mirror images: their ``unrealized_pnl``
        and ``unrealized_pnl_pct`` are negations of each other. A
        zero-quantity holding (or one with a zero cost basis) reports 0.0.
        After direct attribute mutation the fields are coerced through the
        module sanitize contract (unusable values report ``0.0``), and a
        non-finite computed percentage is sanitized to ``0.0``.

        The relation ``unrealized_pnl == abs(quantity) * abs(avg_cost) *
        unrealized_pnl_pct`` holds for every holding.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Holding
            >>> holding = Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=150.0)
            >>> holding.unrealized_pnl_pct
            0.5

        """
        quantity = _coerce_finite_float(self.quantity)
        avg_cost = _coerce_finite_float(self.avg_cost)
        current_price = _coerce_finite_float(self.current_price)
        if quantity is None or avg_cost is None or current_price is None:
            return 0.0
        if quantity == 0 or avg_cost == 0:
            return 0.0
        pct = copysign(1.0, quantity) * (current_price - avg_cost) / avg_cost
        return pct if isfinite(pct) else 0.0

    def update_price(self, price: float) -> None:
        """Update current price and recalculate market value.

        A non-finite price or quantity keeps the last price and reports a
        zero market value; a finite price whose product with the quantity is
        not representable leaves the last consistent price and market value
        unchanged, so the invariant ``market_value == quantity *
        current_price`` holds whenever the value is finite.

        Args:
            price: New current price per unit.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Holding
            >>> holding = Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=100.0)
            >>> holding.update_price(120.0)
            >>> holding.current_price, holding.market_value
            (120.0, 12000.0)

        """
        coerced_price = _coerce_finite_float(price)
        coerced_quantity = _coerce_finite_float(self.quantity)
        if coerced_price is None or coerced_quantity is None:
            # Non-finite price or quantity: keep the last price and report a
            # zero market value, matching the sanitization contract.
            self.market_value = 0.0
            return
        market_value = coerced_quantity * coerced_price
        if not isfinite(market_value):
            # The new price times the position is not representable as a
            # finite float. Keep the last consistent price/market value
            # instead of marking the position at 0 with a new price.
            return
        self.current_price = coerced_price
        self.market_value = market_value

    def to_position(self) -> Position:
        """Convert to a Position object.

        Returns:
            Position mirroring this holding's symbol, quantity, prices, and PnL.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Holding
            >>> holding = Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=150.0)
            >>> position = holding.to_position()
            >>> position.symbol, position.quantity, position.avg_price
            ('AAPL', 100.0, 100.0)

        """
        return Position(
            symbol=self.symbol,
            quantity=self.quantity,
            avg_price=self.avg_cost,
            current_price=self.current_price,
            unrealized_pnl=self.unrealized_pnl,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize holding to a dictionary.

        Numeric fields are coerced through ``_coerce_finite_float`` at
        serialization time (after direct attribute mutation, an unusable
        value serializes as plain ``0.0`` and a finite numpy/Fraction value
        as a plain ``float`` equal to its pre-mutation value) without
        mutating the stored fields, mirroring the read-path contract. The
        ``symbol`` field is likewise type-gated: a ``str`` (incl. ``str``
        subclass/``np.str_``) passes through unchanged, while every other
        value (``123``, ``None``, ...) serializes as the ``from_dict``
        default ``""`` without mutating the stored field, so ``json.dumps``
        always works.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Holding
            >>> holding = Holding(symbol="AAPL", quantity=100, avg_cost=100.0, current_price=150.0)
            >>> holding.to_dict()["market_value"]
            15000.0
            >>> holding.symbol = 123
            >>> holding.to_dict()["symbol"]
            ''
            >>> holding.symbol
            123

        """

        def _plain(value: Any) -> float:
            coerced = _coerce_finite_float(value)
            return coerced if coerced is not None else 0.0

        serialized_symbol = self.symbol if isinstance(self.symbol, str) else ""
        return {
            "symbol": serialized_symbol,
            "quantity": _plain(self.quantity),
            "avg_cost": _plain(self.avg_cost),
            "current_price": _plain(self.current_price),
            "market_value": _plain(self.market_value),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Holding":
        """Deserialize holding from a dictionary.

        Numeric fields that are missing, non-numeric, or non-finite are
        sanitized to ``0.0`` so a corrupted dictionary cannot poison a
        reconstructed holding with NaN or inf market values. Missing optional
        keys fall back to the field defaults; extra keys are ignored.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`Holding` whose numeric fields are finite.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Holding; holding = Holding.from_dict({"symbol": "AAPL", "quantity": float("nan"), "avg_cost": float("inf"), "current_price": -float("inf"), "market_value": float("nan")}); (holding.quantity, holding.avg_cost, holding.current_price, holding.market_value)
            (0.0, 0.0, 0.0, 0.0)
            >>> normal = Holding.from_dict({"symbol": "AAPL", "quantity": 100, "avg_cost": 100.0, "current_price": 150.0, "market_value": 15000.0}); normal.market_value
            15000.0
        """

        def _finite(value: Any, default: float = 0.0) -> float:
            if isinstance(value, (bool, np.bool_)):
                return default
            if isinstance(value, numbers.Real):
                try:
                    if isfinite(value):
                        return float(value)
                except OverflowError:
                    return default
            try:
                result = float(value)
            except (TypeError, ValueError, OverflowError):
                return default
            return result if isfinite(result) else default

        if "symbol" not in data:
            raise ValueError("Holding.from_dict requires a 'symbol' key")
        return cls(
            symbol=data["symbol"],
            quantity=_finite(data.get("quantity", 0.0)),
            avg_cost=_finite(data.get("avg_cost", 0.0)),
            current_price=_finite(data.get("current_price", 0.0)),
            market_value=_finite(data.get("market_value", 0.0)),
        )


@dataclass
class Portfolio:
    """Portfolio state and operations.

    Attributes:
        cash: Available cash balance.
        holdings: Symbol-keyed dictionary of Holding objects.
        total_value: Total portfolio value (cash plus holdings market value).
        initial_capital: Starting capital used as the PnL reference.
        last_rebalance: Timestamp of the last rebalance, if any.

    Examples:
        Create a portfolio and track a position through a price update::

            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
            >>> portfolio.add_holding("AAPL", 100, 100.0)
            >>> portfolio.update_prices({"AAPL": 120.0})
            >>> portfolio.holdings["AAPL"].market_value
            12000.0
            >>> portfolio.summary()["num_positions"]
            1

    """

    cash: float = 0.0
    holdings: dict[str, Holding] = field(default_factory=dict)
    total_value: float = 0.0
    initial_capital: float = 0.0
    last_rebalance: datetime | None = None

    def __post_init__(self) -> None:
        """Derive initial capital and total value when not explicitly provided.

        Finite ``numbers.Real`` inputs are coerced to plain ``float`` so the
        stored fields stay JSON-serializable for numpy/Fraction/int inputs.
        Booleans, non-``Real`` values (``Decimal``, ``str``, ``None``, ...),
        non-finite values, and oversized reals are sanitized rather than
        raising, preserving the existing sanitize-to-``0.0`` contract:
        unusable ``cash``/``initial_capital`` become ``0.0`` (with the usual
        inference of initial capital from a positive cash balance), a finite
        explicit ``total_value`` is kept as a plain float, a zero
        ``total_value`` is derived from cash plus holdings, and an unusable
        explicit ``total_value`` falls back to the cash balance.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> p = Portfolio(cash=100000.0)
            >>> p.initial_capital
            100000.0
            >>> p.total_value
            100000.0
            >>> p = Portfolio(cash=50000.0, initial_capital=100000.0)
            >>> p.initial_capital, p.total_value
            (100000.0, 50000.0)
            >>> p = Portfolio(cash=float("nan"), initial_capital=float("inf"))
            >>> p.cash, p.initial_capital, p.total_value
            (0.0, 0.0, 0.0)
            >>> p = Portfolio(cash=100000, initial_capital=100000)
            >>> p.cash, p.initial_capital, p.total_value
            (100000.0, 100000.0, 100000.0)
            >>> p = Portfolio(cash=True)
            >>> p.cash, p.total_value
            (0.0, 0.0)
            >>> p = Portfolio(cash=10**400)
            >>> p.cash, p.total_value
            (0.0, 0.0)

        """
        cash = _coerce_finite_float(self.cash)
        self.cash = cash if cash is not None else 0.0
        initial_capital = _coerce_finite_float(self.initial_capital)
        self.initial_capital = initial_capital if initial_capital is not None else 0.0
        if self.initial_capital == 0 and self.cash == 0:
            self.initial_capital = 0.0
        elif self.initial_capital == 0 and self.cash > 0:
            self.initial_capital = self.cash
        total_value = _coerce_finite_float(self.total_value)
        if total_value is None:
            self.total_value = self.cash
        elif total_value == 0:
            derived = self.cash + self.get_holdings_value()
            coerced_derived = _coerce_finite_float(derived)
            self.total_value = coerced_derived if coerced_derived is not None else self.cash
        else:
            self.total_value = total_value

    def _refresh_total_value(self) -> None:
        """Recompute ``total_value`` as cash plus holdings value.

        After direct attribute mutation, the raw ``cash`` is sanitized
        through the module contract: a finite non-bool ``Real`` is stored
        as a plain ``float``, and any other value (bool, non-``Real``,
        non-finite, oversized) becomes ``0.0`` with a ``0.0`` total --
        mirroring the constructor. A derived total that overflows to a
        non-finite value falls back to the (finite) cash balance.

        Returns:
            None. Updates ``self.cash`` and ``self.total_value`` in place.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> p = Portfolio(cash=100000.0)
            >>> p._refresh_total_value()
            >>> p.total_value
            100000.0
        """
        cash = _coerce_finite_float(self.cash)
        if cash is None:
            self.cash = 0.0
            self.total_value = 0.0
            return
        self.cash = cash
        derived = _coerce_finite_float(cash + self.get_holdings_value())
        self.total_value = derived if derived is not None else cash

    def get_holdings_value(self) -> float:
        """Calculate total value of all holdings.

        Returns:
            Sum of market values across every holding in the portfolio.
            Unusable market values (non-finite, bool, non-``Real``, or
            oversized after direct mutation) are ignored.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
            >>> portfolio.add_holding("AAPL", 100, 100.0)
            >>> portfolio.get_holdings_value()
            10000.0

        """
        total = 0.0
        for holding in self.holdings.values():
            market_value = _coerce_finite_float(holding.market_value)
            if market_value is not None:
                total += market_value
        return total

    def get_position(self, symbol: str) -> Position | None:
        """Get a single holding as a Position object.

        Args:
            symbol: Ticker symbol of the position to look up.

        Returns:
            The Position for the symbol, or None when the symbol is not held.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
            >>> portfolio.add_holding("AAPL", 100, 100.0)
            >>> portfolio.get_position("AAPL").quantity
            100.0
            >>> portfolio.get_position("MSFT") is None
            True

        """
        holding = self.holdings.get(symbol)
        return holding.to_position() if holding else None

    def get_position_value(self, symbol: str) -> float:
        """Get market value of a specific holding.

        Args:
            symbol: Symbol of the holding to look up.

        Returns:
            Market value of the holding, or 0.0 when the symbol is absent
            or its market value is unusable after direct mutation.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
            >>> portfolio.add_holding("AAPL", 100, 100.0)
            >>> portfolio.get_position_value("AAPL")
            10000.0
            >>> portfolio.get_position_value("MSFT")
            0.0

        """
        holding = self.holdings.get(symbol)
        if holding is None:
            return 0.0
        value = _coerce_finite_float(holding.market_value)
        return value if value is not None else 0.0

    def get_position_pct(self, symbol: str) -> float:
        """Get position as percentage of portfolio.

        Args:
            symbol: Symbol of the holding to evaluate.

        Returns:
            Position market value divided by total portfolio value, or 0.0
            when total value is non-positive or unusable after direct
            mutation, or when the position value is unusable.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
            >>> portfolio.add_holding("AAPL", 100, 100.0)
            >>> portfolio.update_prices({"AAPL": 120.0})
            >>> round(portfolio.get_position_pct("AAPL"), 4)
            0.1176

        """
        total_value = _coerce_finite_float(self.total_value)
        if total_value is None or total_value <= 0:
            return 0.0
        value = self.get_position_value(symbol)
        pct = value / total_value
        return pct if isfinite(pct) else 0.0

    def add_holding(
        self,
        symbol: str,
        quantity: float,
        price: float,
        commission: float = 0.0,
        slippage: float = 0.0,
    ) -> None:
        """Add to, reduce, or open a holding.

        Args:
            symbol: Symbol of the holding to add to or reduce.
            quantity: Signed quantity to trade. A positive quantity buys and a
                negative quantity sells.
            price: Execution price per unit.
            commission: Commission rate applied to the trade.
            slippage: Slippage rate applied to the trade.

        Entry fees (commission + slippage) are capitalized into the average
        cost basis of long positions: a new long position is costed at
        ``price * (1 + commission + slippage)``, and lots added to an existing
        long are averaged at their fee-inclusive cost. Reductions of a long
        leave the remaining basis untouched. Short positions keep the execution
        price as their basis, and lots added to an existing short are averaged
        at the raw execution price.

        A trade in the opposite direction to the open position reduces it. The
        executed quantity is capped at the size of the position, so a reduction
        can never open or flip a position, and a fully offset position is
        removed from the portfolio instead of being left behind with a zero
        quantity. A zero quantity is a no-op and never creates a position.
        Finite ``numbers.Real`` trade inputs are coerced to plain ``float``;
        a bool, non-``Real`` (``Decimal``, ``str``, ...), non-finite, or
        oversized quantity/price/commission/slippage is unusable and takes
        the same no-op path as a zero or non-finite trade. After direct
        attribute mutation, ``cash`` is likewise sanitized in place
        (unusable values become ``0.0``) before cash accounting and the
        total-value refresh. A trade whose notional, resulting position value,
        cash effect, fee-inclusive per-unit cost/average-cost basis, or
        resulting cash balance would overflow to a non-finite float is
        rejected as unusable: the portfolio is left unchanged rather than
        wiping cash or storing a position with a non-representable value.

        Returns:
            None.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
            >>> portfolio.add_holding("AAPL", 100, 100.0)
            >>> portfolio.holdings["AAPL"].quantity
            100.0
            >>> portfolio.cash
            90000.0

        A finite credit that would overflow the cash balance is rejected as
        a no-op instead of sanitizing the portfolio to zero::

            >>> portfolio = Portfolio(cash=1e308, initial_capital=1e308)
            >>> portfolio.add_holding("AAA", -1e154, 1e154)
            >>> portfolio.cash, portfolio.total_value, portfolio.holdings
            (1e+308, 1e+308, {})

        """
        holding = self.holdings.get(symbol)

        coerced_quantity = _coerce_finite_float(quantity)
        coerced_price = _coerce_finite_float(price)
        coerced_commission = _coerce_finite_float(commission)
        coerced_slippage = _coerce_finite_float(slippage)
        if (
            coerced_quantity is None
            or coerced_quantity == 0
            or coerced_price is None
            or coerced_commission is None
            or coerced_slippage is None
        ):
            # A zero-sized or unusable trade must not create a position.
            self._refresh_total_value()
            return
        quantity = coerced_quantity
        price = coerced_price
        commission = coerced_commission
        slippage = coerced_slippage

        existing_quantity = 0.0
        existing_avg_cost = 0.0
        if holding is not None:
            coerced_existing_quantity = _coerce_finite_float(holding.quantity)
            existing_quantity = (
                coerced_existing_quantity if coerced_existing_quantity is not None else 0.0
            )
            coerced_existing_avg_cost = _coerce_finite_float(holding.avg_cost)
            existing_avg_cost = (
                coerced_existing_avg_cost if coerced_existing_avg_cost is not None else 0.0
            )

        if holding is None or existing_quantity == 0:
            executed = quantity
            new_quantity = quantity
        elif (existing_quantity > 0) == (quantity > 0):
            executed = quantity
            new_quantity = existing_quantity + quantity
        else:
            # Reduce the open position. The executed quantity is capped at the
            # size of the position, so a reduction can never open or flip a
            # position.
            size = min(abs(quantity), abs(existing_quantity))
            executed = -copysign(size, existing_quantity)
            new_quantity = existing_quantity + executed

        # Reject a trade whose notional, resulting position value, or cash
        # effect overflows to a non-finite float. Such a trade would wipe cash
        # or leave a position with a stale/zero market value, making the
        # portfolio inconsistent, so it takes the same no-op path as an
        # unusable input instead of mutating anything.
        trade_value = abs(executed) * price
        position_value = new_quantity * price
        if executed > 0:
            cash_delta = executed * price * (1 + commission + slippage)
        else:
            cash_delta = abs(executed) * price * (1 - commission - slippage)
        if not (isfinite(trade_value) and isfinite(position_value) and isfinite(cash_delta)):
            self._refresh_total_value()
            return

        cash = _coerce_finite_float(self.cash)
        cash = cash if cash is not None else 0.0
        if executed > 0:
            new_cash = cash - executed * price * (1 + commission + slippage)
        else:
            new_cash = cash + abs(executed) * price * (1 - commission - slippage)
        if not isfinite(new_cash):
            # The notional, position value, and cash effect are finite, but
            # applying the trade would drive the cash balance non-finite.
            # Reject it so a finite cash/holdings pair is not sanitized to
            # zero by the refresh below.
            self._refresh_total_value()
            return

        if holding is None or existing_quantity == 0:
            # Open a new position, replacing a stale zero-quantity entry.
            entry_price = price * (1 + commission + slippage) if quantity > 0 else price
            if not isfinite(entry_price):
                # The fee-inclusive unit cost is not representable even when
                # the total cash effect is (tiny quantity, huge price/fees);
                # reject the trade so the position is not created with a
                # zeroed or infinite basis.
                self._refresh_total_value()
                return
            self.holdings[symbol] = Holding(
                symbol=symbol,
                quantity=new_quantity,
                avg_cost=entry_price,
                current_price=price,
                market_value=new_quantity * price,
            )
        elif (existing_quantity > 0) == (quantity > 0):
            # Add to the open position and average its cost basis.
            if quantity > 0:
                new_avg_cost = (
                    existing_avg_cost * existing_quantity
                    + price * (1 + commission + slippage) * quantity
                ) / new_quantity
            else:
                new_avg_cost = (
                    existing_avg_cost * abs(existing_quantity) + price * abs(quantity)
                ) / abs(new_quantity)
            if not isfinite(new_avg_cost):
                # The weighted cost basis is not representable even when the
                # trade notional and resulting position value are finite
                # (huge legacy basis plus a large add), so leave the position
                # unchanged rather than storing an infinite average cost.
                self._refresh_total_value()
                return
            holding.avg_cost = new_avg_cost
            holding.quantity = new_quantity
            holding.update_price(price)
        else:
            if new_quantity == 0:
                del self.holdings[symbol]
            else:
                holding.quantity = new_quantity
                holding.update_price(price)

        self.cash = new_cash
        self._refresh_total_value()

    def remove_holding(
        self,
        symbol: str,
        quantity: float,
        price: float,
        commission: float = 0.0,
        slippage: float = 0.0,
    ) -> float:
        """Remove from a holding. Returns the cash effect of the sale.

        Args:
            symbol: Symbol of the holding to reduce.
            quantity: Quantity to remove (capped at the current holding size).
                A zero quantity is a no-op and never mutates the holding.
            price: Execution price per unit.
            commission: Commission rate applied to the trade.
            slippage: Slippage rate applied to the trade.

        Returns:
            Net cash effect of the trade: the proceeds of a sale for a long
            position, the (negative) cost of covering for a short position, or
            0.0 when the symbol is not held, ``quantity`` is zero, or the
            sale/cover or resulting cash balance would overflow to a non-finite
            value (in which case the holding and cash are left unchanged).

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
            >>> portfolio.add_holding("AAPL", 100, 100.0)
            >>> portfolio.remove_holding("AAPL", 50, 110.0)
            5500.0
            >>> portfolio.holdings["AAPL"].quantity
            50.0
            >>> portfolio.remove_holding("MSFT", 10, 10.0)
            0.0
            >>> portfolio.remove_holding("AAPL", 0, 999.0)
            0.0
            >>> portfolio.holdings["AAPL"].current_price
            110.0

        A finite sale credit that would overflow the cash balance is rejected
        as a no-op::

            >>> portfolio = Portfolio(cash=1e308, initial_capital=1e308)
            >>> portfolio.add_holding("AAA", 1e154, 1e-100)
            >>> portfolio.update_prices({"AAA": 1e154})
            >>> cash = portfolio.cash
            >>> portfolio.remove_holding("AAA", 1e154, 1e154)
            0.0
            >>> portfolio.cash == cash and "AAA" in portfolio.holdings
            True

        """
        holding = self.holdings.get(symbol)
        if holding is None:
            return 0.0
        coerced_quantity = _coerce_finite_float(quantity)
        coerced_price = _coerce_finite_float(price)
        coerced_commission = _coerce_finite_float(commission)
        coerced_slippage = _coerce_finite_float(slippage)
        if (
            coerced_quantity is None
            or coerced_quantity == 0
            or coerced_price is None
            or coerced_commission is None
            or coerced_slippage is None
        ):
            # A zero-sized or unusable quantity, price, commission, or
            # slippage must not mutate the portfolio (mirrors add_holding).
            return 0.0
        quantity = coerced_quantity
        price = coerced_price
        commission = coerced_commission
        slippage = coerced_slippage

        coerced_existing_quantity = _coerce_finite_float(holding.quantity)
        existing_quantity = (
            coerced_existing_quantity if coerced_existing_quantity is not None else 0.0
        )

        size = min(abs(quantity), abs(existing_quantity))
        gross = size * price
        if existing_quantity > 0:
            # Selling a long position credits cash.
            remaining_quantity = existing_quantity - size
            cash_effect = gross * (1 - commission - slippage)
        else:
            # Covering a short position costs cash.
            remaining_quantity = existing_quantity + size
            cash_effect = -gross * (1 + commission + slippage)

        # Reject a sale/cover whose gross, cash effect, or remaining position
        # value overflows to a non-finite float: leave the holding and cash
        # untouched (the same no-op path as unusable inputs).
        if not (
            isfinite(gross) and isfinite(cash_effect) and isfinite(abs(remaining_quantity) * price)
        ):
            return 0.0

        cash = _coerce_finite_float(self.cash)
        cash = cash if cash is not None else 0.0
        new_cash = cash + cash_effect
        if not isfinite(new_cash):
            # The sale/cover amount is finite, but applying it would drive
            # the cash balance non-finite. Reject it so a finite cash/holdings
            # pair is not sanitized to zero by the refresh below.
            return 0.0

        if remaining_quantity == 0:
            del self.holdings[symbol]
        else:
            holding.quantity = remaining_quantity
            holding.update_price(price)

        self.cash = new_cash
        self._refresh_total_value()
        return cash_effect

    def update_prices(self, prices: dict[str, float]) -> None:
        """Update prices for all holdings.

        Args:
            prices: Symbol-keyed map of new market prices. Unknown symbols
                are ignored.

        Returns:
            None.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
            >>> portfolio.add_holding("AAPL", 100, 100.0)
            >>> portfolio.update_prices({"AAPL": 150.0})
            >>> portfolio.holdings["AAPL"].market_value
            15000.0

        """
        for symbol, price in prices.items():
            if symbol in self.holdings:
                self.holdings[symbol].update_price(price)
        self._refresh_total_value()

    def get_positions(self) -> dict[str, Position]:
        """Get all positions as Position objects.

        Returns:
            Symbol-keyed Position objects for every current holding.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
            >>> portfolio.add_holding("AAPL", 100, 100.0)
            >>> sorted(portfolio.get_positions())
            ['AAPL']

        """
        return {sym: h.to_position() for sym, h in self.holdings.items()}

    def get_allocation(self, use_absolute: bool = False) -> dict[str, float]:
        """Get portfolio allocation percentages.

        Args:
            use_absolute: When True, use absolute market values so short
                positions contribute positively to gross exposure. When False
                (default), use signed market values (net allocation), where
                shorts appear as negative weights.

        Returns:
            Symbol-keyed market-value fractions of total portfolio value, or
            an empty dictionary when total value is non-positive or unusable
            after direct mutation. Holdings with unusable market values are
            excluded.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
            >>> portfolio.add_holding("AAPL", 100, 100.0)
            >>> portfolio.get_allocation()
            {'AAPL': 0.1}

        """
        total_value = _coerce_finite_float(self.total_value)
        if total_value is None or total_value <= 0:
            return {}
        allocation: dict[str, float] = {}
        for symbol, holding in self.holdings.items():
            market_value = _coerce_finite_float(holding.market_value)
            if market_value is None:
                continue
            fraction = (
                abs(market_value) / total_value if use_absolute else market_value / total_value
            )
            if isfinite(fraction):
                allocation[symbol] = fraction
        return allocation

    def get_net_allocation(self) -> dict[str, float]:
        """Get net allocation (signed weights; shorts are negative).

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
            >>> portfolio.add_holding("AAPL", -100, 100.0)
            >>> portfolio.get_net_allocation()
            {'AAPL': -0.1}

        """
        return self.get_allocation(use_absolute=False)

    def get_gross_allocation(self) -> dict[str, float]:
        """Get gross allocation (absolute weights; shorts contribute positively).

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
            >>> portfolio.add_holding("AAPL", -100, 100.0)
            >>> portfolio.get_gross_allocation()
            {'AAPL': 0.1}

        """
        return self.get_allocation(use_absolute=True)

    def reset(self, capital: float) -> None:
        """Reset portfolio to initial state.

        Args:
            capital: New cash balance, also set as initial capital and total
                value.

        Returns:
            None.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
            >>> portfolio.add_holding("AAPL", 100, 100.0)
            >>> portfolio.reset(200000.0)
            >>> portfolio.cash, portfolio.total_value, len(portfolio.holdings)
            (200000.0, 200000.0, 0)

        """
        coerced_capital = _coerce_finite_float(capital)
        capital = coerced_capital if coerced_capital is not None else 0.0
        self.cash = capital
        self.holdings = {}
        self.total_value = capital
        self.initial_capital = capital
        self.last_rebalance = None

    def summary(self) -> dict[str, Any]:
        """Get portfolio summary.

        Returns:
            Dictionary with total_value, cash, holdings_value, num_positions,
            allocation, pnl, and pnl_pct keys. All numeric values are finite;
            non-finite values are replaced with 0.0.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> portfolio = Portfolio(cash=100000.0, initial_capital=100000.0)
            >>> portfolio.add_holding("AAPL", 100, 100.0)
            >>> portfolio.summary()["num_positions"]
            1

        """
        coerced_total = _coerce_finite_float(self.total_value)
        total_value = coerced_total if coerced_total is not None else 0.0
        coerced_cash = _coerce_finite_float(self.cash)
        cash = coerced_cash if coerced_cash is not None else 0.0
        coerced_initial = _coerce_finite_float(self.initial_capital)
        initial_capital = coerced_initial if coerced_initial is not None else 0.0
        coerced_holdings = _coerce_finite_float(self.get_holdings_value())
        holdings_value = coerced_holdings if coerced_holdings is not None else 0.0
        if coerced_initial is None:
            pnl = 0.0
            pnl_pct: float = 0
        else:
            raw_pnl = total_value - initial_capital
            pnl = raw_pnl if isfinite(raw_pnl) else 0.0
            if initial_capital > 0:
                raw_pct = raw_pnl / initial_capital
                pnl_pct = raw_pct if isfinite(raw_pct) else 0.0
            else:
                pnl_pct = 0
        return {
            "total_value": total_value,
            "cash": cash,
            "holdings_value": holdings_value,
            "num_positions": len(self.holdings),
            "allocation": self.get_allocation(),
            "pnl": pnl,
            "pnl_pct": pnl_pct,
        }

    def to_dict(self) -> dict[str, Any]:
        """Serialize portfolio to a dictionary.

        Numeric fields (``cash``/``total_value``/``initial_capital`` and,
        via :meth:`Holding.to_dict`, each holding's numeric fields) are
        coerced through ``_coerce_finite_float`` at serialization time
        (after direct attribute mutation, an unusable value serializes as
        plain ``0.0`` and a finite numpy/Fraction value as a plain
        ``float`` equal to its pre-mutation value) without mutating the
        stored fields, mirroring the read-path contract.

        ``last_rebalance`` serializes the same way: a ``datetime`` (including
        ``pd.Timestamp``) with a working ``isoformat`` serializes as its ISO
        string and ``None`` as ``None``, while every other value — a ``str``
        (never parsed at serialization time; :meth:`from_dict` parses
        strings), a plain ``date``/``time``, or a broken/non-``str``
        ``isoformat`` — serializes as ``None``. The stored field is never
        mutated.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio
            >>> portfolio = Portfolio(cash=50000.0, initial_capital=50000.0)
            >>> portfolio.to_dict()["cash"]
            50000.0

        """

        def _plain(value: Any) -> float:
            coerced = _coerce_finite_float(value)
            return coerced if coerced is not None else 0.0

        last_rebalance_serialized: str | None = None
        if isinstance(self.last_rebalance, datetime):
            try:
                serialized = self.last_rebalance.isoformat()
            except Exception:  # noqa: BLE001
                serialized = None
            if isinstance(serialized, str):
                last_rebalance_serialized = serialized
        return {
            "cash": _plain(self.cash),
            "holdings": {sym: h.to_dict() for sym, h in self.holdings.items()},
            "total_value": _plain(self.total_value),
            "initial_capital": _plain(self.initial_capital),
            "last_rebalance": last_rebalance_serialized,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Portfolio":
        """Deserialize portfolio from a dictionary.

        Numeric fields that are missing, non-numeric, or non-finite are
        sanitized to ``0.0`` so a corrupted dictionary cannot poison a
        reconstructed portfolio. Holdings are restored through
        :meth:`Holding.from_dict`, which sanitizes each holding's numeric
        fields the same way. Missing optional keys fall back to the field
        defaults; extra keys are ignored.

        ``total_value`` is not read from the dictionary: it is recomputed as
        ``cash`` plus the market value of the restored holdings, so a missing
        or stale serialized value cannot leave the reconstructed portfolio
        inconsistent with its holdings.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`Portfolio` whose numeric fields are finite.

        Examples:
            >>> from quant_trading.portfolio.portfolio import Portfolio; portfolio = Portfolio.from_dict({"cash": float("nan"), "initial_capital": float("inf"), "total_value": -float("inf"), "holdings": {}}); (portfolio.cash, portfolio.initial_capital, portfolio.total_value)
            (0.0, 0.0, 0.0)
            >>> normal = Portfolio.from_dict({"cash": 50000.0, "initial_capital": 50000.0}); (normal.cash, normal.initial_capital)
            (50000.0, 50000.0)
        """
        last_rebalance_raw = data.get("last_rebalance")
        last_rebalance: datetime | None = None
        if isinstance(last_rebalance_raw, str) and last_rebalance_raw:
            try:
                last_rebalance = datetime.fromisoformat(last_rebalance_raw)
            except (ValueError, TypeError):
                last_rebalance = None
        elif isinstance(last_rebalance_raw, datetime):
            last_rebalance = last_rebalance_raw

        def _finite(value: Any, default: float = 0.0) -> float:
            if isinstance(value, (bool, np.bool_)):
                return default
            if isinstance(value, numbers.Real):
                try:
                    if isfinite(value):
                        return float(value)
                except OverflowError:
                    return default
            try:
                result = float(value)
            except (TypeError, ValueError, OverflowError):
                return default
            return result if isfinite(result) else default

        cash = _finite(data.get("cash", 0.0))
        portfolio = cls(
            cash=cash,
            initial_capital=_finite(
                data.get("initial_capital", data.get("cash", 0.0)), default=cash
            ),
        )
        portfolio.last_rebalance = last_rebalance
        portfolio.holdings = {}
        holdings_data = data.get("holdings")
        if not isinstance(holdings_data, dict):
            holdings_data = {}
        for sym, hdata in holdings_data.items():
            if not isinstance(hdata, dict):
                continue
            holding = Holding.from_dict(hdata)
            portfolio.holdings[sym] = holding
        # ``total_value`` is always cash plus the market value of the holdings
        # (the invariant maintained by ``__post_init__``, ``add_holding``,
        # ``remove_holding``, ``update_prices`` and ``reset``). Recompute it
        # after the holdings are restored so a missing or stale serialized
        # ``total_value`` cannot leave the reconstructed portfolio inconsistent
        # with its holdings.
        portfolio.total_value = portfolio.cash + portfolio.get_holdings_value()
        if not isfinite(portfolio.total_value):
            portfolio.total_value = (
                0.0 if not isfinite(portfolio.cash) else portfolio.cash
            )  # pragma: no cover
        return portfolio


__all__ = [
    "Holding",
    "Portfolio",
]
