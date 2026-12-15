"""Backtest metrics calculation.

This module aggregates return, risk, and trade-level statistics from an
equity curve and a trades DataFrame into a single ``BacktestMetrics``
dataclass. The underlying risk calculations are delegated to
``quant_trading.risk.metrics``.

Examples:
    >>> import pandas as pd
    >>> equity = pd.Series([100000, 105000, 110000])
    >>> trades = pd.DataFrame({"pnl": [1000, -500, 2000]})
    >>> from quant_trading.backtest.metrics import calculate_backtest_metrics
    >>> metrics = calculate_backtest_metrics(equity, trades=trades)
    >>> metrics.num_trades
    3
    >>> metrics.win_rate
    0.6666666666666666

"""

import math
import numbers
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from quant_trading.backtest.trade_log import split_trade_log
from quant_trading.risk.metrics import (
    _validate_periods_per_year,
    _validate_risk_free_rate,
    calculate_calmar_ratio,
    calculate_cvar,
    calculate_information_ratio,
    calculate_max_drawdown,
    calculate_omega_ratio,
    calculate_returns,
    calculate_sharpe_ratio,
    calculate_sortino_ratio,
    calculate_treynor_ratio,
    calculate_ulcer_index,
    calculate_var,
    calculate_volatility,
)


def _finite(value: Any, default: float = 0.0) -> float:
    """Convert a value to a finite float, falling back to ``default``.

    Non-numeric, non-finite (NaN/inf), and unconvertible values are replaced
    with ``default`` so a corrupted dictionary cannot poison a reconstructed
    metrics object with NaN/inf.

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
    Numeric strings are *not* parsed.

    Mirrors the local helper in ``engine.py``.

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
    return result if math.isfinite(result) else None


def _plain(value: Any) -> float:
    """Coerce a float field value to a plain ``float``, falling back to 0.0.

    A finite non-bool ``Real`` (including ``int``, ``np.float64``, ``np.int64``,
    ``Fraction``) becomes a plain ``float`` equal to the stored value;
    bool/``np.bool_``, ``Decimal``, ``str``, ``None``, list, non-finite, and
    oversized values become plain ``0.0``. Numeric strings are never parsed.

    Args:
        value: The value to coerce to a plain float.

    Returns:
        A plain ``float`` equal to the input if finite and non-bool, otherwise ``0.0``.

    Examples:
        >>> _plain(1.5)
        1.5
        >>> _plain(42)
        42.0
        >>> _plain(float("nan"))
        0.0
        >>> _plain(float("inf"))
        0.0
        >>> _plain("not a number")
        0.0
        >>> _plain(None)
        0.0
        >>> _plain(True)
        0.0
        >>> _plain(False)
        0.0
        >>> _plain("3.14")
        3.14
    """
    coerced = _coerce_finite_float(value)
    return coerced if coerced is not None else 0.0


def _plain_int(value: Any) -> int:
    """Coerce a count field value to a plain ``int``, falling back to 0.

    A finite non-bool integral (including integral floats/``Fraction``/
    ``np.int64``) becomes a plain ``int`` equal to the stored value;
    bool/``np.bool_``, ``Decimal``, ``str``, ``None``, list, non-integral,
    non-finite, and oversized values become plain ``0``.

    Args:
        value: The value to coerce to a plain int.

    Returns:
        A plain ``int`` equal to the input if finite, integral, and non-bool,
        otherwise ``0``.

    Examples:
        >>> _plain_int(42)
        42
        >>> _plain_int(42.0)
        42
        >>> _plain_int(float("nan"))
        0
        >>> _plain_int(float("inf"))
        0
        >>> _plain_int("not a number")
        0
        >>> _plain_int(None)
        0
        >>> _plain_int(True)
        0
        >>> _plain_int(False)
        0
        >>> _plain_int("42")
        0
        >>> _plain_int(3.14)
        0
    """
    if isinstance(value, (bool, np.bool_)):
        return 0
    if isinstance(value, numbers.Integral):
        return int(value) if _coerce_finite_float(value) is not None else 0
    coerced = _coerce_finite_float(value)
    if coerced is None or not coerced.is_integer():
        return 0
    return int(coerced)


@dataclass
class BacktestMetrics:
    """Comprehensive backtest performance metrics.

    Aggregates return, risk, and trade-level statistics computed from an
    equity curve and a trades DataFrame. All monetary fields are expressed
    in the account's base currency, while ratios and percentages are
    unitless or expressed as percentages.

    Attributes:
        total_return: Absolute net profit/loss (final value - initial value).
        total_pnl: The realized PnL of the run (sum of the trade log PnL).
            This is the PnL the run booked from trades, so it is not the same
            as ``total_return`` (which includes unrealized PnL of positions
            still open).
        unrealized_pnl: The mark-to-market PnL of the positions that were
            still open when the run ended. Together with ``total_pnl`` it
            explains the change of the portfolio value:
            ``final_value - initial_capital == total_pnl + unrealized_pnl``.
            The engine populates this field because it is the only place that
            knows the open positions;
            :func:`~quant_trading.backtest.metrics.calculate_backtest_metrics`
            sees an equity curve and a trade log, neither of which carries the
            market value of an open position, so the field stays ``0.0`` when
            the function is called directly. A run that ended with every
            position closed also reports ``0.0``. This is not the same figure
            as ``TradeAnalysis.open_position_pnl``, which is the part of
            ``total_pnl`` that the positions that are still open booked.
        total_return_pct: Total return as a percentage of initial value.
        annual_return: Annualized mean return (decimal).
        annual_return_pct: Annualized mean return as a percentage.
        volatility: Annualized volatility of returns.
        max_drawdown: Maximum drawdown as a negative decimal.
        max_drawdown_pct: Maximum drawdown as a negative percentage.
        sharpe_ratio: Annualized Sharpe ratio.
        sortino_ratio: Annualized Sortino ratio.
        calmar_ratio: Calmar ratio (annual return / |max drawdown|).
        win_rate: Fraction of the round trips that were profitable (0.0 - 1.0).
        profit_factor: Gross profit / gross loss (0.0 if no losers).
        num_trades: Number of completed round trips (opening rows excluded).
        num_winning_trades: Number of round trips with a positive PnL.
        num_losing_trades: Number of round trips with a negative PnL.
        avg_win: Average PnL of winning trades (0.0 if none).
        avg_loss: Average PnL of losing trades (negative, 0.0 if none).
        largest_win: Largest single-trade PnL (0.0 if none).
        largest_loss: Smallest (most negative) single-trade PnL (0.0 if none).
        var_95: Value at Risk at 95% confidence (historical method).
        var_99: Value at Risk at 99% confidence (historical method).
        cvar_95: Conditional Value at Risk (Expected Shortfall) at 95% confidence.
        cvar_99: Conditional Value at Risk (Expected Shortfall) at 99% confidence.
        beta: Beta relative to the market benchmark.
        alpha: Jensen's alpha (annualized) relative to the market benchmark.
        treynor_ratio: Treynor ratio (excess return / beta).
        information_ratio: Information ratio (active return / tracking error).
        omega_ratio: Omega ratio (probability-weighted gains/losses vs threshold).

    Examples:
        >>> metrics = BacktestMetrics(total_return=1000.0, sharpe_ratio=1.5)
        >>> metrics.total_return
        1000.0
        >>> metrics.to_dict()["sharpe_ratio"]
        1.5

    """

    # Returns
    total_return: float = 0.0
    total_pnl: float = 0.0
    total_return_pct: float = 0.0
    annual_return: float = 0.0
    annual_return_pct: float = 0.0

    # Risk
    volatility: float = 0.0
    max_drawdown: float = 0.0
    max_drawdown_pct: float = 0.0

    # Ratios
    sharpe_ratio: float = 0.0
    sortino_ratio: float = 0.0
    calmar_ratio: float = 0.0

    # Trade statistics
    win_rate: float = 0.0
    profit_factor: float = 0.0
    num_trades: int = 0
    num_winning_trades: int = 0
    num_losing_trades: int = 0
    avg_win: float = 0.0
    avg_loss: float = 0.0
    largest_win: float = 0.0
    largest_loss: float = 0.0

    # VaR/CVaR
    var_95: float = 0.0
    var_99: float = 0.0
    cvar_95: float = 0.0
    cvar_99: float = 0.0

    # Market-relative metrics (populated when market_returns provided)
    beta: float = 0.0
    alpha: float = 0.0
    treynor_ratio: float = 0.0
    information_ratio: float = 0.0
    omega_ratio: float = 0.0
    ulcer_index: float = 0.0

    # Unrealized PnL of the positions that are still open. It is declared last
    # so that the positional order of the fields above stays the same for
    # callers that build a metrics object positionally.
    unrealized_pnl: float = 0.0

    def __post_init__(self) -> None:
        """Validate construction inputs.

        Raises:
            ValueError: If any field has an invalid type or value.

        Examples:
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> metrics = BacktestMetrics(num_trades=3, num_winning_trades=2, win_rate=0.5)
            >>> metrics.num_trades, metrics.win_rate
            (3, 0.5)
            >>> BacktestMetrics(num_trades=True)
            Traceback (most recent call last):
                ...
            ValueError: invalid num_trades: the value must be an integer (got True)
        """
        # Integer fields: must be non-negative ints, not bool
        for field_name in ("num_trades", "num_winning_trades", "num_losing_trades"):
            value = getattr(self, field_name)
            if isinstance(value, bool) or not isinstance(value, numbers.Integral):
                raise ValueError(  # noqa: TRY004
                    f"invalid {field_name}: the value must be an integer (got {value!r})"
                )
            if value < 0:
                raise ValueError(
                    f"invalid {field_name}: the value must be non-negative (got {value})"
                )
            setattr(self, field_name, int(value))

        # Float fields: must be finite numbers, not bool
        float_fields = (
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
        for field_name in float_fields:
            value = getattr(self, field_name)
            if isinstance(value, bool) or not isinstance(value, numbers.Real):
                raise ValueError(  # noqa: TRY004
                    f"invalid {field_name}: the value must be a number (got {value!r})"
                )
            try:
                if not math.isfinite(value):
                    raise ValueError(
                        f"invalid {field_name}: the value must be finite (got {value})"
                    )
                coerced = float(value)
            except OverflowError:
                raise ValueError(
                    f"invalid {field_name}: the value must be finite (got {value})"
                ) from None
            setattr(self, field_name, coerced)

        # win_rate must be in [0, 1]
        if not (0.0 <= self.win_rate <= 1.0):
            raise ValueError(f"invalid win_rate: the value must be in [0, 1] (got {self.win_rate})")

        # profit_factor must be >= 0
        if self.profit_factor < 0:
            raise ValueError(
                f"invalid profit_factor: the value must be non-negative (got {self.profit_factor})"
            )

    def to_dict(self) -> dict[str, Any]:
        """Convert metrics to a dictionary.

        Returns:
            Dictionary containing all metric values with keys matching
            the attribute names of this dataclass.

        A post-construction mutation of any field is sanitized: each float
        field is gated through the strict local ``_plain`` (a finite
        non-bool ``Real`` — including ``int``, ``np.float64``, ``np.int64``,
        ``Fraction`` — becomes a plain ``float`` equal to the stored value,
        finite negatives preserved; bool/``np.bool_``/``Decimal``/``str``/
        ``None``/list/non-finite/oversized -> plain ``0.0``), and each count
        field is gated through a plain-``int`` preserving gate (a finite
        non-bool integral — including integral floats/``Fraction``/
        ``np.int64`` — becomes a plain ``int`` equal to the stored value;
        unusable -> plain ``0``; finite negatives preserved). Numeric strings
        are never parsed.
        Range and type validation remain ``__post_init__``/``from_dict``'s
        job: a finite-but-out-of-range value (``win_rate=1.5``, a negative
        count) is preserved by ``to_dict`` but rejected by ``from_dict``.

        Examples:
            >>> from decimal import Decimal
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> metrics = BacktestMetrics(total_return=1000.0, sharpe_ratio=1.5, num_trades=3)
            >>> as_dict = metrics.to_dict()
            >>> as_dict["total_return"], as_dict["sharpe_ratio"], as_dict["num_trades"]
            (1000.0, 1.5, 3)
            >>> as_dict["win_rate"]
            0.0
            >>> metrics.total_return = Decimal("5")
            >>> metrics.num_trades = "x"
            >>> metrics.to_dict()["total_return"], metrics.to_dict()["num_trades"]
            (0.0, 0)

        """
        return {
            "total_return": _plain(self.total_return),
            "total_pnl": _plain(self.total_pnl),
            "total_return_pct": _plain(self.total_return_pct),
            "annual_return": _plain(self.annual_return),
            "annual_return_pct": _plain(self.annual_return_pct),
            "volatility": _plain(self.volatility),
            "max_drawdown": _plain(self.max_drawdown),
            "max_drawdown_pct": _plain(self.max_drawdown_pct),
            "sharpe_ratio": _plain(self.sharpe_ratio),
            "sortino_ratio": _plain(self.sortino_ratio),
            "calmar_ratio": _plain(self.calmar_ratio),
            "win_rate": _plain(self.win_rate),
            "profit_factor": _plain(self.profit_factor),
            "num_trades": _plain_int(self.num_trades),
            "num_winning_trades": _plain_int(self.num_winning_trades),
            "num_losing_trades": _plain_int(self.num_losing_trades),
            "avg_win": _plain(self.avg_win),
            "avg_loss": _plain(self.avg_loss),
            "largest_win": _plain(self.largest_win),
            "largest_loss": _plain(self.largest_loss),
            "var_95": _plain(self.var_95),
            "var_99": _plain(self.var_99),
            "cvar_95": _plain(self.cvar_95),
            "cvar_99": _plain(self.cvar_99),
            "beta": _plain(self.beta),
            "alpha": _plain(self.alpha),
            "treynor_ratio": _plain(self.treynor_ratio),
            "information_ratio": _plain(self.information_ratio),
            "omega_ratio": _plain(self.omega_ratio),
            "ulcer_index": _plain(self.ulcer_index),
            "unrealized_pnl": _plain(self.unrealized_pnl),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BacktestMetrics":
        """Deserialize backtest metrics from a dictionary.

        Missing keys fall back to the dataclass defaults, so a dictionary
        produced by :meth:`to_dict` (for example after a JSON round-trip) can
        be reconstructed without carrying every field. Extra keys are ignored.

        Invalid values (booleans, non-numeric, NaN, infinite, out of range)
        are rejected with a clear ``ValueError`` rather than silently coerced
        to defaults. This matches the behavior of direct construction.

        Args:
            data: Dictionary whose keys match metric attribute names.

        Returns:
            BacktestMetrics object populated from the dictionary.

        Raises:
            ValueError: If any value fails validation.

        Examples:
            >>> from quant_trading.backtest.metrics import BacktestMetrics
            >>> restored = BacktestMetrics.from_dict({"sharpe_ratio": 1.5, "num_trades": 7})
            >>> restored.sharpe_ratio, restored.num_trades
            (1.5, 7)

        """
        # Pass raw values to constructor; __post_init__ validates them
        return cls(
            total_return=data.get("total_return", 0.0),
            total_pnl=data.get("total_pnl", 0.0),
            total_return_pct=data.get("total_return_pct", 0.0),
            annual_return=data.get("annual_return", 0.0),
            annual_return_pct=data.get("annual_return_pct", 0.0),
            volatility=data.get("volatility", 0.0),
            max_drawdown=data.get("max_drawdown", 0.0),
            max_drawdown_pct=data.get("max_drawdown_pct", 0.0),
            sharpe_ratio=data.get("sharpe_ratio", 0.0),
            sortino_ratio=data.get("sortino_ratio", 0.0),
            calmar_ratio=data.get("calmar_ratio", 0.0),
            win_rate=data.get("win_rate", 0.0),
            profit_factor=data.get("profit_factor", 0.0),
            num_trades=data.get("num_trades", 0),
            num_winning_trades=data.get("num_winning_trades", 0),
            num_losing_trades=data.get("num_losing_trades", 0),
            avg_win=data.get("avg_win", 0.0),
            avg_loss=data.get("avg_loss", 0.0),
            largest_win=data.get("largest_win", 0.0),
            largest_loss=data.get("largest_loss", 0.0),
            var_95=data.get("var_95", 0.0),
            var_99=data.get("var_99", 0.0),
            cvar_95=data.get("cvar_95", 0.0),
            cvar_99=data.get("cvar_99", 0.0),
            beta=data.get("beta", 0.0),
            alpha=data.get("alpha", 0.0),
            treynor_ratio=data.get("treynor_ratio", 0.0),
            information_ratio=data.get("information_ratio", 0.0),
            omega_ratio=data.get("omega_ratio", 0.0),
            ulcer_index=data.get("ulcer_index", 0.0),
            unrealized_pnl=data.get("unrealized_pnl", 0.0),
        )


def calculate_backtest_metrics(
    equity_curve: pd.Series,
    trades: pd.DataFrame | None = None,
    risk_free_rate: float = 0.02,
    periods_per_year: int = 252,
    unrealized_pnl: float | None = None,
    positions: dict[str, Any] | None = None,
    market_returns: pd.Series | None = None,
) -> BacktestMetrics:
    """Calculate comprehensive backtest metrics from an equity curve.

    Computes return, risk, and trade-level statistics. When the equity
    curve has fewer than two points, all return/risk fields remain at their
    default zero values. Trade statistics are only populated when ``trades``
    is provided, contains at least one row, and includes a ``pnl`` column.

    A trade is a completed round trip: the opening rows are excluded and the
    PnL of a short entry is counted with the cover that closes it. The trade
    statistics therefore agree with
    :func:`~quant_trading.backtest.trade_analysis.analyze_trades` for the
    same trades.

    Args:
        equity_curve: Cumulative portfolio value series indexed by time.
        trades: Optional DataFrame of trades; must contain a ``pnl`` column
            to populate trade statistics.
        risk_free_rate: Annual risk-free rate used for Sharpe/Sortino.
        periods_per_year: Trading periods per year for annualization
            (default 252 for daily data). The same value is applied to the
            annualized return, volatility, Sharpe, Sortino and Calmar
            figures so the metrics stay mutually consistent.
        unrealized_pnl: Optional mark-to-market PnL of positions still
            open at the end of the run. If ``None`` (default), the value
            is taken from ``positions`` if provided, otherwise remains
            ``0.0``. The engine passes the value it computes from open
            positions.
        positions: Optional mapping of symbol to position objects/holdings
            with an ``unrealized_pnl`` attribute. When ``unrealized_pnl``
            is ``None`` and positions are provided, the unrealized PnL is
            summed from them.
        market_returns: Optional benchmark return series. When provided,
            additional market-relative metrics (beta, alpha, treynor_ratio,
            information_ratio) are calculated.

    Returns:
        BacktestMetrics object populated with the computed values.

    Examples:
        >>> import pandas as pd
        >>> equity = pd.Series([100000, 110000, 105000, 115000])
        >>> metrics = calculate_backtest_metrics(equity)
        >>> float(metrics.total_return)
        15000.0
        >>> round(float(metrics.sharpe_ratio), 2)
        9.58

    """
    risk_free_rate = _validate_risk_free_rate(risk_free_rate)
    _validate_periods_per_year(periods_per_year)

    metrics = BacktestMetrics()
    if unrealized_pnl is not None:
        metrics.unrealized_pnl = float(unrealized_pnl)
    elif positions is not None:
        try:
            metrics.unrealized_pnl = float(
                sum(getattr(position, "unrealized_pnl", 0.0) for position in positions.values())
            )
        except Exception:  # noqa: BLE001
            metrics.unrealized_pnl = 0.0
    else:
        metrics.unrealized_pnl = 0.0

    equity_curve = equity_curve.replace([np.inf, -np.inf], np.nan).dropna()
    if len(equity_curve) < 2:
        return BacktestMetrics(**metrics.to_dict())

    initial_value = equity_curve.iloc[0]
    final_value = equity_curve.iloc[-1]

    metrics.total_return = final_value - initial_value
    if initial_value != 0:
        metrics.total_return_pct = (final_value / initial_value - 1) * 100
    else:
        metrics.total_return_pct = 0.0

    returns = calculate_returns(equity_curve)
    if len(returns) > 0:
        metrics.annual_return = returns.mean() * periods_per_year
        metrics.annual_return_pct = metrics.annual_return * 100
        metrics.volatility = calculate_volatility(returns, periods_per_year=periods_per_year)
        metrics.max_drawdown = calculate_max_drawdown(equity_curve)
        metrics.max_drawdown_pct = metrics.max_drawdown * 100
        metrics.sharpe_ratio = calculate_sharpe_ratio(
            returns, risk_free_rate, periods_per_year=periods_per_year
        )
        metrics.sortino_ratio = calculate_sortino_ratio(
            returns, risk_free_rate, periods_per_year=periods_per_year
        )
        metrics.calmar_ratio = calculate_calmar_ratio(
            returns, equity_curve, periods_per_year=periods_per_year
        )
        metrics.var_95 = calculate_var(returns, 0.95)
        metrics.var_99 = calculate_var(returns, 0.99)
        metrics.cvar_95 = calculate_cvar(returns, 0.95)
        metrics.cvar_99 = calculate_cvar(returns, 0.99)
        metrics.omega_ratio = calculate_omega_ratio(returns, periods_per_year=periods_per_year)
        metrics.ulcer_index = calculate_ulcer_index(equity_curve)

    # Market-relative metrics (require market_returns)
    if market_returns is not None:
        market_returns = market_returns.replace([np.inf, -np.inf], np.nan).dropna()
    if market_returns is not None and len(market_returns) > 0:
        from quant_trading.risk.metrics import calculate_alpha, calculate_beta

        beta = calculate_beta(returns, market_returns)
        metrics.beta = beta
        # The information ratio is active return divided by tracking error. It
        # does not depend on beta, so it stays defined even when the portfolio
        # is uncorrelated with the benchmark (beta == 0, for example a flat
        # benchmark whose returns have no variance). Computing it outside the
        # beta guard keeps this function consistent with
        # ``quant_trading.risk.metrics.calculate_all_metrics``.
        metrics.information_ratio = calculate_information_ratio(
            returns, market_returns, periods_per_year=periods_per_year
        )
        if beta != 0:
            metrics.alpha = calculate_alpha(
                returns, market_returns, risk_free_rate, periods_per_year=periods_per_year
            )
            metrics.treynor_ratio = calculate_treynor_ratio(
                returns, market_returns, risk_free_rate, periods_per_year=periods_per_year
            )

    # Trade statistics
    if trades is not None and len(trades) > 0 and "pnl" in trades.columns:
        # A trade is a completed round trip: the opening rows are excluded and
        # the PnL of a short entry is counted with the cover that closes it.
        # The same split drives TradeAnalysis, so the two APIs count the same
        # trades for the same result.
        log = split_trade_log(trades)
        round_trips = log.round_trips

        # The realized PnL of the run is the sum of the trade log
        # Unreachable: split_trade_log returns a copy of the non-empty input
        # whenever the caller already verified len(trades) > 0 and a ``pnl``
        # column is present, so ``log.entries`` is never empty here.
        if not log.entries.empty:  # pragma: no cover
            metrics.total_pnl = float(log.entries["pnl"].replace([np.inf, -np.inf], np.nan).sum())

        finite_pnl = round_trips["pnl"].replace([np.inf, -np.inf], np.nan)
        winning = round_trips[finite_pnl > 0]
        losing = round_trips[finite_pnl < 0]

        metrics.num_trades = len(round_trips)
        metrics.num_winning_trades = len(winning)
        metrics.num_losing_trades = len(losing)
        metrics.win_rate = len(winning) / len(round_trips) if len(round_trips) > 0 else 0

        metrics.avg_win = winning["pnl"].mean() if len(winning) > 0 else 0
        metrics.avg_loss = losing["pnl"].mean() if len(losing) > 0 else 0
        metrics.largest_win = winning["pnl"].max() if len(winning) > 0 else 0
        metrics.largest_loss = losing["pnl"].min() if len(losing) > 0 else 0

        gross_profit = winning["pnl"].sum() if len(winning) > 0 else 0
        gross_loss = abs(losing["pnl"].sum()) if len(losing) > 0 else 0
        metrics.profit_factor = gross_profit / gross_loss if gross_loss > 0 else 0

    # Assignments above bypass __post_init__ and may store numpy/pandas
    # scalars; rebuild through the constructor so every field is coerced
    # to its declared plain int/float type (and revalidated).
    return BacktestMetrics(**metrics.to_dict())


__all__ = [
    "BacktestMetrics",
    "calculate_backtest_metrics",
]
