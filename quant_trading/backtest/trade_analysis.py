"""Trade-level analysis for backtest results.

>>> import numpy as np
>>> import pandas as pd
>>> from datetime import datetime
>>> from quant_trading.backtest import analyze_trades
>>> from quant_trading.backtest.engine import BacktestResult
>>> from quant_trading.backtest.metrics import BacktestMetrics
>>> dates = pd.date_range("2024-01-01", periods=10)
>>> equity = pd.Series(100000 + np.arange(10) * 100, index=dates)
>>> trades = pd.DataFrame([
...     {"symbol": "AAPL", "action": "buy", "quantity": 10, "price": 150.0,
...      "timestamp": datetime(2024, 1, 5), "commission": 0.0, "slippage": 0.0,
...      "cost": 1500.0, "pnl": 0.0},
...     {"symbol": "AAPL", "action": "sell", "quantity": 10, "price": 160.0,
...      "timestamp": datetime(2024, 1, 6), "commission": 0.0, "slippage": 0.0,
...      "cost": 1600.0, "pnl": 95.0},
... ])
>>> metrics = BacktestMetrics(total_return=95.0, total_return_pct=0.095, num_trades=1,
...                           num_winning_trades=1, num_losing_trades=0)
>>> result = BacktestResult(equity_curve=equity, trades=trades, positions={},
...                         metrics=metrics, start_date=datetime(2024, 1, 1),
...                         end_date=datetime(2024, 1, 10), initial_capital=100000.0,
...                         final_value=100095.0, total_return=95.0, total_return_pct=0.095)
>>> analysis = analyze_trades(result)
>>> analysis.total_trades
1
>>> data = analysis.to_dict()
>>> data["total_trades"] == analysis.total_trades
True

"""

import math
import numbers
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

import numpy as np
import pandas as pd

from quant_trading.backtest.engine import BacktestResult
from quant_trading.backtest.trade_log import split_trade_log
from quant_trading.risk.metrics import calculate_sharpe_ratio, calculate_sortino_ratio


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
    Numeric strings are *not* parsed. Mirrors the local helper in
    ``backtest/metrics.py``.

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
        0.0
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


_SYMBOL_FLOAT_KEYS = frozenset(
    {
        "win_rate",
        "total_pnl",
        "avg_pnl",
        "avg_win",
        "avg_loss",
        "largest_win",
        "largest_loss",
    }
)
_SYMBOL_COUNT_KEYS = frozenset({"total_trades", "winning_trades", "losing_trades"})


def _plain_returns(value: Any) -> dict[str, float] | None:
    """Gate a monthly/weekly returns mapping, preserving ``None``.

    A mapping becomes a new dict with ``str`` keys and plain-``float``
    values (unusable values -> ``0.0``); ``None`` stays ``None`` and any
    other non-mapping value serializes as ``None`` (the field default).

    Args:
        value: A mapping of period keys to return values, or ``None``.

    Returns:
        A sanitized dict with string keys and plain float values, or ``None``.

    Examples:
        >>> _plain_returns({"2024-01": 0.05, "2024-02": float("nan")})
        {'2024-01': 0.05, '2024-02': 0.0}
        >>> _plain_returns(None)
        >>> _plain_returns("not a mapping")
        >>> _plain_returns({"a": 1.0, "b": "bad"})
        {'a': 1.0, 'b': 0.0}
    """
    if value is None:
        return None
    if not isinstance(value, Mapping):
        return None
    return {str(key): _plain(item) for key, item in value.items()}


def _plain_symbol_value(key: Any, value: Any) -> Any:
    """Gate one ``symbol_stats`` inner value by its key's declared type.

    Args:
        key: The statistics key (e.g., "win_rate", "total_trades").
        value: The value to sanitize based on the key's expected type.

    Returns:
        A sanitized value: int for count keys, float for float keys,
        or a plain scalar for unknown keys (bool stays bool, integral stays int,
        other finite reals become float, str/None pass through, else None).

    Examples:
        >>> _plain_symbol_value("total_trades", 42)
        42
        >>> _plain_symbol_value("total_trades", float("nan"))
        0
        >>> _plain_symbol_value("win_rate", 0.65)
        0.65
        >>> _plain_symbol_value("win_rate", "bad")
        0.0
        >>> _plain_symbol_value("unknown_key", "hello")
        'hello'
        >>> _plain_symbol_value("unknown_key", None)
        >>> _plain_symbol_value("unknown_key", True)
        True
        >>> _plain_symbol_value("unknown_key", 3.14)
        3.14
    """
    if key in _SYMBOL_COUNT_KEYS:
        return _plain_int(value)
    if key in _SYMBOL_FLOAT_KEYS:
        return _plain(value)
    # Unknown keys keep a plain scalar (mirroring the engine's nested
    # sanitizer): bool stays bool, integral stays int, other finite reals
    # become float, str/None pass through, everything else becomes None.
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, str) or value is None:
        return value
    if isinstance(value, numbers.Integral):
        return _plain_int(value)
    if isinstance(value, numbers.Real):
        coerced = _coerce_finite_float(value)
        return coerced if coerced is not None else None
    return None


def _plain_symbol_stats(value: Any) -> dict[str, dict[str, Any]] | None:
    """Gate per-symbol stats, preserving ``None``.

    A mapping becomes a new dict keyed by ``str(symbol)`` whose inner
    mappings gate each known count/float key through ``_plain_int``/
    ``_plain``; a non-mapping inner value serializes as ``{}``. ``None``
    stays ``None`` and any other non-mapping value serializes as ``None``.

    Args:
        value: A mapping of symbol to statistics mappings, or ``None``.

    Returns:
        A sanitized dict with string symbol keys and sanitized inner mappings,
        or ``None``.

    Examples:
        >>> _plain_symbol_stats({"AAPL": {"win_rate": 0.6, "total_trades": 10}})
        {'AAPL': {'win_rate': 0.6, 'total_trades': 10}}
        >>> _plain_symbol_stats({"AAPL": {"win_rate": float("nan"), "total_trades": "bad"}})
        {'AAPL': {'win_rate': 0.0, 'total_trades': 0}}
        >>> _plain_symbol_stats(None)
        >>> _plain_symbol_stats("not a mapping")
    """
    if value is None:
        return None
    if not isinstance(value, Mapping):
        return None
    sanitized: dict[str, dict[str, Any]] = {}
    for symbol, stats in value.items():
        if not isinstance(stats, Mapping):
            sanitized[str(symbol)] = {}
            continue
        sanitized[str(symbol)] = {
            str(key): _plain_symbol_value(key, item) for key, item in stats.items()
        }
    return sanitized


@dataclass
class TradeAnalysis:
    """Detailed trade analysis results.

    Attributes:
        total_trades: Total number of completed round trips.
        winning_trades: Number of winning round trips.
        losing_trades: Number of losing round trips.
        win_rate: Fraction of trades that were winners (0-1).
        total_pnl: The PnL the run booked: the sum of the PnL of every row
            of the trade log, which is the PnL of the completed round trips
            plus the PnL of the positions that are still open.
        open_position_pnl: The PnL the positions that are still open at the
            end of the run booked (the entry fee of the shorts that were
            never covered). It is 0.0 when every position was closed.
        avg_pnl: Average PnL per completed round trip.
        median_pnl: Median PnL per completed round trip.
        std_pnl: Standard deviation of the PnL of the round trips.
        avg_win: Average PnL of winning round trips.
        avg_loss: Average PnL of losing round trips (negative, like the PnL
            of the losing trades themselves).
        largest_win: Largest winning round trip PnL.
        largest_loss: Largest losing round trip PnL.
        profit_factor: Gross profit divided by gross loss.
        avg_holding_period: Average holding period in days.
        median_holding_period: Median holding period in days.
        min_holding_period: Minimum holding period in days.
        max_holding_period: Maximum holding period in days.
        max_consecutive_wins: Longest streak of winning round trips.
        max_consecutive_losses: Longest streak of losing round trips.
        current_streak: Length of the current streak.
        current_streak_type: Type of the current streak ("win" or "loss").
        monthly_returns: Monthly return percentages keyed by date.
        weekly_returns: Weekly return percentages keyed by date.
        symbol_stats: Per-symbol trade statistics.
        expectancy: Expected PnL per round trip.
        sharpe_ratio: Annualized Sharpe ratio of the per-trade return series.
        sortino_ratio: Annualized Sortino ratio of the per-trade return series.

    Examples:
        >>> import numpy as np
        >>> import pandas as pd
        >>> from datetime import datetime
        >>> from quant_trading.backtest import analyze_trades
        >>> from quant_trading.backtest.engine import BacktestResult
        >>> from quant_trading.backtest.metrics import BacktestMetrics
        >>> dates = pd.date_range("2024-01-01", periods=10)
        >>> equity = pd.Series(100000 + np.arange(10) * 100, index=dates)
        >>> trades = pd.DataFrame([
        ...     {"symbol": "AAPL", "action": "buy", "quantity": 10, "price": 150.0,
        ...      "timestamp": datetime(2024, 1, 5), "commission": 0.0, "slippage": 0.0,
        ...      "cost": 1500.0, "pnl": 0.0},
        ...     {"symbol": "AAPL", "action": "sell", "quantity": 10, "price": 160.0,
        ...      "timestamp": datetime(2024, 1, 6), "commission": 0.0, "slippage": 0.0,
        ...      "cost": 1600.0, "pnl": 95.0},
        ... ])
        >>> metrics = BacktestMetrics(total_return=95.0, total_return_pct=0.095)
        >>> result = BacktestResult(equity_curve=equity, trades=trades, positions={},
        ...                         metrics=metrics, start_date=datetime(2024, 1, 1),
        ...                         end_date=datetime(2024, 1, 10), initial_capital=100000.0,
        ...                         final_value=100095.0, total_return=95.0, total_return_pct=0.095)
        >>> analysis = analyze_trades(result)
        >>> 0.0 <= analysis.win_rate <= 1.0
        True
        >>> analysis.profit_factor >= 0.0
        True

    """

    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    win_rate: float = 0.0

    # PnL statistics
    total_pnl: float = 0.0
    open_position_pnl: float = 0.0
    avg_pnl: float = 0.0
    median_pnl: float = 0.0
    std_pnl: float = 0.0
    avg_win: float = 0.0
    avg_loss: float = 0.0
    largest_win: float = 0.0
    largest_loss: float = 0.0
    profit_factor: float = 0.0

    # Holding period statistics
    avg_holding_period: float = 0.0
    median_holding_period: float = 0.0
    min_holding_period: float = 0.0
    max_holding_period: float = 0.0

    # Consecutive wins/losses
    max_consecutive_wins: int = 0
    max_consecutive_losses: int = 0
    current_streak: int = 0
    current_streak_type: str = ""

    # Monthly/weekly analysis
    monthly_returns: dict[str, float] | None = None
    weekly_returns: dict[str, float] | None = None

    # Per-symbol analysis
    symbol_stats: dict[str, dict[str, Any]] | None = None

    # Risk metrics
    expectancy: float = 0.0
    sharpe_ratio: float = 0.0
    sortino_ratio: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize the trade analysis to a dictionary.

        Returns:
            Dictionary of all computed trade statistics.

        A post-construction mutation is sanitized: each float field is
        gated through the strict local ``_plain``, each count field through
        a plain-``int`` preserving gate, and ``current_streak_type`` keeps
        its value only when it is a ``str`` (else ``""``). The
        ``monthly_returns``/``weekly_returns`` mappings are copied with
        plain-``float`` values and ``symbol_stats`` is copied with each
        known count/float key gated by its declared type; a non-mapping
        container serializes as ``None`` (the field default, which
        ``None`` itself preserves). Numeric strings are never parsed,
        stored fields are never mutated, and range validation remains
        ``from_dict``'s job.

        Examples:
            >>> from decimal import Decimal
            >>> ta = TradeAnalysis(total_trades=3, win_rate=0.75, total_pnl=1250.5)
            >>> ta.to_dict()["win_rate"]
            0.75
            >>> ta.to_dict()["total_trades"]
            3
            >>> ta.win_rate = Decimal("0.5")
            >>> ta.total_trades = "x"
            >>> ta.to_dict()["win_rate"], ta.to_dict()["total_trades"]
            (0.0, 0)

        """
        return {
            "total_trades": _plain_int(self.total_trades),
            "winning_trades": _plain_int(self.winning_trades),
            "losing_trades": _plain_int(self.losing_trades),
            "win_rate": _plain(self.win_rate),
            "total_pnl": _plain(self.total_pnl),
            "open_position_pnl": _plain(self.open_position_pnl),
            "avg_pnl": _plain(self.avg_pnl),
            "median_pnl": _plain(self.median_pnl),
            "std_pnl": _plain(self.std_pnl),
            "avg_win": _plain(self.avg_win),
            "avg_loss": _plain(self.avg_loss),
            "largest_win": _plain(self.largest_win),
            "largest_loss": _plain(self.largest_loss),
            "profit_factor": _plain(self.profit_factor),
            "avg_holding_period": _plain(self.avg_holding_period),
            "median_holding_period": _plain(self.median_holding_period),
            "min_holding_period": _plain(self.min_holding_period),
            "max_holding_period": _plain(self.max_holding_period),
            "max_consecutive_wins": _plain_int(self.max_consecutive_wins),
            "max_consecutive_losses": _plain_int(self.max_consecutive_losses),
            "current_streak": _plain_int(self.current_streak),
            "current_streak_type": (
                self.current_streak_type if isinstance(self.current_streak_type, str) else ""
            ),
            "monthly_returns": _plain_returns(self.monthly_returns),
            "weekly_returns": _plain_returns(self.weekly_returns),
            "symbol_stats": _plain_symbol_stats(self.symbol_stats),
            "expectancy": _plain(self.expectancy),
            "sharpe_ratio": _plain(self.sharpe_ratio),
            "sortino_ratio": _plain(self.sortino_ratio),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TradeAnalysis":
        """Deserialize trade analysis from a dictionary.

        Missing keys fall back to the dataclass defaults, so a dictionary
        produced by :meth:`to_dict` (for example after a JSON round-trip) can
        be reconstructed without carrying every field. Extra keys are ignored.
        Non-finite numeric values (NaN/inf) are sanitized to safe defaults.

        Args:
            data: Dictionary whose keys match trade analysis attribute names.

        Returns:
            TradeAnalysis object populated from the dictionary.

        Examples:
            >>> ta = TradeAnalysis.from_dict({"total_trades": 4, "win_rate": 0.5})
            >>> ta.total_trades
            4
            >>> ta.win_rate
            0.5

        """
        return cls(
            total_trades=int(_finite(data.get("total_trades", 0))),
            winning_trades=int(_finite(data.get("winning_trades", 0))),
            losing_trades=int(_finite(data.get("losing_trades", 0))),
            win_rate=_finite(data.get("win_rate", 0.0)),
            total_pnl=_finite(data.get("total_pnl", 0.0)),
            open_position_pnl=_finite(data.get("open_position_pnl", 0.0)),
            avg_pnl=_finite(data.get("avg_pnl", 0.0)),
            median_pnl=_finite(data.get("median_pnl", 0.0)),
            std_pnl=_finite(data.get("std_pnl", 0.0)),
            avg_win=_finite(data.get("avg_win", 0.0)),
            avg_loss=_finite(data.get("avg_loss", 0.0)),
            largest_win=_finite(data.get("largest_win", 0.0)),
            largest_loss=_finite(data.get("largest_loss", 0.0)),
            profit_factor=_finite(data.get("profit_factor", 0.0)),
            avg_holding_period=_finite(data.get("avg_holding_period", 0.0)),
            median_holding_period=_finite(data.get("median_holding_period", 0.0)),
            min_holding_period=_finite(data.get("min_holding_period", 0.0)),
            max_holding_period=_finite(data.get("max_holding_period", 0.0)),
            max_consecutive_wins=int(_finite(data.get("max_consecutive_wins", 0))),
            max_consecutive_losses=int(_finite(data.get("max_consecutive_losses", 0))),
            current_streak=int(_finite(data.get("current_streak", 0))),
            current_streak_type=str(data.get("current_streak_type", "")),
            monthly_returns=data.get("monthly_returns"),
            weekly_returns=data.get("weekly_returns"),
            symbol_stats=data.get("symbol_stats"),
            expectancy=_finite(data.get("expectancy", 0.0)),
            sharpe_ratio=_finite(data.get("sharpe_ratio", 0.0)),
            sortino_ratio=_finite(data.get("sortino_ratio", 0.0)),
        )


def _calculate_holding_periods(trades: pd.DataFrame) -> list[float]:
    """Calculate holding periods in days for each completed round trip.

    Buys and sells are matched per symbol using a FIFO queue of open
    entries. Each sell (or portion of a sell) is paired with the oldest
    open entry, and the elapsed days between entry and fill are recorded.

    Args:
        trades: Trade DataFrame with at least ``symbol``, ``timestamp``,
            ``action``, and ``quantity`` columns.

        Returns:
            List of holding periods in days (as floats). Empty when there are
            no completed round trips, and empty when the trades carry no
            ``action`` column (there are then no entries and exits to pair).

        Examples:
            >>> trades = pd.DataFrame([{"symbol":"AAPL","action":"buy","quantity":10,"timestamp":datetime(2024,1,5),"pnl":0.0},{"symbol":"AAPL","action":"sell","quantity":10,"timestamp":datetime(2024,1,6),"pnl":95.0}])
            >>> _calculate_holding_periods(trades)
            [1.0]

    """
    if trades.empty or "pnl" not in trades.columns or "action" not in trades.columns:
        return []

    # Group trades by symbol to find round trips
    holding_periods = []
    for symbol in trades["symbol"].unique():
        symbol_trades = trades[trades["symbol"] == symbol].copy()
        symbol_trades = symbol_trades.sort_values("timestamp")

        # Track long entries (buy -> sell) and short entries (short -> cover)
        # independently, each with its own FIFO queue.
        long_times: list[datetime] = []
        long_quantities: list[float] = []
        short_times: list[datetime] = []
        short_quantities: list[float] = []

        for _, trade in symbol_trades.iterrows():
            action = trade["action"]
            if action == "buy":
                long_times.append(trade["timestamp"])
                long_quantities.append(trade["quantity"])
            elif action == "sell" and long_times:
                qty_sold = trade["quantity"]
                while qty_sold > 0 and long_times:
                    entry_time = long_times[0]
                    entry_qty = long_quantities[0]
                    holding_periods.append(
                        (trade["timestamp"] - entry_time).total_seconds() / 86400
                    )
                    if qty_sold >= entry_qty:
                        qty_sold -= entry_qty
                        long_times.pop(0)
                        long_quantities.pop(0)
                    else:
                        long_quantities[0] -= qty_sold
                        qty_sold = 0
            elif action == "short":
                short_times.append(trade["timestamp"])
                short_quantities.append(trade["quantity"])
            elif action == "cover" and short_times:
                qty_covered = trade["quantity"]
                while qty_covered > 0 and short_times:
                    entry_time = short_times[0]
                    entry_qty = short_quantities[0]
                    holding_periods.append(
                        (trade["timestamp"] - entry_time).total_seconds() / 86400
                    )
                    if qty_covered >= entry_qty:
                        qty_covered -= entry_qty
                        short_times.pop(0)
                        short_quantities.pop(0)
                    else:
                        short_quantities[0] -= qty_covered
                        qty_covered = 0

    return holding_periods


def _calculate_consecutive_streaks(trades: pd.DataFrame) -> tuple[int, int, int, str]:
    """Calculate max consecutive wins/losses and the current streak.

    Streaks are temporal sequences, so the trades are ordered by their
    timestamp before the streaks are counted. The ordering is stable, so trades
    that share a timestamp keep the order they were given in.

    Args:
        trades: Trade DataFrame with a ``pnl`` column and, optionally, a
            ``timestamp`` column used to order the trades.

        Returns:
            Tuple of ``(max_wins, max_losses, current_streak, current_streak_type)``.
            ``current_streak_type`` is ``"win"`` or ``"loss"`` (empty string when
            the streak is zero).

        Examples:
            >>> trades = pd.DataFrame({"pnl": [10.0, 20.0, -5.0]})
            >>> _calculate_consecutive_streaks(trades)
            (2, 1, 1, 'loss')

    """
    if trades.empty or "pnl" not in trades.columns:
        return 0, 0, 0, ""

    if "timestamp" in trades.columns:
        trades = trades.sort_values("timestamp", kind="stable")

    max_wins = 0
    max_losses = 0
    current_wins = 0
    current_losses = 0
    current_streak = 0
    current_streak_type = ""

    for _, trade in trades.iterrows():
        pnl = trade.get("pnl", 0)
        if pnl > 0:
            current_wins += 1
            current_losses = 0
            max_wins = max(max_wins, current_wins)
        elif pnl < 0:
            current_losses += 1
            current_wins = 0
            max_losses = max(max_losses, current_losses)

    if current_wins > 0:
        current_streak = current_wins
        current_streak_type = "win"
    elif current_losses > 0:
        current_streak = current_losses
        current_streak_type = "loss"

    return max_wins, max_losses, current_streak, current_streak_type


def _calculate_monthly_returns(equity_curve: pd.Series) -> dict[str, float]:
    """Calculate monthly returns from an equity curve.

    The equity curve is resampled to month-end, the percentage change between
    consecutive month-ends is computed, and the result is keyed by the
    month-end date as ``"YYYY-MM-DD"``.

    Args:
        equity_curve: Time-indexed portfolio equity values.

        Returns:
            Mapping of month-end date string to monthly return percentage. Empty
            when fewer than two month-end values are available or when the equity
            curve is not indexed by time.

        Examples:
            >>> equity = pd.Series(100000.0 + np.arange(60), index=pd.date_range("2024-01-01", periods=60, freq="D"))
            >>> round(_calculate_monthly_returns(equity)["2024-02-29"], 4)
            0.029

    """
    if len(equity_curve) < 2:
        return {}
    if not isinstance(equity_curve.index, pd.DatetimeIndex):
        return {}

    monthly = equity_curve.resample("ME").last()
    if len(monthly) < 2:
        return {}

    monthly_returns = monthly.pct_change().dropna() * 100
    return {str(cast(pd.Timestamp, k).date()): float(v) for k, v in monthly_returns.items()}


def _calculate_weekly_returns(equity_curve: pd.Series) -> dict[str, float]:
    """Calculate weekly returns from an equity curve.

    The equity curve is resampled to week-end, the percentage change between
    consecutive week-ends is computed, and the result is keyed by the
    week-end date as ``"YYYY-MM-DD"``.

    Args:
        equity_curve: Time-indexed portfolio equity values.

        Returns:
            Mapping of week-end date string to weekly return percentage. Empty
            when fewer than two week-end values are available or when the equity
            curve is not indexed by time.

        Examples:
            >>> equity = pd.Series(100000.0 + np.arange(60), index=pd.date_range("2024-01-01", periods=60, freq="D"))
            >>> round(_calculate_weekly_returns(equity)["2024-01-14"], 4)
            0.007

    """
    if len(equity_curve) < 2:
        return {}
    if not isinstance(equity_curve.index, pd.DatetimeIndex):
        return {}

    weekly = equity_curve.resample("W").last()
    if len(weekly) < 2:
        return {}

    weekly_returns = weekly.pct_change().dropna() * 100
    return {str(cast(pd.Timestamp, k).date()): float(v) for k, v in weekly_returns.items()}


def _calculate_symbol_stats(
    round_trips: pd.DataFrame, entries: pd.DataFrame
) -> dict[str, dict[str, Any]]:
    """Calculate per-symbol trade statistics.

    The trade level figures (the counts, the win rate and the averages) are
    computed over the completed round trips of the symbol. The PnL of the
    symbol is the PnL it booked in the whole log, so the per symbol PnL adds
    up to the PnL of the run even when a position is still open at the end.

    Args:
        round_trips: The completed round trips. They need at least a
            ``symbol`` and a ``pnl`` column.
        entries: The whole trade log. It needs at least a ``symbol`` and a
            ``pnl`` column.

        Returns:
            Mapping of symbol to a dict with ``total_trades``,
            ``winning_trades``, ``losing_trades``, ``win_rate``, ``total_pnl``,
            ``avg_pnl``, ``avg_win``, ``avg_loss``, ``largest_win``, and
            ``largest_loss``. The loss figures are signed, like the top level
            figures of the same name. Empty when the log carries no trades.

        Examples:
            >>> trades = pd.DataFrame([{"symbol":"AAPL","action":"buy","quantity":10,"timestamp":datetime(2024,1,5),"pnl":0.0},{"symbol":"AAPL","action":"sell","quantity":10,"timestamp":datetime(2024,1,6),"pnl":95.0}])
            >>> _calculate_symbol_stats(trades[trades["pnl"] != 0], trades)["AAPL"]["win_rate"]
            1.0

    """
    if entries.empty or "pnl" not in entries.columns or "symbol" not in entries.columns:
        return {}

    stats = {}
    for symbol in entries["symbol"].unique():
        symbol_trades = round_trips[round_trips["symbol"] == symbol]
        symbol_entries = entries[entries["symbol"] == symbol]
        finite_pnl = symbol_trades["pnl"].replace([np.inf, -np.inf], np.nan)
        winning = symbol_trades[finite_pnl > 0]
        losing = symbol_trades[finite_pnl < 0]
        finite_pnl = finite_pnl.dropna()
        finite_count = len(finite_pnl)

        stats[symbol] = {
            "total_trades": len(symbol_trades),
            "winning_trades": len(winning),
            "losing_trades": len(losing),
            "win_rate": len(winning) / len(symbol_trades) if len(symbol_trades) > 0 else 0,
            "total_pnl": float(symbol_entries["pnl"].replace([np.inf, -np.inf], np.nan).sum()),
            "avg_pnl": float(finite_pnl.mean()) if finite_count > 0 else 0,
            "avg_win": float(winning["pnl"].mean()) if len(winning) > 0 else 0,
            "avg_loss": float(losing["pnl"].mean()) if len(losing) > 0 else 0,
            "largest_win": float(winning["pnl"].max()) if len(winning) > 0 else 0,
            "largest_loss": float(losing["pnl"].min()) if len(losing) > 0 else 0,
        }

    return stats


def _equity_at_trade_times(equity_curve: pd.Series, timestamps: pd.Series) -> pd.Series:
    """Look up the portfolio equity at each trade timestamp.

    The equity curve is treated as the value of the account over time, so the
    value known at or before a trade's timestamp is the capital the trade was
    taken with.

    Args:
        equity_curve: Time-indexed portfolio equity values.
        timestamps: Trade timestamps to look up.

        Returns:
            Series of equity values aligned with ``timestamps``. Entries are NaN
            when the equity curve is empty, is not indexed by time, or does not
            cover the timestamp.

        Examples:
            >>> equity = pd.Series(100000 + np.arange(10) * 100, index=pd.date_range("2024-01-01", periods=10))
            >>> timestamps = pd.Series([datetime(2024, 1, 5), datetime(2024, 1, 6)])
            >>> float(_equity_at_trade_times(equity, timestamps)[0])
            100400.0

    """
    resolved: pd.Series = pd.Series(np.nan, index=timestamps.index, dtype=float)

    if equity_curve is None or len(equity_curve) == 0:
        return resolved
    if not isinstance(equity_curve.index, pd.DatetimeIndex):
        return resolved

    equity = equity_curve.sort_index()
    values: list[Any] = []
    for timestamp in timestamps:
        try:
            values.append(equity.asof(timestamp))
        except (TypeError, ValueError):
            values.append(np.nan)

    resolved = pd.Series(values, index=timestamps.index, dtype=float)
    return cast(pd.Series, resolved)


def _calculate_trade_returns(pnl_trades: pd.DataFrame, equity_curve: pd.Series) -> pd.Series:
    """Convert trade PnL into per-trade portfolio returns.

    Each trade's PnL is expressed as a fraction of the portfolio equity at the
    time of the trade. A return series is what a Sharpe or Sortino ratio is
    defined on, and it is comparable between accounts of different sizes.

    Args:
        pnl_trades: Trades with a ``pnl`` column and a ``timestamp`` column.
        equity_curve: Time-indexed portfolio equity values.

        Returns:
            Series of per-trade returns aligned with ``pnl_trades``. Entries are
            NaN when the equity at the trade time is unknown or not positive.

        Examples:
            >>> equity = pd.Series(100000 + np.arange(10) * 100, index=pd.date_range("2024-01-01", periods=10))
            >>> pnl_trades = pd.DataFrame({"pnl": [95.0], "timestamp": [datetime(2024, 1, 6)]})
            >>> float(_calculate_trade_returns(pnl_trades, equity)[0])
            0.000945273631840796

    """
    returns: pd.Series = pd.Series(np.nan, index=pnl_trades.index, dtype=float)

    if pnl_trades.empty or "timestamp" not in pnl_trades.columns:
        return returns

    equity = _equity_at_trade_times(equity_curve, pnl_trades["timestamp"])
    usable = equity > 0
    if not usable.any():
        return returns

    returns.loc[usable] = pnl_trades.loc[usable, "pnl"] / equity.loc[usable]

    return returns


def analyze_trades(
    result: BacktestResult,
    risk_free_rate: float = 0.02,
    periods_per_year: int = 252,
) -> TradeAnalysis:
    """Perform detailed trade analysis on a backtest result.

    The trade level risk metrics are computed on the per-trade return series:
    the PnL of every trade is expressed as a fraction of the portfolio equity
    at the time of the trade. The trade level metrics treat one trade as one
    period, so ``risk_free_rate`` is converted to a per-period rate with
    ``periods_per_year`` and subtracted from the per-trade returns before the
    ratio is annualized.

    A trade is a completed round trip, and the loss figures (``avg_loss``
    and ``largest_loss``) are signed, so they are negative when there are
    losing trades. They report the same numbers as the same figures in
    :class:`~quant_trading.backtest.metrics.BacktestMetrics`.

    The PnL of the run (``total_pnl``) is the PnL the whole trade log
    booked, which is the PnL of the completed round trips plus the PnL of
    the positions that are still open at the end of the run. The trade level
    statistics (the counts, the win rate and the averages) are computed over
    the completed round trips only, and the PnL of the open positions is
    reported apart from them (``open_position_pnl``).

    Args:
        result: BacktestResult to analyze.
        risk_free_rate: Annual risk-free rate for Sharpe/Sortino. It is
            applied to the per-trade return series as a per-period rate.
        periods_per_year: Number of periods per year for annualization. The
            trade level metrics treat a trade as a period, so this is also the
            number of trades per year they assume.

    Returns:
        TradeAnalysis with detailed statistics.

    Examples:
        >>> from quant_trading.backtest.metrics import BacktestMetrics
        >>> equity = pd.Series(100000 + np.arange(10) * 100, index=pd.date_range("2024-01-01", periods=10))
        >>> trades = pd.DataFrame([{"symbol":"AAPL","action":"buy","quantity":10,"timestamp":datetime(2024,1,5),"pnl":0.0},{"symbol":"AAPL","action":"sell","quantity":10,"timestamp":datetime(2024,1,6),"pnl":95.0}])
        >>> metrics = BacktestMetrics(total_return=95.0, total_return_pct=0.095, num_trades=1, num_winning_trades=1, num_losing_trades=0)
        >>> result = BacktestResult(equity_curve=equity, trades=trades, positions={}, metrics=metrics, start_date=datetime(2024, 1, 1), end_date=datetime(2024, 1, 10), initial_capital=100000.0, final_value=100095.0, total_return=95.0, total_return_pct=0.095)
        >>> analysis = analyze_trades(result)
        >>> analysis.total_trades
        1
        >>> analysis.expectancy
        95.0

    """
    if isinstance(periods_per_year, numbers.Real) and not isinstance(
        periods_per_year, numbers.Integral
    ):
        if periods_per_year != int(periods_per_year):
            raise ValueError(
                f"invalid periods_per_year: the value must be an integer (got {periods_per_year})"
            )
        periods_per_year = int(periods_per_year)
    trades = result.trades.copy()

    if trades.empty or "pnl" not in trades.columns:
        return TradeAnalysis()

    # The short entries are paired with the covers that close them, so a short
    # round trip counts as one trade (entry fee + price move belong to the
    # same round trip), mirroring the long side. The metrics use the same
    # split, so both APIs count the same trades.
    log = split_trade_log(trades)

    # Holding periods are computed before the short entry rows are dropped:
    # a short's entry row carries the entry timestamp its cover must be
    # matched against. Dropping it first would leave every short with no
    # holding period (long entries are never dropped).
    holding_periods = _calculate_holding_periods(log.entries)

    # The round trips are the trades with a PnL (opening trades excluded).
    pnl_trades = log.round_trips

    # Non-finite PnL is treated as missing data: the round trips still count
    # as trades, but non-finite PnL values are excluded from the win/loss
    # split and from every derived PnL statistic. This mirrors
    # ``calculate_backtest_metrics`` so the two APIs stay consistent.
    finite_pnl = pnl_trades["pnl"].replace([np.inf, -np.inf], np.nan)
    winning = pnl_trades[finite_pnl > 0]
    losing = pnl_trades[finite_pnl < 0]
    finite_pnl = finite_pnl.dropna()
    finite_count = len(finite_pnl)

    # The PnL of the run is the PnL the whole log booked: the PnL of the
    # completed round trips and the PnL of the positions that are still open.
    # A run that ends with an open short booked the fee of that short, so
    # the PnL of the run is not the PnL of the round trips alone.
    total_pnl = float(log.entries["pnl"].replace([np.inf, -np.inf], np.nan).sum())
    open_position_pnl = log.open_pnl

    gross_profit = float(winning["pnl"].sum()) if len(winning) > 0 else 0.0
    gross_loss = float(abs(losing["pnl"].sum())) if len(losing) > 0 else 0.0

    # Consecutive streaks
    max_wins, max_losses, current_streak, current_streak_type = _calculate_consecutive_streaks(
        pnl_trades
    )

    # Monthly/weekly returns
    monthly_returns = _calculate_monthly_returns(result.equity_curve)
    weekly_returns = _calculate_weekly_returns(result.equity_curve)

    # Symbol stats
    symbol_stats = _calculate_symbol_stats(pnl_trades, log.entries)

    # Expectancy
    win_rate = len(winning) / len(pnl_trades) if len(pnl_trades) > 0 else 0
    avg_win = float(winning["pnl"].mean()) if len(winning) > 0 else 0
    # The loss figures are signed, like the PnL of the losing trades
    # themselves, so the expectancy is the win rate weighted average of the
    # wins and the losses.
    avg_loss = float(losing["pnl"].mean()) if len(losing) > 0 else 0
    # Weight the losses by the actual losing fraction, not ``1 - win_rate``.
    # Break-even round trips (PnL == 0) count as trades (see ``split_trade_log``)
    # but belong to neither the winning nor the losing set, so ``1 - win_rate``
    # would over-weight the losses and make expectancy disagree with
    # ``avg_pnl`` (both are the expected PnL per round trip). Averaging over the
    # finite round trips also keeps expectancy consistent with ``avg_pnl`` when
    # some PnL values are non-finite (excluded from every derived statistic).
    if finite_count > 0:
        expectancy = (len(winning) * avg_win + len(losing) * avg_loss) / finite_count
    else:
        expectancy = 0.0

    # Trade-level Sharpe/Sortino, computed on the per-trade return series so
    # that the risk-free rate can be applied to it.
    trade_returns = _calculate_trade_returns(pnl_trades, result.equity_curve)
    sharpe = calculate_sharpe_ratio(
        trade_returns,
        risk_free_rate,
        periods_per_year=periods_per_year,
    )
    sortino = calculate_sortino_ratio(
        trade_returns,
        risk_free_rate,
        periods_per_year=periods_per_year,
    )

    return TradeAnalysis(
        total_trades=len(pnl_trades),
        winning_trades=len(winning),
        losing_trades=len(losing),
        win_rate=win_rate,
        total_pnl=total_pnl,
        open_position_pnl=open_position_pnl,
        avg_pnl=float(finite_pnl.mean()) if finite_count > 0 else 0.0,
        median_pnl=float(finite_pnl.median()) if finite_count > 0 else 0.0,
        std_pnl=float(finite_pnl.std()) if finite_count > 1 else 0.0,
        avg_win=avg_win,
        avg_loss=avg_loss,
        largest_win=float(winning["pnl"].max()) if len(winning) > 0 else 0.0,
        largest_loss=float(losing["pnl"].min()) if len(losing) > 0 else 0.0,
        profit_factor=gross_profit / gross_loss if gross_loss > 0 else 0.0,
        avg_holding_period=float(np.mean(holding_periods)) if holding_periods else 0.0,
        median_holding_period=float(np.median(holding_periods)) if holding_periods else 0.0,
        min_holding_period=float(np.min(holding_periods)) if holding_periods else 0.0,
        max_holding_period=float(np.max(holding_periods)) if holding_periods else 0.0,
        max_consecutive_wins=max_wins,
        max_consecutive_losses=max_losses,
        current_streak=current_streak,
        current_streak_type=current_streak_type,
        monthly_returns=monthly_returns,
        weekly_returns=weekly_returns,
        symbol_stats=symbol_stats,
        expectancy=expectancy,
        sharpe_ratio=sharpe,
        sortino_ratio=sortino,
    )


def print_trade_analysis(analysis: TradeAnalysis) -> None:
    """Print a formatted trade analysis report.

    Args:
        analysis: TradeAnalysis to print.

    Examples:
        >>> import numpy as np
        >>> import pandas as pd
        >>> from datetime import datetime
        >>> from quant_trading.backtest import analyze_trades
        >>> from quant_trading.backtest.engine import BacktestResult
        >>> from quant_trading.backtest.metrics import BacktestMetrics
        >>> dates = pd.date_range("2024-01-01", periods=10)
        >>> equity = pd.Series(100000 + np.arange(10) * 100, index=dates)
        >>> trades = pd.DataFrame([{"symbol":"AAPL","action":"buy","quantity":10,"price":150.0,"timestamp":datetime(2024,1,5),"commission":0.0,"slippage":0.0,"cost":1500.0,"pnl":0.0},{"symbol":"AAPL","action":"sell","quantity":10,"price":160.0,"timestamp":datetime(2024,1,6),"commission":0.0,"slippage":0.0,"cost":1600.0,"pnl":95.0}])
        >>> metrics = BacktestMetrics()
        >>> result = BacktestResult(equity_curve=equity, trades=trades, positions={}, metrics=metrics, start_date=datetime(2024,1,1), end_date=datetime(2024,1,10), initial_capital=100000.0, final_value=100095.0, total_return=95.0, total_return_pct=0.095)
        >>> analysis = analyze_trades(result)
        >>> print_trade_analysis(analysis)  # doctest: +SKIP

    """
    print(f"\n{'=' * 60}")
    print("Trade Analysis")
    print(f"{'=' * 60}")

    print(f"\n{'Overview':-^60}")
    print(f"Total Trades:      {analysis.total_trades}")
    print(f"Winning Trades:    {analysis.winning_trades}")
    print(f"Losing Trades:     {analysis.losing_trades}")
    print(f"Win Rate:          {analysis.win_rate:.2%}")

    print(f"\n{'PnL Statistics':-^60}")
    print(f"Total PnL:         ${analysis.total_pnl:,.2f}")
    print(f"Open Position PnL: ${analysis.open_position_pnl:,.2f}")
    print(f"Avg PnL/Trade:     ${analysis.avg_pnl:,.2f}")
    print(f"Median PnL/Trade:  ${analysis.median_pnl:,.2f}")
    print(f"Std Dev PnL:       ${analysis.std_pnl:,.2f}")
    print(f"Avg Win:           ${analysis.avg_win:,.2f}")
    print(f"Avg Loss:          ${analysis.avg_loss:,.2f}")
    print(f"Largest Win:       ${analysis.largest_win:,.2f}")
    print(f"Largest Loss:      ${analysis.largest_loss:,.2f}")
    print(f"Profit Factor:     {analysis.profit_factor:.2f}")
    print(f"Expectancy:        ${analysis.expectancy:,.2f}")

    print(f"\n{'Holding Periods':-^60}")
    print(f"Avg Holding Period: {analysis.avg_holding_period:.1f} days")
    print(f"Median Holding:     {analysis.median_holding_period:.1f} days")
    print(f"Min Holding:        {analysis.min_holding_period:.1f} days")
    print(f"Max Holding:        {analysis.max_holding_period:.1f} days")

    print(f"\n{'Streaks':-^60}")
    print(f"Max Consecutive Wins:   {analysis.max_consecutive_wins}")
    print(f"Max Consecutive Losses: {analysis.max_consecutive_losses}")
    print(f"Current Streak:         {analysis.current_streak} ({analysis.current_streak_type})")

    print(f"\n{'Trade-Level Risk':-^60}")
    print(f"Trade Sharpe:   {analysis.sharpe_ratio:.2f}")
    print(f"Trade Sortino:  {analysis.sortino_ratio:.2f}")

    if analysis.monthly_returns:
        print(f"\n{'Monthly Returns':-^60}")
        for month, ret in list(analysis.monthly_returns.items())[-12:]:
            print(f"  {month}: {ret:+.2f}%")

    if analysis.symbol_stats:
        print(f"\n{'Per-Symbol Statistics':-^60}")
        print(
            f"{'Symbol':<10} {'Trades':>7} {'Win%':>7} {'PnL':>12} {'Avg Win':>10} {'Avg Loss':>10}"
        )
        print(f"{'-' * 60}")
        for symbol, stats in sorted(analysis.symbol_stats.items()):
            print(
                f"{symbol:<10} {stats['total_trades']:>7} {stats['win_rate']:>6.1%} "
                f"${stats['total_pnl']:>10,.2f} ${stats['avg_win']:>9,.2f} ${stats['avg_loss']:>9,.2f}"
            )


__all__ = [
    "TradeAnalysis",
    "analyze_trades",
    "print_trade_analysis",
]
