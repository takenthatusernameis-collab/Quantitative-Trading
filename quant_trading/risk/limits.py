"""Position and portfolio risk limits.

Examples:
    Check a single position against limits::

        >>> from quant_trading.risk.limits import PositionLimit
        >>> from quant_trading.strategies.base import Position
        >>> limit = PositionLimit(max_size=0.1, max_value=10000.0)
        >>> pos = Position(symbol="AAPL", quantity=10, avg_price=150.0, current_price=150.0)
        >>> limit.check(pos, portfolio_value=50000.0)
        []

"""

import math
import numbers
from dataclasses import dataclass, field, fields
from datetime import datetime
from typing import Any

import numpy as np

from quant_trading.strategies.base import Position


def _finite(value: Any, default: float = 0.0) -> float:
    """Convert a value to a finite float, falling back to ``default``.

    Non-numeric, non-finite (NaN/inf), and unconvertible values are replaced
    with ``default`` so a corrupted dictionary cannot poison a reconstructed
    object with NaN/inf.

    Args:
        value: The value to sanitize.
        default: The fallback value when ``value`` is not a finite number.

    Returns:
        A finite float.

    Examples:
        >>> _finite(1.5)
        1.5
        >>> _finite(float("nan"))
        0.0
        >>> _finite(float("inf"))
        0.0
        >>> _finite("not a number")
        0.0
        >>> _finite(None)
        0.0
        >>> _finite(True)
        0.0
        >>> _finite(False)
        0.0
        >>> _finite("3.14")
        3.14
    """
    # Explicitly reject bool since bool is a subclass of int but we don't want
    # True/False to be treated as 1.0/0.0
    if isinstance(value, (bool, np.bool_)):
        return default
    if isinstance(value, numbers.Real):
        try:
            if math.isfinite(value):
                return float(value)
        except OverflowError:
            return default
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return result if math.isfinite(result) else default


def _coerce_finite_float(value: Any) -> float | None:
    """Return ``value`` as a plain ``float`` if it is a finite non-bool Real.

    Booleans (including ``np.bool_``), non-``Real`` values (``Decimal``,
    ``str``, ``None``, ...), non-finite values, and oversized reals whose
    ``float()`` conversion overflows all return ``None`` so callers can
    sanitize them instead of leaking ``TypeError``/``OverflowError``.
    Numeric strings are *not* parsed. Mirrors the local helpers in
    ``risk/manager.py`` and ``portfolio/rebalancer.py``; unlike
    :func:`_finite`, this is the strict direct-call contract, so it never
    parses strings or ``Decimal`` via ``float()``.

    Args:
        value: The value to sanitize.

    Returns:
        A plain finite ``float``, or ``None`` when ``value`` is unusable.

    Examples:
        >>> _coerce_finite_float(1.5)
        1.5
        >>> _coerce_finite_float(True) is None
        True
        >>> _coerce_finite_float("3.14") is None
        True
        >>> _coerce_finite_float(float("nan")) is None
        True
    """
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, numbers.Real):
        return None
    try:
        result = float(value)
    except OverflowError:
        return None
    return result if math.isfinite(result) else None


def _validate_init_param(value: Any, name: str, predicate: Any, message: str) -> None:
    """Validate a numeric config parameter at construction time.

    Rejects booleans, non-numeric values, and non-finite numbers, then applies
    ``predicate``. Bool is rejected even though it is a subclass of int, so
    ``True``/``False`` are never silently coerced to ``1``/``0``.

    Args:
        value: The raw parameter value.
        name: Parameter name, used in the error message.
        predicate: Callable accepting a number and returning ``True`` when valid.
        message: Requirement fragment included in the error message.

    Raises:
        ValueError: When ``value`` is a boolean, non-numeric, non-finite, or
            fails ``predicate``.

    Examples:
        >>> _validate_init_param(0.1, "max_size", lambda v: True, "the value must be finite")
        >>> _validate_init_param(True, "max_size", lambda v: True, "the value must be finite")
        Traceback (most recent call last):
            ...
        ValueError: invalid max_size: the value must be finite (got True)
        >>> _validate_init_param("0.1", "max_size", lambda v: True, "the value must be finite")
        Traceback (most recent call last):
            ...
        ValueError: invalid max_size: the value must be finite (got 0.1)
    """
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"invalid {name}: {message} (got {value})")  # noqa: TRY004
    try:
        invalid = not math.isfinite(value) or not predicate(value)
    except OverflowError:
        invalid = True
    if invalid:
        raise ValueError(f"invalid {name}: {message} (got {value})") from None


def _iso(value: datetime | None) -> str | None:
    """Return ISO-8601 string for a datetime, or None for anything else.

    A ``datetime`` (including ``pd.Timestamp``, a ``datetime`` subclass)
    whose ``isoformat()`` succeeds and returns a ``str`` serializes to that
    string, and ``None`` serializes as ``None``, as before. Every other
    value — a ``str`` (never parsed at serialization time), a plain
    ``date``/``time``, a number, a ``Decimal``, a broken-``isoformat``
    subclass, or a non-``str`` ``isoformat()`` result — serializes as
    ``None`` so a post-construction mutation cannot leak at ``to_dict``
    or break ``json.dumps``. The input is never mutated.

    Args:
        value: A ``datetime`` object (or ``None``) to serialize.

    Returns:
        An ISO-8601 string if ``value`` is a valid ``datetime``, otherwise ``None``.

    Examples:
        >>> from datetime import datetime
        >>> from quant_trading.risk.limits import _iso
        >>> _iso(datetime(2024, 1, 15, 12, 30, 45))
        '2024-01-15T12:30:45'
        >>> _iso(None)
        >>> _iso("2024-01-15T12:30:45")

    """
    if not isinstance(value, datetime):
        return None
    try:
        serialized = value.isoformat()
    except Exception:  # noqa: BLE001
        return None
    return serialized if isinstance(serialized, str) else None


def _coerce_datetime(value: Any) -> datetime | None:
    """Coerce a value to a datetime, accepting ISO-8601 strings.

    Args:
        value: A datetime, an ISO-8601 string, or None.

    Returns:
        The parsed datetime, or None when ``value`` is None or not coercible.

    Examples:
        >>> from datetime import datetime
        >>> from quant_trading.risk.limits import _coerce_datetime
        >>> _coerce_datetime("2024-01-15")
        datetime.datetime(2024, 1, 15, 0, 0)
        >>> _coerce_datetime("2024-01-15T12:30:45")
        datetime.datetime(2024, 1, 15, 12, 30, 45)
        >>> _coerce_datetime(None)

    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except (ValueError, TypeError):
            return None
    return None  # fallback for unexpected types


# Fixed epoch sentinel used as the deterministic fallback for a missing
# CheckResult timestamp, so deserialization never depends on the wall clock.
# Mirrors the epoch fallback used by BacktestRegimeAnalysis.from_dict.
_EPOCH = datetime(1970, 1, 1)


def gross_exposure(position: Position) -> float:
    """Compute the gross exposure of a single position.

    Gross exposure is the absolute market value of a position, so a short
    position counts as a commitment of the same size as a long position of
    equal size. Concentration limits are measured on this gross figure: a
    signed market value would let a short position pass the limit simply
    because its market value is negative.

    Args:
        position: Position to measure.

    Returns:
        Absolute market value of the position.

    Examples:
        >>> from quant_trading.risk.limits import gross_exposure
        >>> from quant_trading.strategies.base import Position
        >>> gross_exposure(Position(symbol="AAPL", quantity=10, avg_price=150.0, current_price=150.0))
        1500.0

    """
    return abs(position.market_value)


@dataclass
class PositionLimit:
    """Limits for a single position.

    Limits are measured on the gross exposure of the position, so a short
    position is limited exactly like a long position of the same size.

    Attributes:
        max_size: Maximum position size as fraction of portfolio (e.g., 0.1 = 10%).
        max_value: Maximum dollar value allowed for the position.
        stop_loss_pct: Default stop loss percentage (fraction).
        take_profit_pct: Default take profit percentage (fraction).

    Examples:
        Create position limits and check for violations::

            >>> from quant_trading.risk.limits import PositionLimit
            >>> from quant_trading.strategies.base import Position
            >>> pl = PositionLimit(max_size=0.1, max_value=50000.0)
            >>> pos = Position(symbol="AAPL", quantity=200, avg_price=100.0, current_price=110.0)
            >>> pl.check(pos, portfolio_value=100000.0)
            ['Position size 22.00% exceeds max 10.00%']

        A short position is limited on its gross exposure too::

            >>> short = Position(symbol="AAPL", quantity=-200, avg_price=100.0, current_price=100.0)
            >>> pl.check(short, portfolio_value=100000.0)
            ['Position size 20.00% exceeds max 10.00%']

    """

    max_size: float = 0.1  # Max fraction of portfolio
    max_value: float = 50000.0  # Max dollar value
    stop_loss_pct: float = 0.05  # Stop loss percentage
    take_profit_pct: float = 0.15  # Take profit percentage

    def __post_init__(self) -> None:
        """Reject non-finite and non-numeric limit values so silent corruption cannot occur.

        Booleans and non-numeric values are rejected with a clear ``ValueError``
        instead of being silently coerced or raising an opaque ``TypeError``.

        Examples:
            >>> from quant_trading.risk.limits import PositionLimit
            >>> pl = PositionLimit(max_size=0.1, max_value=50000.0)
            >>> pl.max_size, pl.max_value
            (0.1, 50000.0)
            >>> PositionLimit(max_size=True)
            Traceback (most recent call last):
                ...
            ValueError: invalid max_size: the value must be finite (got True)
            >>> PositionLimit(max_size=0.1, max_value="50000")
            Traceback (most recent call last):
                ...
            ValueError: invalid max_value: the value must be finite (got 50000)
            >>> PositionLimit(stop_loss_pct=float("nan"))
            Traceback (most recent call last):
                ...
            ValueError: invalid stop_loss_pct: the value must be finite (got nan)
        """
        _validate_init_param(self.max_size, "max_size", lambda v: True, "the value must be finite")
        _validate_init_param(
            self.max_value, "max_value", lambda v: True, "the value must be finite"
        )
        _validate_init_param(
            self.stop_loss_pct, "stop_loss_pct", lambda v: True, "the value must be finite"
        )
        _validate_init_param(
            self.take_profit_pct, "take_profit_pct", lambda v: True, "the value must be finite"
        )
        for field_name in (
            "max_size",
            "max_value",
            "stop_loss_pct",
            "take_profit_pct",
        ):
            setattr(self, field_name, float(getattr(self, field_name)))

    def to_dict(self) -> dict[str, Any]:
        """Convert the position limits to a plain dictionary.

        Returns:
            Dictionary with keys ``max_size``, ``max_value``,
            ``stop_loss_pct``, and ``take_profit_pct``.

        Examples:
            >>> from quant_trading.risk.limits import PositionLimit
            >>> pl = PositionLimit(max_size=0.2, max_value=100000.0)
            >>> d = pl.to_dict()
            >>> d["max_size"], d["max_value"]
            (0.2, 100000.0)

        """
        return {
            "max_size": self.max_size,
            "max_value": self.max_value,
            "stop_loss_pct": self.stop_loss_pct,
            "take_profit_pct": self.take_profit_pct,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PositionLimit":
        """Deserialize a :class:`PositionLimit` from a dictionary.

        Missing keys fall back to the class defaults. Raw values are passed
        to the constructor, so :meth:`__post_init__` validation (rejecting
        booleans, non-numeric, and non-finite values) applies identically for
        direct and dictionary construction.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`PositionLimit`.

        Raises:
            ValueError: If any field is a boolean, non-numeric, or non-finite
                value.

        Examples:
            >>> from quant_trading.risk.limits import PositionLimit
            >>> restored = PositionLimit.from_dict({"max_size": 0.2, "max_value": 100000.0})
            >>> restored.max_size, restored.max_value
            (0.2, 100000.0)

        """
        known = {f.name for f in fields(cls)}
        init_kwargs = {name: value for name, value in data.items() if name in known}
        return cls(**init_kwargs)

    def check(self, position: Position, portfolio_value: float) -> list[str]:
        """Check if position violates limits.

        Args:
            position: Position to evaluate for violations.
            portfolio_value: Total portfolio value used for percentage checks.
                A finite non-bool ``Real`` (including numpy/Fraction/int) is
                used as a plain ``float``; any other value (bool,
                ``Decimal``, ``str``, ``None``, list, non-finite, oversized)
                is treated like a non-positive value: the size percentage is
                0, so only the ``max_value`` check can still fire.

        Returns:
            List of violation messages (empty if none).

        Examples:
            >>> from quant_trading.risk.limits import PositionLimit
            >>> from quant_trading.strategies.base import Position
            >>> PositionLimit(max_size=0.1, max_value=10000.0).check(Position(symbol="AAPL", quantity=0, avg_price=150.0, current_price=150.0), 50000.0)
            []

        """
        violations: list[str] = []

        if position.quantity == 0:
            return violations

        coerced_value = _coerce_finite_float(portfolio_value)
        position_value = gross_exposure(position)
        position_pct = (
            position_value / coerced_value if coerced_value is not None and coerced_value > 0 else 0
        )

        if position_pct > self.max_size:
            violations.append(f"Position size {position_pct:.2%} exceeds max {self.max_size:.2%}")

        if position_value > self.max_value:
            violations.append(
                f"Position value ${position_value:,.2f} exceeds max ${self.max_value:,.2f}"
            )

        return violations


@dataclass
class PortfolioLimit:
    """Limits for the entire portfolio.

    The per-position size limit is measured on the gross exposure of each
    position, so a short position is limited exactly like a long position of
    the same size.

    Attributes:
        max_positions: Maximum number of open positions allowed.
        max_position_size: Maximum single position size as fraction of portfolio.
        max_portfolio_risk: Maximum fraction of the portfolio value that may
            be at risk at any time. The risk of a position is the loss that
            would be realised if its planned stop loss were hit; the portfolio
            risk is the sum of that risk over all open positions.
        max_drawdown: Maximum drawdown before new positions are stopped (fraction,
            e.g., 0.20 = 20%). A signal that adds exposure is rejected while the
            portfolio is in a breach of it.
        max_leverage: Maximum gross exposure as a multiple of the portfolio
            value (1.0 = fully invested with no borrowing).
        stop_loss_pct: Stop loss distance used to size the risk of each open
            position (fraction, e.g., 0.05 = 5%).

    Examples:
        Check portfolio-level constraints::

            >>> from quant_trading.risk.limits import PortfolioLimit
            >>> from quant_trading.strategies.base import Position
            >>> pl = PortfolioLimit(max_positions=20, max_drawdown=0.20)
            >>> positions = {
            ...     "AAPL": Position(symbol="AAPL", quantity=10, avg_price=150.0, current_price=150.0)
            ... }
            >>> pl.check(positions, portfolio_value=100000.0, peak_value=105000.0)
            []

        Too much open risk at once is reported::

            >>> pl = PortfolioLimit(max_portfolio_risk=0.02, max_position_size=1.0)
            >>> positions = {
            ...     "AAPL": Position(symbol="AAPL", quantity=400, avg_price=150.0, current_price=150.0)
            ... }
            >>> pl.check(positions, portfolio_value=100000.0, peak_value=100000.0)
            ['Portfolio risk 3.00% exceeds max 2.00%']

        Gross exposure above the leverage limit is reported::

            >>> pl = PortfolioLimit(max_position_size=1.0, max_portfolio_risk=0.10, max_leverage=1.0)
            >>> positions = {
            ...     "AAPL": Position(symbol="AAPL", quantity=400, avg_price=150.0, current_price=150.0),
            ...     "MSFT": Position(symbol="MSFT", quantity=200, avg_price=300.0, current_price=300.0),
            ... }
            >>> pl.check(positions, portfolio_value=100000.0, peak_value=100000.0)
            ['Portfolio leverage 1.20x exceeds max 1.00x']

        A short position is limited on its gross exposure, like a long::

            >>> pl = PortfolioLimit(max_position_size=0.1, max_portfolio_risk=1.0, max_leverage=1.0)
            >>> positions = {
            ...     "AAPL": Position(symbol="AAPL", quantity=-400, avg_price=150.0, current_price=150.0)
            ... }
            >>> pl.check(positions, portfolio_value=100000.0, peak_value=100000.0)
            ['Position AAPL size 60.00% exceeds max 10.00%']

    """

    max_positions: int = 20
    max_position_size: float = 0.1  # Max single position as fraction
    max_portfolio_risk: float = 0.02  # Max open risk as fraction of portfolio
    max_drawdown: float = 0.20  # Max drawdown before new positions are stopped
    max_leverage: float = 1.0  # Max gross exposure as multiple of portfolio value
    stop_loss_pct: float = 0.05  # Stop loss distance used to size position risk

    def __post_init__(self) -> None:
        """Reject non-finite and non-numeric limit values so silent corruption cannot occur.

        Zero and negative values are deliberately allowed here: some limits
        (max_drawdown, max_portfolio_risk, max_leverage) use 0.0 to disable
        the check. Range enforcement happens at the RiskManager boundary.
        Booleans and non-numeric values are rejected with a clear ``ValueError``
        instead of being silently coerced or raising an opaque ``TypeError``.
        An integer-valued ``max_positions`` float (e.g. ``20.0``) is coerced to
        ``int``; a fractional one (e.g. ``2.5``) is rejected, since
        ``max_positions`` is an ``int`` limit compared against integer position
        counts.

        Examples:
            >>> from quant_trading.risk.limits import PortfolioLimit
            >>> pl = PortfolioLimit(max_positions=20, max_drawdown=0.20)
            >>> pl.max_positions, pl.max_drawdown
            (20, 0.2)
            >>> PortfolioLimit(max_positions=True)
            Traceback (most recent call last):
                ...
            ValueError: invalid max_positions: the value must be at least 0 and finite (got True)
            >>> PortfolioLimit(max_positions=-1)
            Traceback (most recent call last):
                ...
            ValueError: invalid max_positions: the value must be at least 0 and finite (got -1)
            >>> PortfolioLimit(max_drawdown=float("nan"))
            Traceback (most recent call last):
                ...
            ValueError: invalid max_drawdown: the value must be finite (got nan)
            >>> PortfolioLimit(max_positions=2.5)
            Traceback (most recent call last):
                ...
            ValueError: invalid max_positions: the value must be an integer (got 2.5)
            >>> PortfolioLimit(max_positions=3.0).max_positions
            3
        """
        _validate_init_param(
            self.max_positions,
            "max_positions",
            lambda v: v >= 0,
            "the value must be at least 0 and finite",
        )
        if not isinstance(self.max_positions, int):
            if self.max_positions != int(self.max_positions):
                raise ValueError(
                    f"invalid max_positions: the value must be an integer (got {self.max_positions})"
                )
            self.max_positions = int(self.max_positions)
        _validate_init_param(
            self.max_position_size, "max_position_size", lambda v: True, "the value must be finite"
        )
        _validate_init_param(
            self.max_portfolio_risk,
            "max_portfolio_risk",
            lambda v: True,
            "the value must be finite",
        )
        _validate_init_param(
            self.max_drawdown, "max_drawdown", lambda v: True, "the value must be finite"
        )
        _validate_init_param(
            self.max_leverage, "max_leverage", lambda v: True, "the value must be finite"
        )
        _validate_init_param(
            self.stop_loss_pct, "stop_loss_pct", lambda v: True, "the value must be finite"
        )
        for field_name in (
            "max_position_size",
            "max_portfolio_risk",
            "max_drawdown",
            "max_leverage",
            "stop_loss_pct",
        ):
            setattr(self, field_name, float(getattr(self, field_name)))

    def to_dict(self) -> dict[str, Any]:
        """Convert the portfolio limits to a plain dictionary.

        Returns:
            Dictionary with all limit parameters.

        Examples:
            >>> from quant_trading.risk.limits import PortfolioLimit
            >>> pl = PortfolioLimit(max_positions=10, max_drawdown=0.15)
            >>> d = pl.to_dict()
            >>> d["max_positions"], d["max_drawdown"]
            (10, 0.15)

        """
        return {
            "max_positions": self.max_positions,
            "max_position_size": self.max_position_size,
            "max_portfolio_risk": self.max_portfolio_risk,
            "max_drawdown": self.max_drawdown,
            "max_leverage": self.max_leverage,
            "stop_loss_pct": self.stop_loss_pct,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PortfolioLimit":
        """Deserialize a :class:`PortfolioLimit` from a dictionary.

        Missing keys fall back to the class defaults. Raw values are passed
        to the constructor, so :meth:`__post_init__` validation (rejecting
        booleans, non-numeric, and non-finite values) applies identically for
        direct and dictionary construction. Zero and negative values remain
        allowed where the constructor permits them (e.g. ``max_drawdown=0.0``
        disables the check).

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`PortfolioLimit`.

        Raises:
            ValueError: If any field is a boolean, non-numeric, or non-finite
                value, or if ``max_positions`` is negative.

        Examples:
            >>> from quant_trading.risk.limits import PortfolioLimit
            >>> restored = PortfolioLimit.from_dict({"max_positions": 10, "max_drawdown": 0.15})
            >>> restored.max_positions, restored.max_drawdown
            (10, 0.15)

        """
        known = {f.name for f in fields(cls)}
        init_kwargs = {name: value for name, value in data.items() if name in known}
        return cls(**init_kwargs)

    def position_risk(self, position: Position) -> float:
        """Compute the risk committed by a single position.

        The risk of a position is the loss that would be realised if its
        planned stop loss were hit: the position size multiplied by the entry
        price and by the stop loss distance. Measuring from the entry price
        keeps the risk committed to a trade stable while the market moves.
        Positions without a usable entry price fall back to the current price.

        Args:
            position: Position to size the risk of.

        Returns:
            Dollar amount at risk for the position (0.0 for flat positions).

        Examples:
            >>> from quant_trading.risk.limits import PortfolioLimit
            >>> from quant_trading.strategies.base import Position
            >>> pl = PortfolioLimit(stop_loss_pct=0.05)
            >>> pos = Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0)
            >>> pl.position_risk(pos)
            750.0
            >>> pl.position_risk(Position(symbol="AAPL"))
            0.0

        """
        quantity = position.quantity
        if quantity == 0:
            return 0.0

        basis = position.avg_price if position.avg_price > 0 else position.current_price
        if not math.isfinite(basis) or basis <= 0:
            return 0.0

        return abs(quantity) * basis * self.stop_loss_pct

    def portfolio_risk(self, positions: dict[str, Position]) -> float:
        """Compute the total open risk of the portfolio.

        Args:
            positions: Dictionary mapping symbol to current position.

        Returns:
            Sum of the risk of every open position, in dollars.

        Examples:
            >>> from quant_trading.risk.limits import PortfolioLimit
            >>> from quant_trading.strategies.base import Position
            >>> pl = PortfolioLimit(stop_loss_pct=0.05)
            >>> positions = {"AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0)}
            >>> pl.portfolio_risk(positions)
            750.0

        """
        return sum(self.position_risk(pos) for pos in positions.values())

    def portfolio_risk_pct(self, positions: dict[str, Position], portfolio_value: float) -> float:
        """Compute the total open risk as a fraction of the portfolio value.

        Args:
            positions: Dictionary mapping symbol to current position.
            portfolio_value: Current total portfolio value. A finite non-bool
                ``Real`` (including numpy/Fraction/int) is used as a plain
                ``float``; any other value (bool, ``Decimal``, ``str``,
                ``None``, list, non-finite, oversized) is unusable and yields
                ``0.0``, exactly like a non-positive or non-finite value.

        Returns:
            Open risk as a fraction of the portfolio value (0.0 when the
            portfolio value is not positive).

        Examples:
            >>> from quant_trading.risk.limits import PortfolioLimit
            >>> from quant_trading.strategies.base import Position
            >>> pl = PortfolioLimit(stop_loss_pct=0.05)
            >>> positions = {"AAPL": Position(symbol="AAPL", quantity=100, avg_price=150.0, current_price=150.0)}
            >>> pl.portfolio_risk_pct(positions, portfolio_value=100000.0)
            0.0075

        """
        value = _coerce_finite_float(portfolio_value)
        if value is None or value <= 0:
            return 0.0
        return self.portfolio_risk(positions) / value

    def leverage(self, positions: dict[str, Position], portfolio_value: float) -> float:
        """Compute the gross exposure of the portfolio.

        Gross exposure sums the absolute market value of every open position,
        so an equally sized long and short do not cancel each other out.

        Args:
            positions: Dictionary mapping symbol to current position.
            portfolio_value: Current total portfolio value. A finite non-bool
                ``Real`` (including numpy/Fraction/int) is used as a plain
                ``float``; any other value (bool, ``Decimal``, ``str``,
                ``None``, list, non-finite, oversized) is unusable and yields
                ``0.0``, exactly like a non-positive or non-finite value.

        Returns:
            Gross exposure as a multiple of the portfolio value (0.0 when the
            portfolio value is not positive).

        Examples:
            >>> from quant_trading.risk.limits import PortfolioLimit
            >>> from quant_trading.strategies.base import Position
            >>> pl = PortfolioLimit()
            >>> positions = {"AAPL": Position(symbol="AAPL", quantity=400, avg_price=150.0, current_price=150.0)}
            >>> pl.leverage(positions, portfolio_value=100000.0)
            0.6

        """
        value = _coerce_finite_float(portfolio_value)
        if value is None or value <= 0:
            return 0.0
        gross = sum(gross_exposure(pos) for pos in positions.values())
        return gross / value

    def check(
        self,
        positions: dict[str, Position],
        portfolio_value: float,
        peak_value: float,
    ) -> list[str]:
        """Check if portfolio violates limits.

        Args:
            positions: Dictionary mapping symbol to current position.
            portfolio_value: Current total portfolio value. A finite non-bool
                ``Real`` (including numpy/Fraction/int) is used as a plain
                ``float``; any other value (bool, ``Decimal``, ``str``,
                ``None``, list, non-finite, oversized) is unusable: the
                per-position percentage, portfolio risk, and leverage are
                treated as for a non-positive value, and no drawdown is
                computed from it.
            peak_value: Peak portfolio value for drawdown calculation. An
                unusable value (same contract as ``portfolio_value``) or a
                non-positive value skips the drawdown check.

        Returns:
            List of violation messages (empty if none).

        Examples:
            >>> from quant_trading.risk.limits import PortfolioLimit
            >>> from quant_trading.strategies.base import Position
            >>> pl = PortfolioLimit(max_positions=20, max_drawdown=0.20)
            >>> positions = {"AAPL": Position(symbol="AAPL", quantity=10, avg_price=150.0, current_price=150.0)}
            >>> pl.check(positions, portfolio_value=100000.0, peak_value=100000.0)
            []

        """
        violations: list[str] = []

        coerced_value = _coerce_finite_float(portfolio_value)
        coerced_peak = _coerce_finite_float(peak_value)
        # An unusable portfolio value reaches the helpers as 0.0, which they
        # already treat as the non-positive path (0.0 risk/leverage).
        helper_value = coerced_value if coerced_value is not None else 0.0

        if len(positions) > self.max_positions:
            violations.append(
                f"Number of positions {len(positions)} exceeds max {self.max_positions}"
            )

        for symbol, pos in positions.items():
            if pos.quantity == 0:
                continue
            pos_pct = (
                gross_exposure(pos) / coerced_value
                if coerced_value is not None and coerced_value > 0
                else 0
            )
            if pos_pct > self.max_position_size:
                violations.append(
                    f"Position {symbol} size {pos_pct:.2%} exceeds max {self.max_position_size:.2%}"
                )

        if (
            coerced_value is not None
            and coerced_peak is not None
            and coerced_peak > 0
            and self.max_drawdown > 0
        ):
            drawdown = (coerced_value - coerced_peak) / coerced_peak
            if drawdown < -self.max_drawdown:
                violations.append(f"Drawdown {drawdown:.2%} exceeds max {self.max_drawdown:.2%}")

        risk_pct = self.portfolio_risk_pct(positions, helper_value)
        if risk_pct > self.max_portfolio_risk:
            violations.append(
                f"Portfolio risk {risk_pct:.2%} exceeds max {self.max_portfolio_risk:.2%}"
            )

        leverage = self.leverage(positions, helper_value)
        if leverage > self.max_leverage:
            violations.append(
                f"Portfolio leverage {leverage:.2f}x exceeds max {self.max_leverage:.2f}x"
            )

        return violations


@dataclass
class CheckResult:
    """Result of a risk check.

    Attributes:
        passed: True if no violations occurred, False otherwise.
        violations: List of violation messages collected during checks.
        timestamp: Time at which the check result was created. Defaults to a
            fixed epoch (:data:`_EPOCH`) so deserialization is deterministic.

    Examples:
        >>> from quant_trading.risk.limits import CheckResult
        >>> res = CheckResult(passed=True)
        >>> res.ok is True
        True
        >>> res.add_violation("Position too large")
        >>> res.passed
        False

    """

    passed: bool
    violations: list[str] = field(default_factory=list)
    timestamp: datetime = field(default_factory=lambda: _EPOCH)

    def to_dict(self) -> dict[str, Any]:
        """Convert the check result to a plain dictionary.

        Returns:
            Dictionary with keys ``passed``, ``violations``, and ``timestamp``
            (as ISO-8601 string).

        Examples:
            >>> from quant_trading.risk.limits import CheckResult
            >>> res = CheckResult(passed=False, violations=["Too big"])
            >>> d = res.to_dict()
            >>> d["passed"], d["violations"]
            (False, ['Too big'])

        """
        return {
            "passed": self.passed,
            "violations": list(self.violations),
            "timestamp": _iso(self.timestamp),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CheckResult":
        """Deserialize a :class:`CheckResult` from a dictionary.

        Missing keys fall back to safe defaults. ISO-8601 timestamps are
        accepted. Non-finite and non-numeric values in numeric fields are
        sanitized to ``0.0``.

        Args:
            data: Dictionary previously produced by :meth:`to_dict`.

        Returns:
            A reconstructed :class:`CheckResult`. A missing or uncoercible
            timestamp falls back to a fixed epoch (:data:`_EPOCH`) so
            deserialization is deterministic and does not depend on the wall
            clock.

        Raises:
            TypeError: If ``passed`` is present and is not a bool.

        Examples:
            >>> from quant_trading.risk.limits import CheckResult
            >>> restored = CheckResult.from_dict({"passed": True})
            >>> restored.passed
            True

        """
        timestamp = _coerce_datetime(data.get("timestamp"))
        if timestamp is None:
            # A missing or uncoercible timestamp falls back to the fixed epoch
            # so deserialization is deterministic (no wall-clock dependency).
            timestamp = _EPOCH
        passed = data.get("passed", True)
        if not isinstance(passed, bool):
            raise TypeError(f"passed must be a bool, got {type(passed).__name__}")
        return cls(
            passed=passed,
            violations=list(data.get("violations") or []),
            timestamp=timestamp,
        )

    @property
    def ok(self) -> bool:
        """Check if result passed.

        Returns:
            True if passed, False otherwise.

        Examples:
            >>> from quant_trading.risk.limits import CheckResult
            >>> CheckResult(passed=True).ok
            True
            >>> CheckResult(passed=False).ok
            False
            >>> res = CheckResult(passed=True)
            >>> res.passed = "x"
            >>> res.ok
            False

        """
        value = getattr(self, "passed", False)
        return bool(isinstance(value, bool) and value)

    def add_violation(self, message: str) -> None:
        """Add a violation and mark result as failed.

        Args:
            message: Description of the violation.

        Examples:
            >>> from quant_trading.risk.limits import CheckResult
            >>> res = CheckResult(passed=True)
            >>> res.add_violation("Position too large")
            >>> res.passed, res.violations
            (False, ['Position too large'])

        """
        self.violations.append(message)
        self.passed = False


__all__ = [
    "CheckResult",
    "PortfolioLimit",
    "PositionLimit",
    "gross_exposure",
]
