"""Formatting helpers for the trading system."""

import math
import numbers
from typing import Any

import numpy as np


def _finite(value: Any, default: float = 0.0) -> float:
    """Convert a value to a finite float, falling back to ``default``.

    Non-numeric, non-finite (NaN/inf), and unconvertible values are replaced
    with ``default`` so a corrupted value cannot crash or poison the formatters
    with ``nan``/``inf`` output.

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


def format_currency(value: float, currency: str = "$", decimals: int = 2) -> str:
    """Format a number as a currency string.

    Non-finite (NaN/inf) or non-numeric ``value`` inputs are sanitized to
    ``0.0`` before formatting.

    Args:
        value: Numeric value to format.
        currency: Currency symbol to prepend.
        decimals: Number of decimal places.

    Returns:
        Formatted currency string.

    Examples:
        >>> format_currency(1234.5)
        '$1,234.50'
        >>> format_currency(-1000, decimals=0)
        '-$1,000'
        >>> format_currency(float("nan"))
        '$0.00'
        >>> format_currency(float("inf"))
        '$0.00'

    """
    value = _finite(value)
    sign = "-" if value < 0 else ""
    formatted = f"{abs(value):,.{decimals}f}"
    return f"{sign}{currency}{formatted}"


def format_percent(value: float, decimals: int = 2) -> str:
    """Format a ratio (e.g. 0.05) as a percentage string.

    Non-finite (NaN/inf) or non-numeric ``value`` inputs are sanitized to
    ``0.0`` before formatting.

    Args:
        value: Ratio value to format.
        decimals: Number of decimal places.

    Returns:
        Formatted percentage string.

    Examples:
        >>> format_percent(0.05)
        '5.00%'
        >>> format_percent(1.5, decimals=1)
        '150.0%'
        >>> format_percent(float("nan"))
        '0.00%'
        >>> format_percent(float("-inf"))
        '0.00%'

    """
    value = _finite(value)
    return f"{value * 100:.{decimals}f}%"


def format_number(value: float, decimals: int = 0) -> str:
    """Format a number with thousands separators.

    Non-finite (NaN/inf) or non-numeric ``value`` inputs are sanitized to
    ``0.0`` before formatting.

    Args:
        value: Numeric value to format.
        decimals: Number of decimal places.

    Returns:
        Formatted number string.

    Examples:
        >>> format_number(1234567)
        '1,234,567'
        >>> format_number(1234.5678, decimals=2)
        '1,234.57'
        >>> format_number(float("inf"))
        '0'
        >>> format_number(float("nan"))
        '0'

    """
    value = _finite(value)
    return f"{value:,.{decimals}f}"


def format_basis_points(bps: float, decimals: int = 1) -> str:
    """Format basis points as a human-readable percentage string.

    One basis point equals 0.01%, so 100 basis points = 1.00%.

    Non-finite (NaN/inf) or non-numeric ``bps`` inputs are sanitized to ``0.0``
    before formatting.

    Args:
        bps: Value in basis points.
        decimals: Number of decimal places for the percentage.

    Returns:
        Formatted percentage string representing basis points.

    Examples:
        >>> format_basis_points(100)
        '1.0%'
        >>> format_basis_points(25, decimals=2)
        '0.25%'
        >>> format_basis_points(150)
        '1.5%'
        >>> format_basis_points(float("nan"))
        '0.0%'
        >>> format_basis_points(float("inf"))
        '0.0%'

    """
    bps = _finite(bps)
    return f"{bps / 10000 * 100:.{decimals}f}%"


def format_shares(quantity: float, decimals: int = 0) -> str:
    """Format a share quantity with appropriate decimal places.

    Non-finite (NaN/inf) or non-numeric ``quantity`` inputs are sanitized to
    ``0.0`` before formatting.

    Args:
        quantity: Number of shares/units.
        decimals: Number of decimal places for fractional shares.
            When 0 (default), fractional shares are formatted with up to
            10 decimal places, trailing zeros trimmed, and no scientific
            notation.

    Returns:
        Formatted share quantity string.

    Examples:
        >>> format_shares(100)
        '100'
        >>> format_shares(10.5)
        '10.5'
        >>> format_shares(100, decimals=2)
        '100.00'
        >>> format_shares(1234567.5)
        '1,234,567.5'
        >>> format_shares(10000000.5)
        '10,000,000.5'
        >>> format_shares(float("nan"))
        '0'
        >>> format_shares(float("inf"))
        '0'

    """
    quantity = _finite(quantity)
    # Check if it's a whole number
    if abs(quantity - round(quantity)) < 1e-9:
        if decimals == 0:
            return f"{round(quantity):,}"
        else:
            return f"{round(quantity):,.{decimals}f}"
    else:
        # Has fractional part
        if decimals == 0:
            # Use fixed-point with up to 10 decimal places, trim trailing zeros,
            # avoid scientific notation for large numbers
            formatted = f"{quantity:,.10f}"
            return formatted.rstrip("0").rstrip(".")
        else:
            return f"{quantity:,.{decimals}f}"


def format_duration_days(days: float) -> str:
    """Format a duration in days as a human-readable string.

    Non-finite (NaN/inf) or non-numeric ``days`` inputs are sanitized to
    ``0.0`` before formatting.

    Args:
        days: Number of days.

    Returns:
        Formatted duration string.

    Examples:
        >>> format_duration_days(1)
        '1 day'
        >>> format_duration_days(7)
        '1 week'
        >>> format_duration_days(30)
        '1 month'
        >>> format_duration_days(365)
        '1 year'
        >>> format_duration_days(3)
        '3 days'
        >>> format_duration_days(float("nan"))
        '0 days'
        >>> format_duration_days(float("inf"))
        '0 days'

    """
    days = _finite(days)
    if days < 0:
        return f"-{format_duration_days(abs(days))}"
    if days == 0:
        return "0 days"
    if days < 7:
        if days == 1:
            return "1 day"
        return f"{int(days) if days == int(days) else days} days"
    elif days < 30:
        weeks = days / 7
        if weeks == 1:
            return "1 week"
        if weeks == int(weeks):
            return f"{int(weeks)} weeks"
        return f"{weeks:.1f} weeks"
    elif days < 365:
        months = days / 30.44
        rounded_months = round(months)
        if rounded_months == 1:
            return "1 month"
        if abs(months - rounded_months) < 1e-9:
            return f"{rounded_months} months"
        return f"{months:.1f} months"
    else:
        years = days / 365.25
        rounded_years = round(years)
        if rounded_years == 1:
            return "1 year"
        if abs(years - rounded_years) < 1e-9:
            return f"{rounded_years} years"
        return f"{years:.1f} years"


__all__ = [
    "format_basis_points",
    "format_currency",
    "format_duration_days",
    "format_number",
    "format_percent",
    "format_shares",
]
