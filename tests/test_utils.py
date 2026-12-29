"""Tests for utility helpers."""

import logging
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

import pytest

from quant_trading.utils import (
    clear_loggers,
    format_basis_points,
    format_currency,
    format_duration_days,
    format_number,
    format_percent,
    format_shares,
    get_logger,
    setup_logger,
)
from quant_trading.utils.formatting import _finite


def test_format_currency() -> None:
    assert format_currency(1234.5) == "$1,234.50"
    assert format_currency(0.0) == "$0.00"
    assert format_currency(-500.0, decimals=0) == "-$500"


def test_format_currency_custom_symbol() -> None:
    assert format_currency(1234.5, currency="€") == "€1,234.50"


def test_format_percent() -> None:
    assert format_percent(0.05) == "5.00%"
    assert format_percent(0.123456, decimals=2) == "12.35%"
    assert format_percent(1.0) == "100.00%"


def test_format_number() -> None:
    assert format_number(1234567.89) == "1,234,568"
    assert format_number(1234.5, decimals=2) == "1,234.50"


def test_format_basis_points() -> None:
    assert format_basis_points(100) == "1.0%"
    assert format_basis_points(25, decimals=2) == "0.25%"
    assert format_basis_points(150) == "1.5%"


def test_format_shares() -> None:
    assert format_shares(100) == "100"
    assert format_shares(10.5) == "10.5"
    assert format_shares(100, decimals=2) == "100.00"
    assert format_shares(100, decimals=0) == "100"
    assert format_shares(10.5, decimals=2) == "10.50"
    assert format_shares(-100) == "-100"
    assert format_shares(-10.5) == "-10.5"


def test_format_duration_days() -> None:
    assert format_duration_days(3) == "3 days"
    assert format_duration_days(1) == "1 day"
    assert format_duration_days(7) == "1 week"
    assert format_duration_days(14) == "2 weeks"
    assert format_duration_days(15) == "2.1 weeks"
    assert format_duration_days(30) == "1 month"
    assert format_duration_days(30.44) == "1 month"
    assert format_duration_days(59) == "1.9 months"
    assert format_duration_days(60.88) == "2 months"
    assert format_duration_days(365) == "1 year"
    assert format_duration_days(365.25) == "1 year"
    assert format_duration_days(730.5) == "2 years"
    assert format_duration_days(800) == "2.2 years"
    assert format_duration_days(0) == "0 days"
    assert format_duration_days(-3) == "-3 days"


def test_format_currency_negative_and_zero_decimals() -> None:
    assert format_currency(-1234.5) == "-$1,234.50"
    assert format_currency(1234.5, decimals=0) == "$1,234"


def test_format_percent_negative_and_zero_decimals() -> None:
    assert format_percent(-0.05) == "-5.00%"
    assert format_percent(0.5, decimals=0) == "50%"


def test_format_number_negative_and_zero_decimals() -> None:
    assert format_number(-1234.5) == "-1,234"
    assert format_number(1234.5, decimals=0) == "1,234"


def test_format_basis_points_negative_zero_and_zero_decimals() -> None:
    assert format_basis_points(-100) == "-1.0%"
    assert format_basis_points(0) == "0.0%"
    assert format_basis_points(100, decimals=0) == "1%"


def test_format_shares_whole_with_decimals_and_negative() -> None:
    assert format_shares(100, decimals=2) == "100.00"
    assert format_shares(-100, decimals=2) == "-100.00"


def test_format_duration_days_fractional_and_negative_fractional() -> None:
    assert format_duration_days(2.5) == "2.5 days"
    assert format_duration_days(-2.5) == "-2.5 days"


# (formatter, expected output when the value is sanitized to 0.0)
_SANITIZED_FORMATTERS: list[tuple[Callable[..., str], str]] = [
    (format_currency, "$0.00"),
    (format_percent, "0.00%"),
    (format_number, "0"),
    (format_basis_points, "0.0%"),
    (format_shares, "0"),
    (format_duration_days, "0 days"),
]

_NON_FINITE_VALUES = [float("nan"), float("inf"), float("-inf")]


@pytest.mark.parametrize("value", _NON_FINITE_VALUES)
def test_format_currency_sanitizes_non_finite(value: float) -> None:
    assert format_currency(value) == "$0.00"


@pytest.mark.parametrize("value", _NON_FINITE_VALUES)
def test_format_percent_sanitizes_non_finite(value: float) -> None:
    assert format_percent(value) == "0.00%"


@pytest.mark.parametrize("value", _NON_FINITE_VALUES)
def test_format_number_sanitizes_non_finite(value: float) -> None:
    assert format_number(value) == "0"


@pytest.mark.parametrize("value", _NON_FINITE_VALUES)
def test_format_basis_points_sanitizes_non_finite(value: float) -> None:
    assert format_basis_points(value) == "0.0%"


@pytest.mark.parametrize("value", _NON_FINITE_VALUES)
def test_format_shares_sanitizes_non_finite(value: float) -> None:
    assert format_shares(value) == "0"


@pytest.mark.parametrize("value", _NON_FINITE_VALUES)
def test_format_duration_days_sanitizes_non_finite(value: float) -> None:
    assert format_duration_days(value) == "0 days"


def test_format_helpers_sanitize_non_numeric() -> None:
    """Non-numeric / None inputs sanitize to the default instead of raising."""
    for func, expected in _SANITIZED_FORMATTERS:
        assert func("not a number") == expected
        assert func(None) == expected


def test_format_helpers_reject_bool() -> None:
    """bool inputs are rejected (not treated as 1.0/0.0), mirroring ``_finite``."""
    for func, expected in _SANITIZED_FORMATTERS:
        assert func(True) == expected
        assert func(False) == expected


def test_finite_handles_oversized_fraction() -> None:
    """An oversized Fraction that makes math.isfinite raise OverflowError returns default."""
    assert _finite(Fraction(10**400, 1)) == 0.0
    assert _finite(Fraction(10**400, 1), default=3.0) == 3.0
    assert _finite(Fraction(-(10**400), 1)) == 0.0


def test_setup_logger_console_only(tmp_path: Path) -> None:
    name = "_test_utils_console_logger"
    logger = setup_logger(name=name, level="WARNING")
    try:
        assert logger.level == logging.WARNING
        assert len(logger.handlers) == 1
    finally:
        clear_loggers(name)


def test_setup_logger_with_file(tmp_path: Path) -> None:
    name = "_test_utils_file_logger"
    log_file = str(tmp_path / "logs" / "test.log")
    logger = setup_logger(name=name, level="DEBUG", log_file=log_file)
    try:
        assert logger.level == logging.DEBUG
        assert len(logger.handlers) == 2
        logger.info("hello world")
        with open(log_file) as f:
            assert "hello world" in f.read()
    finally:
        clear_loggers(name)


def test_setup_logger_idempotent(tmp_path: Path) -> None:
    name = "_test_utils_idempotent_logger"
    log_file = str(tmp_path / "test.log")
    logger = setup_logger(name=name, level="DEBUG", log_file=log_file)
    handler_count = len(logger.handlers)
    logger2 = setup_logger(name=name, level="INFO")
    try:
        assert logger2 is logger
        assert len(logger.handlers) == handler_count
    finally:
        clear_loggers(name)


def test_get_logger_creates_or_returns_existing() -> None:
    """get_logger exercises both the no-handler and existing-handler arms (logging.py:44)."""
    name = "_test_utils_get_logger_both"
    clear_loggers(name)
    fresh = get_logger(name)  # no handlers -> setup_logger invoked
    try:
        assert fresh.name == name
        assert len(fresh.handlers) >= 1
        again = get_logger(name)  # handlers present -> returns existing logger
        assert again is fresh
    finally:
        clear_loggers(name)


def test_format_shares_fractional_and_edge_cases() -> None:
    assert format_shares(10.5, decimals=0) == "10.5"
    assert format_shares(1000.25, decimals=0) == "1,000.25"
    assert format_shares(0) == "0"
    assert format_shares(0, decimals=2) == "0.00"
    assert format_shares(-10.5, decimals=0) == "-10.5"


def test_format_shares_large_fractional_no_scientific_notation() -> None:
    """Regression test: large fractional quantities must not use scientific notation."""
    assert format_shares(1234567.5) == "1,234,567.5"
    assert format_shares(10000000.5) == "10,000,000.5"
    assert format_shares(1e10 + 0.5) == "10,000,000,000.5"
    assert format_shares(1234567.5, decimals=2) == "1,234,567.50"
    assert format_shares(10000000.5, decimals=2) == "10,000,000.50"


def test_format_duration_days_weeks_months_years_edge_cases() -> None:
    assert format_duration_days(2) == "2 days"
    assert format_duration_days(2.5) == "2.5 days"
    assert format_duration_days(14) == "2 weeks"
    assert format_duration_days(10.5) == "1.5 weeks"
    assert format_duration_days(60) == "2.0 months"
    assert format_duration_days(90) == "3.0 months"
    assert format_duration_days(730) == "2.0 years"
    assert format_duration_days(-7) == "-1 week"
    assert format_duration_days(365.25) == "1 year"


def test_clear_loggers_named_and_root() -> None:
    name = "_test_utils_clear_loggers"
    logger = setup_logger(name=name, level="INFO")
    assert len(logger.handlers) >= 1
    clear_loggers(name)
    assert len(logging.getLogger(name).handlers) == 0

    root = logging.getLogger()
    root.addHandler(logging.StreamHandler())
    try:
        assert len(root.handlers) >= 1
        clear_loggers()
        assert len(root.handlers) == 0
    finally:
        clear_loggers()


def test_clear_loggers_swallow_handler_close_error() -> None:
    """clear_loggers must not propagate an error raised by handler.close().

    A handler whose close() raises OSError (or ValueError) is still removed
    from the logger; the exception is swallowed (logging.py:107-108).
    """

    for exc in (OSError, ValueError):
        name = "_test_utils_clear_close_error"
        logger = setup_logger(name=name, level="INFO")
        handler = logger.handlers[0]
        try:
            with patch.object(handler, "close", side_effect=exc("boom")):
                clear_loggers(name)
            assert len(logging.getLogger(name).handlers) == 0
        finally:
            clear_loggers(name)


if __name__ == "__main__":
    import pytest

    pytest.main([__file__, "-v"])
